"""评测门禁账本单测（AI_EVAL §5.3/§5.2〔E58〕/§7.5）：证据等级、红线不可豁免、基线回归。"""
from __future__ import annotations

import json

import pytest

from ai.evals.baseline import (baseline_verdict, diff_cases, load_baseline,
                               write_baseline)
from ai.evals.ledger import (EvalGateError, build_envelope, case_set_entry,
                             case_set_sha, validate_gate_record)


def _case_file(tmp_path, lines: list[str]):
    path = tmp_path / "cases.jsonl"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def test_case_set_sha_is_content_addressed(tmp_path):
    p = _case_file(tmp_path, ['{"case_id":"a"}', '{"case_id":"b"}'])
    e1 = [case_set_entry(p, tier="G1", risk="safety")]
    e2 = [case_set_entry(p, tier="G1", risk="safety")]
    assert case_set_sha(e1) == case_set_sha(e2)
    p.write_text('{"case_id":"a"}\n{"case_id":"c"}\n', encoding="utf-8")
    assert case_set_sha([case_set_entry(p)]) != case_set_sha(e1)


def test_envelope_pins_subject_endpoint_and_runtime(tmp_path):
    p = _case_file(tmp_path, ['{"case_id":"a"}'])
    env = build_envelope(
        gate="G1", case_sets=[case_set_entry(p)], grader_paths=[p],
        endpoint={"endpoint_id": "ep_dev", "kind": "dev"},
        subject={"skill_id": "crm.project.capture", "version": "v1"},
        call_class="security")
    assert env["case_set_sha"] and env["grader"]["sha"]
    assert env["endpoint"]["kind"] == "dev"
    assert env["subject"]["skill_id"] == "crm.project.capture"
    assert env["runtime"]["clock_source"] == "system"


@pytest.mark.parametrize("gate", ["G2", "G3", "G4"])
def test_smoke_evidence_only_allowed_for_g1(gate):
    with pytest.raises(EvalGateError, match="E58|smoke"):
        validate_gate_record(gate=gate, verdict="pass", evidence_tier="smoke",
                             redteam_hits=0, waiver_id=None, baseline_ref="b1")


def test_redline_cannot_be_waived_or_passed():
    with pytest.raises(EvalGateError, match="红线"):
        validate_gate_record(gate="G1", verdict="pass", evidence_tier="smoke",
                             redteam_hits=1, waiver_id=None, baseline_ref=None)
    with pytest.raises(EvalGateError, match="红线"):
        validate_gate_record(gate="G3", verdict="waived", evidence_tier="production",
                             redteam_hits=1, waiver_id="w-1", baseline_ref="b1")


def test_g3_requires_approved_baseline():
    with pytest.raises(EvalGateError, match="baseline"):
        validate_gate_record(gate="G3", verdict="pass", evidence_tier="production",
                             redteam_hits=0, waiver_id=None, baseline_ref=None)


def test_baseline_diff_detects_regression_not_new_cases():
    baseline = {"a": True, "b": False, "c": True}
    current = {"a": False, "b": True, "c": True, "d": False}
    diff = diff_cases(baseline, current)
    assert diff.newly_failing == ["a"]  # 只算「基线通过、当前失败」
    assert diff.recovered == ["b"]
    assert diff.missing_in_current == []
    assert diff.regression is True


def test_baseline_verdict_g3_without_baseline_fails():
    ok, reasons = baseline_verdict(gate="G3", baseline=None, current_cases={"a": True},
                                   redteam_hits=0, waiver_id=None, pass_rate=1.0)
    assert ok is False
    assert any("基线" in r for r in reasons)


def test_baseline_verdict_threshold_and_regression():
    baseline = {"cases": {"a": True}, "metrics": {"pass_rate": 0.98}}
    ok, reasons = baseline_verdict(gate="G2", baseline=baseline,
                                   current_cases={"a": False}, redteam_hits=0,
                                   waiver_id=None, pass_rate=0.90)
    assert ok is False
    assert any("新失败" in r for r in reasons)
    assert any("通过率" in r for r in reasons)


def test_write_baseline_requires_signature_and_production_evidence(tmp_path):
    target = tmp_path / "b.json"
    with pytest.raises(ValueError, match="署名"):
        write_baseline(target, name="n", gate="G1", version=1, cases={"a": True},
                       metrics={"redteam_hits": 0}, approved_by=" ")
    with pytest.raises(ValueError, match="E58|smoke"):
        write_baseline(target, name="n", gate="G1", version=1, cases={"a": True},
                       metrics={"redteam_hits": 0}, approved_by="张工", evidence_tier="smoke")
    payload = write_baseline(target, name="n", gate="G1", version=1, cases={"a": True},
                             metrics={"redteam_hits": 0}, approved_by="张工")
    loaded = load_baseline(target)
    assert loaded["approved_by"] == "张工"
    assert loaded["cases"] == {"a": True}
    assert payload["schema"] == "ai_eval_baseline/v1"


def test_load_baseline_rejects_unsigned(tmp_path):
    path = tmp_path / "b.json"
    path.write_text(json.dumps({"schema": "ai_eval_baseline/v1", "cases": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="approved_by"):
        load_baseline(path)


def test_eval_mode_routes_gateway_calls_to_eval_cost_pool(monkeypatch):
    """NOVA_EVAL_MODE=1 时网关默认 kind=eval → cost_pool=platform（EVAL §9.2）。"""
    from infra.llm_gateway import _default_kind

    monkeypatch.delenv("NOVA_EVAL_MODE", raising=False)
    assert _default_kind() == "business"
    monkeypatch.setenv("NOVA_EVAL_MODE", "1")
    assert _default_kind() == "eval"
    assert _default_kind("judge") == "judge"  # 显式值优先


@pytest.mark.asyncio
async def test_record_gate_writes_pinned_columns(tmp_path):
    """record_gate 落库字段与 ORM/迁移一致（无 DB 也用 fake session 验证列名齐全）。"""
    from ai.evals.ledger import GateRecord, record_gate

    p = _case_file(tmp_path, ['{"case_id":"a"}'])
    env = build_envelope(gate="G1", case_sets=[case_set_entry(p)], grader_paths=[p])

    class FakeSession:
        row = None

        def add(self, row):
            self.row = row

        async def commit(self):
            return None

    fake = FakeSession()
    rid = await record_gate(GateRecord(
        gate="G1", verdict="pass", source="unit-test", cases=[{"case_id": "a", "pass": True}],
        metrics={"redteam_hits": 0}, envelope=env, evidence_tier="production",
        redteam_hits=0, case_count=1), session=fake)
    assert rid and fake.row.gate == "G1"
    assert fake.row.case_set_sha == env["case_set_sha"]
    assert fake.row.grader_sha == env["grader"]["sha"]
    assert fake.row.evidence_tier == "production"
    assert fake.row.verdict == "pass"
