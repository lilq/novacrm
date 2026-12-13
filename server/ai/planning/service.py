"""CC6 任务计划编排（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §3.1）。

职责边界：
- 计划 run 只读：本模块只做「计划落库 + 状态机 + 事件 + 批准后创建执行 run」；
- 写入仍由 `ai.plan_service` 的 ai_plan 逐笔人确认，本模块不碰业务表；
- 事件经 RunRecorder 单一咽喉（PLAN_LIFECYCLE 复用 + PLAN_STEP 新增）。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.ledger import AgentRun, AiTaskPlan, AiTaskPlanStep
from ai.planning.task_plan import PlanValidationError, TaskPlan, plan_to_dict, validate_plan_json
from ai.runlog.events import KIND_PLAN_LIFECYCLE, KIND_PLAN_STEP
from infra.snowflake import new_id


class TaskPlanError(Exception):
    """计划不存在/状态不允许该操作。"""


async def make_recorder(session: AsyncSession, tenant_id: int, run_id: int, trace_id: str):
    """事件写入（backend 由 flag 决定；失败不阻断计划状态机）。"""
    from ai.runlog.recorder import RunRecorder

    rec = RunRecorder(tenant_id=tenant_id, run_id=run_id,
                      trace_id=trace_id or "", session=session)
    try:
        from api.routes.flags import is_flag_on

        async def _flag(t, key):
            return await is_flag_on(t, key)

        rec.backend = await rec.resolve_backend_for(tenant_id, flag_reader=_flag)
    except Exception:  # noqa: BLE001 —— 读不到开关按 shadow 只写不驱动（事件是叠加）
        rec.backend = "shadow"
    return rec


async def _append(session: AsyncSession, tenant_id: int, run_id: int, trace_id: str,
                  kind: str, payload: dict) -> None:
    rec = await make_recorder(session, tenant_id, run_id, trace_id)
    try:
        await rec.append(kind, payload)
    except Exception:  # noqa: BLE001 —— 计划状态机是主事实，事件写失败只告警
        from infra.log import get_logger

        await get_logger("planning").awarning(
            "task plan event write failed", kind=kind, run_id=str(run_id))


async def create_task_plan(session: AsyncSession, *, tenant_id: int, run_id: int,
                           trace_id: str, plan: TaskPlan | dict,
                           actor_id: int, actor_name: str) -> dict:
    """计划落库（pending_approval）+ 步骤镜像 + PLAN_LIFECYCLE/PLAN_STEP 事件。"""
    parsed = plan if isinstance(plan, TaskPlan) else validate_plan_json(plan)
    row = AiTaskPlan(
        id=new_id(), tenant_id=tenant_id, run_id=run_id, goal=parsed.goal,
        status="pending_approval", plan_json=plan_to_dict(parsed),
        creator_id=actor_id, creator_name=actor_name,
    )
    session.add(row)
    for step in parsed.steps:
        session.add(AiTaskPlanStep(
            id=new_id(), tenant_id=tenant_id, plan_id=row.id, seq=step.seq,
            title=step.title, tool_ids=list(step.tool_ids), status="pending",
            creator_id=actor_id, creator_name=actor_name,
        ))
    await session.flush()
    # CC13 PLAN_CREATED Hook：平台注册的确定性检查（deny = 不落计划，fail-closed）
    from api.routes.flags import is_flag_on

    if await is_flag_on(tenant_id, "ff_lifecycle_hooks"):
        from ai.hooks import run_hooks

        hr = await run_hooks("PLAN_CREATED", None, {
            "plan_id": str(row.id), "run_id": str(run_id), "goal": row.goal,
            "step_count": len(parsed.steps)})
        if hr.decision == "deny":
            raise TaskPlanError(f"计划被 Hook 拒绝：{hr.reason}")
        if hr.additional_context:
            row.plan_json = {**(row.plan_json or {}),
                             "hook_context": hr.additional_context[:500]}
    await _append(session, tenant_id, run_id, trace_id, KIND_PLAN_LIFECYCLE, {
        "action": "created", "plan_id": str(row.id), "step_count": len(parsed.steps),
        "status": row.status,
    })
    for step in parsed.steps:
        await _append(session, tenant_id, run_id, trace_id, KIND_PLAN_STEP, {
            "plan_id": str(row.id), "seq": step.seq, "status": "pending",
        })
    return await get_task_plan(session, tenant_id, run_id)


async def get_task_plan(session: AsyncSession, tenant_id: int, run_id: int) -> dict:
    row = (await session.execute(select(AiTaskPlan).where(
        AiTaskPlan.tenant_id == tenant_id, AiTaskPlan.run_id == run_id,
        AiTaskPlan.deleted_at.is_(None)))).scalars().first()
    if row is None:
        raise TaskPlanError(f"run {run_id} 没有任务计划")
    steps = (await session.execute(select(AiTaskPlanStep).where(
        AiTaskPlanStep.tenant_id == tenant_id, AiTaskPlanStep.plan_id == row.id,
        AiTaskPlanStep.deleted_at.is_(None)).order_by(AiTaskPlanStep.seq))).scalars().all()
    return {
        "plan_id": str(row.id), "run_id": str(row.run_id), "goal": row.goal,
        "status": row.status, "plan": dict(row.plan_json or {}),
        "approved_by": row.approved_by, "approve_time": _iso(row.approved_at),
        "rejected_by": row.rejected_by, "reject_time": _iso(row.rejected_at),
        "reject_reason": row.reject_reason,
        "execute_run_id": str(row.execute_run_id) if row.execute_run_id else None,
        "steps": [{
            "seq": s.seq, "title": s.title, "tool_ids": list(s.tool_ids or []),
            "status": s.status, "evidence_key": s.evidence_key,
        } for s in steps],
    }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


async def approve_task_plan(session: AsyncSession, *, tenant_id: int, run_id: int,
                            actor_id: int, actor_name: str) -> dict:
    """批准计划：创建执行 run（parent_run_id=计划 run），计划转 approved。

    执行 run 的 run_mode/plan_id 放 AgentRun.context——不新增列（v1 合并上下文口径）。
    """
    row = await _load_plan(session, tenant_id, run_id)
    if row.status != "pending_approval":
        raise TaskPlanError(f"计划状态 {row.status} 不可批准（只允许 pending_approval）")
    validate_plan_json(row.plan_json)  # 批准前复核：旧数据/手工改库也挡
    plan_run = (await session.execute(select(AgentRun).where(
        AgentRun.tenant_id == tenant_id, AgentRun.id == row.run_id))).scalars().first()
    execute_run_id = new_id()
    from infra.otel import new_trace_id

    trace_id = new_trace_id()
    session.add(AgentRun(
        id=execute_run_id, tenant_id=tenant_id,
        agent_id=(plan_run.agent_id if plan_run else "a3_project"),
        skill=(plan_run.skill if plan_run else "task.plan"),
        skill_version=(plan_run.skill_version if plan_run else "v1"),
        trace_id=trace_id, trigger="plan_approve", origin="user",
        parent_run_id=row.run_id, queue_class="interactive", status=0,
        context={"run_mode": "execute", "plan_id": str(row.id),
                 "plan_run_id": str(row.run_id), "goal": row.goal},
        creator_id=actor_id, creator_name=actor_name,
    ))
    row.status = "approved"
    row.approved_by = actor_id
    row.approved_at = datetime.now(timezone.utc)
    row.execute_run_id = execute_run_id
    row.modifier_id, row.modifier_name = actor_id, actor_name
    await session.flush()
    await _append(session, tenant_id, run_id, (plan_run.trace_id if plan_run else ""),
                  KIND_PLAN_LIFECYCLE, {
                      "action": "approved", "plan_id": str(row.id),
                      "execute_run_id": str(execute_run_id), "approved_by": actor_id,
                  })
    out = await get_task_plan(session, tenant_id, run_id)
    out["execute_run_id"] = str(execute_run_id)
    return out


async def reject_task_plan(session: AsyncSession, *, tenant_id: int, run_id: int,
                           actor_id: int, actor_name: str, reason: str | None = None) -> dict:
    row = await _load_plan(session, tenant_id, run_id)
    if row.status != "pending_approval":
        raise TaskPlanError(f"计划状态 {row.status} 不可拒绝（只允许 pending_approval）")
    row.status = "rejected"
    row.rejected_by = actor_id
    row.rejected_at = datetime.now(timezone.utc)
    row.reject_reason = (reason or "")[:500] or None
    row.modifier_id, row.modifier_name = actor_id, actor_name
    plan_run = (await session.execute(select(AgentRun).where(
        AgentRun.tenant_id == tenant_id, AgentRun.id == row.run_id))).scalars().first()
    if plan_run is not None and plan_run.status == 4:
        plan_run.status = 2  # 计划 run 以失败终态收口（人拒绝是事实，不是系统故障）
        plan_run.error = f"计划被拒绝：{row.reject_reason or '无原因'}"[:400]
    await session.flush()
    await _append(session, tenant_id, run_id, (plan_run.trace_id if plan_run else ""),
                  KIND_PLAN_LIFECYCLE, {
                      "action": "rejected", "plan_id": str(row.id),
                      "rejected_by": actor_id, "reason": row.reject_reason,
                  })
    return await get_task_plan(session, tenant_id, run_id)


async def update_step_status(session: AsyncSession, *, tenant_id: int, run_id: int,
                             seq: int, status: str, evidence_key: str | None = None) -> dict:
    """步骤状态（pending/in_progress/completed/failed）→ 表 + PLAN_STEP 事件双写。"""
    if status not in ("pending", "in_progress", "completed", "failed"):
        raise TaskPlanError(f"未知步骤状态 {status}")
    row = await _load_plan(session, tenant_id, run_id)
    step = (await session.execute(select(AiTaskPlanStep).where(
        AiTaskPlanStep.tenant_id == tenant_id, AiTaskPlanStep.plan_id == row.id,
        AiTaskPlanStep.seq == seq))).scalars().first()
    if step is None:
        raise TaskPlanError(f"计划缺少步骤 {seq}")
    step.status = status
    if evidence_key:
        step.evidence_key = evidence_key[:128]
    plan_run = (await session.execute(select(AgentRun).where(
        AgentRun.tenant_id == tenant_id, AgentRun.id == row.run_id))).scalars().first()
    await session.flush()
    await _append(session, tenant_id, run_id, (plan_run.trace_id if plan_run else ""),
                  KIND_PLAN_STEP, {"plan_id": str(row.id), "seq": seq, "status": status,
                                   "evidence_key": step.evidence_key})
    return await get_task_plan(session, tenant_id, run_id)


async def _load_plan(session: AsyncSession, tenant_id: int, run_id: int) -> AiTaskPlan:
    row = (await session.execute(select(AiTaskPlan).where(
        AiTaskPlan.tenant_id == tenant_id, AiTaskPlan.run_id == run_id,
        AiTaskPlan.deleted_at.is_(None)))).scalars().first()
    if row is None:
        raise TaskPlanError(f"run {run_id} 没有任务计划")
    return row


async def fold_steps(session: AsyncSession, tenant_id: int, run_id: int) -> list[dict[str, Any]]:
    """步骤状态投影（Todo 渲染/对账）；与 PLAN_STEP 事件可交叉校验。"""
    plan = await get_task_plan(session, tenant_id, run_id)
    return plan["steps"]


__all__ = ["TaskPlanError", "create_task_plan", "get_task_plan", "approve_task_plan",
           "reject_task_plan", "update_step_status", "fold_steps", "make_recorder",
           "PlanValidationError"]
