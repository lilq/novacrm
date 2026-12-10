"""Runner 分派（阶段 3.3）：off / shadow / on 三态 + 唯一入口 `run_skill`。

设计取舍（评审后定稿）：

- **三态而非布尔**：`is_flag_on` 是「平台级或租户级任一开即 on」，平台默认开后租户无法回退；
  所以 runner 用 `value` 列表达 `off / shadow / on`，并由本模块的解析函数决定（不改全局语义）。
- **shadow 是前置阶段**：旧路径结果生效、新路径结果只落对比表（`ai_runner_shadow_pair`），
  用户无感；否则「灰度」等于在生产上直接换内核。
- **记账一分为二**：shadow 调用也走网关，但 `kind='shadow'` → `cost_pool='platform'`、
  不累加租户实时配额（`infra/quota.accrue` 只对 `kind='business'` 生效）。
- **分层红线**：`ai/` 不能 import `modules/*`，所以开关读取由调用方注入 `flag_reader`
  （api/worker 传 `modules.identity.service.is_flag_on`），未知则回落到环境变量。

## 用法

    backend = await backend_for(tenant_id, flag_reader=is_flag_on)
    result = await run_skill(call=ctx, system=SYS, user_content=text,
                            skill_id="bid.draft", run_ctx=run_ctx, backend=backend)
"""

from __future__ import annotations

from typing import Awaitable, Callable, Literal

from ai.runtime import AgentResult, RunContext, SkillRef

Backend = Literal["off", "shadow", "on"]
FlagReader = Callable[[int | None, str], Awaitable[bool | str | None]]
ShadowSink = Callable[[AgentResult, AgentResult], Awaitable[None]]

RUNNER_FLAG = "ff_runner_pydantic"

_TRUE = {"1", "true", "on", "yes"}
_VALID = {"off", "shadow", "on"}


def resolve_backend(flag_value: object, env_default: str | None = "off") -> Backend:
    """flag 值 → 三态。flag 缺省（None）时才看环境变量，避免「环境覆盖了租户回退」。

    接受 `on/off/shadow` 字符串、`True/False`（布尔开关沿用旧语义 = on/off）、`1/0`。
    """
    if flag_value is not None:
        if isinstance(flag_value, bool):
            return "on" if flag_value else "off"
        text = str(flag_value).strip().lower()
        if text in _VALID:
            return text  # type: ignore[return-value]
        if text in _TRUE:
            return "on"
        if text in {"0", "false", "no", ""}:
            return "off"
    env = (env_default or "off").strip().lower()
    return env if env in _VALID else "off"  # type: ignore[return-value]


async def backend_for(tenant_id: int | None, *, flag_reader: FlagReader | None = None) -> Backend:
    """读 `ff_runner_pydantic`（租户优先、平台次之由 flag_reader 保证），无读取器则看环境变量。"""
    import os

    env_default = os.getenv("NOVA_RUNNER_BACKEND", "off")
    if flag_reader is None:
        return resolve_backend(None, env_default)
    try:
        value = await flag_reader(tenant_id, RUNNER_FLAG)
    except Exception:  # noqa: BLE001 —— 开关读不到不能把业务打挂：回落环境默认（fail-open 到旧路径）
        return resolve_backend(None, env_default)
    return resolve_backend(value, env_default)


def legacy_result_to_agent_result(res: object, *, agent_id: str, trace_id: str | None,
                                  require_citations: bool = False) -> AgentResult:
    """把网关 `LlmResult` 转成统一 `AgentResult`（legacy 路径的观测字段对齐）。

    `ok` 口径必须与 `PydanticAIRunner` 一致：**只有任务显式要求引用时**才把「无 citations」
    判为失败。此前这里写死 `bool(data) and bool(citations)`，抽取/生成类（不要求引用）在
    legacy 侧永远 ok=False，shadow 对比会整批落成 `both_failed`（阶段 3.3 实测发现）。
    """
    from infra.llm_json import parse_json_object

    content = getattr(res, "content", "") or ""
    data = parse_json_object(content) if content else None
    citations = list((data or {}).get("citations") or [])
    return AgentResult(
        agent_id=agent_id,
        ok=bool(data) and (bool(citations) or not require_citations),
        content=content,
        data=data,
        citations=citations,
        confidence=getattr(res, "confidence", 0.0) or 0.0,
        degraded=bool(getattr(res, "degraded", False)),
        model=getattr(res, "model", None),
        endpoint_id=getattr(res, "endpoint_id", None),
        tokens_in=int(getattr(res, "tokens_in", 0) or 0),
        tokens_out=int(getattr(res, "tokens_out", 0) or 0),
        latency_ms=getattr(res, "latency_ms", None),
        first_token_ms=getattr(res, "first_token_ms", None),
        evidence_tier=getattr(res, "evidence_tier", None),
        cost=getattr(res, "cost", None),
        trace_id=trace_id,
    )


async def run_skill(
    *,
    call,
    system: str,
    user_content: str,
    skill_id: str,
    run_ctx: RunContext,
    required_fields: list[str] | None = None,
    backend: Backend = "off",
    shadow_sink: ShadowSink | None = None,
) -> AgentResult:
    """唯一入口：同一组治理参数，按 backend 走 legacy 或 pydantic-ai，shadow 则双跑。"""
    from infra import llm_gateway

    legacy_kwargs = call.chat_kwargs()
    legacy_kwargs.update({"system": system, "user_content": user_content})

    if backend == "off":
        res = await llm_gateway.chat_completion(**legacy_kwargs)
        return legacy_result_to_agent_result(
            res, agent_id=call.agent_id, trace_id=call.trace_id,
            require_citations=run_ctx.task.acceptance.require_citations)

    # 新路径：模型每 run 单独构造（禁止跨 run 复用，否则 run_id/trace_id 串号）
    from ai.runners.call_context import GatewayCallContext
    from ai.runners.pydantic_ai_model import GatewayModel
    from ai.runners.pydantic_ai_runner import PydanticAIRunner

    skill = SkillRef(skill_id=skill_id, version=call.skill_version)

    async def _pydantic_run(ctx_call: GatewayCallContext) -> AgentResult:
        model = GatewayModel(ctx_call)
        runner = PydanticAIRunner(call.agent_id, system_prompt=system, model=model,
                                  required_fields=required_fields)
        # 技能正文即 goal：pydantic-ai 的 Agent 一次 run 只吃一个 user prompt。
        # 不能原地改 `run_ctx.task.goal`——那是调用方的对象，shadow 双跑时会互相覆盖。
        local_ctx = run_ctx.model_copy(update={
            "task": run_ctx.task.model_copy(update={"goal": user_content}),
            "run_id": ctx_call.run_id,
        })
        return await runner.run(skill, local_ctx)

    if backend == "on":
        return await _pydantic_run(call)

    # shadow：legacy 生效，新路径只观测；失败不影响主流程
    legacy = await llm_gateway.chat_completion(**legacy_kwargs)
    primary = legacy_result_to_agent_result(
        legacy, agent_id=call.agent_id, trace_id=call.trace_id,
        require_citations=run_ctx.task.acceptance.require_citations)
    try:
        shadow_call = call.with_template()
        shadow_call.kind = "shadow"
        shadow_call.shadow_of_run_id = call.run_id
        shadow = await _pydantic_run(shadow_call)
        if shadow_sink is not None:
            await shadow_sink(primary, shadow)
    except Exception:  # noqa: BLE001 —— 影子失败只留痕，绝不冒泡到业务
        from infra.log import get_logger

        await get_logger("runner_shadow").awarning(
            "runner shadow failed", agent_id=call.agent_id, trace_id=call.trace_id)
    return primary


__all__ = ["Backend", "resolve_backend", "backend_for", "run_skill",
           "legacy_result_to_agent_result", "RUNNER_FLAG"]
