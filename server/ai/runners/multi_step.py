"""有界多步 Agent 循环（W2.2）：tool_calls → 执行 → 回填 → 再推理。

- 每步模型出口仍经 `infra.llm_gateway.chat_completion`（W2.0 已支持 messages/tools/tool_calls），
  治理（路由/密级/kill switch/熔断/记账）全在网关内，本类不绕过。
- 工具执行由注入的 `execute_tool(name, args)` 负责；生产侧应在其中过 `ai/tools/registry.decide`
  （判定链 + 幂等 + 审计），本骨架只做“有界循环 + 结果验收”。
- 预算取 `TaskCard.budget.max_turns / max_total_tokens`（AI_DESIGN §3.2）；耗尽即 fail-closed
  （标 degraded + needs_human），不允许无限循环。
- 最终无工具调用时，其 content 视为结构化答案；`confidence` 由代码回填（不采信模型自报）。
"""

from __future__ import annotations

import hashlib
import json
from typing import Awaitable, Callable

from ai.runtime import AgentResult, RunContext, SkillRef, compute_confidence

LlmCall = Callable[..., Awaitable[object]]
ToolExecutor = Callable[[str, dict], Awaitable[object]]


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

    async def run(self, skill: SkillRef, ctx: RunContext) -> AgentResult:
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

        while turns < max_turns:
            turns += 1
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
                except Exception:
                    args = {}
                try:
                    out = await self._exec(name, args)
                    ok = bool(out.get("ok", True)) if isinstance(out, dict) else True
                    result = out.get("result") if isinstance(out, dict) else out
                except Exception as exc:  # 工具失败不拖垮整次 run，进轨迹并继续
                    ok, result = False, {"error": str(exc)[:200]}
                tool_trace.append({"tool": name, "args": args, "ok": ok, "digest": _digest(result)})
                messages.append({"role": "tool", "tool_call_id": str(tc.get("id") or ""),
                                 "content": json.dumps(result, ensure_ascii=False, default=str)[:4000]})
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
        if not ok:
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
