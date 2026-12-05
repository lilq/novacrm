"""Policy Kernel 最小集（GATE-0：G0-3 判定链取最小；完整四源交集与两闸 I1 起 GATE-1 补齐）。

设计口径（BUILD_ARCHITECTURE §5.1 / §2 原则 4）：
- Effect 由多源取最小、再经标签闸门只向下压
- global_forbidden 任一 op 声明 AUTO_WRITE/CONFIRM_WRITE → 必须 FORBIDDEN 且配置不可覆盖
- 判定失败一律 deny（fail-closed）
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..contracts import EFFECTS, EFFECT_ORDER, load_global_forbidden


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

    @property
    def allowed(self) -> bool:
        return self.effect is not Effect.FORBIDDEN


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
    if not isinstance(cap, Effect):
        cap = Effect(cap)
    if cap is Effect.FORBIDDEN or EFFECT_ORDER[requested.value] > EFFECT_ORDER[cap.value]:
        return Decision(Effect.FORBIDDEN, f"{source}_CAP")
    return Decision(requested)


def declare_effect(op: str, requested: Effect, *, rbac_ok: bool = True,
                   agent_max: Effect | str | None = None,
                   skill_max: Effect | str | None = None,
                   overlay_max: Effect | str | None = None,
                   call_data_class: int | None = None,
                   data_class_max: int | None = None,
                   taint: int = 0) -> Decision:
    """权威四源交集 + 两闸（B-W01，GATE-1 完整版；PRD 原则 2 / TOOLS §4.2〔D17〕判定链 13 步）。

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
    # 密级闸：调用携带数据的密级超过载体/端点上限 → 禁
    if call_data_class is not None and data_class_max is not None and call_data_class > data_class_max:
        return Decision(Effect.FORBIDDEN, f"DATA_CLASS:data_class={call_data_class}>max={data_class_max}")
    reason = next((d.reason for d in decisions if d.reason and d.effect is Effect.FORBIDDEN), None)
    if reason is None and overlay.effect is Effect.FORBIDDEN:
        reason = overlay.reason
    if reason is None and taint_note:
        reason = taint_note
    return Decision(result, reason)


def validate_effect_enum(value: str) -> Effect:
    if value not in EFFECTS:
        raise ValueError(f"非法 Effect: {value}（权威枚举 {EFFECTS}，禁止私扩）")
    return Effect(value)
