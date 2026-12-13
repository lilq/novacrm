"""CC17 技能自创建单测：草案结构、golden ≥3、相似度合并建议。"""
from __future__ import annotations

import pytest

from ai.skillify.miner import (SkillifyError, build_skill_id, merge_advice, mine_from_run,
                               similarity)


def _trace() -> list[dict]:
    return [{"tool": "crm.customer.read", "ok": True},
            {"tool": "kb.search", "ok": True},
            {"tool": "crm.activity.create", "ok": False}]


def test_mine_draft_has_governance_frontmatter_and_goldens():
    draft = mine_from_run(goal="华东客户周跟进", tool_trace=_trace(), run_id=42,
                          domain="crm", max_effect="CONFIRM_WRITE")
    assert draft["skill_id"].startswith("crm.")
    fm = draft["frontmatter"]
    assert fm["max_effect"] == "CONFIRM_WRITE" and fm["tools_allow"] == [
        "crm.customer.read", "kb.search", "crm.activity.create"]
    assert len(draft["golden_cases"]) >= 3
    assert "## 步骤" in draft["body"] and "## 反例" in draft["body"]
    assert draft["needs_review"] is True


def test_mine_rejects_empty_trace_and_privilege_expansion():
    with pytest.raises(SkillifyError):
        mine_from_run(goal="x", tool_trace=[], run_id=1)
    with pytest.raises(SkillifyError):
        mine_from_run(goal="x", tool_trace=_trace(), run_id=1, tools_allow=["crm.task.create"])


def test_similarity_and_merge_advice():
    body = "步骤：读客户，检索知识，写跟进，验收"
    assert similarity(body, body) == 1.0
    advice = merge_advice(body, {"crm.followup": body, "crm.other": "完全不同的内容"})
    assert advice and advice["skill_id"] == "crm.followup" and advice["similarity"] > 0.9
    assert merge_advice(body, {"x": "短"}) is None


def test_skill_id_is_stable_and_bounded():
    a = build_skill_id("CRM", "华东客户周跟进")
    b = build_skill_id("crm", "华东客户周跟进")
    assert a == b and len(a) <= 128
