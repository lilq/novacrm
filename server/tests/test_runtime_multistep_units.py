"""W2.2 有界多步循环单测（注入 fake LLM / 工具，不触网、不依赖 DB/模型）。"""
from __future__ import annotations

import asyncio

from ai.runtime import AgentId, Budget, RunContext, SkillRef, TaskCard
from ai.runners.multi_step import MultiStepRunner


class _Res:
    def __init__(self, *, content: str = "", tool_calls=None, degraded: bool = False) -> None:
        self.content = content
        self.tool_calls = tool_calls or []
        self.degraded = degraded
        self.model = "test-model"
        self.tokens_in = 2
        self.tokens_out = 1
        self.trace_id = "trace"


def _ctx(max_turns: int = 8) -> RunContext:
    task = TaskCard(tenant_id=1, assignee=AgentId.A3, goal="查客户并补全",
                    skill=SkillRef(skill_id="project.capture"),
                    budget=Budget(max_turns=max_turns, max_total_tokens=100000),
                    trace_id="trace-ms")
    return RunContext(tenant_id=1, actor_user_id=9, task=task)


def _tool_call(cid: str, name: str, args: str = "{}") -> dict:
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": args}}


def test_multistep_executes_tool_then_returns_final():
    seq = iter([
        _Res(tool_calls=[_tool_call("c1", "lookup", '{"id": 1}')]),
        _Res(content='{"a": "x", "citations": [{"ref": "doc:1"}]}'),
    ])

    async def fake_llm(**kw):
        return next(seq)

    called: list[tuple[str, dict]] = []

    async def exec_tool(name, args):
        called.append((name, args))
        return {"ok": True, "result": {"name": "lead"}}

    runner = MultiStepRunner("a3_project", system_prompt="SYS",
                             tools_spec=[{"type": "function", "function": {"name": "lookup"}}],
                             execute_tool=exec_tool, required_fields=["a"], llm_call=fake_llm)
    res = asyncio.run(runner.run(SkillRef(skill_id="project.capture"), _ctx()))
    assert res.ok is True
    assert res.data and res.data["a"] == "x"
    assert called == [("lookup", {"id": 1})]
    assert res.tool_calls and res.tool_calls[0]["tool"] == "lookup" and res.tool_calls[0]["ok"] is True


def test_multistep_budget_exhaustion_fails_closed():
    async def fake_llm(**kw):
        return _Res(tool_calls=[_tool_call("c", "loop")])

    async def exec_tool(name, args):
        return {"ok": True, "result": {}}

    runner = MultiStepRunner("a3_project", system_prompt="SYS",
                             tools_spec=[{"type": "function", "function": {"name": "loop"}}],
                             execute_tool=exec_tool, llm_call=fake_llm)
    res = asyncio.run(runner.run(SkillRef(skill_id="s"), _ctx(max_turns=3)))
    assert res.ok is False
    assert res.degraded is True
    assert len(res.tool_calls) == 3  # 恰好跑满预算，不无限循环
    assert res.needs_human_reason


def test_multistep_tool_error_recorded_and_continues():
    seq = iter([
        _Res(tool_calls=[_tool_call("c1", "boom")]),
        _Res(content='{"a": "x", "citations": [{"ref": "d"}]}'),
    ])

    async def fake_llm(**kw):
        return next(seq)

    async def exec_tool(name, args):
        raise RuntimeError("tool down")

    runner = MultiStepRunner("a3_project", system_prompt="SYS",
                             tools_spec=[{"type": "function", "function": {"name": "boom"}}],
                             execute_tool=exec_tool, required_fields=["a"], llm_call=fake_llm)
    res = asyncio.run(runner.run(SkillRef(skill_id="s"), _ctx()))
    assert res.ok is True  # 工具失败不阻断最终结构化答案
    assert res.tool_calls and res.tool_calls[0]["ok"] is False
