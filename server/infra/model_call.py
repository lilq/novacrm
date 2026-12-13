"""调用点适配层（阶段 3.3）：`call_model` 与 `chat_completion` 同签名，可一行切换。

放在 `infra/` 而不是 `ai/runners/`：架构机检禁止 `modules/ -> ai/`，而业务调用点都在 modules/，
适配层必须落在两者都能 import 的位置（`infra/` 允许 import `ai/`，见 `llm_gateway.py` 先例）。

为什么需要它：33 处业务调用点各自拼 prompt、读 `.content/.tokens_in/.endpoint_id/.degraded`。
若要求每处都重写成 `run_skill(...)` + `GatewayCallContext`，迁移面大、回滚难。这里提供
**鸭子类型兼容**的入口：返回 `AgentResult`，字段与 `LlmResult` 重叠的部分保持一致
（`content / model / endpoint_id / tokens_in / tokens_out / latency_ms / first_token_ms /
cost / degraded / evidence_tier / trace_id`），因此调用点只需把函数名换掉。

    - result = await chat_completion(tenant_id=..., route_key=..., ...)
    + result = await call_model(tenant_id=..., route_key=..., ...)

开关来源：`configure_flag_reader()` 由 api/worker 启动时注入 `is_flag_on`（分层红线：
`ai/` 不能 import `modules/*`，所以只能注入）；未注入时退回 `NOVA_RUNNER_BACKEND`。

**不接管 routes/tools/messages 三类调用**：流式与原生工具调用仍走 `chat_completion`
（`GatewayModel` 尚未实现 `request_stream`，见 ADR-054 B 节的流式单列决策）。
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from ai.runtime import AcceptanceSpec, AgentId, RunContext, SkillRef, TaskCard
from ai.runners.call_context import GatewayCallContext
from ai.runners.dispatch import Backend, FlagReader, backend_for, run_skill

_flag_reader: FlagReader | None = None

# `chat_completion` 的治理参数白名单（其余参数属 routes/tools/流式，走 legacy）
_CTX_FIELDS = {
    "tenant_id", "route_key", "agent_id", "skill_version", "run_id", "trace_id",
    "call_data_class", "state_truncated", "require_serving", "pool_wait_s",
    "response_json", "temperature", "max_tokens", "kind",
}


def configure_flag_reader(reader: FlagReader | None) -> None:
    """启动时注入开关读取器（通常是 `modules.identity.service.is_flag_on`）。"""
    global _flag_reader
    _flag_reader = reader


def _pick_agent(agent_id: str) -> AgentId:
    try:
        return AgentId(agent_id)
    except ValueError:
        return AgentId.A3


async def call_model(
    *,
    tenant_id: int,
    route_key: str | None = None,
    agent_id: str = "a3_project",
    system: str = "",
    user_content: str = "",
    messages: list[dict] | None = None,
    tools: list[dict] | None = None,
    tool_choice: str | dict | None = None,
    shadow_sink: Callable[[Any, Any], Awaitable[None]] | None = None,
    backend: Backend | None = None,
    **kwargs,
) -> Any:
    """统一调用入口；返回对象与 `LlmResult` 字段兼容（额外多出 `ok/citations/confidence`）。"""
    from infra import llm_gateway

    endpoint_id = kwargs.pop("endpoint_id", None)
    if endpoint_id:  # 运维探测/评测显式端点：仍经网关治理（密钥/密级/熔断/记账）
        return await llm_gateway.chat_completion(
            tenant_id=tenant_id, endpoint_id=endpoint_id, agent_id=agent_id,
            system=system, user_content=user_content, **kwargs)

    # routes/tools 类调用（流式、原生工具）不迁 runner：能力未接，迁了就是自欺
    if messages is not None or tools is not None or tool_choice is not None:
        return await llm_gateway.chat_completion(
            tenant_id=tenant_id, route_key=route_key, agent_id=agent_id,
            messages=messages, tools=tools, tool_choice=tool_choice, **kwargs,
        )

    call = GatewayCallContext(
        tenant_id=tenant_id,
        route_key=route_key or "",
        agent_id=agent_id,
        **{k: v for k, v in kwargs.items() if k in _CTX_FIELDS},
    )
    resolved = backend or await backend_for(tenant_id, flag_reader=_flag_reader)
    task = TaskCard(
        tenant_id=tenant_id,
        assignee=_pick_agent(agent_id),
        goal=user_content,
        skill=SkillRef(skill_id=route_key or agent_id, version=call.skill_version),
        acceptance=AcceptanceSpec(require_citations=call.response_json),
        trace_id=call.trace_id or "",
    )
    run_ctx = RunContext(tenant_id=tenant_id, task=task, run_id=call.run_id)
    if resolved == "shadow" and shadow_sink is None:
        # shadow 档默认落对比表（否则双跑只花钱不留证据）
        from ai.runners.shadow_sink import make_shadow_sink

        shadow_sink = make_shadow_sink(
            skill_id=route_key or agent_id, skill_version=call.skill_version,
            tenant_id=tenant_id, run_id=call.run_id,
        )
    return await run_skill(
        call=call, system=system, user_content=user_content,
        skill_id=route_key or agent_id, run_ctx=run_ctx, backend=resolved,
        shadow_sink=shadow_sink,
    )


__all__ = ["call_model", "configure_flag_reader"]
