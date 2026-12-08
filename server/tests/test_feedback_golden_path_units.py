"""反馈回流 golden 路径单测：必须写 runner 实际读取的 skills 路径（单源）。"""
from __future__ import annotations

from worker.feedback_pipeline import _golden_path


def test_feedback_writes_canonical_skill_golden_path():
    path = _golden_path("crm.project.capture").as_posix()
    assert path.endswith("ai/skills/crm/project.capture/eval/cases.jsonl")
    assert "ai/evals/golden" not in path


def test_unknown_skill_falls_back_to_legacy_path():
    path = _golden_path("no.such.skill").as_posix()
    assert path.endswith("ai/evals/golden/no.such.skill/cases.jsonl")
