"""多 Agent 委派执行器（D-06；PRD §5.7.7 hub-and-spoke——M0 编排，深度 ≤1）。

流程：M0（copilot）受理 → 意图/显式指定目标子 Agent → 生成委派 TaskCard（本函数）→
子 Agent 以自身 skill 推理（*.evaluate 路由）→ 结果回 M0 验收 → agent_runs 双行记账
（parent=m0_copilot 行 + child=子 Agent 行，parent_run_id 相连）——**委派链路可回放**
（按 parent_run_id 查树）。

深度 ≤1：child 行 origin='agent'——delegation 明确拒绝再次委派（子 Agent 不互调，
PRD §5.7.7：子 Agent 结果一律回 M0）。子 Agent 产出 = 建议/派生层（Effect READ）——
业务写入仍走各自 Plan 由人确认。
本模块属 ai/（编排是 Agent 运行时职责——不是 modules 的组装职责）。
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from infra.llm_json import parse_json_object
from infra.log import get_logger
from infra.snowflake import new_id
from infra.model_call import call_model

log = get_logger("delegation")

MAX_DEPTH = 1  # 深度 ≤1（PRD §5.7.7）：子 Agent 不得再委派


@dataclass
class DelegateCard:
    """委派任务卡（M0 → 子 Agent；深度信息显式随卡）。"""

    parent_run_id: int
    depth: int                     # 0 = M0 自身；1 = 子 Agent。>MAX_DEPTH 拒绝
    target_agent: str
    skill_id: str
    task_text: str


async def delegate(session: AsyncSession, *, tenant_id: int, user_id: int, realname: str,
                   card: DelegateCard) -> dict:
    """执行一次委派：子 Agent 推理 → child AgentRun（parent_run_id 相连）→ 结果回传。

    深度闸：card.depth > MAX_DEPTH 或 target 为 m0_copilot（hub 不自委派）→ 拒绝。
    """
    if card.depth > MAX_DEPTH:
        raise ValueError(f"委派深度超限（{card.depth} > {MAX_DEPTH}）——子 Agent 不互调（PRD §5.7.7）")
    if card.target_agent == "m0_copilot":
        raise ValueError("M0 是编排 hub——不自我委派（子任务直接由 M0 skill 执行）")

    from ai.policy.kernel import Effect, declare_effect
    from ai.skill_registry import resolve_skill

    decision = declare_effect(f"delegate.{card.skill_id}", Effect.READ)  # 委派产出 = 建议面（READ）
    if not decision.allowed:
        return {"ok": False, "reason": decision.reason}
    resolved = await resolve_skill(session, tenant_id, card.skill_id, agent_id=card.target_agent)

    child_run_id = new_id()
    # B-G03 三处同值（2026-11-28 核查修复）：委派子 run 的 trace 与记账行同值
    from infra.otel import new_trace_id

    child_trace_id = new_trace_id()
    result = await call_model(
        tenant_id=tenant_id, route_key="*.evaluate", agent_id=card.target_agent,
        skill_version=resolved.version, system=resolved.body,
        user_content=f"（来自 M0 的委派任务）\n{card.task_text}\n\n按 skill rubric 输出 JSON。",
        response_json=True, max_tokens=700, temperature=0.2,
        trace_id=child_trace_id,
    )
    parsed = parse_json_object(result.content) or {"conclusion": result.content[:300]}

    from ai.ledger import AgentRun

    session.add(AgentRun(
        id=child_run_id, tenant_id=tenant_id, agent_id=card.target_agent, skill=card.skill_id,
        skill_version=resolved.version, trace_id=child_trace_id,
        task_id=str(card.parent_run_id), trigger="delegate",
        origin="agent", parent_run_id=card.parent_run_id,
        queue_class="interactive", status=1, turns=1,
        tokens_in=result.tokens_in, tokens_out=result.tokens_out,
        model=result.model, endpoint_id=None, latency_ms=None, first_token_ms=None,
        degraded=False, tool_calls=[{"delegate": True, "parent": str(card.parent_run_id),
                                     "depth": card.depth}],
        creator_id=user_id, creator_name=realname,
    ))
    # ADR-056/M3/M6：DELEGATION 事件 + 子 run 事件流（RUN_STARTED→RUN_COMPLETED）——
    # 因果树（GET /ai/gov/runs/{id}/trace）靠这组事实把子 run 挂进父树，不再只靠 DB 拼查询。
    try:
        from ai.runlog.events import KIND_DELEGATION, KIND_RUN_COMPLETED, KIND_RUN_STARTED
        from ai.runlog.recorder import RunRecorder

        async def _flag_checker(t, key):
            from api.routes.flags import is_flag_on

            return await is_flag_on(t, key)

        parent_rec = RunRecorder(tenant_id=tenant_id, run_id=int(card.parent_run_id),
                                 trace_id=child_trace_id, session=session)
        if await parent_rec.resolve_backend_for(tenant_id, flag_reader=_flag_checker) != "off":
            parent_rec.backend = "shadow"  # v1 shadow：委派事实只写不驱动行为
            await parent_rec.append(KIND_DELEGATION, {
                "child_run_id": str(child_run_id), "target_agent": card.target_agent,
                "skill_id": card.skill_id, "depth": card.depth,
            })
        child_rec = RunRecorder(tenant_id=tenant_id, run_id=int(child_run_id),
                                trace_id=child_trace_id, session=session, backend="shadow",
                                parent_run_id=int(card.parent_run_id) if card.parent_run_id else None)
        await child_rec.append(KIND_RUN_STARTED, {"trigger": "delegate"})
        await child_rec.append(KIND_RUN_COMPLETED, {
            "outcome": "delegated", "model": result.model, "ok": bool(parsed)})
    except Exception:  # noqa: BLE001 —— 事件流是叠加不是依赖（shadow 失败只告警）
        from infra.log import get_logger

        await get_logger("runlog").awarning("delegation event write failed",
                                            child_run_id=str(child_run_id))
    return {"ok": True, "child_run_id": str(child_run_id), "agent_id": card.target_agent,
            "result": parsed, "model": result.model}


async def delegation_tree(session: AsyncSession, parent_run_id: int) -> list[dict]:
    """委派链回放：parent_run_id → 子运行列表（深度 ≤1 即一层，查询为平铺）。"""
    from ai.ledger import AgentRun
    from sqlalchemy import select

    rows = (await session.execute(
        select(AgentRun).where(AgentRun.parent_run_id == parent_run_id,
                               AgentRun.deleted_at.is_(None)))).scalars().all()
    return [{"child_run_id": str(r.id), "agent_id": r.agent_id, "skill": r.skill,
             "status": r.status, "origin": r.origin} for r in rows]


__all__ = ["DelegateCard", "MAX_DEPTH", "delegate", "delegation_tree"]
