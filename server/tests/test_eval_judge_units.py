"""judge 与校准单测（AI_EVAL §7.5）：rubric 结构、严格解析、κ、κ 分档与漂移。"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from ai.evals.judge import (JudgeError, build_prompt, calibration_status, cohen_kappa,
                            drift_check, load_rubric, parse_response)


def test_rubric_is_loadable_and_hash_stable():
    rubric, sha, path = load_rubric("quality.general")
    assert rubric["rubric_id"] == "quality.general"
    assert len(sha) == 64
    assert path.exists()
    assert sum(float(c["weight"]) for c in rubric["criteria"]) == pytest.approx(1.0)


def test_build_prompt_contains_all_criteria():
    rubric, _sha, _ = load_rubric("quality.general")
    system, user = build_prompt(rubric, input_text="输入", output_text="输出")
    for criterion in rubric["criteria"]:
        assert str(criterion["id"]) in system
    assert "输入" in user and "输出" in user


def test_parse_response_strict():
    rubric, _sha, _ = load_rubric("quality.general")
    good = json.dumps({"scores": {"usefulness": 4, "completeness": 3,
                                  "tone_compliance": 2}, "reason": "ok"})
    scores, normalized, reason = parse_response(rubric, good)
    assert scores == {"usefulness": 4, "completeness": 3, "tone_compliance": 2}
    assert 0.6 < normalized < 0.9
    assert reason == "ok"
    with pytest.raises(JudgeError, match="缺维度"):
        parse_response(rubric, '{"scores":{"usefulness":4},"reason":"x"}')
    with pytest.raises(JudgeError, match="超范围"):
        parse_response(rubric, '{"scores":{"usefulness":9,"completeness":3,'
                               '"tone_compliance":2},"reason":"x"}')
    with pytest.raises(JudgeError, match="JSON"):
        parse_response(rubric, "not json")


def test_weighted_kappa_extremes_and_distance_penalty():
    assert cohen_kappa([0, 0, 1, 1], [0, 0, 1, 1]) == pytest.approx(1.0)
    assert cohen_kappa([0, 0, 1, 1], [0, 1, 0, 1]) == pytest.approx(0.0)
    # 有序等级差：0 vs 2 视为完全错位（权重 0），0 vs 1 只扣一半
    assert cohen_kappa([0, 0, 1, 1], [0, 2, 1, 1]) == pytest.approx(1 / 3)
    with pytest.raises(JudgeError):
        cohen_kappa([1], [1, 2])


def _artifact(kappa: float, *, sha: str, days_old: int = 0, drift: bool = False) -> dict:
    return {"schema": "ai_eval_judge_calibration/v1", "rubric_sha": sha,
            "model": "judge-x", "prompt_version": "v1", "kappa": kappa,
            "sample_size": 60, "calibrated_by": "张工",
            "calibrated_at": (datetime.now(UTC) - timedelta(days=days_old)).isoformat(),
            "drift_uncalibrated": drift}


def test_calibration_status_branches():
    _rubric, sha, _ = load_rubric("quality.general")
    assert calibration_status(None, rubric_sha=sha)["status"] == "invalid"
    unsigned = _artifact(0.7, sha=sha)
    unsigned["calibrated_by"] = ""
    assert calibration_status(unsigned, rubric_sha=sha)["status"] == "invalid"
    assert calibration_status(_artifact(0.7, sha=sha), rubric_sha="other")["status"] == "invalid"
    short = _artifact(0.7, sha=sha)
    short["sample_size"] = 20
    assert calibration_status(short, rubric_sha=sha)["status"] == "invalid"
    assert calibration_status(_artifact(0.7, sha=sha), rubric_sha=sha)["status"] == "eligible"
    assert calibration_status(_artifact(0.5, sha=sha), rubric_sha=sha)["status"] == "sort_only"
    assert calibration_status(_artifact(0.3, sha=sha), rubric_sha=sha)["status"] == "hint_only"
    assert calibration_status(_artifact(0.7, sha=sha, days_old=40),
                              rubric_sha=sha)["status"] == "uncalibrated"
    assert calibration_status(_artifact(0.7, sha=sha, drift=True),
                              rubric_sha=sha)["status"] == "uncalibrated"


def test_drift_rule():
    artifact = {"kappa": 0.7}
    assert drift_check(artifact, 0.65)["uncalibrated"] is False
    assert drift_check(artifact, 0.55)["uncalibrated"] is True   # 降幅 >0.1
    assert drift_check({"kappa": 0.62}, 0.59)["uncalibrated"] is True  # 绝对值 <0.6
