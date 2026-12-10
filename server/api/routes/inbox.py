"""Inbox（P66：待办/消息两 Tab）。

待办 = 未完成任务 + 逾期任务（I0）；消息 = notification 表（I2 通知中心基础版，
PRD §5.0.5 P0 站内信；WS 实时推送经 infra.events，断线由 Stream 24h 补发兜底）。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from infra.degrade import DegradeReason, degrade
from infra.snowflake import new_id
from modules.crm.models import CrmTask
from modules.notification.models import Notification
from ..deps import actor_of, require_principal
from modules.identity.service import PrincipalContext
from infra.model_call import call_model

router = APIRouter(prefix="/inbox", tags=["inbox"])


@router.get("/todos")
async def todos(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    rows = (
        await session.execute(
            select(CrmTask).where(
                CrmTask.tenant_id == principal.tenant_id,
                CrmTask.owner_user_id == principal.user_id,
                CrmTask.status.in_([0, 2]),
                CrmTask.deleted_at.is_(None),
            ).order_by(CrmTask.deadline.is_(None), CrmTask.deadline).limit(50)
        )
    ).scalars().all()
    return {
        "code": "OK",
        "data": [{"id": t.id, "title": t.title, "deadline": t.deadline, "status": t.status, "overdue": t.status == 2} for t in rows],
    }


@router.get("/messages")
async def messages(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """站内信列表（最近 50 条）+ 未读数（Tab 徽标）。"""
    conds = [Notification.tenant_id == principal.tenant_id, Notification.user_id == principal.user_id, Notification.deleted_at.is_(None)]
    rows = (
        await session.execute(select(Notification).where(*conds).order_by(Notification.id.desc()).limit(50))
    ).scalars().all()
    unread = (
        await session.execute(select(func.count()).select_from(Notification).where(*conds, Notification.read_at.is_(None)))
    ).scalar_one()
    return {
        "code": "OK",
        "data": [
            {"id": n.id, "category": n.category, "title": n.title, "content": n.content,
             "ref": n.ref, "read": n.read_at is not None, "time": n.gmt_create_time}
            for n in rows
        ],
        "unread": unread,
    }


@router.post("/messages/{notification_id}/read")
async def mark_read(notification_id: int, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """标记已读（收件人本人；越权与不存在不可区分 404）。"""
    n = (
        await session.execute(
            select(Notification).where(
                Notification.id == notification_id, Notification.tenant_id == principal.tenant_id,
                Notification.user_id == principal.user_id, Notification.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if n is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    if n.read_at is None:
        n.read_at = datetime.now(UTC)
        n.modifier_id, n.modifier_name = principal.user_id, principal.realname or f"成员{principal.user_id}"
        await session.commit()
    return {"code": "OK", "data": {"id": n.id, "read": True}}


@router.post("/messages/read-all")
async def mark_all_read(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    from sqlalchemy import update

    await session.execute(
        update(Notification)
        .where(
            Notification.tenant_id == principal.tenant_id, Notification.user_id == principal.user_id,
            Notification.read_at.is_(None), Notification.deleted_at.is_(None),
        )
        .values(read_at=datetime.now(UTC), modifier_id=principal.user_id, modifier_name=principal.realname or f"成员{principal.user_id}")
    )
    await session.commit()
    return {"code": "OK", "data": {"read_all": True}}


# ── B-R06：Inbox 摘要（「今日该处理什么、为什么」——确定性聚合 + LLM 解读排序）──

@router.get("/summary")
async def inbox_summary(principal: PrincipalContext = Depends(require_principal),
                        session: AsyncSession = Depends(provide_session)):
    """今日该处理什么（B-R06）：聚合待办/未读卡片/逾期 → LLM 排序与理由（受打扰预算〔E45〕：
    每日一次摘要卡，不逐条打扰）。LLM 不可用 → 确定性聚合列表降级返回（不静默）。"""
    from ..deps import ensure_ai_live

    await ensure_ai_live(principal)  # 摘要会调模型：全局止血时拒绝
    from sqlalchemy import text as _t

    uid = principal.user_id
    agg = {}
    rows = (await session.execute(_t(
        "SELECT 'task_due' AS kind, count(*) AS n FROM crm_task WHERE tenant_id=:t "
        "  AND owner_user_id=:u AND status=0 AND deleted_at IS NULL AND deadline < now() "
        "UNION ALL SELECT 'task_today', count(*) FROM crm_task WHERE tenant_id=:t "
        "  AND owner_user_id=:u AND status=0 AND deleted_at IS NULL AND deadline::date = now()::date "
        "UNION ALL SELECT 'approval_pending', count(*) FROM approval_task WHERE tenant_id=:t "
        "  AND approver_user_id=:u AND status=0 "
        "UNION ALL SELECT 'ai_cards', count(*) FROM notification WHERE tenant_id=:t "
        "  AND user_id=:u AND category='ai_card' AND gmt_create_time > now() - interval '3 days'"),
        {"t": principal.tenant_id, "u": uid})).all()
    agg = {r.kind: int(r.n) for r in rows}
    items = [{"kind": k, "count": v} for k, v in agg.items() if v]
    # 聚合是只读的：先结束事务释放连接，再调 LLM（最长 120s）——否则并发摘要会把连接池占满
    await session.commit()

    from infra.llm_gateway import LlmUnavailable, LocalPoolFull
    from infra.quota import QuotaExceeded

    from ai.skill_registry import try_resolve_skill

    _spec = await try_resolve_skill(session, principal.tenant_id, "project.daily_brief",
                                    agent_id="a3_project")
    if _spec is not None:
        system = _spec.body
        _skill_version = _spec.version
        _skill_dc = _spec.max_data_class
    else:
        _skill_version = "unknown"
        _skill_dc = None
        system = ("你是 NovaCRM 的日程助手。基于用户今日的工作聚合数据，输出「今日该处理什么、为什么」"
                  "的摘要 JSON：{\"summary\": \"2-3 句\", \"order\": [按优先级排序的 kind 列表], "
                  "\"reason\": \"排序理由（引用数字）\"}。只输出 JSON。")
    user = f"工作聚合：{json.dumps(items, ensure_ascii=False)}"
    try:
        result = await call_model(tenant_id=principal.tenant_id, route_key="*.evaluate",
                                       system=system, user_content=user, temperature=0.2,
                                       max_tokens=400, agent_id="a3_project", skill_version=_skill_version,
                                       call_data_class=_skill_dc,
                                       state_truncated=False)
        from infra.llm_json import parse_json_object

        interp = parse_json_object(result.content) or {}
        degraded = False
    except (LlmUnavailable, LocalPoolFull, QuotaExceeded) as exc:
        interp = {"summary": f"今日待处理：任务逾期 {agg.get('task_due', 0)} 件、今日到期 "
                             f"{agg.get('task_today', 0)} 件、待审批 {agg.get('approval_pending', 0)} 件、"
                             f"近 3 日 AI 卡片 {agg.get('ai_cards', 0)} 张。"}
        degraded = True
    except Exception as exc:  # noqa: BLE001 —— 任何未归类的模型/解析异常都降级，绝不 500（B-R06 可用性）
        degrade(DegradeReason.OTHER, role="api", where="inbox_summary", error=str(exc))
        interp = {"summary": f"今日待处理：任务逾期 {agg.get('task_due', 0)} 件、今日到期 "
                             f"{agg.get('task_today', 0)} 件、待审批 {agg.get('approval_pending', 0)} 件、"
                             f"近 3 日 AI 卡片 {agg.get('ai_cards', 0)} 张。"}
        degraded = True
    return {"code": "OK", "data": {"items": items, "summary": interp.get("summary"),
                                   "order": interp.get("order"), "reason": interp.get("reason"),
                                   "degraded": degraded}}


# ── V3-P0-3：建议 → 办理闭环（derived / plan / auto action 聚合）──────────────

OWNED_TABLES: dict[str, tuple[str, str]] = {
    "crm_lead": ("crm_lead", "owner_user_id"),
    "crm_customer": ("crm_customer", "owner_user_id"),
    "crm_opportunity": ("crm_opportunity", "owner_user_id"),
    "crm_task": ("crm_task", "owner_user_id"),
}

_OWNED_WHERE = """
( (d.obj_type = 'crm_lead' AND EXISTS (SELECT 1 FROM crm_lead x WHERE x.id = d.obj_id
      AND x.tenant_id = d.tenant_id AND x.owner_user_id = :u AND x.deleted_at IS NULL))
  OR (d.obj_type = 'crm_customer' AND EXISTS (SELECT 1 FROM crm_customer x WHERE x.id = d.obj_id
      AND x.tenant_id = d.tenant_id AND x.owner_user_id = :u AND x.deleted_at IS NULL))
  OR (d.obj_type = 'crm_opportunity' AND EXISTS (SELECT 1 FROM crm_opportunity x WHERE x.id = d.obj_id
      AND x.tenant_id = d.tenant_id AND x.owner_user_id = :u AND x.deleted_at IS NULL))
  OR (d.obj_type = 'crm_task' AND EXISTS (SELECT 1 FROM crm_task x WHERE x.id = d.obj_id
      AND x.tenant_id = d.tenant_id AND x.owner_user_id = :u AND x.deleted_at IS NULL)) )
"""


async def _owned(session: AsyncSession, tenant_id: int, user_id: int,
                 obj_type: str, obj_id: int) -> bool:
    """对象归属判定（fail-closed）：未登记类型/非负责人 = False，避免越权读建议。"""
    spec = OWNED_TABLES.get(obj_type)
    if spec is None:
        return False
    table, col = spec
    row = (await session.execute(sql_text(
        f"SELECT 1 FROM {table} WHERE tenant_id = :t AND id = :i AND {col} = :u "
        f"AND deleted_at IS NULL LIMIT 1"), {"t": tenant_id, "i": obj_id, "u": user_id})).scalar_one_or_none()
    return row is not None


@router.get("/suggestions")
async def suggestions(limit: int = 30,
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """今日建议（V3-P0-3）：派生层判断 + 待决 Plan + 可撤销自动动作，按负责人过滤。"""
    limit = max(1, min(int(limit), 50))
    rows = (await session.execute(sql_text(
        "SELECT d.id, d.obj_type, d.obj_id, d.kind, d.value, d.evidence, d.confidence, "
        "d.skill_id, d.skill_version, d.agent_id, d.run_id, d.model, d.gmt_create_time, "
        "COALESCE("
        " (SELECT x.project_name FROM crm_lead x WHERE x.id = d.obj_id AND x.tenant_id = d.tenant_id AND x.deleted_at IS NULL),"
        " (SELECT x.customer_name FROM crm_customer x WHERE x.id = d.obj_id AND x.tenant_id = d.tenant_id AND x.deleted_at IS NULL),"
        " (SELECT x.project_name FROM crm_opportunity x WHERE x.id = d.obj_id AND x.tenant_id = d.tenant_id AND x.deleted_at IS NULL),"
        " (SELECT x.title FROM crm_task x WHERE x.id = d.obj_id AND x.tenant_id = d.tenant_id AND x.deleted_at IS NULL)"
        ") AS obj_title "
        f"FROM ai_derived d WHERE d.tenant_id = :t AND d.deleted_at IS NULL AND {_OWNED_WHERE} "
        "ORDER BY d.gmt_create_time DESC LIMIT :lim"),
        {"t": principal.tenant_id, "u": principal.user_id, "lim": limit})).mappings().all()

    from ai.ui_protocol import build_component

    items: list[dict] = []
    for r in rows:
        v = r["value"] or {}
        if not isinstance(v, dict):
            v = {}
        conf = float(r["confidence"]) if r["confidence"] is not None else None
        try:  # AG-UI：后端只产白名单组件描述，前端按白名单渲染
            ui = build_component("suggestion", {
                "title": r["obj_title"] or r["obj_type"], "conclusion": v.get("conclusion"),
                "next_step": v.get("next_step"), "confidence": conf,
            })
        except ValueError:
            ui = None
        items.append({
            "type": "derived", "id": str(r["id"]),
            "obj_type": r["obj_type"], "obj_id": str(r["obj_id"]), "title": r["obj_title"],
            "kind": r["kind"], "skill_id": r["skill_id"], "agent_id": r["agent_id"],
            "confidence": conf,
            "conclusion": v.get("conclusion"), "reason": v.get("reason"),
            "next_step": v.get("next_step"), "investigation": v.get("investigation"),
            "ui": ui, "time": r["gmt_create_time"],
        })

    from ai.ledger import AiAction, AiPlan
    from sqlalchemy import or_

    plans = (await session.execute(
        select(AiPlan).where(AiPlan.tenant_id == principal.tenant_id, AiPlan.status == "pending",
                             AiPlan.deleted_at.is_(None),
                             or_(AiPlan.creator_id == principal.user_id,
                                 AiPlan.on_behalf == principal.membership_id))
        .order_by(AiPlan.id.desc()).limit(limit))).scalars().all()
    for p in plans:
        items.append({
            "type": "plan", "id": str(p.id), "op": p.op, "agent_id": p.agent_id,
            "target_type": p.target_type, "target_id": p.target_id, "diff": p.diff,
            "reason": p.reason, "status": p.status, "expires_at": p.expires_at,
            "time": p.gmt_create_time,
        })

    actions = (await session.execute(
        select(AiAction).where(AiAction.tenant_id == principal.tenant_id,
                               AiAction.status == "auto_applied",
                               AiAction.deleted_at.is_(None),
                               AiAction.proposed_by == principal.user_id)
        .order_by(AiAction.id.desc()).limit(limit))).scalars().all()
    for a in actions:
        items.append({
            "type": "action", "id": str(a.id),
            "tool_id": (a.diff or {}).get("tool_call", {}).get("tool_id"),
            "status": a.status, "undo_payload": a.undo_payload,
            "time": a.gmt_create_time,
        })

    items.sort(key=lambda x: str(x.get("time") or ""), reverse=True)
    return {"code": "OK", "data": {"items": items, "limit": limit}}


class SuggestionTaskBody(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    deadline: datetime | None = None


@router.post("/suggestions/{derived_id}/task")
async def suggestion_to_task(derived_id: int, body: SuggestionTaskBody,
                             session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    """把建议转为 task.create Plan（不直接建任务；人确认后才执行）。同建议幂等。"""
    row = (await session.execute(sql_text(
        "SELECT id, tenant_id, obj_type, obj_id, value, skill_version, agent_id, run_id, model "
        "FROM ai_derived WHERE id = :i AND tenant_id = :t AND deleted_at IS NULL"),
        {"i": derived_id, "t": principal.tenant_id})).mappings().one_or_none()
    if row is None or not await _owned(session, principal.tenant_id, principal.user_id,
                                       str(row["obj_type"]), int(row["obj_id"])):
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    v = row["value"] if isinstance(row["value"], dict) else {}
    title = (body.title or str(v.get("next_step") or v.get("conclusion") or "")).strip()[:200] or "跟进 AI 建议"
    # 幂等：同一 derived 已有待决 task.create Plan → 返回原 Plan
    existing = (await session.execute(sql_text(
        "SELECT id FROM ai_plan WHERE tenant_id = :t AND op = 'task.create' AND status = 'pending' "
        "AND target_type = :tt AND target_id = :ti AND deleted_at IS NULL "
        "AND diff->>'derived_id' = :d LIMIT 1"),
        {"t": principal.tenant_id, "tt": row["obj_type"], "ti": str(row["obj_id"]),
         "d": str(derived_id)})).scalar_one_or_none()
    if existing is not None:
        return {"code": "OK", "data": {"plan_id": str(existing), "status": "pending", "idempotent": True}}

    from ai.plan_service import create_plan

    # Plan 执行器从 diff.args / diff.tool_call.args 取工具入参（plan_service.execute_plan）；
    # 顶层 title/deadline 仅用于列表展示与幂等键，必须同步一份可执行参数。
    obj_type = str(row["obj_type"])
    deadline = body.deadline.isoformat() if body.deadline else None
    task_args: dict = {"title": title, "deadline": deadline}
    related_type = {"crm_lead": 1, "crm_customer": 2, "crm_opportunity": 3}.get(obj_type)
    if related_type is not None:
        task_args["related"] = {"obj_type": related_type, "obj_id": int(row["obj_id"])}
    uid, uname = actor_of(principal)
    out = await create_plan(
        session, tenant_id=principal.tenant_id, agent_id=str(row["agent_id"] or "a3_project"),
        run_id=int(row["run_id"]) if row["run_id"] is not None else None,
        on_behalf=principal.membership_id, op="task.create",
        target_type=obj_type, target_id=str(row["obj_id"]),
        diff={"args": task_args,
              "tool_call": {"tool_id": "crm.task.create", "args": task_args},
              "title": title, "deadline": deadline,
              "derived_id": str(derived_id), "source": "ai_suggestion",
              "conclusion": v.get("conclusion"), "next_step": v.get("next_step")},
        reason=str(v.get("conclusion") or "AI 建议转任务")[:1000],
        proposed_by=uid, proposed_name=uname, current_values=None,
        skill_version=row["skill_version"], model=row["model"],
    )
    await session.commit()
    return {"code": "OK", "data": {**out, "idempotent": False}}


class SuggestionFeedbackBody(BaseModel):
    decision: str = Field(pattern="^(accept|ignore)$")
    comment: str | None = Field(default=None, max_length=500)


@router.post("/suggestions/{derived_id}/feedback")
async def suggestion_feedback(derived_id: int, body: SuggestionFeedbackBody,
                              session: AsyncSession = Depends(provide_session),
                              principal: PrincipalContext = Depends(require_principal)):
    """采纳/忽略建议：写 ai_feedback（👍 回流 golden / 👎 进 Annotation Queue）。"""
    row = (await session.execute(sql_text(
        "SELECT id, obj_type, obj_id FROM ai_derived WHERE id = :i AND tenant_id = :t "
        "AND deleted_at IS NULL"), {"i": derived_id, "t": principal.tenant_id})).mappings().one_or_none()
    if row is None or not await _owned(session, principal.tenant_id, principal.user_id,
                                       str(row["obj_type"]), int(row["obj_id"])):
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    from worker.feedback_pipeline import record_feedback

    uid, uname = actor_of(principal)
    rating = "thumb_up" if body.decision == "accept" else "thumb_down"
    out = await record_feedback(session, tenant_id=principal.tenant_id, user_id=uid, realname=uname,
                                derived_id=derived_id, rating=rating, comment=body.comment)
    from modules.identity.models import SysAuditLog

    session.add(SysAuditLog(
        id=new_id(), tenant_id=principal.tenant_id, category="AI", actor_type=1,
        actor_id=uid, actor_name=uname, action="suggestion.feedback",
        target_type="ai_derived", target_id=str(derived_id),
        after={"decision": body.decision, "rating": rating},
    ))
    await session.commit()
    return {"code": "OK", "data": out}
