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
    # P1-06：skill_version 从注册表读（此前写死 "v1"——目标 skill 升版后审计失真）；未入册兜底 unknown
    try:
        from ai.skill_loader import get_skill

        skill_version = str(get_skill(body.skill_id).version or "unknown")
    except Exception:
        skill_version = "unknown"
    parent_run_id = body.parent_run_id
    if parent_run_id is None:
        parent_run_id = new_id()
        session.add(AgentRun(id=parent_run_id, tenant_id=principal.tenant_id, agent_id="m0_copilot",
                             skill="delegate.hub", skill_version=skill_version, trigger="web_ui",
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
