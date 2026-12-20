"""ToolCallContext → 判定内核输入适配（tool-and-proposal.md §4）。

纯组装层：把上下文里的档案/技能/收窄/两闸字段解析成 `ToolPolicyRequest`，再交给
`ai.policy.kernel.evaluate_request`。独立成模块是为了让 `registry.py` 保持行数棘轮内。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from ai.policy.kernel import Decision, Effect, ToolPolicyRequest, evaluate_request
from ai.policy.rbac import has as rbac_has

if TYPE_CHECKING:  # pragma: no cover
    from ai.tools.registry import ToolCallContext
    from ai.tools.spec import ToolSpec


def _stricter_effect(a: Effect | str | None, b: Effect | str | None) -> Effect | str | None:
    """两个上限取更严（None = 未启用）。"""
    if a is None:
        return b
    if b is None:
        return a
    ea, eb = (a if isinstance(a, Effect) else Effect(a), b if isinstance(b, Effect) else Effect(b))
    if ea is Effect.FORBIDDEN or eb is Effect.FORBIDDEN:
        return Effect.FORBIDDEN
    from ai.contracts import EFFECT_ORDER

    return ea if EFFECT_ORDER[ea.value] <= EFFECT_ORDER[eb.value] else eb


def _resolve_profile(ctx: "ToolCallContext"):
    """档案源：显式覆盖优先（测试/确认路径），否则按 ctx.agent_id 查 agents.yaml。"""
    if ctx.profile_present is not None:
        return (ctx.profile_present, ctx.profile_status or "active",
                ctx.profile_tools, ctx.profile_max_effect)
    agent_id = str(ctx.agent_id or "").strip()
    if not agent_id:
        return False, "missing", None, None  # 档案必填（NO_PROFILE）
    from ai.agents_registry import AgentRegistryError, load_agents

    try:
        agents = load_agents()
    except AgentRegistryError:
        return True, "load_failed", None, None
    for a in agents:
        if a["id"] == agent_id:
            return True, str(a.get("status") or "inactive"), frozenset(a.get("tools") or []), a.get("max_effect")
    return True, "unknown", frozenset(), None


def _resolve_skill(ctx: "ToolCallContext"):
    """技能源：未声明即「无技能」（NO_SKILL，除元工具）；声明了工具为空即 EMPTY_SKILL_TOOLS。"""
    tools = ctx.skill_tools if ctx.skill_tools is not None else ctx.skill_tools_allow
    present = bool(ctx.skill_present) or bool(ctx.skill_status) or tools is not None \
        or ctx.skill_max_effect is not None
    status = ctx.skill_status or "active"
    frozenset_tools = frozenset(tools) if tools is not None else None
    return present, status, frozenset_tools, ctx.skill_max_effect


def decide_from_context(ctx: "ToolCallContext", spec: "ToolSpec", *,
                        overlay_max: Effect | str | None = None,
                        call_data_class: int | None = None,
                        data_class_max: int | None = None,
                        taint: int | None = None,
                        requested_effect: Effect | None = None) -> Decision:
    profile_present, profile_status, profile_tools, profile_max = _resolve_profile(ctx)
    skill_present, skill_status, skill_tools, skill_max = _resolve_skill(ctx)
    overlay_cap = _stricter_effect(ctx.overlay_max, overlay_max)
    overlay_cap = _stricter_effect(overlay_cap, spec.max_effect_cap)
    denied = set(ctx.overlay_deny_tools or ()) | set(getattr(ctx, "overlay_denied_tools", None) or ())
    req = ToolPolicyRequest(
        tool_name=spec.id,
        tool_effect=spec.effect,
        requested_effect=requested_effect,
        rbac_ok=rbac_has(ctx.permissions, spec.required_permission),
        profile_present=profile_present,
        profile_status=profile_status,
        profile_tools=profile_tools,
        profile_max_effect=profile_max,
        skill_present=skill_present,
        skill_status=skill_status,
        skill_tools=skill_tools,
        skill_max_effect=skill_max,
        overlay_disabled=bool(getattr(ctx, "overlay_disabled", False)),
        overlay_max_effect=overlay_cap,
        overlay_denied_tools=frozenset(denied) if denied else None,
        origin=str(getattr(ctx, "origin", "user") or "user"),
        assistant_off=bool(getattr(ctx, "assistant_off", False)),
        write_off=bool(getattr(ctx, "write_off", False)),
        tool_data_class=spec.data_class,
        call_data_class=call_data_class if call_data_class is not None else ctx.data_class,
        endpoint_max_class=(
            data_class_max if data_class_max is not None
            else (ctx.endpoint_max_class if ctx.endpoint_max_class is not None else ctx.data_class_max)),
        taint=int(ctx.taint if taint is None else taint),
    )
    return evaluate_request(req)


__all__ = ["decide_from_context"]
