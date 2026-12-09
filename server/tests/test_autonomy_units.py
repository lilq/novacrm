"""W2.4 自治晋级策略单测（纯函数，无副作用/无外部依赖）。"""
from __future__ import annotations

from ai.autonomy import (
    AutonomyLevel, PromotionDecision, RollingMetrics, Thresholds, decide, window_satisfied,
)

T = Thresholds()


def test_window_ok_by_either_day_or_triggers():
    assert window_satisfied(RollingMetrics(days=7, triggers=0), T) is True
    assert window_satisfied(RollingMetrics(days=0, triggers=200), T) is True
    assert window_satisfied(RollingMetrics(days=3, triggers=50), T) is False


def test_observe_promotes_to_l0_only_when_window_met():
    d, _ = decide(AutonomyLevel.OBSERVE, RollingMetrics(days=8, triggers=230))
    assert d is PromotionDecision.PROMOTE_L0
    d2, reason = decide(AutonomyLevel.OBSERVE, RollingMetrics(days=2, triggers=10))
    assert d2 is PromotionDecision.HOLD and "未达成" in reason


def test_l0_promotes_to_l1_when_metrics_good():
    m = RollingMetrics(days=7, triggers=220, acceptance_rate=0.8, undo_rate=0.05)
    d, reason = decide(AutonomyLevel.L0, m)
    assert d is PromotionDecision.PROMOTE_L1


def test_l0_holds_on_low_acceptance_or_high_undo():
    low_acc = RollingMetrics(days=7, triggers=220, acceptance_rate=0.5, undo_rate=0.05)
    assert decide(AutonomyLevel.L0, low_acc)[0] is PromotionDecision.HOLD
    high_undo = RollingMetrics(days=7, triggers=220, acceptance_rate=0.9, undo_rate=0.30)
    assert decide(AutonomyLevel.L0, high_undo)[0] is PromotionDecision.HOLD


def test_l1_rolls_back_on_undo_over_threshold():
    d, reason = decide(AutonomyLevel.L1, RollingMetrics(undo_rate=0.20))
    assert d is PromotionDecision.ROLLBACK_L0 and "撤销率" in reason
    ok, _ = decide(AutonomyLevel.L1, RollingMetrics(undo_rate=0.10))
    assert ok is PromotionDecision.HOLD
