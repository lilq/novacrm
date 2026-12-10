"""PydanticAI runner（W2.1 / 阶段 3.1 修订）：以 pydantic-ai 的 `Agent` 为执行器，模型经 `GatewayModel` 走网关。

修订要点（评审实测的三处偏差，均已修）：
1. **system prompt 不再固定**：原先把 system 固化在 `__init__`，而 33 处调用点的 system 都是按
   业务数据动态生成的——现改为每次 `run()` 渲染（`system_prompt` 支持 str 或 `(skill, ctx) -> str`）；
2. **降级标志不再写死 False**：从 `GatewayModel.last_result.degraded` 回填，否则置信度不打折、
   G4 的「污点降级率」也抓不到；
3. **观测字段回填**：`model/endpoint_id/tokens_in/tokens_out/latency_ms/first_token_ms/
   evidence_tier/cost` 全部从网关结果取——页面与质量看板读的就是这些字段。

框架无关接缝不变：本文件只是 `AgentRunner` 的一种实现，治理仍全在网关。
"""

from __future__ import annotations

from typing import Callable

from ai.runtime import AgentResult, RunContext, SkillRef, compute_confidence

SystemPrompt = str | Callable[[SkillRef, RunContext], str]


class PydanticAIRunner:
    def __init__(self, agent_id: str, *, system_prompt: SystemPrompt, model,
                 required_fields: list[str] | None = None) -> None:
        self.agent_id = agent_id
        self._system = system_prompt
        self._model = model
        self._required = required_fields or []

    def _render_system(self, skill: SkillRef, ctx: RunContext) -> str:
        return self._system(skill, ctx) if callable(self._system) else self._system

    async def run(self, skill: SkillRef, ctx: RunContext) -> AgentResult:
        from pydantic_ai import Agent

        from infra.llm_json import parse_json_object

        agent = Agent(self._model, system_prompt=self._render_system(skill, ctx), output_type=str)
        result = await agent.run(ctx.task.goal)
        content = getattr(result, "output", "") or ""
        data = parse_json_object(content) if content else None
        citations = list((data or {}).get("citations") or [])

        raw = getattr(self._model, "last_result", None)
        degraded = bool(getattr(raw, "degraded", False))
        confidence = compute_confidence(required_fields=self._required, data=data,
                                        citations=citations, degraded=degraded)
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
            degraded=degraded,
            model=getattr(raw, "model", None),
            endpoint_id=getattr(raw, "endpoint_id", None),
            tokens_in=int(getattr(raw, "tokens_in", 0) or 0),
            tokens_out=int(getattr(raw, "tokens_out", 0) or 0),
            latency_ms=getattr(raw, "latency_ms", None),
            first_token_ms=getattr(raw, "first_token_ms", None),
            evidence_tier=getattr(raw, "evidence_tier", None),
            cost=getattr(raw, "cost", None),
        )


__all__ = ["PydanticAIRunner"]
