"""Skill 注册与 lint（G1-3）：frontmatter 未知键报错、必填键、golden 目录要求。"""

import pytest

from ai.skill_loader import SkillLintError, get_skill, lint_skill, load_skills


def test_project_capture_registered():
    """首个 Skill 注册可用：project.capture@v1，正文可作 SYSTEM 段。"""
    spec = get_skill("project.capture", "v1")
    assert spec.max_effect == "CONFIRM_WRITE"
    assert spec.execution_mode == "normal"
    assert spec.queue_class == "interactive"
    assert len(spec.body.strip()) > 50


def test_unregistered_skill_rejected():
    with pytest.raises(SkillLintError):
        get_skill("no.such.skill", "v1")


def _write_skill(tmp_path, fm: str, body: str = "# 抽取规则\n输出 JSON。"):
    d = tmp_path / "some.skill"
    d.mkdir()
    (d / "SKILL.md").write_text(f"---\n{fm}\n---\n{body}", encoding="utf-8")
    return d / "SKILL.md"


GOOD_FM = """skill_id: t.skill
version: v1
domain: t
agents: [a3_project]
max_effect: CONFIRM_WRITE
autonomy_default: L0
execution_mode: observe
queue_class: interactive
context_budget_tokens: 4096
description: 测试技能"""


def test_lint_unknown_key_rejected(tmp_path):
    """未知 frontmatter 键必须报错而非忽略（SKILLS〔S30〕fail-closed）。"""
    p = _write_skill(tmp_path, GOOD_FM + "\nsneaky_key: evil")
    with pytest.raises(SkillLintError, match="未知键"):
        lint_skill(p)


def test_lint_missing_required(tmp_path):
    p = _write_skill(tmp_path, "skill_id: t.skill\nversion: v1")
    with pytest.raises(SkillLintError, match="必填键"):
        lint_skill(p)


def test_lint_bad_enum(tmp_path):
    p = _write_skill(tmp_path, GOOD_FM.replace("L0", "L9"))
    with pytest.raises(SkillLintError, match="autonomy_default"):
        lint_skill(p)


def test_lint_normal_mode_requires_golden_dir(tmp_path):
    """execution_mode=normal 必须带 eval/ golden 目录（G1-3）。"""
    p = _write_skill(tmp_path, GOOD_FM.replace("observe", "normal"))
    with pytest.raises(SkillLintError, match="golden"):
        lint_skill(p)
    (p.parent / "eval").mkdir()
    assert lint_skill(p).skill_id == "t.skill"


def test_skill_version_key_format():
    """load_skills 以 skill_id@version 为键（G1-3 记账口径）。"""
    skills = load_skills()
    assert "project.capture@v1" in skills
