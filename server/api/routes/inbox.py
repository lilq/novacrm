"""Inbox（P66：待办/消息两 Tab）。

待办 = 未完成任务 + 逾期任务（I0）；消息 = notification 表（I2 通知中心基础版，
PRD §5.0.5 P0 站内信；WS 实时推送经 infra.events，断线由 Stream 24h 补发兜底）。
"""

from __future__ import annotations

import json

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.crm.models import CrmTask
from modules.notification.models import Notification
from ..deps import require_principal
from modules.identity.service import PrincipalContext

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
    from sqlalchemy import func, text as _t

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

    from infra.llm_gateway import LlmUnavailable, LocalPoolFull, chat_completion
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
        result = await chat_completion(tenant_id=principal.tenant_id, route_key="*.evaluate",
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
    return {"code": "OK", "data": {"items": items, "summary": interp.get("summary"),
                                   "order": interp.get("order"), "reason": interp.get("reason"),
                                   "degraded": degraded}}
