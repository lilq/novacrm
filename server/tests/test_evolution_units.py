"""EV7 半自动 Skill 演化单测（frontmatter 禁改 / 溯源 fail-closed / flag 三态 / PR 工件）。"""
import pytest

from ai.evolution.drafts import export_pr_payload, guard_frontmatter, verify_sources
from ai.evolution.worker import evolution_mode, target_skills
from ai.evolution.drafts import AiSkillDraft

BASE_MD = """---
skill_id: lead.evaluate
version: v1
max_effect: READ
tools_allow: []
---

# rubric
步骤一
# acceptance
- golden 20 例
"""


# ── frontmatter 禁改（对齐 harness「staging 正式 Skill 哈希不可变」） ──────

def test_frontmatter_unchanged_passes():
    guard_frontmatter(BASE_MD, BASE_MD.replace("步骤一", "步骤一（修订）"))


def test_frontmatter_governance_field_change_rejected():
    poisoned = BASE_MD.replace("max_effect: READ", "max_effect: AUTO_WRITE")
    with pytest.raises(ValueError) as ei:
        guard_frontmatter(BASE_MD, poisoned)
    assert "禁止" in str(ei.value)


def test_frontmatter_tools_allow_change_rejected():
    poisoned = BASE_MD.replace("tools_allow: []", "tools_allow: [crm.write_all]")
    with pytest.raises(ValueError):
        guard_frontmatter(BASE_MD, poisoned)


def test_frontmatter_missing_rejected():
    with pytest.raises(ValueError):
        guard_frontmatter(BASE_MD, "# 无 frontmatter 正文")


def test_frontmatter_removal_rejected():
    with pytest.raises(ValueError):
        guard_frontmatter(BASE_MD, BASE_MD.split("---\n", 2)[-1])


# ── 溯源强制（fail-closed） ───────────────────────────────────────────────

@pytest.mark.asyncio
async def test_verify_sources_empty_rejected_without_db():
    """source_refs 为空 → 直接拒绝（不碰 DB）——防「模型凭空发明改进」。"""
    ok, why = await verify_sources(None, None)
    assert ok is False and "必须关联" in why
    ok, why = await verify_sources(None, {})
    assert ok is False
    ok, why = await verify_sources(None, {"run_ids": [], "eval_gate_ids": []})
    assert ok is False


# ── flag 三态（off/shadow/on） ────────────────────────────────────────────

def test_evolution_mode_parsing():
    assert evolution_mode("off") == "off"
    assert evolution_mode("shadow") == "shadow"
    assert evolution_mode("on") == "on"
    assert evolution_mode(True) == "on"
    assert evolution_mode(False) == "off"
    assert evolution_mode("1") == "on"
    assert evolution_mode(None, "shadow") == "shadow"
    assert evolution_mode(None, "garbage") == "off"
    assert evolution_mode("nonsense") == "off"


def test_target_skills_dedupe_and_extend():
    assert target_skills() == target_skills()
    extended = target_skills(["lead.evaluate", "custom.skill"])
    assert extended.count("lead.evaluate") == 1 and "custom.skill" in extended


# ── PR 工件（批准后导出；正文唯一权威源仍是 Git） ─────────────────────────

def _draft(**kw) -> AiSkillDraft:
    base = dict(id=9, tenant_id=0, skill_id="lead.evaluate", base_version="v1",
                base_body_sha="c" * 64, proposed_body_md=BASE_MD, rationale="修复 c2",
                intent="fix", source_refs={"run_ids": [11]}, status="approved",
                reviewed_by="boss", improvement_run_id=77)
    base.update(kw)
    return AiSkillDraft(**base)


def test_export_pr_payload_path_and_pin():
    payload = export_pr_payload(_draft())
    assert payload["files"][0]["path"] == "ai/skills/lead/lead.evaluate/SKILL.md"
    assert payload["files"][0]["content"] == BASE_MD
    ev = payload["review_evidence"]
    assert ev["base_body_sha"] == "c" * 64 and ev["improvement_run_id"] == 77
    assert ev["proposed_body_sha"] != ev["base_body_sha"]
    assert payload["branch"].startswith("evolution/lead.evaluate-")


def test_export_pr_payload_carries_review_trail():
    payload = export_pr_payload(_draft())
    assert payload["review_evidence"]["approved_by"] == "boss"
    assert payload["review_evidence"]["rationale"] == "修复 c2"
    assert payload["review_evidence"]["source_refs"] == {"run_ids": [11]}
