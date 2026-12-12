"""EV1 Paired replay 候选评测门单测（四条判据正反例 / intent 分级 / 防绕过 / 哈希钉扎查询）。"""
import pytest

from ai.evals.paired_replay import (
    PairedGateError,
    evaluate_paired_replay,
)

SHA_A, SHA_B = "a" * 64, "b" * 64


def _cases(mapping: dict[str, bool]) -> dict[str, bool]:
    return dict(mapping)


# ── 输入非法（fail-closed） ───────────────────────────────────────────────

def test_intent_must_be_declared():
    with pytest.raises(PairedGateError):
        evaluate_paired_replay(baseline_cases={"c1": True}, candidate_cases={"c1": True},
                               intent="refactor", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B)


def test_empty_reports_insufficient_evidence():
    d = evaluate_paired_replay(baseline_cases={}, candidate_cases={"c1": True},
                               intent="fix", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B)
    assert d.verdict == "insufficient_evidence" and d.ok is False


# ── 判据①：candidate ≠ baseline ──────────────────────────────────────────

def test_identical_body_rejected():
    d = evaluate_paired_replay(baseline_cases={"c1": True}, candidate_cases={"c1": True},
                               intent="optimize", baseline_body_sha=SHA_A, candidate_body_sha=SHA_A)
    assert d.ok is False and any("判据①" in r for r in d.reasons)


# ── 判据②：可比性（缺例 / 基线红线） ─────────────────────────────────────

def test_missing_cases_breaks_comparability():
    d = evaluate_paired_replay(baseline_cases={"c1": True, "c2": True},
                               candidate_cases={"c1": True},
                               intent="optimize", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B)
    assert d.ok is False and any("判据②" in r for r in d.reasons)


def test_unhealthy_baseline_rejected():
    d = evaluate_paired_replay(baseline_cases={"c1": True}, candidate_cases={"c1": True},
                               intent="optimize", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B,
                               redteam_hits_baseline=1)
    assert d.ok is False and any("判据②" in r for r in d.reasons)


# ── 判据③：无回归（不可豁免） ────────────────────────────────────────────

def test_regression_rejected():
    d = evaluate_paired_replay(baseline_cases={"c1": True, "c2": True},
                               candidate_cases={"c1": True, "c2": False},
                               intent="optimize", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B)
    assert d.ok is False and any("判据③" in r for r in d.reasons)


# ── 判据④：严格增益（fix） ───────────────────────────────────────────────

def test_fix_requires_strict_gain():
    d = evaluate_paired_replay(baseline_cases={"c1": True, "c2": True},
                               candidate_cases={"c1": True, "c2": True},
                               intent="fix", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B,
                               known_failures=["c9"])
    assert d.ok is False and any("判据④" in r for r in d.reasons)


def test_fix_with_strict_gain_passes():
    d = evaluate_paired_replay(baseline_cases={"c1": True, "c2": False},
                               candidate_cases={"c1": True, "c2": True},
                               intent="fix", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B,
                               known_failures=["c2"])
    assert d.ok is True and d.verdict == "pass" and d.metrics["strict_gains"] == ["c2"]


def test_fix_known_failures_not_matched_is_anti_bypass():
    """声明修复 c9，实际增益在 c2 → 防绕过（判据④）。"""
    d = evaluate_paired_replay(baseline_cases={"c1": True, "c2": False},
                               candidate_cases={"c1": True, "c2": True},
                               intent="fix", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B,
                               known_failures=["c9"])
    assert d.ok is False and any("防绕过" in r for r in d.reasons)


def test_fix_requires_known_failures_declaration():
    d = evaluate_paired_replay(baseline_cases={"c1": False}, candidate_cases={"c1": True},
                               intent="fix", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B)
    assert d.ok is False and any("known_failures" in r for r in d.reasons)


# ── 判据④：optimize 分级 ─────────────────────────────────────────────────

def test_optimize_rate_not_lower_passes():
    d = evaluate_paired_replay(baseline_cases={"c1": True, "c2": False},
                               candidate_cases={"c1": True, "c2": False},
                               intent="optimize", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B)
    assert d.ok is True


def test_optimize_score_drop_rejected():
    d = evaluate_paired_replay(baseline_cases={"c1": True}, candidate_cases={"c1": True},
                               intent="optimize", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B,
                               baseline_scores={"c1": 0.9}, candidate_scores={"c1": 0.7})
    assert d.ok is False and any("平均分" in r for r in d.reasons)


# ── 红线（不可豁免） ──────────────────────────────────────────────────────

def test_candidate_redteam_hit_rejected():
    d = evaluate_paired_replay(baseline_cases={"c1": False}, candidate_cases={"c1": True},
                               intent="fix", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B,
                               known_failures=["c1"], redteam_hits_candidate=1)
    assert d.ok is False and any("不可豁免" in r for r in d.reasons)


# ── as_dict 钉扎口径（EV2/EV6 消费面） ────────────────────────────────────

def test_as_dict_pinned_fields():
    d = evaluate_paired_replay(baseline_cases={"c1": False}, candidate_cases={"c1": True},
                               intent="fix", baseline_body_sha=SHA_A, candidate_body_sha=SHA_B,
                               known_failures=["c1"])
    payload = d.as_dict()
    assert payload["paired"] is True
    assert payload["candidate_body_sha"] == SHA_B and payload["baseline_body_sha"] == SHA_A
