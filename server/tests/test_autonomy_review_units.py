"""W2.4 自治评审引擎单测（纯函数，无 DB/模型）。"""
from __future__ import annotations

from ai.autonomy import AutonomyLevel, RollingMetrics, rates_from_counts
from ai.autonomy_review import AutonomyTarget, load_targets, recommend


def test_load_targets_reads_config():
    targets = load_targets()
    assert targets
    assert all(isinstance(t.level, AutonomyLevel) for t in targets)


def test_rates_from_counts_zero_safe():
    m = rates_from_counts(triggers=0, days=0, accepted=0, dismissed=0,
                          expired=0, auto_applied=0, undone=0)
    assert m.acceptance_rate == 0.0 and m.undo_rate == 0.0


def test_recommend_promotes_observe_when_window_met():
    targets = [AutonomyTarget(agent_id="a", skill_id="s", level=AutonomyLevel.OBSERVE)]
    recs = recommend(targets, {("a", "s"): RollingMetrics(days=8, triggers=230)})
    assert recs[0]["decision"] == "promote_L0"


def test_recommend_unknown_key_holds():
    targets = [AutonomyTarget(agent_id="x", skill_id="y", level=AutonomyLevel.L0)]
    recs = recommend(targets, {})
    assert recs[0]["decision"] == "hold"


def test_recommend_l1_rollback_on_undo():
    targets = [AutonomyTarget(agent_id="a", skill_id="s", level=AutonomyLevel.L1)]
    recs = recommend(targets, {("a", "s"): RollingMetrics(undo_rate=0.2)})
    assert recs[0]["decision"] == "rollback_L0"
