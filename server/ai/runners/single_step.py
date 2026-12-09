"""单步 Agent runner（W2.1）：一次 LLM 调用 → 结构化结果 + 代码验收。

- 模型出口经 `infra.llm_gateway.chat_completion`（路由/密级/kill switch/熔断/记账全在网关内，
  本类**不绕过任何治理**）；`llm_call` 可注入以便单测（不触网、不依赖模型/DB）。
- 结果验收：JSON 解析 + 必填齐全度 + 引用非空（受 `AcceptanceSpec.require_citations` 控制）；
  置信度由 `compute_confidence` 代码回填，**不采信模型自报**（AI_DESIGN〔R30〕）。
- 多步循环（W2.2）将在此之上引入 turns/budget，本文件只做单步。
"""

from __future__ import annotations

from typing import Awaitable, Callable

from ai.runtime import AgentResult, RunContext, SkillRef, compute_confidence

LlmCall = Callable[..., Awaitable[object]]


class SingleStepRunner:
    """AI_DESIGN §3.1 的 `AgentRunner` 最小实现。"""

    def __init__(
        self,
        agent_id: str,
        *,
        render_skill: Callable[[SkillRef], str],
        route_key: str | Callable[[SkillRef], str] = "*.evaluate",
        required_fields: list[str] | None = None,
        llm_call: LlmCall | None = None,
    ) -> None:
        self.agent_id = agent_id
        self._render = render_skill
        self._route_key = route_key if callable(route_key) else (lambda _s: route_key)
        self._required = required_fields or []
        self._llm = llm_call

    async def run(self, skill: SkillRef, ctx: RunContext) -> AgentResult:
        import infra.llm_gateway as gw
        from infra.llm_json import parse_json_object

        llm = self._llm or gw.chat_completion
        system = self._render(skill)
        res = await llm(
            tenant_id=ctx.tenant_id,
            route_key=self._route_key(skill),
            system=system,
            user_content=ctx.task.goal,
            response_json=True,
            agent_id=self.agent_id,
            run_id=None,
            trace_id=ctx.task.trace_id,
        )

        content = getattr(res, "content", "") or ""
        data = parse_json_object(content) if content else None
        citations = list((data or {}).get("citations") or [])
        degraded = bool(getattr(res, "degraded", False))
        confidence = compute_confidence(
            required_fields=self._required, data=data, citations=citations, degraded=degraded)

        has_fields = bool(data) and confidence > 0.0
        has_citations = bool(citations) or not ctx.task.acceptance.require_citations
        ok = has_fields and has_citations
        needs_reason: str | None = None
        if not ok:
            if data is None:
                needs_reason = "结构化输出解析失败"
            elif not citations and ctx.task.acceptance.require_citations:
                needs_reason = "缺少引用（引用非空为验收硬条件）"
            else:
                needs_reason = "必填字段/置信度不足，需人工复核"

        return AgentResult(
            agent_id=self.agent_id,
            ok=ok,
            content=content,
            data=data,
            citations=citations,
            confidence=confidence,
            needs_human_reason=needs_reason,
            degraded=degraded,
            tool_calls=getattr(res, "tool_calls", None),
            model=getattr(res, "model", None),
            tokens_in=int(getattr(res, "tokens_in", 0) or 0),
            tokens_out=int(getattr(res, "tokens_out", 0) or 0),
            trace_id=getattr(res, "trace_id", None) or ctx.task.trace_id,
        )


__all__ = ["SingleStepRunner"]
