"""Policy Kernel 最小集（GATE-0：G0-3 判定链取最小；完整四源交集与两闸 I1 起 GATE-1 补齐）。

设计口径（tool-and-proposal.md §4；BUILD_ARCHITECTURE §5.1 / §2 原则 4）：
- Effect 由多源取最小、再经标签闸门只向下压；请求效力有下限（模型请求不得低于工具声明档）
- global_forbidden 任一 op 声明 AUTO_WRITE/CONFIRM_WRITE → 必须 FORBIDDEN 且配置不可覆盖
- 四源全部求值（global_forbidden / rbac / 助手上限 / 技能上限），缺省不放行
- 来源约束：主动触发（proactive/trigger/event）的运行请求写档 → PROACTIVE_WRITE
- 判定失败一律 deny（fail-closed）
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from ..contracts import EFFECTS, EFFECT_ORDER, load_global_forbidden

# 元工具不受技能白名单约束（skill.load/skill.read_ref/ask_user + novacrm 的检索/制品/提问/工具发现）
META_TOOLS = frozenset({"skill.load", "skill.read_ref", "ask_user", "tool.search", "artifact.get"})
# 主动运行来源：只读，不得请求写档（设计 §4.2 步骤 4 / §4.6 PROACTIVE_WRITE）
PROACTIVE_ORIGINS = frozenset({"proactive", "trigger", "event", "scheduled", "system", "2", "3"})


class Effect(str, Enum):
    READ = "READ"
    AUTO_WRITE = "AUTO_WRITE"
    CONFIRM_WRITE = "CONFIRM_WRITE"
    FORBIDDEN = "FORBIDDEN"


class DenyReason(str, Enum):
    GLOBAL_FORBIDDEN = "GLOBAL_FORBIDDEN"
    KILL_SWITCH = "KILL.RUNNING"
    NO_PRINCIPAL = "AUTHZ.NO_PRINCIPAL"
    OBJ_DENIED = "AUTHZ.OBJ_DENIED"


@dataclass
class Decision:
    effect: Effect
    reason: str | None = None
    decisions: list[dict] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return self.effect is not Effect.FORBIDDEN


def _as_effect(value: Effect | str) -> Effect:
    return value if isinstance(value, Effect) else Effect(str(value))


def max_effect(a: Effect | str, b: Effect | str) -> Effect:
    """效力下限：取风险更高的声明档（FORBIDDEN 单列压过一切）。"""
    ea, eb = _as_effect(a), _as_effect(b)
    if ea is Effect.FORBIDDEN or eb is Effect.FORBIDDEN:
        return Effect.FORBIDDEN
    return ea if EFFECT_ORDER[ea.value] >= EFFECT_ORDER[eb.value] else eb


def _min_effect(a: Effect, b: Effect) -> Effect:
    """取更保守档（能力交集）：任一源 FORBIDDEN → FORBIDDEN；否则取更严档（order 较小）。

    EFFECT_ORDER 是上限/宽松序：FORBIDDEN < READ < CONFIRM_WRITE < AUTO_WRITE。
    FORBIDDEN 单列：它不是「权限级别」而是「禁止」——必须压过一切组合。
    反例（修复前）：旧序把 AUTO_WRITE 排在 CONFIRM_WRITE 前，cap=CONFIRM_WRITE 会放行
    AUTO_WRITE（自动写越权）；新序下 CW 比 AW 严，cap=CW 对 AUTO_WRITE 请求即拒。
    """
    if a is Effect.FORBIDDEN or b is Effect.FORBIDDEN:
        return Effect.FORBIDDEN
    return a if EFFECT_ORDER[a.value] <= EFFECT_ORDER[b.value] else b


def check_global_forbidden(op: str, requested: Effect) -> Decision:
    """G0-3：global_forbidden 判定。红线口径——声明档一律压到 FORBIDDEN，不可配置覆盖。"""
    gf = load_global_forbidden()
    if op in gf.ops and requested.value in gf.forbid_effects:
        return Decision(Effect.FORBIDDEN, f"{DenyReason.GLOBAL_FORBIDDEN.value}:{op}")
    return Decision(requested)


def _cap_source(requested: Effect, cap: Effect | str | None, source: str) -> Decision:
    """上限源（skill / overlay / agent）：None = 未启用该源（原样放行，不参与压档）；
    否则按「只降不升」语义判定：请求档比 cap 更宽松（order 更大）→ FORBIDDEN。

    cap 语义 = 允许的最高风险档：超 cap 即拒（不是把 AUTO_WRITE 降成 CONFIRM_WRITE 放行——
    自动写降级必须由**调用层**回落到 Plan 人确认，不能在判定层静默当成 CW 执行）。
    放行时 Decision.effect = requested（对聚合取最小是恒等元，不改变其它源的结论）。"""
    if cap is None:
        return Decision(requested)
    cap = _as_effect(cap)
    if cap is Effect.FORBIDDEN or EFFECT_ORDER[requested.value] > EFFECT_ORDER[cap.value]:
        return Decision(Effect.FORBIDDEN, f"{source}_CAP")
    return Decision(requested)


# ── 完整判定（tool-and-proposal.md §4.2：四源全部求值 + 缺省不放行）────────────

@dataclass(frozen=True)
class ToolPolicyRequest:
    """一次判定的完整输入（纯数据；调用方从上下文/注册表解析，内核零 IO）。"""

    tool_name: str
    tool_effect: Effect | str
    requested_effect: Effect | str | None = None
    rbac_ok: bool = True
    profile_present: bool = True
    profile_status: str = "active"
    profile_tools: frozenset[str] | None = None
    profile_max_effect: Effect | str | None = None
    skill_present: bool = True
    skill_status: str = "active"
    skill_tools: frozenset[str] | None = None
    skill_max_effect: Effect | str | None = None
    overlay_disabled: bool = False
    overlay_max_effect: Effect | str | None = None
    overlay_denied_tools: frozenset[str] | None = None
    origin: str = "user"
    assistant_off: bool = False
    write_off: bool = False
    tool_data_class: int | None = None
    call_data_class: int | None = None
    endpoint_max_class: int | None = None
    taint: int = 0


def _agent_source(req: ToolPolicyRequest, eff: Effect) -> tuple[bool, str | None, str]:
    if not req.profile_present:
        if req.profile_status == "load_failed":
            return False, "PROFILE_LOAD_FAILED", "加载失败"
        return False, "NO_PROFILE", "无档案"
    if req.profile_status != "active":
        return False, "PROFILE_INACTIVE", "档案非 active"
    if not req.profile_tools:
        return False, "EMPTY_ALLOWLIST", "档案工具清单为空"
    if req.tool_name not in req.profile_tools:
        return False, "PROFILE_TOOL", "工具不在档案清单"
    if req.profile_max_effect is None:
        return False, "AGENT_CAP", "档案缺 max_effect"
    cap = _as_effect(req.profile_max_effect)
    if cap is Effect.FORBIDDEN or EFFECT_ORDER[eff.value] > EFFECT_ORDER[cap.value]:
        return False, "AGENT_CAP", "超出档案上限"
    return True, None, "通过"


def _skill_source(req: ToolPolicyRequest, eff: Effect) -> tuple[bool, str | None, str]:
    if req.tool_name in META_TOOLS:
        return True, None, "元工具不适用"
    if req.skill_status == "load_failed":
        return False, "SKILL_LOAD_FAILED", "技能加载失败"
    if not req.skill_present:
        return False, "NO_SKILL", "无技能"
    if req.skill_status != "active":
        return False, "SKILL_INACTIVE", "技能非 active"
    if not req.skill_tools:
        return False, "EMPTY_SKILL_TOOLS", "技能工具清单为空"
    if req.tool_name not in req.skill_tools:
        return False, "SKILL_TOOL", "工具不在技能清单"
    if req.skill_max_effect is None:
        return False, "SKILL_CAP", "技能缺 max_effect"
    cap = _as_effect(req.skill_max_effect)
    if cap is Effect.FORBIDDEN or EFFECT_ORDER[eff.value] > EFFECT_ORDER[cap.value]:
        return False, "SKILL_CAP", "超出技能上限"
    return True, None, "通过"


def evaluate_request(req: ToolPolicyRequest) -> Decision:
    """完整判定内核（§4.2 算法 1–9；四源全部求值不短路，decisions 记录每源结果）。"""
    # 2. 请求效力下限：不得低于工具声明档
    eff = max_effect(req.requested_effect or req.tool_effect, req.tool_effect)
    decisions: list[dict] = []
    if eff is Effect.FORBIDDEN:
        return Decision(Effect.FORBIDDEN, "TOOL.FORBIDDEN", decisions)
    # 3. 止血开关（调用方读取失败时按「开」传入）
    if req.assistant_off:
        return Decision(Effect.FORBIDDEN, "KILL_SWITCH_OFF",
                        [{"source": "kill_switch", "ok": False, "reason": "KILL_SWITCH_OFF"}])
    if req.write_off and EFFECT_ORDER[eff.value] > EFFECT_ORDER[Effect.READ.value]:
        return Decision(Effect.FORBIDDEN, "KILL_SWITCH_WRITE_OFF",
                        [{"source": "kill_switch", "ok": False, "reason": "KILL_SWITCH_WRITE_OFF"}])
    # 4. 来源约束：主动运行只能只读
    if str(req.origin).strip().lower() in PROACTIVE_ORIGINS \
            and EFFECT_ORDER[eff.value] > EFFECT_ORDER[Effect.READ.value]:
        return Decision(Effect.FORBIDDEN, "PROACTIVE_WRITE",
                        [{"source": "origin", "ok": False, "reason": "PROACTIVE_WRITE"}])
    # 5. 四源全部求值（顺序：global_forbidden → rbac → agent → skill）
    gf = check_global_forbidden(req.tool_name, eff)
    decisions.append({"source": "global_forbidden", "ok": gf.allowed or gf.effect is not Effect.FORBIDDEN,
                      "reason": gf.reason})
    rbac_ok = bool(req.rbac_ok)
    decisions.append({"source": "rbac", "ok": rbac_ok,
                      "reason": None if rbac_ok else "PERMISSION_DENIED"})
    agent_ok, agent_reason, agent_note = _agent_source(req, eff)
    decisions.append({"source": "agent", "ok": agent_ok, "reason": agent_reason, "note": agent_note})
    skill_ok, skill_reason, skill_note = _skill_source(req, eff)
    decisions.append({"source": "skill", "ok": skill_ok, "reason": skill_reason, "note": skill_note})
    for item in decisions:
        if not item["ok"]:
            return Decision(Effect.FORBIDDEN, item["reason"], decisions)
    # 6. 租户收窄（独立一层）
    if req.overlay_disabled:
        return Decision(Effect.FORBIDDEN, "PROFILE_DISABLED", decisions)
    if req.overlay_max_effect is not None:
        cap = _as_effect(req.overlay_max_effect)
        if cap is Effect.FORBIDDEN or EFFECT_ORDER[eff.value] > EFFECT_ORDER[cap.value]:
            return Decision(Effect.FORBIDDEN, "TENANT_CAP", decisions)
    if req.overlay_denied_tools and req.tool_name in req.overlay_denied_tools:
        return Decision(Effect.FORBIDDEN, "TENANT_TOOL", decisions)
    # 7. 密级闸：工具/调用/端点密级任一缺失 → NO_DATA_CLASS（无缺省放行）
    if req.tool_data_class is None or req.call_data_class is None \
            or req.endpoint_max_class is None:
        return Decision(Effect.FORBIDDEN, "NO_DATA_CLASS", decisions)
    if req.tool_data_class > req.endpoint_max_class or req.call_data_class > req.endpoint_max_class:
        return Decision(Effect.FORBIDDEN, "DATA_CLASS", decisions)
    # 8. 污点闸：不可信内容在场时 AUTO_WRITE 降为提案（CONFIRM_WRITE）
    out_eff = eff
    reason = None
    if out_eff is Effect.AUTO_WRITE and int(req.taint or 0) >= 3:
        out_eff = Effect.CONFIRM_WRITE
        reason = "TAINT_CAP:taint>=3→CONFIRM_WRITE"
    # 9.
    return Decision(out_eff, reason, decisions)


def declare_effect(op: str, requested: Effect, *, rbac_ok: bool = True,
                   agent_max: Effect | str | None = None,
                   skill_max: Effect | str | None = None,
                   overlay_max: Effect | str | None = None,
                   call_data_class: int | None = None,
                   data_class_max: int | None = None,
                   taint: int = 0,
                   tool_effect: Effect | str | None = None,
                   origin: str | None = None,
                   assistant_off: bool = False,
                   write_off: bool = False) -> Decision:
    """权威四源交集 + 两闸（兼容存量调用点的聚合入口；完整缺省拒绝语义在 evaluate_request）。

    四源（decisions 列表恒四元素 = 权威口径「执行人 ∩ Agent 能力 ∩ Skill 白名单 ∩ 全局禁列」；
    任一源独立可关断测试）：
      1. global_forbidden 红线（不可覆盖）
      2. rbac 功能权限（rbac_ok=False → FORBIDDEN；生产调用点由 registry.decide 注入 rbac_has 结果）
      3. agent_max：Agent 能力配置上限（agents.yaml 的 max_effect，status≠active 时由
         registry.decide 注入 FORBIDDEN——AGENT.NOT_ACTIVE；None=未启用）
      4. skill_max：SKILL.md 的 max_effect 上限（生产侧从 skill_loader 注入；None=未启用）
    overlay_max（D25 判定链第 3 步的运行期生效点）：租户 overlay 六键的 max_effect，只降不升——
    属租户收窄而非授权来源（TOOLS §4.2 术语三分），单独聚合、不占四源列表位。
    两闸（P0-7「密级与污点入 kernel」）：
      - 密级闸：call_data_class > data_class_max → FORBIDDEN（如端点 data_class_max=3 时 L4 调用拒）
      - 污点闸：taint ≥ 3 → AUTO_WRITE 压为 CONFIRM_WRITE（污点内容永不自动写，〔AI27〕/〔D24〕口径）
    兼容：不带新参调用 = 旧行为（I0 单源语义，仅红线），存量调用点不受影响。
    """
    requested = _as_effect(requested)
    if tool_effect is not None:
        requested = max_effect(requested, tool_effect)
    if requested is Effect.FORBIDDEN:
        return Decision(Effect.FORBIDDEN, "TOOL.FORBIDDEN")
    if assistant_off:
        return Decision(Effect.FORBIDDEN, "KILL_SWITCH_OFF")
    if write_off and EFFECT_ORDER[requested.value] > EFFECT_ORDER[Effect.READ.value]:
        return Decision(Effect.FORBIDDEN, "KILL_SWITCH_WRITE_OFF")
    if origin is not None and str(origin).strip().lower() in PROACTIVE_ORIGINS \
            and EFFECT_ORDER[requested.value] > EFFECT_ORDER[Effect.READ.value]:
        return Decision(Effect.FORBIDDEN, "PROACTIVE_WRITE")
    decisions = [
        check_global_forbidden(op, requested),
        Decision(Effect.FORBIDDEN, "PERM_DENIED:rbac") if not rbac_ok else Decision(requested),
        _cap_source(requested, agent_max, "AGENT"),
        _cap_source(requested, skill_max, "SKILL"),
    ]
    result = requested
    for d in decisions:
        result = _min_effect(result, d.effect)
    # overlay 收窄（只降不升；与四源同语义但来源不同——错误码 OVERLAY_CAP 单列）
    overlay = _cap_source(requested, overlay_max, "OVERLAY")
    if overlay.effect is Effect.FORBIDDEN:
        result = Effect.FORBIDDEN
    else:
        result = _min_effect(result, overlay.effect)
    # 污点闸：taint≥3 的内容永不自动生效（AUTO_WRITE 压为 CONFIRM_WRITE；FORBIDDEN 保持 FORBIDDEN）
    taint_note = None
    if taint >= 3 and result is Effect.AUTO_WRITE:
        result = Effect.CONFIRM_WRITE
        taint_note = "TAINT_CAP:taint>=3→CONFIRM_WRITE"
    # 密级闸：调用携带数据的密级超过载体/端点上限 → 禁；只传一侧按缺失拒绝（fail-closed）
    if call_data_class is not None or data_class_max is not None:
        if call_data_class is None or data_class_max is None:
            return Decision(Effect.FORBIDDEN, "NO_DATA_CLASS")
        if call_data_class > data_class_max:
            return Decision(Effect.FORBIDDEN, f"DATA_CLASS:data_class={call_data_class}>max={data_class_max}")
    reason = next((d.reason for d in decisions if d.reason and d.effect is Effect.FORBIDDEN), None)
    if reason is None and overlay.effect is Effect.FORBIDDEN:
        reason = overlay.reason
    if reason is None and taint_note:
        reason = taint_note
    detail = [
        {"source": "global_forbidden", "effect": decisions[0].effect.value,
         "reason": decisions[0].reason},
        {"source": "rbac", "effect": decisions[1].effect.value, "reason": decisions[1].reason},
        {"source": "agent", "effect": decisions[2].effect.value, "reason": decisions[2].reason},
        {"source": "skill", "effect": decisions[3].effect.value, "reason": decisions[3].reason},
    ]
    return Decision(result, reason, detail)


def validate_effect_enum(value: str) -> Effect:
    if value not in EFFECTS:
        raise ValueError(f"非法 Effect: {value}（权威枚举 {EFFECTS}，禁止私扩）")
    return Effect(value)
