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
                   card: DelegateCard, child_run_id: int | None = None,
                   fanout_id: int | None = None, fanout_index: int | None = None) -> dict:
    """执行一次委派：子 Agent 推理 → child AgentRun（parent_run_id 相连）→ 结果回传。

    深度闸：card.depth > MAX_DEPTH 或 target 为 m0_copilot（hub 不自委派）→ 拒绝。
    child_run_id/fanout_* 由 delegate_batch 预生成传入（HM2：取消标记可按子 run 预检）。
    """
    if card.depth > MAX_DEPTH:
        raise ValueError(f"委派深度超限（{card.depth} > {MAX_DEPTH}）——子 Agent 不互调（PRD §5.7.7）")
    if card.target_agent == "m0_copilot":
        raise ValueError("M0 是编排 hub——不自我委派（子任务直接由 M0 skill 执行）")
    # HM2：取消标记预检（agent_interrupt 对未启动的卡在此拦截，先于任何 DB/LLM 开销；
    # 执行中的卡完成当次调用后正常结算——深度 ≤1 的委派只有一次模型调用，
    # 无工具边界可停靠，v1 中断语义 = 启动前拦截）
    if child_run_id is not None:
        from infra.ratelimit import is_delegate_cancelled

        if await is_delegate_cancelled(child_run_id):
            return {"ok": False, "reason": "DELEGATE.INTERRUPTED", "interrupted": True,
                    "child_run_id": str(child_run_id), "agent_id": card.target_agent}

    from ai.policy.kernel import Effect, declare_effect
    from ai.skill_registry import resolve_skill

    decision = declare_effect(f"delegate.{card.skill_id}", Effect.READ)  # 委派产出 = 建议面（READ）
    if not decision.allowed:
        return {"ok": False, "reason": decision.reason}
    resolved = await resolve_skill(session, tenant_id, card.skill_id, agent_id=card.target_agent)

    child_run_id = child_run_id or new_id()
    # B-G03 三处同值（2026-11-28 核查修复）：委派子 run 的 trace 与记账行同值
    from infra.otel import new_trace_id

    child_trace_id = new_trace_id()
    # HM5/HM6：子 run recorder 前置创建——call_model 期间的 attempt/装配观测经它落账
    child_rec = None
    try:
        from ai.runlog.recorder import RunRecorder

        child_rec = RunRecorder(tenant_id=tenant_id, run_id=int(child_run_id),
                                trace_id=child_trace_id, session=session, backend="shadow",
                                parent_run_id=int(card.parent_run_id) if card.parent_run_id else None)
    except Exception:  # noqa: BLE001 —— 事件流是叠加不是依赖
        child_rec = None
    from ai.runlog.attempt_events import attach_token, detach_token

    _att = attach_token(child_rec)
    try:
        result = await call_model(
            tenant_id=tenant_id, route_key="*.evaluate", agent_id=card.target_agent,
            skill_version=resolved.version, system=resolved.body,
            user_content=f"（来自 M0 的委派任务）\n{card.task_text}\n\n按 skill rubric 输出 JSON。",
            response_json=True, max_tokens=700, temperature=0.2,
            trace_id=child_trace_id,
        )
    finally:
        detach_token(_att)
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
    # child_rec 已在 call_model 前创建（HM5/HM6 观测挂载），此处直接复用。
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
            _deleg_payload = {
                "child_run_id": str(child_run_id), "target_agent": card.target_agent,
                "skill_id": card.skill_id, "depth": card.depth,
            }
            if fanout_id is not None:  # HM2：fanout 归因（并行委派结算与回放）
                _deleg_payload.update({"fanout_id": str(fanout_id), "fanout_index": fanout_index})
            await parent_rec.append(KIND_DELEGATION, _deleg_payload)
        if child_rec is None:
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


# ── HM2 并行委派与子代理控制面（AI_HARNESS_MIGRATION_DESIGN §4.2）──────────────

DELEGATE_BATCH_MAX = 16


async def delegate_batch(*, tenant_id: int, user_id: int, realname: str,
                         parent_run_id: int, specs: list[dict],
                         concurrency: int | None = None) -> dict:
    """并行 fanout（HM2）：N 张卡并发执行，每张卡仍走 delegate() 全治理（不旁路）。

    - 并发闸双层：租户级 Valkey 槽（deleg:slots:{tenant}，崩溃自回收）+ 进程内
      asyncio.Semaphore（interactive 档默认 4）；
    - 每张卡独立 tenant_session（AsyncSession 非并发安全，禁止共享）；
    - 深度 ≤1 不变（fanout 不增深度）；子任务失败不整批回滚（部分结算语义）；
    - 结算落 FANOUT_SETTLE 事件（fold 进 RunView.fanouts，kill -9 后可由 runlog 重放）。
    """
    import asyncio as _asyncio

    from infra.db import tenant_session
    from infra.otel import new_trace_id
    from infra.ratelimit import (
        DELEGATE_DEFAULT_CONCURRENCY, delegate_slot_guard, is_delegate_cancelled,
    )

    if not specs:
        raise ValueError("delegate_batch: specs 为空")
    if len(specs) > DELEGATE_BATCH_MAX:
        raise ValueError(f"delegate_batch: 单次 fanout 上限 {DELEGATE_BATCH_MAX} 张卡（防配额挤兑）")
    limit = max(1, int(concurrency or DELEGATE_DEFAULT_CONCURRENCY))
    fanout_id = new_id()
    fanout_trace = new_trace_id()
    sem = _asyncio.Semaphore(limit)
    child_ids = [new_id() for _ in specs]

    async def _one(idx: int, spec: dict, cid: int) -> dict:
        async with sem:
            if await is_delegate_cancelled(cid):
                return {"ok": False, "reason": "DELEGATE.INTERRUPTED", "interrupted": True,
                        "child_run_id": str(cid), "agent_id": str(spec.get("target_agent"))}
            card = DelegateCard(parent_run_id=parent_run_id, depth=1,
                                target_agent=str(spec["target_agent"]),
                                skill_id=str(spec["skill_id"]),
                                task_text=str(spec["task_text"]))
            async with tenant_session(tenant_id) as s:
                out = await delegate(s, tenant_id=tenant_id, user_id=user_id, realname=realname,
                                     card=card, child_run_id=cid,
                                     fanout_id=fanout_id, fanout_index=idx)
                await s.commit()
                out["fanout_index"] = idx
                return out

    async with delegate_slot_guard(tenant_id, limit) as allowed:
        if not allowed:
            return {"ok": False, "reason": "DELEGATE.SLOTS_BUSY",
                    "fanout_id": str(fanout_id),
                    "note": "租户并发槽已满——稍后重试或降低 concurrency"}
        gathered = await _asyncio.gather(
            *[_one(i, sp, cid) for i, (sp, cid) in enumerate(zip(specs, child_ids))],
            return_exceptions=True)

    results: list[dict] = []
    succeeded = failed = interrupted = 0
    for r in gathered:
        if isinstance(r, BaseException):
            results.append({"ok": False, "error": str(r)[:200]})
            failed += 1
            continue
        results.append(r)
        if r.get("interrupted"):
            interrupted += 1
        elif r.get("ok"):
            succeeded += 1
        else:
            failed += 1

    # FANOUT_SETTLE：波次结算事件（失败不整批回滚——M0 验收兜底的事实面）
    try:
        from ai.runlog.events import KIND_FANOUT_SETTLE
        from ai.runlog.recorder import RunRecorder

        async def _flag_checker(t, key):
            from api.routes.flags import is_flag_on

            return await is_flag_on(t, key)

        async with tenant_session(tenant_id) as s:
            rec = RunRecorder(tenant_id=tenant_id, run_id=int(parent_run_id),
                              trace_id=fanout_trace, session=s)
            if await rec.resolve_backend_for(tenant_id, flag_reader=_flag_checker) != "off":
                rec.backend = "shadow"
                await rec.append(KIND_FANOUT_SETTLE, {
                    "fanout_id": str(fanout_id), "total": len(specs),
                    "succeeded": succeeded, "failed": failed, "interrupted": interrupted,
                })
    except Exception:  # noqa: BLE001 —— 结算事件是叠加不是依赖
        from infra.log import get_logger

        await get_logger("runlog").awarning("fanout settle event write failed",
                                            fanout_id=str(fanout_id))
    return {"ok": True, "fanout_id": str(fanout_id), "total": len(specs),
            "succeeded": succeeded, "failed": failed, "interrupted": interrupted,
            "results": results}


async def delegate_interrupt(session: AsyncSession, *, tenant_id: int,
                             child_run_id: int) -> dict:
    """中断委派子任务（HM2 控制面）：Valkey 取消标记 + 子 run RUN_INTERRUPTED 事件。

    v1 中断语义 = 启动前拦截（batch 卡启动前预检标记）；执行中的卡完成当次单模型调用后
    按正常路径结算（深度 ≤1 无工具边界可停靠——诚实口径，不宣称强杀）。
    """
    from sqlalchemy import func, select

    from ai.ledger import AgentRun
    from ai.runlog.events import KIND_RUN_INTERRUPTED
    from ai.runlog.recorder import RunRecorder
    from infra.otel import new_trace_id
    from infra.ratelimit import mark_delegate_cancel

    marked = await mark_delegate_cancel(child_run_id)
    row = (await session.execute(
        select(AgentRun).where(AgentRun.id == child_run_id,
                               AgentRun.tenant_id == tenant_id))).scalar_one_or_none()
    row_existed = row is not None
    if row_existed and row.status == 0:
        row.status = 3  # 尚未落终态的在途行 → interrupted（已完成行不动，不篡改事实）
        row.gmt_modify_time = func.now()
    try:
        trace = new_trace_id()
        rec = RunRecorder(tenant_id=tenant_id, run_id=int(child_run_id),
                          trace_id=trace, session=session, backend="shadow")
        await rec.append(KIND_RUN_INTERRUPTED, {"reason": "agent_interrupt",
                                                "marked": bool(marked)})
    except Exception:  # noqa: BLE001 —— 事件流是叠加不是依赖
        from infra.log import get_logger

        await get_logger("runlog").awarning("delegate interrupt event write failed",
                                            child_run_id=str(child_run_id))
    return {"ok": True, "marked": bool(marked), "row_existed": row_existed,
            "note": "启动前拦截生效；执行中的卡完成当次调用后结算（v1 语义）"}


__all__ = ["DelegateCard", "DELEGATE_BATCH_MAX", "MAX_DEPTH", "delegate", "delegate_batch",
           "delegate_interrupt", "delegation_tree"]
