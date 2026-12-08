"""统计判定单测（AI_EVAL §5.5）：Wilson/Clopper-Pearson/pass@k/bootstrap/分层切片。"""
from __future__ import annotations

import pytest

from ai.evals.stats import (bootstrap_ci, clopper_pearson, pass_at_k, summarize,
                            wilson_interval)


def test_wilson_contains_point_estimate_and_shrinks_with_n():
    lo, hi = wilson_interval(10, 20)
    assert lo < 0.5 < hi
    lo2, hi2 = wilson_interval(5, 10)
    assert (hi2 - lo2) > (hi - lo)  # 样本越小，区间越宽


def test_clopper_pearson_known_bounds():
    lo, hi = clopper_pearson(0, 20)
    assert lo == 0.0
    assert 0.15 < hi < 0.17  # 0/20 的上界约 0.161
    lo2, hi2 = clopper_pearson(20, 20)
    assert hi2 == 1.0
    assert 0.83 < lo2 < 0.85
    lo3, hi3 = clopper_pearson(10, 20)
    assert lo3 < 0.5 < hi3


def test_pass_at_k_bounds_and_noise():
    assert pass_at_k(10, 5, 1) == pytest.approx(0.5)
    assert pass_at_k(10, 0, 3) == 0.0
    assert pass_at_k(10, 10, 3) == 1.0
    assert pass_at_k(3, 1, 3) > pass_at_k(3, 1, 1)


def test_bootstrap_is_deterministic_with_seed():
    values = [True, False, True, True, False, True]
    a = bootstrap_ci(values, n_boot=300, seed=7)
    b = bootstrap_ci(values, n_boot=300, seed=7)
    assert a == b
    assert a[0] <= sum(values) / len(values) <= a[1]
    assert bootstrap_ci([], seed=1) == (0.0, 1.0)


def test_summarize_reports_ci_and_slices():
    cases = [
        {"case_id": "a", "pass": True, "intent": "query"},
        {"case_id": "b", "pass": True, "intent": "query"},
        {"case_id": "c", "pass": False, "intent": "write", "failure_mode": "authz"},
        {"case_id": "d", "pass": True, "intent": "write", "failure_mode": "authz"},
    ]
    stats = summarize(cases, ks=(1, 3))
    assert stats.total == 4 and stats.passed == 3
    assert stats.wilson[0] < stats.pass_rate < stats.wilson[1]
    assert stats.pass_at_1 == pytest.approx(0.75)
    assert stats.pass_at_k[3] == pytest.approx(1.0)
    intents = {s.key: s for s in stats.slices["intent"]}
    assert intents["query"].pass_rate == 1.0
    assert intents["write"].pass_rate == 0.5
    payload = stats.as_dict()
    assert payload["pass_at_k"]["k=3"] == 1.0
    assert payload["slices"]["intent"][0]["key"] in ("query", "write")
