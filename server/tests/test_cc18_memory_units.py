"""CC18 记忆自动抽取单测：信号门控、候选 proposed、合并与固化门控。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ai.context.memory_extract import (consolidation_digest, consolidation_due, draft_candidates,
                                       merge_candidate, should_extract)


def test_should_extract_only_for_decisions_preferences_corrections_commitments():
    assert should_extract("客户偏好：只接受本地化部署") is True
    assert should_extract("纠正一下，不是 100 万而是 120 万") is True
    assert should_extract("承诺下周给技术方案") is True
    assert should_extract("今天天气不错") is False
    assert should_extract("你好") is False


def test_candidates_are_proposed_with_evidence_and_taint():
    cands = draft_candidates("客户偏好：只接受本地化部署。承诺下周给方案。",
                             anchors=[{"type": "customer", "id": "9"}], source_taint=1)
    assert 1 <= len(cands) <= 5
    for c in cands:
        assert c["status"] == 0
        assert c["anchor_refs"] == [{"type": "customer", "id": "9"}]
        assert c["source_taint"] == 1 and c["trust_level"] <= 1
        assert c["evidence"]["quote"]


def test_merge_high_similarity_into_revision():
    existing = [{"id": 1, "mem_key": "preference.x", "value_text": "客户只接受本地化部署方案"}]
    out = merge_candidate(existing, {"mem_key": "preference.x",
                                     "value_text": "客户只接受本地化部署方案"})
    assert out["action"] == "revision" and out["target_id"] == 1
    assert merge_candidate(existing, {"mem_key": "other", "value_text": "不同"})["action"] == "create"


def test_consolidation_gate_and_digest():
    now = datetime.now(timezone.utc)
    assert consolidation_due(None, 5, now) is True
    assert consolidation_due(now - timedelta(hours=23), 10, now) is False
    assert consolidation_due(now - timedelta(hours=25), 4, now) is False
    assert consolidation_due(now - timedelta(hours=25), 6, now) is True
    digest = consolidation_digest([
        {"value_text": "只接受本地化", "evidence": {"kind": "preference"}},
        {"value_text": "下周给方案", "evidence": {"kind": "commitment"}},
    ])
    assert "preference" in digest and "commitment" in digest
