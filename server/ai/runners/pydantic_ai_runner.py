"""PydanticAI runner（W2.1）：以 pydantic-ai 的 `Agent` 为执行器，模型经 `GatewayModel` 走网关。

- 单步：一次 `Agent.run(goal)` → 文本输出 → 解析为结构化结果 + 代码验收（引用/必填/置信度）。
- 框架无关接缝：本文件是 `AgentRunner` 的一种实现；不改变内核与治理。
- 可注入任意 `pydantic_ai.models.Model`（测试用 GatewayModel + 打桩网关，无需真实模型）。
"""

from __future__ import annotations

from ai.runtime import AgentResult, RunContext, SkillRef, compute_confidence


class PydanticAIRunner:
    def __init__(self, agent_id: str, *, system_prompt: str, model, required_fields: list[str] | None = None) -> None:
        from pydantic_ai import Agent

        self.agent_id = agent_id
        self._agent = Agent(model, system_prompt=system_prompt, output_type=str)
        self._required = required_fields or []

    async def run(self, skill: SkillRef, ctx: RunContext) -> AgentResult:
        from infra.llm_json import parse_json_object

        result = await self._agent.run(ctx.task.goal)
        content = getattr(result, "output", "") or ""
        data = parse_json_object(content) if content else None
        citations = list((data or {}).get("citations") or [])
        confidence = compute_confidence(required_fields=self._required, data=data,
                                        citations=citations, degraded=False)
        ok = bool(data) and confidence > 0.0 and (
            bool(citations) or not ctx.task.acceptance.require_citations)
        needs: str | None = None
        if not ok:
            if data is None:
                needs = "结构化输出解析失败"
            elif not citations and ctx.task.acceptance.require_citations:
                needs = "缺少引用（引用非空为验收硬条件）"
            else:
                needs = "必填字段/置信度不足，需人工复核"
        return AgentResult(
            agent_id=self.agent_id, ok=ok, content=content, data=data, citations=citations,
            confidence=confidence, needs_human_reason=needs, trace_id=ctx.task.trace_id,
        )


__all__ = ["PydanticAIRunner"]
