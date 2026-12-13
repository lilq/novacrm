"""AI 治理台 + Plan 账本路由（I5；P44 AI 治理台 / P43 提案与撤销 / overlay 六键 / GATE-2 机检）。

- /ai/plans：Plan 列表（状态过滤）；/ai/plans/{id}/accept|reject：确认/拒绝（maker-checker +
  单管理员 24h 冷却 + 执行前重判 + 字段级 stale）
- /ai/actions/{id}/undo：auto_applied 撤销（72h 窗口 / UNDO.CONFLICT / UNDO.EXPIRED）
- /ai/gov/overview：止血状态 + Plan 确认记录 + auto_applied/撤销 + 用量聚合（P44）
- /ai/gov/overlays：overlay 列表/发起/确认/拒绝（六键白名单只降不升，双人确认，单管理员 24h 冷却）
- /ai/gov/observe：observe 窗口达成表（GATE-2 机检证据源）
- /ai/derived/{id}/feedback：派生层卡片反馈（LE-P0-1：👍 回流 golden / 👎 Annotation Queue / ↩️ 恢复）
- /ai/feedback/queue：Annotation Queue 查询；/ai/feedback/{id}/resolve：人工重写出队（落 golden）
"""
from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.ledger import AgentRun, AiAction, AiAgentOverlay, AiObservedAction, AiPlan
from ai.plan_service import (
    TOOL_UNDO_TABLE,
    Gate2Error,
    PlanError,
    UndoConflict,
    accept_plan,
    confirm_overlay,
    effective_overlay,
    execute_plan,
    propose_overlay,
    reject_overlay,
    reject_plan,
    undo_action,
    validate_overlay,
)
from infra.db import provide_session
from infra.snowflake import new_id
from modules.identity.models import SysAuditLog, SysMembership
from modules.identity.service import PrincipalContext, is_flag_on, kb_tokens

from ..deps import actor_of, require_principal, require_step_up

router = APIRouter(prefix="/ai/gov", tags=["ai-governance"])


def _plan_err(exc: PlanError) -> HTTPException:
    status = {
        "PLAN.STALE_FIELDS": 409,
        "PLAN.BLOCKED": 409,
        "PLAN.INVALID": 422,
        "UNDO.CONFLICT": 409,
        "UNDO.EXPIRED": 410,
        "GATE2.NOT_SATISFIED": 403,
    }.get(exc.code, 422)
    return HTTPException(status_code=status, detail={"code": exc.code, "errors": exc.errors})


async def _tenant_member_count(session: AsyncSession, tenant_id: int) -> int:
    rows = (
        await session.execute(
            select(SysMembership.id).where(SysMembership.tenant_id == tenant_id,
                                           SysMembership.deleted_at.is_(None),
                                           SysMembership.status == 1)
        )
    ).scalars().all()
    return len(rows)


async def _gate2_audit(session: AsyncSession, principal: PrincipalContext, agent_id: str, info: dict) -> None:
    """gate2.reject 留痕（ITERATIONS §8「被拒并留痕」）——自提交：调用点在 raise 前，外层不会 commit。"""
    uid, uname = actor_of(principal)
    session.add(SysAuditLog(
        id=new_id(), tenant_id=principal.tenant_id, category="AI", actor_type=1,
        actor_id=uid, actor_name=uname, action="gate2.reject",
        target_type="ai_agent", target_id=agent_id,
        before={"window": info}, after={"reason": "observe window not satisfied"},
    ))
    await session.commit()


class OverlayBody(BaseModel):
    agent_id: str = Field(max_length=64)
    skill: str | None = Field(default=None, max_length=128)
    overlay: dict = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=255)


@router.post("/overlays", status_code=201)
async def create_overlay(body: OverlayBody, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """发起 overlay 变更（六键白名单、相对生效值只降不升；单管理员租户 24h 冷却）。"""
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": ["仅管理员可变更自治配置"]})
    uid, uname = actor_of(principal)
    try:
        validate_overlay(body.overlay)
        member_cnt = await _tenant_member_count(session, principal.tenant_id)
        result = await propose_overlay(
            session, tenant_id=principal.tenant_id, proposed_by=uid, agent_id=body.agent_id,
            skill=body.skill, overlay=body.overlay, note=body.note, single_admin=member_cnt <= 1,
        )
    except PlanError as exc:
        raise _plan_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": result}


@router.get("/overlays")
async def list_overlays(session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    rows = (
        await session.execute(
            select(AiAgentOverlay).where(AiAgentOverlay.tenant_id == principal.tenant_id)
            .order_by(AiAgentOverlay.id.desc()).limit(100)
        )
    ).scalars().all()
    current = await effective_overlay(session, principal.tenant_id, "m0_copilot", None)
    return {"code": "OK", "data": [
        {"id": str(r.id), "agent_id": r.agent_id, "skill": r.skill, "overlay": r.overlay,
         "state": r.state, "proposed_by": str(r.proposed_by),
         "confirmed_by": str(r.confirmed_by) if r.confirmed_by else None,
         "cooling_until": r.cooling_until, "note": r.note, "time": r.gmt_create_time}
        for r in rows
    ], "effective": current}


class OverlayConfirmBody(BaseModel):
    decision: str = Field(pattern="^(confirm|reject)$")


@router.post("/overlays/{overlay_id}/confirm")
async def confirm_overlay_route(overlay_id: int, body: OverlayConfirmBody,
                                _step_up: None = Depends(require_step_up),
                                session: AsyncSession = Depends(provide_session),
                                principal: PrincipalContext = Depends(require_principal)):
    """确认/拒绝 overlay（confirmed_by ≠ proposed_by〔R46〕；单管理员须过 24h 冷却）。

    GATE-2 G2-2 机检：确认 autonomy=L1 的 overlay 前校验 observe 窗口，未跑满即拒并留痕
    （ITERATIONS §8 验收句「未跑满 observe 的档位在配置 L1 时被拒并留痕」）。
    """
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": ["仅管理员可确认自治配置"]})
    uid, uname = actor_of(principal)
    row = (
        await session.execute(
            select(AiAgentOverlay).where(AiAgentOverlay.id == overlay_id,
                                         AiAgentOverlay.tenant_id == principal.tenant_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    try:
        if body.decision == "confirm":
            if (row.overlay or {}).get("autonomy") == "L1":
                from ai.plan_service import require_gate2_or_raise
                await require_gate2_or_raise(session, principal.tenant_id, row.agent_id, row.skill,
                                             (uid, uname))
            result = await confirm_overlay(session, principal.tenant_id, overlay_id, uid)
        else:
            result = await reject_overlay(session, principal.tenant_id, overlay_id, uid)
    except Gate2Error as exc:
        await _gate2_audit(session, principal, row.agent_id, {"skill": row.skill})  # 内部自提交
        raise HTTPException(status_code=403, detail={"code": "GATE2.NOT_SATISFIED", "message": str(exc)}) from exc
    except PlanError as exc:
        raise _plan_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": result}


@router.get("/observe")
async def observe_windows(session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """observe 窗口达成表（GATE-2 机检证据源，按 agent×skill 聚合可回查）。"""
    from sqlalchemy import func

    rows = (
        await session.execute(
            select(AiObservedAction.agent_id, AiObservedAction.skill,
                   func.count().label("n"), func.min(AiObservedAction.gmt_create_time).label("first_at"),
                   func.max(AiObservedAction.gmt_create_time).label("last_at"))
            .where(AiObservedAction.tenant_id == principal.tenant_id)
            .group_by(AiObservedAction.agent_id, AiObservedAction.skill)
        )
    ).mappings().all()
    data = []
    for r in rows:
        n = int(r["n"] or 0)
        span = 0.0
        if r["first_at"] and r["last_at"]:
            span = (r["last_at"] - r["first_at"]).total_seconds() / 86400
        data.append({"agent_id": r["agent_id"], "skill": r["skill"], "count": n,
                     "span_days": round(span, 2), "satisfied": n >= 200 or span >= 7,
                     "first_at": r["first_at"], "last_at": r["last_at"]})
    return {"code": "OK", "data": data}


class PlanDecideBody(BaseModel):
    note: str | None = Field(default=None, max_length=400)
    # B-W03 modified 生产入口（2026-11-28 核查修复）：确认人可改 args 后再接受——
    # 传 modified_args 且 ≠ 原始 args 时 Plan 落 modified 态（diff 记「AI 提案 vs 人改后」）
    modified_args: dict | None = Field(default=None, max_length=None)
    # EV8 逐笔授权码（POST /plans/{id}/authorize-challenge 签发；flag ff_stepup_grant 开启时必填）
    stepup_code: str | None = Field(default=None, max_length=16)


@router.post("/plans/{plan_id}/authorize-challenge")
async def authorize_plan_challenge(plan_id: int,
                                   session: AsyncSession = Depends(provide_session),
                                   principal: PrincipalContext = Depends(require_principal)):
    """EV8：签发绑定该 Plan 的一次性授权码（短过期 ≤10min，challenge 防跨单重放）。"""
    if not await is_flag_on(principal.tenant_id, "ff_stepup_grant"):
        raise HTTPException(status_code=403, detail={"code": "STEPUP.DISABLED",
                                                     "errors": ["逐笔授权未启用（ff_stepup_grant off）"]})
    row = (await session.execute(
        select(AiPlan).where(AiPlan.id == plan_id, AiPlan.tenant_id == principal.tenant_id,
                             AiPlan.deleted_at.is_(None)))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    uid, uname = actor_of(principal)
    from ai.stepup import issue_challenge

    grant = await issue_challenge(session, tenant_id=principal.tenant_id, target_type="plan",
                                  target_id=str(plan_id), created_by=uname)
    await session.commit()
    return {"code": "OK", "data": grant}


@router.post("/plans/{plan_id}/accept")
async def accept_plan_route(plan_id: int, body: PlanDecideBody,
                            session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    """确认 Plan（maker-checker + 24h 冷却 + 执行前重判 + 字段级 stale → 执行）。"""
    row = (
        await session.execute(
            select(AiPlan).where(AiPlan.id == plan_id, AiPlan.tenant_id == principal.tenant_id,
                                 AiPlan.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    uid, uname = actor_of(principal)
    # EV8 逐笔授权：flag 开启时确认请求须携带该 Plan 绑定的一次性授权码（原子 consume，
    # 过期/已消费/绑定不符 → 423）；与会话级 MFA step-up 分层互补。
    if await is_flag_on(principal.tenant_id, "ff_stepup_grant"):
        from ai.stepup import StepupError, consume_grant
        if not body.stepup_code:
            raise HTTPException(status_code=423, detail={"code": "STEPUP.REQUIRED",
                                                         "errors": ["请先调用 authorize-challenge 获取逐笔授权码"]})
        try:
            await consume_grant(session, tenant_id=principal.tenant_id, target_type="plan",
                                target_id=str(plan_id), code=body.stepup_code, consumed_by=uname)
        except StepupError as exc:
            raise HTTPException(status_code=423, detail={"code": exc.code, "errors": [str(exc)]}) from exc
    member_cnt = await _tenant_member_count(session, principal.tenant_id)
    try:
        await accept_plan(session, row, uid, uname, principal, single_admin=member_cnt <= 1,
                          modified_diff=body.modified_args)
        if row.status == "modified":
            await session.commit()  # modified 不再自动执行——人以修改后版本重新决定
            return {"code": "OK", "data": {"plan_id": str(row.id), "status": "modified"}}
        # 确认先提交再执行：accept 持有审计链 advisory lock，工具处理器独立事务写审计会自锁超时。
        await session.commit()
        result = await execute_plan(session, row, principal)
    except PlanError as exc:
        await session.commit()
        if exc.code == "GATE2.NOT_SATISFIED":
            await _gate2_audit(session, principal, row.agent_id, {})
        raise _plan_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": result}


@router.post("/plans/{plan_id}/reject")
async def reject_plan_route(plan_id: int, body: PlanDecideBody,
                            session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    row = (
        await session.execute(
            select(AiPlan).where(AiPlan.id == plan_id, AiPlan.tenant_id == principal.tenant_id,
                                 AiPlan.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    uid, uname = actor_of(principal)
    try:
        result = await reject_plan(session, row, uid, uname, body.note)
    except PlanError as exc:
        raise _plan_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": result}


@router.get("/improvements")
async def list_improvements(limit: int = 50,
                            session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    """EV6 改进闭环列表（AI 质量看板「改进闭环」页签数据面）。

    可见范围：本租户相关闭环（tenant_id = 本租户）∪ 平台级闭环聚合（tenant_id = 0，
    只出脱敏摘要：kind/trigger/skill/status/时间——body_sha 不下发）；
    平台运营（NOVA_PLATFORM_ADMIN_IDS 白名单）可看全量含哈希钉扎。
    """
    from ai.ledger import AiImprovementRun
    from infra.config import get_settings

    allow = {x.strip() for x in (get_settings().platform_admin_ids or "").split(",") if x.strip()}
    is_platform_admin = str(principal.user_id) in allow
    conds = [AiImprovementRun.deleted_at.is_(None)]
    if not is_platform_admin:
        conds.append(AiImprovementRun.tenant_id.in_((principal.tenant_id, 0)))
    rows = (await session.execute(
        select(AiImprovementRun).where(*conds)
        .order_by(AiImprovementRun.id.desc()).limit(min(limit, 100)))).scalars().all()

    def _dto(r: AiImprovementRun) -> dict:
        d = {"id": str(r.id), "kind": r.kind, "trigger": r.trigger,
             "skill_id": r.skill_id, "status": r.status,
             "baseline_version": r.baseline_skill_version,
             "candidate_version": r.candidate_skill_version,
             "paired_gate_id": str(r.paired_gate_id) if r.paired_gate_id else None,
             "proposed_by": r.proposed_by, "approved_by": r.approved_by,
             "published_at": r.published_at, "adopted_at": r.adopted_at,
             "rollback_at": r.rollback_at, "notes": r.notes,
             "time": r.gmt_create_time}
        if is_platform_admin:  # 哈希钉扎只给平台运营（复盘「评测对象=运行对象」）
            d["baseline_body_sha"] = r.baseline_body_sha
            d["candidate_body_sha"] = r.candidate_body_sha
        return d

    summary = {"total": len(rows),
               "by_status": {}}
    for r in rows:
        summary["by_status"][r.status] = summary["by_status"].get(r.status, 0) + 1
    return {"code": "OK", "data": {"items": [_dto(r) for r in rows], "summary": summary}}


@router.get("/plans")
async def list_plans(status: str | None = None,
                     session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """Plan 列表（P43 提案记录 I5 起 = ai_plan + auto_applied/undone 卡片合并视图）。"""
    conds = [AiPlan.tenant_id == principal.tenant_id, AiPlan.deleted_at.is_(None)]
    if status:
        conds.append(AiPlan.status == status)
    rows = (
        await session.execute(
            select(AiPlan).where(*conds).order_by(AiPlan.id.desc()).limit(50)
        )
    ).scalars().all()
    actions = (
        await session.execute(
            select(AiAction).where(AiAction.tenant_id == principal.tenant_id,
                                   AiAction.deleted_at.is_(None),
                                   AiAction.status.in_(("auto_applied", "undone")))
            .order_by(AiAction.id.desc()).limit(50)
        )
    ).scalars().all()
    return {"code": "OK", "data": {
        "plans": [
            {"id": str(r.id), "agent_id": r.agent_id, "op": r.op, "status": r.status,
             "target_type": r.target_type, "target_id": r.target_id,
             "diff": r.diff, "reason": r.reason, "error": r.error,
             "proposed_by": str(r.creator_id or ""), "proposed_name": r.creator_name,
             "confirmed_by": str(r.confirmed_by) if r.confirmed_by else None,
             "expires_at": r.expires_at, "executed_at": r.executed_at,
             "time": r.gmt_create_time}
            for r in rows
        ],
        "auto_actions": [
            {"id": str(a.id), "tool_id": (a.diff or {}).get("tool_call", {}).get("tool_id"),
             "status": a.status, "args": (a.diff or {}).get("tool_call", {}).get("args"),
             "undo_payload": a.undo_payload, "proposed_by": str(a.proposed_by or ""),
             "time": a.gmt_create_time}
            for a in actions
        ],
    }}


class UndoBody(BaseModel):
    confirm: bool = True


@router.post("/actions/{action_id}/undo")
async def undo_action_route(action_id: int, body: UndoBody,
                            session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    """撤销 auto_applied（窗口 72h 可配 24h–7d；UNDO.EXPIRED / UNDO.CONFLICT）。"""
    uid, uname = actor_of(principal)
    action = (await session.execute(
        select(AiAction).where(AiAction.id == action_id, AiAction.tenant_id == principal.tenant_id,
                               AiAction.deleted_at.is_(None))
    )).scalar_one_or_none()
    undo = dict((action.undo_payload if action is not None else None) or {})
    tool_id = undo.get("tool_id") or ((action.diff if action is not None else None) or {}).get("tool_call", {}).get("tool_id")
    # 目标表随工具走：跟进落 crm_activity、任务落 crm_task。此前恒为 crm_task——撤销「写跟进」时
    # UPDATE 命中 0 行却不报错，跟进原样留在时间线、卡片却标成已撤销（I6 全量测试发现）
    table = TOOL_UNDO_TABLE.get(tool_id, "crm_task")
    version = (undo.get("result") or {}).get("version")

    async def rollback(target_id: int) -> None:
        from sqlalchemy import text as sql_text

        # 条件回滚：仅当目标仍是自动执行落库时的那一版（乐观锁 version）；后续有人改过/已删 → 冲突
        params: dict = {"id": target_id, "t": principal.tenant_id}
        cond = ""
        if version is not None:
            cond, params["v"] = "AND version = :v", int(version)
        rs = await session.execute(
            sql_text(f"UPDATE {table} SET deleted_at = now() "
                     f"WHERE id = :id AND tenant_id = :t AND deleted_at IS NULL {cond}"),
            params,
        )
        if rs.rowcount == 0:
            raise UndoConflict("目标记录在自动执行后已被修改或删除，无法安全撤销——UNDO.CONFLICT")

    try:
        result = await undo_action(session, principal.tenant_id, action_id, (uid, uname),
                                   undo_window_h=await _tenant_undo_hours(session, principal.tenant_id),
                                   rollback=rollback)  # B-W06：窗口接租户配置（24h–7d）
    except PlanError as exc:
        await session.rollback()
        raise _plan_err(exc) from exc
    session.add(SysAuditLog(
        id=new_id(), tenant_id=principal.tenant_id, category="AI", actor_type=1,
        actor_id=uid, actor_name=uname, action="card.undo",
        target_type="ai_action", target_id=str(action_id),
        after={"undone_target": result.get("undone_target")},
    ))
    await session.commit()
    return {"code": "OK", "data": result}


@router.get("/overview")
async def gov_overview(session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """P44 AI 治理台总览：止血 + Plan 确认记录 + auto/撤销 + 用量（四档止血完整版随 I8）。"""
    from api.routes.flags import is_flag_on
    from sqlalchemy import func

    from ai.ledger import AgentRun, LlmCall

    kill = await is_flag_on(principal.tenant_id, "ff_kill_switch")
    auto_on = await is_flag_on(principal.tenant_id, "ff_auto_write")
    plan_counts = (
        await session.execute(
            select(AiPlan.status, func.count().label("n"))
            .where(AiPlan.tenant_id == principal.tenant_id, AiPlan.deleted_at.is_(None))
            .group_by(AiPlan.status)
        )
    ).mappings().all()
    undone = (
        await session.execute(
            select(func.count()).select_from(AiAction)
            .where(AiAction.tenant_id == principal.tenant_id, AiAction.status == "undone")
        )
    ).scalar_one()
    auto_n = (
        await session.execute(
            select(func.count()).select_from(AiAction)
            .where(AiAction.tenant_id == principal.tenant_id, AiAction.status.in_(("auto_applied", "undone")))
        )
    ).scalar_one()
    usage = (
        await session.execute(
            select(func.coalesce(func.sum(LlmCall.tokens_in), 0).label("tin"),
                   func.coalesce(func.sum(LlmCall.tokens_out), 0).label("tout"),
                   func.count().label("calls"))
            .where(LlmCall.tenant_id == principal.tenant_id)
        )
    ).mappings().first()
    runs = (
        await session.execute(
            select(func.count()).select_from(AgentRun)
            .where(AgentRun.tenant_id == principal.tenant_id)
        )
    ).scalar_one()
    undo_rate = (undone / auto_n) if auto_n else None  # G2-5：撤销率 >15% 触发回滚（I8 治理台自动处置）
    return {"code": "OK", "data": {
        "kill_switch": kill, "auto_write": auto_on,
        "plan_counts": {r["status"]: int(r["n"]) for r in plan_counts},
        "auto_executed": int(auto_n), "undone": int(undone),
        "undo_rate": round(undo_rate, 4) if undo_rate is not None else None,
        "g2_5_threshold": 0.15,
        "usage": {"tokens_in": int(usage["tin"]), "tokens_out": int(usage["tout"]),
                  "llm_calls": int(usage["calls"]), "agent_runs": int(runs)},
        "time": datetime.now(UTC),
    }}


# ── B-R09 全局找记录（⌘K 自然语言找线索/客户/项目/文档；无权对象不出现）──

@router.get("/search")
async def global_search(q: str, limit: int = 10,
                        principal: PrincipalContext = Depends(require_principal),
                        session: AsyncSession = Depends(provide_session)):
    """跨对象语义找记录（B-R09）：复用 READ 工具的数据面（keyword 投影）+ KB 检索；
    行级数据范围闸沿用（scope=1 仅本人；无权对象不出现）。LLM 语义解析随增强批次——
    当前为关键词分发（确定性），无权与不存在不可区分口径不变。"""
    from sqlalchemy import or_ as _or

    from modules.crm.models import (CrmCustomer, CrmLead, CrmOpportunity)
    kw = f"%{q.strip()}%"
    out: list[dict] = []
    if len(q.strip()) >= 2:
        for model, kind in ((CrmLead, "lead"), (CrmCustomer, "customer"), (CrmOpportunity, "opportunity")):
            cond = [_or(getattr(model, c).ilike(kw) for c in
                        ("project_name", "customer_name") if hasattr(model, c))]
            qq = select(model).where(model.tenant_id == principal.tenant_id,
                                     model.deleted_at.is_(None), *cond)
            if principal.data_scope == 1 and hasattr(model, "owner_user_id"):
                qq = qq.where(model.owner_user_id == principal.user_id)
            rows = (await session.execute(qq.order_by(model.id.desc()).limit(limit))).scalars().all()
            for r in rows:
                out.append({"kind": kind, "id": str(r.id),
                            "title": getattr(r, "project_name", None) or getattr(r, "customer_name", "")})
    try:
        from modules.kb.service import search as kb_search

        kb_out = await kb_search(session, principal.tenant_id, principal.user_id, q,
                                 k=min(limit, 8), caller_tokens=kb_tokens(principal))
        for h in kb_out.get("hits") or []:
            out.append({"kind": "kb", "id": h.get("chunk_id"), "title": h.get("title"),
                        "quote": (h.get("quote") or "")[:80]})
    except Exception:  # noqa: S110
        pass  # KB 不可用 → 结构化对象结果仍返回（降级不静默在 kb 层有 refused 标记）
    return {"code": "OK", "data": {"items": out[:limit], "q": q}}


async def _tenant_undo_hours(session, tenant_id: int) -> int | None:
    """B-W06（P1-9）：撤销窗口接租户配置——载体 = flag `undo_window_hours` 的 value（小时数；
    未配置 = None → 默认 72h；越界由 undo_window_hours 夹取 24h–7d）。
    2026-11-28 核查修复：此前只读 enabled 不读值恒 72h——现读 value 列（h5c8d2f7b9e1）。"""
    from sqlalchemy import text as _t

    try:
        row = (await session.execute(_t(
            "SELECT value FROM sys_feature_flag WHERE flag_key='undo_window_hours' "
            "AND tenant_id = :t AND enabled"), {"t": tenant_id})).first()
        if row and row.value is not None:
            return int(row.value)
        return None
    except Exception:
        return None


# ---------------------------------------------------------------- 反馈回流（LE-P0-1）


@router.get("/derived")
async def derived_read_route(obj_type: str, obj_id: int,
                             session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    """派生层读取（设计 v2.2 §6.13 消费方：详情页/列表行的 AI 评估结果；2026-11-28 核查补缺口）。

    此前 ai_derived 只在生成时的 POST 响应内联返回、页面刷新即不可读（读方仅反馈流水线与
    治理台计数）。RLS 按租户隔离；行带「AI 生成」标识字段（source_trust/skill_id）供前端挂 AiBadge；
    source_trust=auto_derived 的结论不得作为授权判定依据（〔MM10〕同口径）。
    """
    from sqlalchemy import text as _t

    rows = (await session.execute(_t(
        "SELECT id, obj_type, obj_id, kind, value, evidence, confidence, skill_id, skill_version, "
        "agent_id, run_id, model, source_trust, taint, gmt_create_time "
        "FROM ai_derived WHERE tenant_id = :t AND obj_type = :ot AND obj_id = :oid "
        "AND deleted_at IS NULL ORDER BY gmt_create_time DESC LIMIT 20"),
        {"t": principal.tenant_id, "ot": obj_type, "oid": obj_id})).mappings().all()
    return {"code": "OK", "data": {"items": [
        {"id": str(r["id"]), "obj_type": r["obj_type"], "obj_id": str(r["obj_id"]),
         "kind": r["kind"], "value": r["value"], "evidence": r["evidence"],
         "confidence": r["confidence"], "skill_id": r["skill_id"], "skill_version": r["skill_version"],
         "agent_id": r["agent_id"], "run_id": str(r["run_id"]) if r["run_id"] else None,
         "model": r["model"], "ai_generated": True, "source_trust": r["source_trust"],
         "taint": r["taint"], "created_at": str(r["gmt_create_time"])} for r in rows]}}


class FeedbackBody(BaseModel):
    rating: str = Field(pattern="^(thumb_up|thumb_down|undo)$")
    comment: str | None = None


@router.post("/derived/{derived_id}/feedback")
async def derived_feedback_route(derived_id: int, body: FeedbackBody,
                                 session: AsyncSession = Depends(provide_session),
                                 principal: PrincipalContext = Depends(require_principal)):
    """派生层卡片反馈（LE-P0-1）：👍 采纳 → golden 回流；👎 推翻 → Annotation Queue；
    ↩️ 撤销 → golden 恢复上一版本。同对象同 rating 幂等。"""
    from worker.feedback_pipeline import record_feedback

    uid, uname = actor_of(principal)
    try:
        out = await record_feedback(session, tenant_id=principal.tenant_id, user_id=uid,
                                    realname=uname, derived_id=derived_id,
                                    rating=body.rating, comment=body.comment)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": [str(exc)]})
    session.add(SysAuditLog(
        id=new_id(), tenant_id=principal.tenant_id, category="AI", actor_type=1,
        actor_id=uid, actor_name=uname, action="derived.feedback",
        target_type="ai_derived", target_id=str(derived_id),
        after={"rating": body.rating, "comment": (body.comment or "")[:200]},
    ))
    await session.commit()
    return {"code": "OK", "data": out}


@router.get("/feedback/queue")
async def feedback_queue_route(session: AsyncSession = Depends(provide_session),
                               principal: PrincipalContext = Depends(require_principal)):
    """Annotation Queue（LE-P0-1）：pending 的 👎 推翻反馈——人工重写 expected_output 的队列。"""
    from sqlalchemy import text as sql_text

    rows = (await session.execute(sql_text(
        "SELECT id, derived_id, obj_type, obj_id, skill_id, rating, comment, run_id, "
        "gmt_create_time FROM ai_feedback "
        "WHERE tenant_id = :t AND status = 'pending' AND deleted_at IS NULL ORDER BY id"),
        {"t": principal.tenant_id})).mappings().all()
    return {"code": "OK", "data": {"items": [dict(r) for r in rows],
                                   "count": len(rows),
                                   "note": "👎 待人工重写 expected_output 后经 resolve 出队落 golden"}}


class FeedbackResolveBody(BaseModel):
    expected_output: dict | None = None  # 人工重写后的期望输出（None = 出队但不落 golden）


@router.post("/feedback/{feedback_id}/resolve")
async def feedback_resolve_route(feedback_id: int, body: FeedbackResolveBody,
                                 session: AsyncSession = Depends(provide_session),
                                 principal: PrincipalContext = Depends(require_principal)):
    """Annotation Queue 人工出队（LE-P0-1）：expected_output 落 golden（备份后追加）+ 关单。"""
    from worker.feedback_pipeline import resolve_feedback

    uid, uname = actor_of(principal)
    try:
        out = await resolve_feedback(session, principal.tenant_id, feedback_id, (uid, uname),
                                     body.expected_output)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND", "errors": [str(exc)]})
    session.add(SysAuditLog(
        id=new_id(), tenant_id=principal.tenant_id, category="AI", actor_type=1,
        actor_id=uid, actor_name=uname, action="feedback.resolve",
        target_type="ai_feedback", target_id=str(feedback_id),
        after={"resolution": out.get("resolution")},
    ))
    await session.commit()
    return {"code": "OK", "data": out}


@router.get("/endpoints")
async def list_model_endpoints(session: AsyncSession = Depends(provide_session),
                               principal: PrincipalContext = Depends(require_principal)):
    """P52 AI 服务商与端点登记（只读面）：数据源 = ai/config/model_endpoints*.yaml 注册表。

    **登记载体说明**（ADR-023「运行期不得有第二个来源」）：YAML + check_manifest/check_contracts
    双机检是唯一权威；表化（I8 专项）需先补「YAML ↔ 表对账」机检后才引入，本端点不引入双源。
    数据密级（data_policy_fit / data_class_max）与 serving 档随行返回——页面按此呈现
    「数据密级与 AI 服务商」；仅租户管理员可见（与 P50 配置面同权限口径）。"""
    from sqlalchemy import text as sql_text

    rows = (await session.execute(sql_text(
        "SELECT r.code FROM sys_role r JOIN sys_membership_role mr ON mr.role_id = r.id "
        "WHERE mr.membership_id = :m AND mr.deleted_at IS NULL"),
        {"m": principal.membership_id})).scalars().all()
    if "tenant_admin" not in rows and "*" not in rows:
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "端点登记面仅租户管理员可见"})

    # P52 表化：读 ai_model_endpoint 表（YAML 的登记快照，check_endpoint_sync 机检锁定一致）。
    # 运行期读取仍在 ai/contracts（YAML）——ADR-023 单一来源；表化第二步（运行期切表）需异步
    # 调用链改造，独立 ADR。
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from ai.endpoint_models import AiModelEndpoint
    from infra.db import get_engine

    engine = get_engine()
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        rows = (await session.execute(
            select(AiModelEndpoint).order_by(AiModelEndpoint.kind, AiModelEndpoint.endpoint_id))).scalars().all()
    await engine.dispose()
    if not rows:
        raise HTTPException(status_code=409, detail={"code": "ENDPOINTS.NOT_SYNCED",
                                                     "message": "端点表为空——先跑 make bootstrap（seed_endpoints_cli 同步 YAML）"})
    eps = []
    for r in rows:
        e = {c: getattr(r, c) for c in ("endpoint_id", "kind", "provider", "model", "ctx_window", "out_max",
                                        "capabilities", "serving", "data_policy_fit", "status",
                                        "max_concurrency", "first_token_p95_ms", "data_class_max",
                                        "tier", "byok", "evidence_tier")}
        if e["kind"] != "dev":
            # base_url 只对 dev 直连端点有意义；云端点凭据经环境注入，不回显
            r.base_url = None
        e["base_url"] = r.base_url if e["kind"] == "dev" else None
        eps.append(e)
    return {"code": "OK", "data": {"endpoints": eps,
                                   "note": "登记载体 = ai/config/model_endpoints*.yaml（机检权威）；表为登记快照（check_endpoint_sync 锁定一致）；新增端点走配置评审（模型侧变更 = 发布事件）"}}


# ---------------------------------------------------------------- 轨迹评测（V3-P0-4）

def _step_ok(step: dict) -> bool:
    """工具步骤成功判定：显式 ok=false 才算失败；缺省视为成功（老数据兼容）。"""
    return step.get("ok") is not False


def _aggregate_trajectory(rows, days: int) -> dict:
    """轨迹聚合纯函数（端点与单测共用）：不读 prompt/答案原文，只读步骤摘要。"""
    runs = len(rows)
    turns = [int(r.turns) for r in rows if r.turns is not None]
    latencies = sorted(int(r.latency_ms) for r in rows if r.latency_ms is not None)
    tool_total = tool_ok = tool_failed = 0
    runs_with_steps = 0
    failures: dict[tuple[str, str], int] = {}
    recent_failures: list[dict] = []
    for r in rows:
        steps = r.tool_calls if isinstance(r.tool_calls, list) else []
        if steps:
            runs_with_steps += 1
        for step in steps:
            if not isinstance(step, dict):
                continue
            tool_total += 1
            if _step_ok(step):
                tool_ok += 1
            else:
                tool_failed += 1
                key = (str(r.skill or ""), str(step.get("error") or "unknown")[:80])
                failures[key] = failures.get(key, 0) + 1
        if r.degraded or r.status == 2:
            key = (str(r.skill or ""), str(r.error or r.degrade_reason or "degraded")[:80])
            failures[key] = failures.get(key, 0) + 1
            if len(recent_failures) < 10:
                recent_failures.append({
                    "run_id": str(r.id), "skill": r.skill, "agent_id": r.agent_id,
                    "status": r.status, "degraded": bool(r.degraded),
                    "error": (r.error or r.degrade_reason or "")[:200],
                    "trace_id": r.trace_id,
                    "time": str(r.gmt_create_time),
                })
    p95 = latencies[math.ceil(0.95 * len(latencies)) - 1] if latencies else None
    top = sorted(failures.items(), key=lambda kv: -kv[1])[:10]
    return {
        "window_days": days,
        "runs": runs,
        "turns_avg": round(sum(turns) / len(turns), 2) if turns else None,
        "tool_calls": {
            "total": tool_total, "ok": tool_ok, "failed": tool_failed,
            "success_rate": round(tool_ok / tool_total, 4) if tool_total else None,
        },
        "degraded_rate": round(sum(1 for r in rows if r.degraded) / runs, 4) if runs else None,
        "evidence_coverage": round(runs_with_steps / runs, 4) if runs else None,
        "trace_consistency": round(sum(1 for r in rows if r.trace_id) / runs, 4) if runs else None,
        "confidence_avg": None,
        "latency_p95_ms": p95,
        "top_failures": [{"skill": k[0], "error": k[1], "n": v} for k, v in top],
        "recent_failures": recent_failures,
        "note": "轨迹来自 agent_runs.tool_calls；confidence_avg 待 P0-2 写入运行级置信度后启用（不伪造）",
    }


def _aggregate_cost(rows, days: int) -> dict:
    """成本聚合纯函数（端点与单测共用）：按模型/路由/日汇总，币种=折算单位。"""
    total_cost = total_in = total_out = 0
    by_model: dict[str, dict] = {}
    by_route: dict[str, dict] = {}
    by_day: dict[str, dict] = {}
    for r in rows:
        cost = float(r.cost_num or 0.0)
        tin, tout = int(r.tokens_in or 0), int(r.tokens_out or 0)
        total_cost += cost
        total_in += tin
        total_out += tout
        for bucket, key in ((by_model, str(r.model or "unknown")),
                            (by_route, str(r.route_key or "unknown"))):
            item = bucket.setdefault(key, {"calls": 0, "cost": 0.0, "tokens_in": 0, "tokens_out": 0})
            item["calls"] += 1
            item["cost"] = round(item["cost"] + cost, 6)
            item["tokens_in"] += tin
            item["tokens_out"] += tout
        day = str(r.gmt_create_time)[:10]
        d = by_day.setdefault(day, {"calls": 0, "cost": 0.0})
        d["calls"] += 1
        d["cost"] = round(d["cost"] + cost, 6)
    return {
        "window_days": days,
        "total": {"calls": len(rows), "cost": round(total_cost, 6),
                  "tokens_in": total_in, "tokens_out": total_out},
        "by_model": [{"model": k, **v} for k, v in sorted(by_model.items(), key=lambda kv: -kv[1]["cost"])],
        "by_route": [{"route_key": k, **v} for k, v in sorted(by_route.items(), key=lambda kv: -kv[1]["cost"])],
        "by_day": [{"day": k, **v} for k, v in sorted(by_day.items())],
        "note": "成本为折算单位快照（cost_num，rate_version 逐调用落列）；不含平台巡检池（cost_pool=platform）",
    }


@router.get("/cost")
async def cost_route(days: int = Query(7, ge=1, le=90),
                     session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """模型档位与成本 UX（V3-P2-3）：按模型/路由/日聚合，租户隔离、脱敏。"""
    from ai.ledger import LlmCall

    since = datetime.now(UTC) - timedelta(days=days)
    rows = (await session.execute(select(LlmCall).where(
        LlmCall.tenant_id == principal.tenant_id, LlmCall.gmt_create_time >= since,
        LlmCall.cost_pool == "tenant").order_by(LlmCall.id.desc()).limit(5000))).scalars().all()
    return {"code": "OK", "data": _aggregate_cost(rows, days)}


@router.get("/trajectory")
async def trajectory_route(days: int = Query(7, ge=1, le=90),
                           skill: str | None = Query(None, max_length=128),
                           agent_id: str | None = Query(None, max_length=64),
                           session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """轨迹质量聚合（V3-P0-4）：从 agent_runs.tool_calls 读步骤/工具成功率/降级/延迟。

    只对租户做脱敏聚合；不返回 prompt/答案原文。confidence_avg 暂缺省（运行级置信度
    尚未写入 agent_runs.context，P0-2 落 investigation 后随 ai_derived 校准），不伪造。
    """
    since = datetime.now(UTC) - timedelta(days=days)
    conds = [AgentRun.tenant_id == principal.tenant_id, AgentRun.gmt_create_time >= since]
    if skill:
        conds.append(AgentRun.skill == skill)
    if agent_id:
        conds.append(AgentRun.agent_id == agent_id)
    rows = (await session.execute(
        select(AgentRun).where(*conds).order_by(AgentRun.gmt_create_time.desc()).limit(2000)
    )).scalars().all()
    return {"code": "OK", "data": _aggregate_trajectory(rows, days)}


@router.get("/runs/{run_id}/trace")
async def run_trace_route(run_id: int,
                          session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """Run 因果树（ADR-056/M6）：`ai_run_events` 的 1:1 投影（零聚合丢失）+ 委派子 run 并入。

    - run 不存在或属他租户 → 404（存在性不回显）；RLS 会话已保证租户隔离；
    - 返回 = RunView 摘要（C-10 折叠）+ Span 树（含 DELEGATION 子 run 事件作为 children）；
    - flag=off 期间无事件流的 run → 404 `RUNLOG.EMPTY`（如实：无事实可投影，不伪造）。
    """
    from ai.runlog.fold import fold_events
    from ai.runlog.resume import load_events
    from ai.runlog.trace import build_trace

    row = (await session.execute(
        select(AgentRun.id, AgentRun.trace_id, AgentRun.status, AgentRun.degraded)
        .where(AgentRun.id == run_id, AgentRun.tenant_id == principal.tenant_id))).first()
    if row is None:
        raise HTTPException(status_code=404, detail="run not found")
    events = await load_events(session, run_id, principal.tenant_id)
    if not events:
        raise HTTPException(status_code=404, detail="RUNLOG.EMPTY：该 run 无事件流（ff_run_event_log off 期间产生）")
    # 委派子 run 事件并入父树（D-06 链；子 run 同租户归属由 RLS 会话保证）
    child_ids = [int(e.payload.get("child_run_id")) for e in events
                 if e.kind == "DELEGATION" and e.payload.get("child_run_id")]
    children: dict[int, list] = {}
    for cid in set(child_ids):
        children[cid] = await load_events(session, cid, principal.tenant_id)
    view = fold_events(events)
    tree = build_trace(events, children=children)
    return {"code": "OK", "data": {"view": view.to_dict(), "trace": tree,
                                   "summary": {"status": row.status, "degraded": row.degraded,
                                               "trace_id": row.trace_id}}}
