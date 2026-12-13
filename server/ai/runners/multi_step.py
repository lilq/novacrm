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

import hashlib
import json
import os
from typing import Awaitable, Callable

from ai.runtime import AgentResult, RunContext, SkillRef, compute_confidence

LlmCall = Callable[..., Awaitable[object]]
ToolExecutor = Callable[[str, dict], Awaitable[object]]

# HM4 阈值（环境可覆盖；租户 overlay 只收窄不放宽——与 overlay「只降不升」〔D17〕同向）
LOOP_REMIND_AT_DEFAULT = 3
LOOP_BREAK_AT_DEFAULT = 5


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

        messages: list[dict] = [
            {"role": "system", "content": self._system(skill)},
            {"role": "user", "content": ctx.task.goal},
        ]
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
            res = await llm(
                tenant_id=ctx.tenant_id, route_key=route_key, messages=messages,
                tools=self._tools, tool_choice="auto", response_json=False,
                agent_id=self.agent_id, run_id=None, trace_id=ctx.task.trace_id,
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
                try:
                    out = await self._exec(name, args)
                    ok = bool(out.get("ok", True)) if isinstance(out, dict) else True
                    result = out.get("result") if isinstance(out, dict) else out
                except Exception as exc:  # 工具失败不拖垮整次 run，进轨迹并继续  # noqa: BLE001
                    ok, result = False, {"error": str(exc)[:200]}
                tool_trace.append({"tool": name, "args": args, "ok": ok, "digest": _digest(result)})
                messages.append({"role": "tool", "tool_call_id": str(tc.get("id") or ""),
                                 "content": json.dumps(result, ensure_ascii=False, default=str)[:4000]})
                if dup_n >= _loop_remind_at():
                    # HM4：确定性提醒注入（零 token，模板文本；不采信模型自述）
                    messages.append({"role": "system", "content": _loop_reminder_text(name, dup_n)})
            if loop_broken:
                degraded = True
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

        exhausted = turns >= max_turns and not final_content
        if exhausted:
            degraded = True

        data = parse_json_object(final_content) if final_content else None
        citations = list((data or {}).get("citations") or [])
        confidence = compute_confidence(
            required_fields=self._required, data=data, citations=citations, degraded=degraded)

        has_fields = bool(data) and confidence > 0.0
        has_citations = bool(citations) or not ctx.task.acceptance.require_citations
        ok = has_fields and has_citations and not exhausted
        needs: str | None = None
        if loop_broken:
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
        )


__all__ = ["MultiStepRunner"]
