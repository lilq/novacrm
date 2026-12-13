"""有界多步 Agent 循环（W2.2）：tool_calls → 执行 → 回填 → 再推理。

- 每步模型出口仍经 `infra.llm_gateway.chat_completion`（W2.0 已支持 messages/tools/tool_calls），
  治理（路由/密级/kill switch/熔断/记账）全在网关内，本类不绕过。
- 工具执行由注入的 `execute_tool(name, args)` 负责；生产侧应在其中过 `ai/tools/registry.decide`
  （判定链 + 幂等 + 审计），本骨架只做“有界循环 + 结果验收”。
- 预算取 `TaskCard.budget.max_turns / max_total_tokens`（AI_DESIGN §3.2）；耗尽即 fail-closed
  （标 degraded + needs_human），不允许无限循环。
- 最终无工具调用时，其 content 视为结构化答案；`confidence` 由代码回填（不采信模型自报）。
- HM4 loop 卫生（AI_HARNESS_MIGRATION_DESIGN §2.1）：同参重复调用 ≥ 阈值注入确定性提醒
  （零 token），≥ 熔断阈值终止 run（fail-closed）并落 LOOP_BREAK 事件。
- runlog（HM5/HM6）：传入 `runlog`（RunRecorder）即自动挂网关 attempt 观测——
  LLM_ATTEMPT / REQUEST_HEADER / STREAM_INTERRUPTED 经 RunRecorder 单一咽喉落账。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from typing import Awaitable, Callable

from ai.runtime import AgentResult, RunContext, SkillRef, compute_confidence
from ai.questions import ASK_LIMIT, asked_payload, limit_payload, parse_question
from ai.runners.guards import (ask_disabled_payload, denial_break_at, denial_payload,
                                denial_remind_at, tool_result_ttl)
from ai.runlog.events import KIND_QUESTION_ASKED
from ai.tools.scheduler import ScheduledCall, build_batches, execute_batch
from ai.tools.spec import ToolPermDenied

LlmCall = Callable[..., Awaitable[object]]
ToolExecutor = Callable[[str, dict], Awaitable[object]]

# HM4 阈值（环境可覆盖；租户 overlay 只收窄不放宽——与 overlay「只降不升」〔D17〕同向）
LOOP_REMIND_AT_DEFAULT = 3
LOOP_BREAK_AT_DEFAULT = 5
CLEARED_TOOL_RESULT = "[Old tool result content cleared]"


def _clear_old_tool_results(messages: list[dict], turns_by_id: dict[str, int],
                            current_turn: int, ttl: int) -> None:
    """CC2：按轮次清理旧工具结果（保留 tool_call_id 配对，file_ref 仍可回查）。"""
    for m in messages:
        if m.get("role") != "tool":
            continue
        cid = str(m.get("tool_call_id") or "")
        turn = turns_by_id.get(cid)
        if turn is not None and current_turn - turn > ttl and m.get("content") != CLEARED_TOOL_RESULT:
            m["content"] = CLEARED_TOOL_RESULT


def _fill_missing_tool_results(messages: list[dict], pending: set[str]) -> None:
    """CC2：中断/熔断时给悬空 tool_call 补 synthetic tool_result（保证配对）。"""
    for cid in sorted(pending):
        messages.append({
            "role": "tool", "tool_call_id": cid,
            "content": json.dumps({"error": "cancelled", "code": "RUN.INTERRUPTED"},
                                  ensure_ascii=False),
        })
    pending.clear()


def _loop_remind_at() -> int:
    try:
        return max(2, int(os.environ.get("NOVA_LOOP_REMIND_AT", "") or LOOP_REMIND_AT_DEFAULT))
    except ValueError:
        return LOOP_REMIND_AT_DEFAULT


def _loop_break_at() -> int:
    try:
        return max(_loop_remind_at(), int(os.environ.get("NOVA_LOOP_BREAK_AT", "") or LOOP_BREAK_AT_DEFAULT))
    except ValueError:
        return LOOP_BREAK_AT_DEFAULT


def _loop_reminder_text(tool: str, count: int) -> str:
    return (
        f"[loop-guard] 工具 {tool} 已用完全相同的参数连续调用 {count} 次，结果不会改变。"
        "请更换参数、换用其他工具，或终止并如实上报；禁止继续重复同一调用。"
    )


def _digest(obj: object) -> str:
    blob = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


class MultiStepRunner:
    """AI_DESIGN §3.1 `AgentRunner` 的有界多步实现。"""

    def __init__(
        self,
        agent_id: str,
        *,
        system_prompt: str | Callable[[SkillRef], str],
        tools_spec: list[dict],
        execute_tool: ToolExecutor,
        route_key: str | Callable[[SkillRef], str] = "*.evaluate",
        required_fields: list[str] | None = None,
        llm_call: LlmCall | None = None,
        max_turns: int = 8,
        max_total_tokens: int = 120_000,
        runlog=None,
        session_id: str | None = None,
        context_compact: bool | None = None,
        parallel_mode: str | None = None,
        plan_mode: bool = False,
        is_parallel_safe: Callable[[str], bool] | None = None,
        initial_messages: list[dict] | None = None,
        initial_ask_count: int = 0,
        result_governor: bool | None = None,
        denial_budget: bool | None = None,
        ask_user_enabled: bool | None = None,
    ) -> None:
        self.agent_id = agent_id
        self._system = system_prompt if callable(system_prompt) else (lambda _s: system_prompt)
        self._route_key = route_key if callable(route_key) else (lambda _s: route_key)
        self._tools = tools_spec
        self._exec = execute_tool
        self._required = required_fields or []
        self._llm = llm_call
        self._max_turns = max_turns
        self._max_tokens = max_total_tokens
        self._runlog = runlog  # RunRecorder | None（HM5/HM6/HM4 观测接线）
        self._session_id = session_id  # HM11：steer/inject 会话通道（缺省不接线）
        self._compact = (os.environ.get("NOVA_CONTEXT_COMPACT", "1") == "1"
                         if context_compact is None else context_compact)
        # CC5：off=逐条串行 / shadow=只计算分组仍串行 / on=只读安全组并发
        from ai.tools.scheduler import resolve_parallel_mode

        self._parallel_mode = resolve_parallel_mode(parallel_mode)
        self._is_parallel_safe = is_parallel_safe or self._registry_parallel_safe
        # CC6：计划模式只读——写工具在进入执行前被代码拒绝（PLAN.WRITE_FORBIDDEN）
        self._plan_mode = plan_mode
        # CC7：恢复时注入历史消息（答案作为下一条 user 消息由调用方追加）
        self._initial_messages = list(initial_messages) if initial_messages else None
        self._initial_ask_count = max(0, int(initial_ask_count))
        # CC2/CC8/CC7 运行期开关：生产调用点按 ff_* 解析后显式传入；未传时保持历史行为
        self._result_governor = True if result_governor is None else bool(result_governor)
        self._denial_budget = True if denial_budget is None else bool(denial_budget)
        self._ask_user_enabled = True if ask_user_enabled is None else bool(ask_user_enabled)

    @staticmethod
    def _registry_parallel_safe(name: str) -> bool:
        """并行安全 = READ 且 ToolSpec.concurrency_safe（默认按「写」处理，未知工具不放行）。"""
        try:
            from ai.tools.registry import get_registry

            spec = get_registry().get(name)
        except Exception:  # noqa: BLE001 —— 未登记/装载失败按不安全处理（fail-closed）
            return False
        return spec.effect.value == "READ" and bool(spec.concurrency_safe)

    def _activate_tools(self, matches: object) -> None:
        """CC1：把 tool.search 命中的 schema 追加到本轮工具集（去重、保持原顺序）。"""
        if not isinstance(matches, list):
            return
        existing = {str(((t or {}).get("function") or {}).get("name") or "") for t in self._tools}
        for m in matches:
            if not isinstance(m, dict):
                continue
            tid = str(m.get("tool_id") or "").strip()
            schema = m.get("args_schema")
            if not tid or tid in existing or not isinstance(schema, dict):
                continue
            self._tools.append({
                "type": "function",
                "function": {
                    "name": tid,
                    "description": str(m.get("one_line") or "")[:200],
                    "parameters": schema,
                },
            })
            existing.add(tid)

    _PLAN_META_TOOLS = frozenset({"tool.search", "skill.load", "artifact.get", "ask_user"})

    def _plan_write_forbidden(self, name: str) -> bool:
        """CC6：计划模式写闸——写工具/未知工具一律禁止；只读与元工具放行。"""
        from ai.tools.registry import get_registry
        from ai.tools.spec import WRITE_EFFECTS

        try:
            spec = get_registry().get(name)
        except Exception:  # noqa: BLE001 —— 名册外工具在计划模式按不可用处理（fail-closed）
            return name not in self._PLAN_META_TOOLS
        return spec.effect in WRITE_EFFECTS

    async def run(self, skill: SkillRef, ctx: RunContext) -> AgentResult:
        if self._runlog is None:
            return await self._run(skill, ctx)
        from ai.runlog.attempt_events import attach_attempt_events

        with attach_attempt_events(self._runlog):
            return await self._run(skill, ctx)

    async def _run(self, skill: SkillRef, ctx: RunContext) -> AgentResult:
        import infra.llm_gateway as gw
        from infra.llm_json import parse_json_object

        llm = self._llm or gw.chat_completion
        budget = ctx.task.budget
        max_turns = min(self._max_turns, budget.max_turns) if budget.max_turns else self._max_turns
        max_tokens = budget.max_total_tokens or self._max_tokens
        route_key = self._route_key(skill)

        messages: list[dict] = (
            list(self._initial_messages) if self._initial_messages else [
                {"role": "system", "content": self._system(skill)},
                {"role": "user", "content": ctx.task.goal},
            ])
        tool_trace: list[dict] = []
        tokens_in = tokens_out = 0
        degraded = False
        final_content = ""
        last_content = ""
        last_model: str | None = None
        turns = 0
        # HM4 loop 卫生：同参重复调用计数（键 = 工具名 + 参数摘要，复用 tool_trace 的 digest 口径）
        dup_counts: dict[tuple[str, str], int] = {}
        loop_broken = False
        break_tool = ""
        break_count = 0
        pending_tool_ids: set[str] = set()
        tool_turns: dict[str, int] = {}
        denial_counts: dict[str, int] = {}
        denial_total = 0
        denial_broken = False
        denial_tool = ""
        ask_counts = self._initial_ask_count
        suspended = False
        suspended_question: dict | None = None
        scheduler_mode = "sequential"
        parallel_group_sizes: list[int] = []

        while turns < max_turns:
            turns += 1
            # HM11 三通道投递：step 边界 drain——steer（改变走向）→ user 消息；
            # inject（补充背景，不唤醒）→ system note。通道故障降级为空（不阻断 run）。
            if self._session_id:
                try:
                    from infra.session_channels import drain

                    for _m in await drain(ctx.tenant_id, self._session_id, "steer"):
                        messages.append({"role": "user", "content": f"[插话] {_m}"})
                    for _m in await drain(ctx.tenant_id, self._session_id, "inject"):
                        messages.append({"role": "system", "content": f"[背景补充] {_m}"})
                except Exception:  # noqa: BLE001
                    pass
            # CC2：旧工具结果按 TTL 清理，避免长会话被历史结果挤占预算
            _clear_old_tool_results(messages, tool_turns, turns, tool_result_ttl())
            # CC3：超预算时压缩较早对话，并重注入当前工具清单（不压缩 tool 配对）
            if self._compact:
                from ai.context.compactor import compact_messages, rehydrate_block

                comp = compact_messages(messages, budget_tokens=max(8000, int(max_tokens * 0.6)))
                if comp.dropped:
                    messages = comp.messages
                    tool_names = [str(((t or {}).get("function") or {}).get("name") or "")
                                  for t in self._tools]
                    extra = rehydrate_block(tools=[x for x in tool_names if x])
                    if extra:
                        messages.append({"role": "system", "content": extra})
            res = await llm(
                tenant_id=ctx.tenant_id, route_key=route_key, messages=messages,
                tools=self._tools, tool_choice="auto", response_json=False,
                agent_id=self.agent_id, run_id=None, trace_id=ctx.task.trace_id,
                # CC5：调度模式进 HM6 装配指纹（不新增 kind；off 时不携带噪声）
                request_meta=({"scheduler_mode": scheduler_mode,
                               "parallel_group_sizes": parallel_group_sizes}
                              if parallel_group_sizes or scheduler_mode != "sequential" else None),
            )
            tokens_in += int(getattr(res, "tokens_in", 0) or 0)
            tokens_out += int(getattr(res, "tokens_out", 0) or 0)
            last_model = getattr(res, "model", None)
            if getattr(res, "degraded", False):
                degraded = True
            content = getattr(res, "content", "") or ""
            last_content = content
            tcs = getattr(res, "tool_calls", None) or []
            if not tcs:
                final_content = content
                break

            messages.append({"role": "assistant", "content": content or None, "tool_calls": tcs})
            pending_tool_ids.update(str(tc.get("id") or "") for tc in tcs)
            # CC5：先做 HM4 同参熔断预检与 CC6 计划模式写闸，再把可执行调用交给调度器
            batch: list[ScheduledCall] = []
            for tc in tcs:
                fn = tc.get("function", {}) or {}
                name = str(fn.get("name") or "")
                raw = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
                except Exception:  # noqa: BLE001
                    args = {}
                # HM4：同参重复计数——先判熔断再执行，熔断阈值命中即终止（不再浪费一次执行）
                dup_key = (name, _digest(args))
                dup_counts[dup_key] = dup_counts.get(dup_key, 0) + 1
                dup_n = dup_counts[dup_key]
                if dup_n >= _loop_break_at():
                    loop_broken = True
                    break_tool = name
                    break_count = dup_n
                    tool_trace.append({"tool": name, "args": args, "ok": False,
                                       "digest": "", "skipped": "loop_break"})
                    break
                cid = str(tc.get("id") or "")
                if self._plan_mode and self._plan_write_forbidden(name):
                    # CC6：计划 run 只读——写工具在代码层拒绝（不进入调度/执行），模型可换读工具
                    tool_trace.append({"tool": name, "args": args, "ok": False,
                                       "digest": "", "skipped": "plan_write_forbidden"})
                    messages.append({"role": "tool", "tool_call_id": cid,
                                     "content": json.dumps({
                                         "error": "计划模式禁止写操作", "code": "PLAN.WRITE_FORBIDDEN",
                                         "hint": "先完成只读探索并产出计划，待人工批准后再执行写操作",
                                         "denied": True}, ensure_ascii=False)})
                    pending_tool_ids.discard(cid)
                    tool_turns[cid] = turns
                    continue
                if name == "ask_user" and not self._ask_user_enabled:
                    # CC7：ff_ask_user=off 时不暴露提问通道（确定性拒绝，模型继续或上报）
                    tool_trace.append({"tool": name, "args": args, "ok": False,
                                       "digest": "", "skipped": "ask_disabled"})
                    messages.append({"role": "tool", "tool_call_id": cid,
                                     "content": json.dumps(ask_disabled_payload(), ensure_ascii=False)})
                    pending_tool_ids.discard(cid)
                    tool_turns[cid] = turns
                    continue
                if name == "ask_user" and ask_counts >= ASK_LIMIT:
                    # CC7：限额是确定性闸（不执行工具、不挂起），模型据此继续或上报
                    tool_trace.append({"tool": name, "args": args, "ok": False,
                                       "digest": "", "skipped": "ask_limit"})
                    messages.append({"role": "tool", "tool_call_id": cid,
                                     "content": json.dumps(limit_payload(), ensure_ascii=False)})
                    pending_tool_ids.discard(cid)
                    tool_turns[cid] = turns
                    continue
                batch.append(ScheduledCall(call_id=cid, name=name, args=args, dup_count=dup_n))
            outcomes = []
            if batch:
                planned = build_batches(batch, self._is_parallel_safe)
                parallel_groups = [b for b in planned if b.mode == "parallel" and len(b.indexes) > 1]
                run_parallel = self._parallel_mode == "on" and bool(parallel_groups)
                if parallel_groups:
                    parallel_group_sizes = [len(b.indexes) for b in parallel_groups]
                outcomes, _ = await execute_batch(
                    batch, execute=self._exec, is_safe=self._is_parallel_safe,
                    parallel=run_parallel)
                if run_parallel:
                    scheduler_mode = "parallel"
            for sc, oc in zip(batch, outcomes):
                name, args = sc.name, sc.args
                if oc.denied:
                    ok = False
                    if self._denial_budget:
                        denial_total += 1
                        denial_counts[name] = denial_counts.get(name, 0) + 1
                    if isinstance(oc.exception, ToolPermDenied):
                        result = denial_payload(oc.exception)
                    else:
                        result = {"error": oc.error, "code": oc.code,
                                  "hint": oc.hint, "denied": True}
                    if self._denial_budget and denial_total >= denial_break_at():
                        denial_broken = True
                        denial_tool = name
                elif oc.aborted:
                    ok, result = False, {"error": oc.error, "code": oc.code, "aborted": True}
                elif oc.exception is not None:
                    ok, result = False, {"error": oc.error, "code": oc.code}
                else:
                    out = oc.raw
                    ok = bool(out.get("ok", True)) if isinstance(out, dict) else True
                    result = out.get("result") if isinstance(out, dict) else out
                    # 兼容直接返回工具结果的执行器：提问/拒绝标记本身就是结果（不吞成 None）
                    if result is None and isinstance(out, dict) \
                            and ("ask_user" in out or "denied" in out):
                        result = out
                tool_trace.append({"tool": name, "args": args, "ok": ok, "digest": _digest(result)})
                # CC1：tool.search 命中后把 schema 追加到本轮工具集（deferred → active）。
                # 不放宽权限——后续调用仍逐次走 ToolRegistry.call 的四源判定。
                if name == "tool.search" and isinstance(result, dict):
                    self._activate_tools(result.get("matches"))
                # CC2：大结果落盘，上下文只留摘要 + file_ref；tool_call_id 配对保持不变。
                # ff_tool_result_governor=off 时回历史口径（4k 截断），指针字段只在开启时出现。
                if self._result_governor:
                    from ai.runners.result_governor import govern

                    governed = await asyncio.to_thread(
                        govern, name, result, tenant_id=ctx.tenant_id,
                        run_id=int(ctx.run_id or 0))
                else:
                    governed = result
                messages.append({"role": "tool", "tool_call_id": sc.call_id,
                                 "content": json.dumps(governed, ensure_ascii=False, default=str)[:4000]})
                pending_tool_ids.discard(sc.call_id)
                tool_turns[sc.call_id] = turns
                if name == "ask_user":
                    question = parse_question(result)
                    if question:
                        # CC7：标记成立即挂起——不再消耗 turn，剩余未执行调用由 synthetic 补配对
                        ask_counts += 1
                        suspended = True
                        suspended_question = {**question, "call_id": sc.call_id}
                        if self._runlog is not None:
                            try:
                                await self._runlog.append(
                                    KIND_QUESTION_ASKED,
                                    asked_payload(question, call_id=sc.call_id, count=ask_counts))
                            except Exception:  # noqa: BLE001 —— 留痕失败不阻断挂起（shadow 语义）
                                pass
                        break
                if sc.dup_count >= _loop_remind_at():
                    # HM4：确定性提醒注入（零 token，模板文本；不采信模型自述）
                    messages.append({"role": "system", "content": _loop_reminder_text(name, sc.dup_count)})
                if self._denial_budget and isinstance(result, dict) and result.get("denied") \
                        and denial_counts.get(name, 0) >= denial_remind_at():
                    # CC8：拒绝原因回传 + 确定性提醒（零 token）；提示模型换方式而不是重试
                    messages.append({"role": "system", "content": (
                        f"[permission-denied] 工具 {name} 已被治理策略拒绝 "
                        f"{denial_counts.get(name, 0)} 次（code={result.get('code')}）。"
                        f"{result.get('hint') or '不要用相同参数重试；请换用允许的方式或结束并上报。'}")})
            if suspended:
                _fill_missing_tool_results(messages, pending_tool_ids)
                final_content = ""
                break
            if denial_broken:
                degraded = True
                _fill_missing_tool_results(messages, pending_tool_ids)
                final_content = last_content
                break
            if loop_broken:
                degraded = True
                _fill_missing_tool_results(messages, pending_tool_ids)
                if self._runlog is not None:
                    try:
                        await self._runlog.append(
                            "LOOP_BREAK",
                            {"tool": break_tool, "dup_count": break_count,
                             "threshold": _loop_break_at()})
                    except Exception:  # 诊断留痕失败不阻断业务（shadow 语义）  # noqa: BLE001
                        pass
                final_content = last_content
                break
            if tokens_in + tokens_out > max_tokens:
                degraded = True
                final_content = last_content
                break

        _fill_missing_tool_results(messages, pending_tool_ids)
        exhausted = turns >= max_turns and not final_content
        if exhausted:
            degraded = True

        data = parse_json_object(final_content) if final_content else None
        citations = list((data or {}).get("citations") or [])
        confidence = compute_confidence(
            required_fields=self._required, data=data, citations=citations, degraded=degraded)

        has_fields = bool(data) and confidence > 0.0
        has_citations = bool(citations) or not ctx.task.acceptance.require_citations
        ok = has_fields and has_citations and not exhausted and not denial_broken and not suspended
        needs: str | None = None
        if suspended and suspended_question:
            needs = f"等待用户回答：{suspended_question['question'][:120]}"
        elif denial_broken:
            needs = (f"权限拒绝超限（{denial_total} 次，最近 {denial_tool}），已终止，需人工复核")
        elif loop_broken:
            needs = f"同参重复调用超限（{break_tool} ×{break_count}），已熔断终止，需人工复核"
        elif not ok:
            if data is None:
                needs = "多步未产出结构化结果" + ("（turns 预算耗尽）" if exhausted else "")
            elif not citations and ctx.task.acceptance.require_citations:
                needs = "缺少引用（引用非空为验收硬条件）"
            else:
                needs = "必填字段/置信度不足，需人工复核"

        return AgentResult(
            agent_id=self.agent_id, ok=ok, content=final_content or last_content,
            data=data, citations=citations, confidence=confidence, needs_human_reason=needs,
            degraded=degraded, tool_calls=tool_trace, model=last_model,
            tokens_in=tokens_in, tokens_out=tokens_out, trace_id=ctx.task.trace_id,
            turns=turns, suspended=suspended, pending_question=suspended_question,
        )


__all__ = ["MultiStepRunner"]
