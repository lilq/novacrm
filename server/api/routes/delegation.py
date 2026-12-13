"""多 Agent 委派路由（D-06；组装层）。

- POST /ai/delegate：M0 hub 显式委派（指定目标子 Agent + skill + 任务文本）——深度 ≤1，
  子 Agent 产出为建议面（READ）；业务写入仍走各自 Plan 由人确认。
- GET  /ai/delegate/{parent_run_id}/tree：委派链回放（agent_runs 按 parent_run_id 查树）。
委派产生的 child AgentRun origin='agent'——再次委派被深度闸拒绝（PRD §5.7.7 子 Agent 不互调）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from ai.delegation import DelegateCard, MAX_DEPTH, delegate, delegation_tree
from ai.gateway import KillSwitchActive, check_kill_switch
from ai.ledger import AgentRun
from infra.db import provide_session
from infra.llm_gateway import LlmUnavailable
from infra.snowflake import new_id
from modules.identity.service import PrincipalContext, is_flag_on

from ..deps import actor_of, require_principal

router = APIRouter(prefix="/ai/delegate", tags=["delegation"])

# 可委派目标（hub-and-spoke：子 Agent 白名单——skill 必须已入册）
DELEGATABLE = {
    "a1_lead": "lead.evaluate",
    "a2_establish": "lead.establish.followup",
    "a3_project": "opp.evaluate",
    "a4_intel": "intel.scan",
    "a5_bid": "bid.parse_checklist",
    "a6_approval": "approval.pre_review",
    "a7_analyst": "insight.interpret",
    "a8_coach": "customer.segment",
}


class DelegateBody(BaseModel):
    target_agent: str = Field(pattern=r"^a[1-9]_[a-z]+$")
    skill_id: str = Field(min_length=3, max_length=128)
    task_text: str = Field(min_length=4, max_length=4000)
    parent_run_id: int | None = None  # 缺省新建 M0 parent 行


@router.post("", status_code=201)
async def run_delegate(body: DelegateBody, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """M0 hub 委派：目标必须在白名单且 skill 已入册；深度 ≤1（child origin=agent 不可再委派）。"""
    if not await is_flag_on(principal.tenant_id, "ff_tools"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED"})
    if body.target_agent not in DELEGATABLE:
        raise HTTPException(status_code=422, detail={"code": "DELEGATE.TARGET",
                                                     "message": f"可委派目标：{sorted(DELEGATABLE)}"})
    if body.skill_id != DELEGATABLE[body.target_agent]:
        raise HTTPException(status_code=422, detail={"code": "DELEGATE.SKILL_MISMATCH",
                                                     "message": f"{body.target_agent} 的默认 skill 为 {DELEGATABLE[body.target_agent]}"})
    async def _flag_checker(tenant_id, key):
        return await is_flag_on(tenant_id, key)

    try:
        await check_kill_switch(_flag_checker, tenant_id=principal.tenant_id)
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效中"}) from exc
    uid, uname = actor_of(principal)
    # 父行是 M0 编排内部 run（delegate.hub@v1）；目标 skill 版本由 delegate() 写入 child 行
    parent_run_id = body.parent_run_id
    if parent_run_id is None:
        parent_run_id = new_id()
        session.add(AgentRun(id=parent_run_id, tenant_id=principal.tenant_id, agent_id="m0_copilot",
                             skill="delegate.hub", skill_version="v1", trigger="web_ui",
                             queue_class="interactive", status=0, turns=0, origin="user",
                             tool_calls=[], creator_id=uid, creator_name=uname))
        await session.flush()
    card = DelegateCard(parent_run_id=parent_run_id, depth=1, target_agent=body.target_agent,
                        skill_id=body.skill_id, task_text=body.task_text.strip())
    try:
        out = await delegate(session, tenant_id=principal.tenant_id, user_id=uid, realname=uname, card=card)
    except (ValueError, LlmUnavailable) as exc:
        raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 503,
                            detail={"code": "DELEGATE.REJECTED" if isinstance(exc, ValueError) else "LLM.UNAVAILABLE",
                                    "message": str(exc)}) from exc
    # P1-06（单父行）：UPDATE 同一条父行落终态——此前再 INSERT 一条 status=1 新行，
    # 原父行永挂 status=0（运行中），runs_30d.delegated 被放大且回放页出现双 M0 记录。
    from sqlalchemy import update

    await session.execute(
        update(AgentRun)
        .where(AgentRun.id == parent_run_id, AgentRun.tenant_id == principal.tenant_id)
        .values(status=1, turns=1,
                tool_calls=[{"delegated_to": body.target_agent, "skill": body.skill_id,
                             "child": out["child_run_id"]}],
                modifier_id=uid, modifier_name=uname, gmt_modify_time=func.now()))
    await session.commit()
    return {"code": "OK", "data": {"parent_run_id": str(parent_run_id), **out,
                                   "note": "子 Agent 产出为建议面（READ）——业务写入走各自 Plan 由人确认"}}


@router.get("/{parent_run_id}/tree")
async def delegate_tree(parent_run_id: int, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """委派链回放：parent → 子运行列表（深度 ≤1 平铺）。"""
    rows = await delegation_tree(session, parent_run_id)
    return {"code": "OK", "data": {"parent_run_id": str(parent_run_id), "children": rows,
                                   "depth_limit": MAX_DEPTH}}


# ── HM2 并行委派与控制面（AI_HARNESS_MIGRATION_DESIGN §4.2）────────────────────

class DelegateSpec(BaseModel):
    target_agent: str = Field(pattern=r"^a[1-9]_[a-z]+$")
    skill_id: str = Field(min_length=3, max_length=128)
    task_text: str = Field(min_length=4, max_length=4000)


class DelegateBatchBody(BaseModel):
    parent_run_id: int | None = None
    specs: list[DelegateSpec] = Field(min_length=1, max_length=16)
    concurrency: int | None = Field(default=None, ge=1, le=8,
                                    description="并发上限（缺省 4；租户 Valkey 槽另闸）")


def _validate_spec(sp: DelegateSpec) -> None:
    if sp.target_agent not in DELEGATABLE:
        raise HTTPException(status_code=422, detail={"code": "DELEGATE.TARGET",
                                                     "message": f"可委派目标：{sorted(DELEGATABLE)}"})
    if sp.skill_id != DELEGATABLE[sp.target_agent]:
        raise HTTPException(status_code=422, detail={
            "code": "DELEGATE.SKILL_MISMATCH",
            "message": f"{sp.target_agent} 的默认 skill 为 {DELEGATABLE[sp.target_agent]}"})


@router.post("/batch", status_code=201)
async def run_delegate_batch(body: DelegateBatchBody,
                             session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    """并行 fanout 委派（HM2）：同构任务 × N（竞对调研/批量预审），深度 ≤1 不变。

    并发闸：租户 Valkey 槽（崩溃自回收）+ 进程内信号量；子任务失败不整批回滚
    （FANOUT_SETTLE 波次结算事件给 M0 验收兜底）。
    """
    if not await is_flag_on(principal.tenant_id, "ff_tools"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED"})
    for sp in body.specs:
        _validate_spec(sp)

    async def _flag_checker(tenant_id, key):
        return await is_flag_on(tenant_id, key)

    try:
        await check_kill_switch(_flag_checker, tenant_id=principal.tenant_id)
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效中"}) from exc
    uid, uname = actor_of(principal)
    parent_run_id = body.parent_run_id
    if parent_run_id is None:
        parent_run_id = new_id()
        session.add(AgentRun(id=parent_run_id, tenant_id=principal.tenant_id,
                             agent_id="m0_copilot", skill="delegate.hub", skill_version="v1",
                             trigger="web_ui", queue_class="interactive", status=0, turns=0,
                             origin="user", tool_calls=[], creator_id=uid, creator_name=uname))
        await session.flush()
    from ai.delegation import delegate_batch

    try:
        out = await delegate_batch(
            tenant_id=principal.tenant_id, user_id=uid, realname=uname,
            parent_run_id=int(parent_run_id),
            specs=[sp.model_dump() for sp in body.specs],
            concurrency=body.concurrency)
    except (ValueError, LlmUnavailable) as exc:
        raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 503,
                            detail={"code": "DELEGATE.REJECTED" if isinstance(exc, ValueError)
                                    else "LLM.UNAVAILABLE", "message": str(exc)}) from exc
    from sqlalchemy import update

    await session.execute(
        update(AgentRun)
        .where(AgentRun.id == parent_run_id, AgentRun.tenant_id == principal.tenant_id)
        .values(status=1 if out.get("ok") else 2, turns=len(body.specs),
                tool_calls=[{"fanout": True, "total": out.get("total"),
                             "succeeded": out.get("succeeded"), "failed": out.get("failed"),
                             "interrupted": out.get("interrupted")}],
                modifier_id=uid, modifier_name=uname, gmt_modify_time=func.now()))
    await session.commit()
    return {"code": "OK", "data": {"parent_run_id": str(parent_run_id), **out,
                                   "note": "子任务失败不整批回滚（FANOUT_SETTLE 结算可回放）"}}


@router.post("/{child_run_id}/interrupt", status_code=200)
async def interrupt_delegate(child_run_id: int,
                             session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    """中断委派子任务（HM2 控制面 HTTP 面；模型侧走 agent_interrupt 工具，同一实现）。"""
    if not await is_flag_on(principal.tenant_id, "ff_tools"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED"})
    uid, uname = actor_of(principal)
    from ai.delegation import delegate_interrupt

    try:
        out = await delegate_interrupt(session, tenant_id=principal.tenant_id,
                                       child_run_id=int(child_run_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "DELEGATE.REJECTED",
                                                     "message": str(exc)}) from exc
    from modules.identity.models import SysAuditLog

    session.add(SysAuditLog(id=new_id(), tenant_id=principal.tenant_id, category="AI",
                            actor_type=1, actor_id=uid, actor_name=uname,
                            action="delegate.interrupt", target_type="ai_agent_run",
                            target_id=str(child_run_id),
                            before={}, after={"marked": out.get("marked")}))
    await session.commit()
    return {"code": "OK", "data": out}
