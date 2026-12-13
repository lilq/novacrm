"""CC6 任务计划 API：计划生成 → 待批准 → 批准（创建执行 run）/拒绝。

路由：
- POST /ai/copilot/plan            生成计划 run（只读探索产出，不执行写）
- GET  /ai/plans                   待批准/历史计划列表（Todo 入口）
- GET  /ai/runs/{run_id}/plan      计划详情（步骤/Todo 状态）
- POST /ai/runs/{run_id}/plan/approve  批准 → 新建执行 run（parent_run_id 指向计划 run）
- POST /ai/runs/{run_id}/plan/reject   拒绝 → 计划 run 失败收口
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.ledger import AiTaskPlan
from ai.planning.service import (TaskPlanError, approve_task_plan, get_task_plan,
                                 reject_task_plan)
from infra.db import provide_session
from modules.identity.service import PrincipalContext

from ..deps import require_principal

router = APIRouter(prefix="/ai", tags=["ai-plan"])


class PlanCreateBody(BaseModel):
    goal: str = Field(min_length=5, max_length=2000, description="任务目标（自然语言）")
    context: dict | None = Field(default=None, description="页面上下文（对象/页面标识）")


class PlanRejectBody(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


async def _plan_mode(tenant_id: int) -> str:
    """ff_plan_mode 三态：on / shadow / off（租户显式回退优先）。"""
    from modules.identity.service import is_flag_value

    raw = await is_flag_value(tenant_id, "ff_plan_mode")
    text = str(raw).strip().lower() if raw is not None else ""
    if text in ("on", "true") or raw is True:
        return "on"
    if text == "shadow":
        return "shadow"
    return "off"


async def _require_flag(tenant_id: int, key: str) -> None:
    from modules.identity.service import is_flag_on

    if not await is_flag_on(tenant_id, key):
        raise HTTPException(status_code=403, detail={
            "code": "AI.DISABLED", "message": f"AI 能力未开启（{key}）"})


@router.post("/copilot/plan", status_code=201)
async def create_plan(body: PlanCreateBody, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """进入计划模式：只读工具目录 → 模型产计划 → 待批准（shadow 只回预览不落库）。"""
    await _require_flag(principal.tenant_id, "ff_tools")
    mode = await _plan_mode(principal.tenant_id)
    if mode == "off":
        raise HTTPException(status_code=403, detail={
            "code": "PLAN.DISABLED", "message": "任务计划模式未开启（ff_plan_mode）"})
    from ai.gateway import KillSwitchActive, check_kill_switch
    from ai.planning.orchestrator import PlanGenerationError, create_plan_run
    from infra.llm_gateway import LlmUnavailable, LocalPoolFull
    from modules.identity.service import is_flag_on, is_flag_value

    async def _flag(t, key):
        return await is_flag_value(t, key)

    try:
        await check_kill_switch(_flag, tenant_id=principal.tenant_id)
        require_serving = "local" if await is_flag_on(principal.tenant_id, "ff_local_only") else None
        cac_raw = str(await is_flag_value(principal.tenant_id, "ff_cac_assembler") or "").lower()
        cac_mode = "on" if cac_raw in ("on", "true") else ("shadow" if cac_raw == "shadow" else "off")
        out = await create_plan_run(
            session, tenant_id=principal.tenant_id, user_id=principal.user_id,
            realname=principal.realname, permissions=principal.permissions,
            goal=body.goal, context=body.context, require_serving=require_serving,
            persist=mode == "on", cac_mode=cac_mode)
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效"}) from exc
    except LocalPoolFull as exc:
        raise HTTPException(status_code=429, detail={"code": "QUEUE.FULL", "message": str(exc)},
                             headers={"Retry-After": "30"}) from exc
    except PlanGenerationError as exc:
        raise HTTPException(status_code=422, detail={"code": "PLAN.INVALID", "errors": [str(exc)]}) from exc
    except LlmUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": "LLM.UNAVAILABLE",
                                                     "message": str(exc)[:200]}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.get("/plans")
async def list_plans(status: str | None = Query(default=None, max_length=32),
                     limit: int = Query(default=20, ge=1, le=50),
                     session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """计划列表（本人创建；管理员看租户全部）。"""
    if await _plan_mode(principal.tenant_id) == "off":
        return {"code": "OK", "data": {"plans": [], "enabled": False}}
    conds = [AiTaskPlan.tenant_id == principal.tenant_id, AiTaskPlan.deleted_at.is_(None)]
    is_admin = principal.data_scope >= 3 or "tenant_admin" in (principal.roles or [])
    if not is_admin:
        conds.append(AiTaskPlan.creator_id == principal.user_id)
    if status:
        conds.append(AiTaskPlan.status == status)
    rows = (await session.execute(select(AiTaskPlan).where(*conds)
                                  .order_by(AiTaskPlan.id.desc()).limit(limit))).scalars().all()
    return {"code": "OK", "data": {"enabled": True, "plans": [{
        "plan_id": str(r.id), "run_id": str(r.run_id), "goal": r.goal, "status": r.status,
        "step_count": len((r.plan_json or {}).get("steps") or []),
        "execute_run_id": str(r.execute_run_id) if r.execute_run_id else None,
        "time": r.gmt_create_time.isoformat() if r.gmt_create_time else None,
    } for r in rows]}}


@router.get("/runs/{run_id}/plan")
async def run_plan(run_id: int, session: AsyncSession = Depends(provide_session),
                   principal: PrincipalContext = Depends(require_principal)):
    if await _plan_mode(principal.tenant_id) == "off":
        raise HTTPException(status_code=404, detail={"code": "PLAN.NOT_FOUND"})
    try:
        data = await get_task_plan(session, principal.tenant_id, run_id)
    except TaskPlanError as exc:
        raise HTTPException(status_code=404, detail={"code": "PLAN.NOT_FOUND",
                                                     "message": str(exc)}) from exc
    return {"code": "OK", "data": data}


@router.post("/runs/{run_id}/plan/approve")
async def approve_plan(run_id: int, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """批准计划：创建执行 run（写操作仍逐笔走 ai_plan 人确认）。"""
    if await _plan_mode(principal.tenant_id) != "on":
        raise HTTPException(status_code=403, detail={
            "code": "PLAN.APPROVAL_DISABLED", "message": "计划批准需要 ff_plan_mode=on"})
    try:
        data = await approve_task_plan(
            session, tenant_id=principal.tenant_id, run_id=run_id,
            actor_id=principal.user_id, actor_name=principal.realname)
    except TaskPlanError as exc:
        raise HTTPException(status_code=409, detail={"code": "PLAN.STATE_CONFLICT",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": data}


@router.post("/runs/{run_id}/execute")
async def execute_plan_run(run_id: int, session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """执行已批准计划产生的执行 run：读直查、写转为 Plan 提案（人逐笔确认）。"""
    if await _plan_mode(principal.tenant_id) != "on":
        raise HTTPException(status_code=403, detail={"code": "PLAN.EXECUTION_DISABLED"})
    from ai.planning.executor import execute_approved_plan

    try:
        out = await execute_approved_plan(
            session, tenant_id=principal.tenant_id, execute_run_id=run_id,
            user_id=principal.user_id, realname=principal.realname,
            permissions=principal.permissions, data_scope=principal.data_scope,
            resume=True)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": "PLAN.EXECUTE_FAILED",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.post("/runs/{run_id}/plan/reject")
async def reject_plan(run_id: int, body: PlanRejectBody | None = None,
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    if await _plan_mode(principal.tenant_id) == "off":
        raise HTTPException(status_code=404, detail={"code": "PLAN.NOT_FOUND"})
    try:
        data = await reject_task_plan(
            session, tenant_id=principal.tenant_id, run_id=run_id,
            actor_id=principal.user_id, actor_name=principal.realname,
            reason=(body.reason if body else None))
    except TaskPlanError as exc:
        raise HTTPException(status_code=409, detail={"code": "PLAN.STATE_CONFLICT",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": data}
