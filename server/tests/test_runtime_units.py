"""W2.1 运行时节骨架：TaskCard/RunContext/AgentResult + SingleStepRunner 单测。

不触网、不依赖 DB/模型：注入 fake llm_call。
"""
from __future__ import annotations

import asyncio

from ai.runtime import (
    AgentId, AcceptanceSpec, RunContext, SkillRef, TaskCard, compute_confidence,
)
from ai.runners.single_step import SingleStepRunner


class _Res:
    def __init__(self, content: str, *, degraded: bool = False) -> None:
        self.content = content
        self.degraded = degraded
        self.model = "test-model"
        self.tokens_in = 5
        self.tokens_out = 3
        self.trace_id = "trace-x"
        self.tool_calls = None


def _ctx(require_citations: bool = True) -> RunContext:
    task = TaskCard(tenant_id=1, assignee=AgentId.A3, goal="补全线索",
                    skill=SkillRef(skill_id="lead.evaluate"),
                    acceptance=AcceptanceSpec(require_citations=require_citations),
                    trace_id="trace-card")
    return RunContext(tenant_id=1, actor_user_id=9, task=task)


def test_compute_confidence_penalizes_missing_citation_and_degrade():
    high = compute_confidence(required_fields=["a", "b"], data={"a": 1, "b": 2},
                              citations=[{"ref": "d"}], degraded=False)
    no_cit = compute_confidence(required_fields=["a", "b"], data={"a": 1, "b": 2},
                                citations=[], degraded=False)
    degr = compute_confidence(required_fields=["a", "b"], data={"a": 1, "b": 2},
                              citations=[{"ref": "d"}], degraded=True)
    assert 0.9 <= high <= 1.0
    assert no_cit < high
    assert degr < high
    assert compute_confidence(required_fields=["a"], data=None, citations=[], degraded=False) == 0.0


def test_single_step_ok_with_citations():
    captured: dict = {}

    async def fake_llm(**kw):
        captured.update(kw)
        return _Res('{"a": "x", "b": 1, "citations": [{"ref": "doc:1"}]}')

    runner = SingleStepRunner("a3_project", render_skill=lambda s: "SYS",
                              route_key="*.evaluate", required_fields=["a", "b"],
                              llm_call=fake_llm)
    res = asyncio.run(runner.run(SkillRef(skill_id="lead.evaluate"), _ctx()))
    assert res.ok is True
    assert res.citations and res.citations[0]["ref"] == "doc:1"
    assert res.confidence > 0.5
    assert res.needs_human_reason is None
    assert captured["route_key"] == "*.evaluate"
    assert captured["agent_id"] == "a3_project"
    assert captured["tenant_id"] == 1
    assert captured["trace_id"] == "trace-card"


def test_single_step_rejects_missing_citations():
    async def fake_llm(**kw):
        return _Res('{"a": "x", "b": 1}')  # 无 citations

    runner = SingleStepRunner("a3_project", render_skill=lambda s: "SYS",
                              required_fields=["a", "b"], llm_call=fake_llm)
    res = asyncio.run(runner.run(SkillRef(skill_id="lead.evaluate"), _ctx(require_citations=True)))
    assert res.ok is False
    assert res.needs_human_reason and "引用" in res.needs_human_reason


def test_single_step_parse_failure_is_not_ok():
    async def fake_llm(**kw):
        return _Res("not json")

    runner = SingleStepRunner("a3_project", render_skill=lambda s: "SYS", llm_call=fake_llm)
    res = asyncio.run(runner.run(SkillRef(skill_id="lead.evaluate"), _ctx(require_citations=False)))
    assert res.ok is False
    assert res.confidence == 0.0
