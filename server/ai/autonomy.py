"""自治升级策略（W2.4）：纯函数、**只产建议**，供平台审批落地。

与既有机制的关系（避免重复造轮子）：
- 复用已存在的 `observe_window_satisfied()`、`undo_action()`、`rollback_on_g4()`；
- 晋级**不走 overlay**（overlay 对 max_effect/autonomy 只能降，升档抛 SKILL.OVERLAY_WIDEN）；
  本模块只给出 `PromotionDecision` 建议，由“平台/Git 配置 + 人工审批”真正改声明；
- 回滚建议对应已存在的 G4/overlay 降级路径。

档位：`observe`（零副作用影子）→ `L0`（全确认）→ `L1`（白名单自动 + 可撤销）。
窗口口径（AI_DESIGN / SKILLS）：**≥ 7 天或 ≥ 200 次触发**（满足其一）。
L0→L1 额外要求：采纳率达标、撤销率 ≤ 上限（与 G4 撤销率门禁 ≤15% 同口径）。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel


class AutonomyLevel(StrEnum):
    OBSERVE = "observe"
    L0 = "L0"
    L1 = "L1"


class PromotionDecision(StrEnum):
    HOLD = "hold"
    PROMOTE_L0 = "promote_L0"
    PROMOTE_L1 = "promote_L1"
    ROLLBACK_L0 = "rollback_L0"


class RollingMetrics(BaseModel):
    """7 日滚动指标（来自 agent_runs / ai_plan / ai_observed_action）。"""

    triggers: int = 0
    days: float = 0.0
    acceptance_rate: float = 0.0   # accepted / (accepted + dismissed + expired)
    undo_rate: float = 0.0         # undone / auto_applied


@dataclass(frozen=True)
class Thresholds:
    observe_min_days: float = 7.0
    observe_min_triggers: int = 200
    l1_min_acceptance: float = 0.70
    l1_max_undo: float = 0.15


def window_satisfied(m: RollingMetrics, t: Thresholds) -> bool:
    """窗口达成：≥ min_days 天 **或** ≥ min_triggers 次（满足其一）。"""
    return m.days >= t.observe_min_days or m.triggers >= t.observe_min_triggers


def decide(level: AutonomyLevel, m: RollingMetrics, t: Thresholds | None = None,
           *, window_ok: bool | None = None) -> tuple[PromotionDecision, str]:
    """返回（建议, 原因）。只读纯函数，不产生副作用。"""
    t = t or Thresholds()
    ok = window_satisfied(m, t) if window_ok is None else window_ok

    if level is AutonomyLevel.L1:
        if m.undo_rate > t.l1_max_undo:
            return (PromotionDecision.ROLLBACK_L0,
                    f"撤销率 {m.undo_rate:.2f} > {t.l1_max_undo:.2f}，建议回滚到 L0")
        return PromotionDecision.HOLD, "L1 运行中，撤销率未超阈"

    if level is AutonomyLevel.OBSERVE:
        if ok:
            return PromotionDecision.PROMOTE_L0, "影子窗口达成，可审批开写（L0 全确认）"
        return PromotionDecision.HOLD, "影子窗口未达成（<7 天且 <200 次触发）"

    # L0 → L1
    if not ok:
        return PromotionDecision.HOLD, "窗口未达成，暂不进入自动写"
    if m.acceptance_rate < t.l1_min_acceptance:
        return PromotionDecision.HOLD, f"采纳率 {m.acceptance_rate:.2f} < {t.l1_min_acceptance:.2f}"
    if m.undo_rate > t.l1_max_undo:
        return PromotionDecision.HOLD, f"撤销率 {m.undo_rate:.2f} > {t.l1_max_undo:.2f}"
    return PromotionDecision.PROMOTE_L1, "窗口/采纳率/撤销率均达标，可审批进入 L1"


def rates_from_counts(*, triggers: int, days: float, accepted: int, dismissed: int,
                      expired: int, auto_applied: int, undone: int) -> RollingMetrics:
    """由计数计算滚动指标（分母为 0 时比率记 0，避免除零）。"""
    decided = accepted + dismissed + expired
    acceptance = accepted / decided if decided > 0 else 0.0
    undo = undone / auto_applied if auto_applied > 0 else 0.0
    return RollingMetrics(triggers=int(triggers), days=float(days),
                          acceptance_rate=round(acceptance, 4), undo_rate=round(undo, 4))


__all__ = [
    "AutonomyLevel", "PromotionDecision", "RollingMetrics", "Thresholds",
    "window_satisfied", "decide", "rates_from_counts",
]
