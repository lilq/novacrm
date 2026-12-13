"""AI_INSIGHT_GOVERNANCE 单元测试：排序/预筛/分类/渲染/幂等键（无活库）。"""
from __future__ import annotations

from datetime import UTC, date, datetime

from modules.collection.prefilter import classify_text as prefilter_classify
from modules.crm.influence import _seniority
from modules.insights.provenance import edit_distance
from modules.insights.scoring import (apply_brief_scores, combine, log_norm, novelty_score,
                                      recency_decay, score_brief_item)
from modules.report.facts import _change, resolve_period, sha256_json
from modules.report.publish import idempotency_key
from modules.report.renderer import (fallback_narrative, render_channel, render_report,
                                     validate_claims)
from modules.review.service import stable_item_key
from modules.semantic.taxonomy import classify_text as taxonomy_classify
from modules.semantic.taxonomy import coverage as taxonomy_coverage


def _factpack(**overrides):
    payload = {
        "factpack_version": "1.0",
        "kind": "weekly_report",
        "period": {"start": "2026-12-07", "end": "2026-12-13", "timezone": "Asia/Shanghai"},
        "metrics": {
            "leads_new": {"this": 42, "last": 38, "change": 0.11},
            "opps_new": {"this": 12, "last": 15, "change": -0.2},
            "opps_won": {"this": 3, "last": 2, "change": 0.5},
            "contracts_new": {"this": 2, "last": 1, "change": 1.0},
            "receivable_sum": {"this": 1200000, "last": 800000, "change": 0.5},
            "activities": {"this": 50, "last": 40, "change": 0.25},
        },
        "entities": {"top_opportunities": [
            {"id": "9001", "name": "某市政务云", "customer_name": "某政务局",
             "amount": 5000000, "win_rate": 60, "days_to_deadline": 2,
             "score": 0.91, "score_components": {"urgency": 0.95}, "score_reasons": ["投标截止 2 天"]},
        ]},
        "data_quality": {
            "queries_ok": True, "sources": ["crm_lead"], "row_counts": {"crm_lead": 1200},
            "missing_sources": [], "stale_sources": [], "sample_sufficient": True,
            "as_of": "2026-12-13T08:00:00+08:00", "timezone": "Asia/Shanghai",
            "definitions": {"leads_new": "gmt_create_time 在周期内"},
        },
        "evidence_index": {
            "leads_new.this": 42, "opps_new.this": 12, "opps_won.this": 3,
            "receivable_sum.this": 1200000, "top_opportunities[0].score": 0.91,
        },
    }
    payload.update(overrides)
    return payload


def test_rank_combine_and_weights():
    out = combine("brief", {k: 1.0 for k in ("urgency", "value", "stage_fit", "relationship", "novelty")})
    assert out["score"] == 1.0
    assert out["version"]
    assert set(out["components"]) == {"urgency", "value", "stage_fit", "relationship", "novelty"}


def test_rank_norm_and_decay():
    assert log_norm(0, 100) == 0
    assert log_norm(100, 100) == 1.0
    assert 0 < log_norm(50, 100) < 1
    assert recency_decay(0, 14) == 1.0
    assert recency_decay(14, 14) == 0.5
    assert novelty_score(10, 30) == 1.0
    assert novelty_score(1000, 30) == 0.0


def test_apply_brief_scores_sorted_and_shadow():
    items = [
        {"type": "low", "obj_id": 1, "_features": {"days_overdue": 0}},
        {"type": "high", "obj_id": 2, "_features": {"amount": 10_000_000, "days_overdue": 10}},
    ]
    sorted_items = apply_brief_scores(items, sort=True)
    assert sorted_items[0]["type"] == "high"
    assert sorted_items[0]["score"] > sorted_items[1]["score"]
    assert "score_components" in sorted_items[0]
    shadow = apply_brief_scores(items, sort=False)
    assert [x["type"] for x in shadow] == ["low", "high"]


def test_brief_score_reasons():
    out = score_brief_item({"type": "opp", "_features": {"amount": 10_000_000, "days_to_deadline": 1}})
    assert out["score"] > 0.5
    assert any("投标" in r or "高价值" in r or "紧急" in r or "阶段" in r for r in out["reasons"])


def test_prefilter_tender_pass_and_negative_drop():
    assert prefilter_classify("某市政务云项目招标公告，预算 1000 万，投标截止 12-20")["action"] == "pass"
    assert prefilter_classify("招聘销售经理，提供培训，欢迎投递")["action"] == "drop"
    assert prefilter_classify("今天天气不错")["action"] == "review"


def test_taxonomy_multi_label():
    out = taxonomy_classify("某市政务云招标公告，预算 1000 万")
    ids = {x["id"] for x in out["labels"]}
    assert "industry.government" in ids
    assert "source.tender" in ids
    assert out["unclassified"] is False


def test_taxonomy_coverage_suggests_terms():
    out = taxonomy_coverage(["量子计算 招商 招聘", "量子计算 招商"], limit=5)
    assert out["total"] == 2
    assert out["unclassified"] == 2
    assert any(x["term"] for x in out["suggested_terms"])


def test_renderer_evidence_validation_and_degraded():
    fp = _factpack()
    narrative = {
        "conclusion": "本周线索 42 条。",
        "claims": [
            {"text": "新线索 42 条", "evidence_key": "leads_new.this"},
            {"text": "不存在的结论", "evidence_key": "unknown.key"},
        ],
        "risks": [{"text": "商机环比下降", "evidence_key": "opps_new.this"}],
        "next_step": "关注回款",
    }
    md, cj = render_report(fp, narrative)
    assert "新线索 42 条" in md
    assert cj["claims"] and cj["unverified_claims"]
    assert cj["degraded"] is True
    assert cj["degraded_reason"] == "LOW_EVIDENCE"


def test_renderer_missing_source_degraded():
    fp = _factpack()
    fp["data_quality"]["queries_ok"] = False
    fp["data_quality"]["missing_sources"] = ["receivable_sum.this"]
    md, cj = render_report(fp, fallback_narrative(fp), generated_by="rule_fallback")
    assert "数据不完整" in md
    assert cj["degraded"] is True
    assert cj["degraded_reason"] == "QUERY_FAILED"


def test_validate_claims():
    valid, unverified = validate_claims(
        [{"text": "a", "evidence_key": "x"}, {"text": "b", "evidence_key": "missing"}], {"x": 1})
    assert len(valid) == 1 and valid[0]["text"] == "a"
    assert len(unverified) == 1 and unverified[0]["evidence_key"] == "missing"


def test_fallback_narrative_contains_only_facts():
    out = fallback_narrative(_factpack())
    assert "42" in out["conclusion"]
    assert out["claims"] == []


def test_period_and_change():
    start, end = resolve_period("2026-12-07~2026-12-13")
    assert start == date(2026, 12, 7) and end == date(2026, 12, 13)
    assert _change(10, 8) == 0.25
    assert _change(0, 0) is None
    assert _change(5, 0) == 1.0
    assert _change(None, 5) is None


def test_sha_and_idempotency_stable():
    assert sha256_json({"a": 1, "b": [2]}) == sha256_json({"b": [2], "a": 1})
    assert idempotency_key(1, 2, "feishu", "abc") == idempotency_key(1, 2, "feishu", "abc")
    assert idempotency_key(1, 2, "feishu", "abc") != idempotency_key(1, 2, "webhook", "abc")


def test_item_key_stable_and_source_sensitive():
    assert stable_item_key("collection", "rss:1", "标题") == stable_item_key("collection", "rss:1", "标题")
    assert stable_item_key("collection", "rss:1", "标题") != stable_item_key("collection", "rss:2", "标题")


def test_edit_distance_and_seniority():
    assert edit_distance("abc", "abc") == 0
    assert edit_distance("abc", "ab") == 1
    assert edit_distance("", "abc") == 3
    assert _seniority("总经理") == 1.0
    assert _seniority("销售经理") == 0.7
    assert _seniority(None) == 0.4


def test_render_channel_truncates_and_links():
    fp = _factpack()
    _, cj = render_report(fp, fallback_narrative(fp))
    text = render_channel("ignored", cj, "telegram", report_url="https://example.com/r/1")
    assert "完整报告" in text
    assert len(text) <= 4096
