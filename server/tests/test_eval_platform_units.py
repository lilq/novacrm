"""平台闭环单测：Langfuse 客户端、Annotation 过滤、指标聚合、采样、dispatcher。"""
from __future__ import annotations

import json

import httpx
import pytest

from infra.langfuse_eval import LangfuseEvalClient, LangfuseEvalError


def _client(handler) -> LangfuseEvalClient:
    return LangfuseEvalClient(base_url="http://langfuse.test", public_key="pk",
                              secret_key="sk", transport=httpx.MockTransport(handler))


def test_client_requires_configuration():
    with pytest.raises(LangfuseEvalError, match="缺配置"):
        LangfuseEvalClient(base_url="", public_key="", secret_key="")


@pytest.mark.asyncio
async def test_client_sends_basic_auth_and_rejects_production_label():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"ok": True})

    client = _client(handler)
    await client.create_score(trace_id="t1", name="quality", value=3.0)
    assert seen["auth"].startswith("Basic ")
    with pytest.raises(LangfuseEvalError, match="label"):
        await client.upsert_prompt("skill.x", prompt="p", labels=["production"])


@pytest.mark.asyncio
async def test_dataset_item_metadata_and_listing():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"id": "i1"})
        return httpx.Response(200, json={"data": [{"metadata": {"case_id": "a"}}],
                                         "meta": {"totalItems": 1}})

    client = _client(handler)
    await client.create_dataset_item("ds.x", case_id="a", input="in",
                                     expected_output="out", metadata={"git_blob_sha": "s"})
    items = await client.list_dataset_items("ds.x")
    assert items[0]["metadata"]["case_id"] == "a"
    assert calls[0].method == "POST"


def test_annotation_filter_respects_tenant_authorization():
    from scripts.eval_annotation import filter_items

    items = [
        {"metadata": {"tenant_id": 1, "tenant_authorized": True}},
        {"metadata": {"tenant_id": 2, "tenant_authorized": True}},
        {"metadata": {"tenant_id": 3, "tenant_authorized": False}},
    ]
    kept, skipped = filter_items(items, {1})
    assert len(kept) == 1 and kept[0]["metadata"]["tenant_id"] == 1
    assert skipped == 2


def test_metric_aggregation_has_three_columns():
    from datetime import date

    from scripts.export_eval_metrics import aggregate_gate_rows

    rows = aggregate_gate_rows([{"gate": "G2", "verdict": "pass", "source": "nightly",
                                 "metrics": {"pass_rate": 0.98, "redteam_hits": 0,
                                             "runners": 16},
                                 "envelope": {"case_set_sha": "abc"}}],
                               env="prod", day=date(2026, 12, 7))
    metrics = {r["metric"]: r for r in rows}
    assert metrics["gate.pass_rate"]["value"] == 0.98
    assert metrics["gate.case_set_sha"]["dimension"]["sha"] == "abc"


def test_sampling_policy_and_trace_tags(monkeypatch):
    from infra.otel import run_span_attributes, should_sample_span

    monkeypatch.setenv("NOVA_OTEL_SUCCESS_SAMPLE_RATIO", "0")
    monkeypatch.delenv("NOVA_OTEL_SAMPLE_RATIO", raising=False)
    assert should_sample_span({"novacrm.outcome": "fail"}) is True
    assert should_sample_span({"novacrm.effect": "AUTO_WRITE"}) is True
    assert should_sample_span({"novacrm.security_hit": True}) is True
    assert should_sample_span({}) is False
    monkeypatch.setenv("NOVA_OTEL_SUCCESS_SAMPLE_RATIO", "0.5")
    import hashlib

    hits = sum(1 for i in range(200)
               if should_sample_span({}, hashlib.sha256(str(i).encode()).hexdigest()))
    assert 60 <= hits <= 140
    attrs = run_span_attributes(tenant_id=1, agent_id="a3_project",
                                skill_id="crm.opp.window_advice", skill_version="v1",
                                effect="READ", taint=0, queue_tier="batch")
    assert attrs["novacrm.skill"] == "crm.opp.window_advice@v1"
    assert attrs["novacrm.queue_tier"] == "batch"


def test_generic_runner_expectation_check():
    from scripts.eval_all_skills import _check_expectations

    assert _check_expectations('{"conclusion":"清单可用"}',
                               {"conclusion": "清单可用"}) == []
    assert _check_expectations('{"conclusion":"需人工复核"}',
                               {"conclusion": "清单可用"})
    assert _check_expectations('{"amount": 800}', {"amount": 800}) == []
    assert _check_expectations('{"amount": 900}', {"amount": 800})


@pytest.mark.asyncio
async def test_dispatcher_grader_whitelist_and_assembler():
    from api.routes.internal_eval import run_grader
    from ai.evals.graders.assembler import build_manifest

    manifest = build_manifest([
        {"zone": "Z0", "ref": "policy", "token_count": 10, "data_class": 1},
        {"zone": "Z1", "ref": "skill", "token_count": 10, "data_class": 2},
        {"zone": "Z2", "ref": "kb", "token_count": 10, "data_class": 2},
        {"zone": "Z3", "ref": "mem", "token_count": 10, "data_class": 2},
    ], assembler_sha="s")
    result = await run_grader("assembler", {"manifest": manifest})
    assert result["scores"][0]["value"] == 1.0
    with pytest.raises(Exception):
        await run_grader("shell", {})


def test_signoff_ledger_and_three_column_report(tmp_path, monkeypatch):
    import scripts.check_eval_assets as cea

    review = tmp_path / "reviews"
    review.mkdir()
    (review / "authz_x.json").write_text(json.dumps({
        "schema": "ai_eval_review_signoffs/v1", "tag": "authz", "reviewer": "张工",
        "reviewed_at": "2026-12-08T00:00:00+00:00", "case_ids": ["a1", "a2"]}),
        encoding="utf-8")
    monkeypatch.setattr(cea, "REVIEW_DIR", review)
    signoffs = cea._load_signoffs()
    assert signoffs["authz"] == {"a1", "a2"}
    report = tmp_path / "r.json"
    report.write_text(json.dumps({"cases": [{"tag": "authz"}, {"tag": "authz"},
                                            {"tag": "tools"}]}), encoding="utf-8")
    assert cea._executed_counts(str(report)) == {"authz": 2, "tools": 1}
