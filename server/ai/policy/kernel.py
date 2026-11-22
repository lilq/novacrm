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
    """取最小权限（能力交集）：任一源 FORBIDDEN → FORBIDDEN；否则取能力最弱档（order 较小）。

    为什么 FORBIDDEN 要单列：EFFECT_ORDER 把它编为最大值（终态优先级），但它不是一种
    「权限级别」而是「禁止」——按能力集排序它是空集（最严），必须压过一切组合。
    反例（修复前）：_min_effect(CONFIRM_WRITE, cap=READ) 返回 CONFIRM_WRITE——
    skill/overlay 上限只降不升的口径（〔S32〕/〔D39〕）完全压不住写档，属权限升级缺口。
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


def declare_effect(op: str, requested: Effect) -> Decision:
    """工具/动作 Effect 声明入口（I0 单源；I1 GATE-1 起四源交集进本函数）。

    顺序（v1 6 步判定链的步骤 2 最小语义）：
      1. global_forbidden 硬闸（不可覆盖）
      2. 后续来源取最小
    """
    decisions = [check_global_forbidden(op, requested)]
    result = requested
    for d in decisions:
        result = _min_effect(result, d.effect)
    reason = next((d.reason for d in decisions if d.reason and d.effect is Effect.FORBIDDEN), None)
    return Decision(result, reason)


def validate_effect_enum(value: str) -> Effect:
    if value not in EFFECTS:
        raise ValueError(f"非法 Effect: {value}（权威枚举 {EFFECTS}，禁止私扩）")
    return Effect(value)
