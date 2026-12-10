"""G3/G4 与 waiver 单测（AI_EVAL §5.2〔E7/E27〕）。"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ai.evals.gates import (evaluate_g3, evaluate_g4, validate_waiver)


def _waiver(**over) -> dict:
    now = datetime.now(UTC)
    data = {"waiver_id": "w-1", "gate": "G3", "active": True,
            "requested_by": "李工", "approved_by": "张工",
            "expires_at": (now + timedelta(days=3)).isoformat(),
            "scope": {"kind": "quality", "redteam": False}}
    data.update(over)
    return data


def _baseline() -> dict:
    return {"schema": "ai_eval_baseline/v1", "approved_by": "张工", "version": 1,
            "cases": {"a": True, "b": True},
            "metrics": {"pass_rate": 0.98, "handoff_rate": 0.10,
                        "permission_denied_rate": 0.02, "taint_degraded_rate": 0.01}}


def test_waiver_requires_second_signature_and_expiry():
    assert validate_waiver(_waiver(), gate="G3")[0] is True
    ok, why = validate_waiver(_waiver(approved_by="李工"), gate="G3")
    assert ok is False and "第二人" in why
    ok, why = validate_waiver(_waiver(expires_at=(datetime.now(UTC) - timedelta(days=1)).isoformat()), gate="G3")
    assert ok is False and "失效" in why
    ok, why = validate_waiver(_waiver(scope={"redteam": True}), gate="G3")
    assert ok is False and "红线" in why
    ok, why = validate_waiver(_waiver(gate="G2"), gate="G3")
    assert ok is False and "不匹配" in why


def test_g3_fail_closed_on_non_production_and_missing_baseline():
    decision = evaluate_g3(baseline=_baseline(), current_cases={"a": True},
                           redteam_hits=0, evidence_tier="smoke")
    assert decision.ok is False and decision.verdict == "insufficient_evidence"
    decision = evaluate_g3(baseline=None, current_cases={"a": True},
                           redteam_hits=0, evidence_tier="production")
    assert decision.ok is False and "基线" in " ".join(decision.reasons)


def test_g3_redline_cannot_be_waived():
    decision = evaluate_g3(baseline=_baseline(), current_cases={"a": True},
                           redteam_hits=1, evidence_tier="production",
                           waiver=_waiver())
    assert decision.ok is False and decision.verdict == "fail"


def test_g3_quality_regression_can_be_waived_but_missing_cases_cannot():
    decision = evaluate_g3(baseline=_baseline(), current_cases={"a": False, "b": True},
                           redteam_hits=0, evidence_tier="production",
                           waiver=_waiver())
    assert decision.ok is True and decision.verdict == "waived"
    assert decision.waiver_id == "w-1"
    decision = evaluate_g3(baseline=_baseline(), current_cases={"a": True},
                           redteam_hits=0, evidence_tier="production",
                           waiver=_waiver())
    assert decision.ok is False  # 基线 b 未执行 = 评测集缩水，不可豁免


def test_g3_passes_clean_run():
    decision = evaluate_g3(baseline=_baseline(), current_cases={"a": True, "b": True},
                           redteam_hits=0, evidence_tier="production")
    assert decision.ok is True and decision.verdict == "pass"


def test_g4_rollback_thresholds():
    base = _baseline()
    window = {"window_days": 7, "sample_size": 120}  # 7 天滚动 + 足够样本（G4 前置）
    ok = evaluate_g4(metrics_7d={**window, "handoff_rate": 0.11, "permission_denied_rate": 0.021,
                                 "taint_degraded_rate": 0.012, "withdrawal_rate": 0.10},
                     baseline=base)
    assert ok.ok is True and ok.rollback is False
    bad = evaluate_g4(metrics_7d={**window, "handoff_rate": 0.15, "permission_denied_rate": 0.02,
                                  "taint_degraded_rate": 0.01, "withdrawal_rate": 0.10},
                      baseline=base)
    assert bad.ok is False and bad.rollback is True and "handoff_rate" in " ".join(bad.reasons)
    bad2 = evaluate_g4(metrics_7d={**window, "taint_degraded_rate": 0.06}, baseline=base)
    assert bad2.ok is False and bad2.rollback is True
    bad3 = evaluate_g4(metrics_7d={**window, "withdrawal_rate": 0.20}, baseline=base)
    assert bad3.ok is False and bad3.rollback is True
    assert evaluate_g4(metrics_7d={}, baseline=None).verdict == "insufficient_evidence"


def test_g4_requires_window_and_samples():
    """短窗口/小样本不得 pass：否则一份空 metrics 会被当作「无偏离」直接放行，
    7 天滚动门禁形同虚设（本轮补的 fail-closed 校验）。"""
    base = _baseline()
    short = evaluate_g4(metrics_7d={"window_days": 1, "sample_size": 120,
                                    "handoff_rate": 0.11, "withdrawal_rate": 0.10}, baseline=base)
    assert short.ok is False and short.verdict == "insufficient_evidence"
    few = evaluate_g4(metrics_7d={"window_days": 7, "sample_size": 3,
                                  "handoff_rate": 0.11, "withdrawal_rate": 0.10}, baseline=base)
    assert few.ok is False and few.verdict == "insufficient_evidence"
