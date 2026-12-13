"""CC6/CC7 单元测试：计划 schema、run 内提问挂起与限额（无 DB/网络）。"""
from __future__ import annotations

import asyncio

from ai.planning.task_plan import PlanValidationError, parse_plan
from ai.runners.multi_step import MultiStepRunner
from ai.runtime import AgentId, Budget, RunContext, SkillRef, TaskCard


def test_executor_tool_list_respects_cc_flags():
    """CC1/CC7/CC14：执行 run 工具清单按 flag 收窄（默认全量 = 旧行为）。"""
    from ai.planning.executor import _tool_specs

    from api import tool_handlers

    tool_handlers.register_all()
    full = {s["function"]["name"] for s in _tool_specs({"*": ["*"]})}
    assert {"ask_user", "mcp.resource.read", "config.write", "tool.search"} <= full

    narrowed = {s["function"]["name"] for s in _tool_specs(
        {"*": ["*"]}, skill_catalog=True, ask_user_enabled=False, mcp_resources=False)}
    assert "tool.search" in narrowed
    assert "config.write" not in narrowed        # deferred：由 tool.search 按需激活
    assert "ask_user" not in narrowed            # ff_ask_user=off
    assert "mcp.resource.read" not in narrowed   # ff_mcp_resources=off


def _plan(**over) -> dict:
    base = {
        "goal": "梳理华东区本周商机",
        "steps": [{
            "seq": 999, "title": "读商机列表", "tool_ids": ["crm.opportunity.read"],
            "expected_output": "商机清单", "risk": "low", "cost_estimate": 1,
        }],
        "acceptance": "清单覆盖本周新增",
        "rollback": "无写入",
        "assumptions": ["数据权限覆盖华东区"],
    }
    base.update(over)
    return base


def test_parse_plan_normalizes_seq_and_validates():
    plan = parse_plan(_plan())
    assert plan.goal.startswith("梳理")
    assert plan.steps[0].seq == 1
    assert plan.steps[0].tool_ids == ["crm.opportunity.read"]
    assert plan.steps[0].risk == "low"


def test_parse_plan_rejects_incomplete_steps():
    for bad in (
        _plan(steps=[]),
        _plan(steps=[{"title": "x", "tool_ids": [], "expected_output": "y"}]),
        _plan(steps=[{"title": "x", "tool_ids": ["a.b"], "expected_output": ""}]),
        _plan(goal=""),
    ):
        try:
            parse_plan(bad)
        except PlanValidationError:
            continue
        raise AssertionError(f"应当拒绝：{bad}")


class _Res:
    def __init__(self, content="", tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls or []
        self.degraded = False
        self.model = "m"
        self.tokens_in = 1
        self.tokens_out = 1


def _ctx() -> RunContext:
    return RunContext(
        tenant_id=1, actor_user_id=9,
        task=TaskCard(tenant_id=1, assignee=AgentId.A3, goal="补全客户信息",
                      skill=SkillRef(skill_id="project.capture"),
                      budget=Budget(max_turns=6, max_total_tokens=10000),
                      trace_id="t"),
    )


def _runlog():
    from ai.runlog.recorder import RunRecorder

    events: list = []

    async def sink(ev):
        events.append(ev)

    rec = RunRecorder(tenant_id=1, run_id=77, trace_id="t", sink=sink, backend="shadow")
    return rec, events


def test_ask_user_suspends_run_and_records_event():
    rec, events = _runlog()
    calls = {"n": 0}

    async def fake_llm(**kw):
        calls["n"] += 1
        return _Res(tool_calls=[{
            "id": "q1", "type": "function",
            "function": {"name": "ask_user", "arguments": '{"question":"客户全称是？"}'},
        }])

    async def exec_tool(name, args):
        return {"ask_user": True, "question": "客户全称是？", "options": ["A 公司", "B 公司"],
                "allow_free_text": True, "timeout_s": 60}

    runner = MultiStepRunner(
        "a3_project", system_prompt="SYS",
        tools_spec=[{"type": "function", "function": {"name": "ask_user"}}],
        execute_tool=exec_tool, required_fields=["ok"], llm_call=fake_llm, runlog=rec)
    res = asyncio.run(runner.run(SkillRef(skill_id="project.capture"), _ctx()))
    assert res.suspended is True
    assert res.ok is False
    assert res.pending_question and res.pending_question["question"] == "客户全称是？"
    assert "等待用户回答" in (res.needs_human_reason or "")
    assert calls["n"] == 1  # 挂起后不再请求模型
    assert any(e.kind == "QUESTION_ASKED" for e in events)


def test_ask_user_limit_is_deterministic_without_execution():
    executed: list[str] = []
    turns = {"n": 0}

    async def fake_llm(**kw):
        turns["n"] += 1
        if turns["n"] == 1:
            return _Res(tool_calls=[{
                "id": "q3", "type": "function",
                "function": {"name": "ask_user", "arguments": '{"question":"再问一次？"}'},
            }])
        return _Res(content='{"ok": true, "citations": [{"ref": "x"}]}')

    async def exec_tool(name, args):
        executed.append(name)
        return {"ask_user": True, "question": "再问一次？"}

    runner = MultiStepRunner(
        "a3_project", system_prompt="SYS",
        tools_spec=[{"type": "function", "function": {"name": "ask_user"}}],
        execute_tool=exec_tool, required_fields=["ok"], llm_call=fake_llm,
        initial_ask_count=2)
    res = asyncio.run(runner.run(SkillRef(skill_id="project.capture"), _ctx()))
    assert executed == []  # 第 3 次提问不进入执行器
    assert res.ok is True
    assert (res.tool_calls or [])[0]["skipped"] == "ask_limit"
