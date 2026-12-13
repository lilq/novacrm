"""CC5 工具调度单测：分组、顺序、兄弟中止、写工具独占（无 DB/网络）。"""
from __future__ import annotations

import asyncio
import time

from ai.runners.multi_step import MultiStepRunner
from ai.runtime import AgentId, Budget, RunContext, SkillRef, TaskCard
from ai.tools.scheduler import (ScheduledCall, build_batches, execute_batch,
                                resolve_parallel_mode)
from ai.tools.spec import ToolPermDenied, ToolUpstream

SAFE = {"artifact.get", "skill.load", "kb.search"}
WRITE = {"crm.opportunity.update"}


def _is_safe(name: str) -> bool:
    return name in SAFE


def test_build_batches_never_puts_write_in_parallel_group():
    calls = [ScheduledCall("1", "artifact.get", {}), ScheduledCall("2", "skill.load", {}),
             ScheduledCall("3", "crm.opportunity.update", {}), ScheduledCall("4", "kb.search", {})]
    batches = build_batches(calls, _is_safe)
    assert [(b.mode, b.indexes) for b in batches] == [
        ("parallel", (0, 1)), ("serial", (2,)), ("parallel", (3,))]
    for b in batches:
        if b.mode == "parallel":
            assert not any(calls[i].name in WRITE for i in b.indexes)


def test_parallel_mode_normalization():
    assert resolve_parallel_mode(True) == "on"
    assert resolve_parallel_mode("shadow") == "shadow"
    assert resolve_parallel_mode("off") == "off"
    assert resolve_parallel_mode(None, env_default="on") == "on"


def test_execute_batch_preserves_order_and_runs_concurrently():
    barrier = {"started": 0}
    both = asyncio.Event()

    async def execute(name, args):
        barrier["started"] += 1
        if barrier["started"] == 2:
            both.set()
        await asyncio.wait_for(both.wait(), timeout=1.0)
        return {"ok": True, "result": {"name": name}}

    calls = [ScheduledCall("c1", "artifact.get", {}), ScheduledCall("c2", "skill.load", {})]
    started = time.monotonic()
    outcomes, batches = asyncio.run(execute_batch(
        calls, execute=execute, is_safe=_is_safe, parallel=True, max_parallel=2))
    elapsed = time.monotonic() - started
    assert elapsed < 1.0
    assert [o.raw["result"]["name"] for o in outcomes] == ["artifact.get", "skill.load"]
    assert [b.mode for b in batches] == ["parallel"]


def test_shadow_executes_serially_but_still_reports_groups():
    order: list[str] = []

    async def execute(name, args):
        order.append(name)
        return {"ok": True, "result": {}}

    calls = [ScheduledCall("c1", "artifact.get", {}), ScheduledCall("c2", "skill.load", {})]
    _outcomes, batches = asyncio.run(execute_batch(
        calls, execute=execute, is_safe=_is_safe, parallel=False))
    assert order == ["artifact.get", "skill.load"]
    assert [(b.mode, len(b.indexes)) for b in batches] == [("parallel", 2)]


def test_upstream_failure_aborts_unstarted_siblings_only():
    started: list[str] = []

    async def execute(name, args):
        started.append(name)
        if name == "artifact.get":
            raise ToolUpstream("upstream down")
        return {"ok": True, "result": {"name": name}}

    calls = [ScheduledCall("c1", "artifact.get", {}), ScheduledCall("c2", "skill.load", {}),
             ScheduledCall("c3", "kb.search", {})]
    outcomes, _ = asyncio.run(execute_batch(
        calls, execute=execute, is_safe=_is_safe, parallel=True, max_parallel=1))
    assert outcomes[0].exception is not None
    assert outcomes[1].aborted is True and outcomes[2].aborted is True
    assert started == ["artifact.get"]  # 兄弟未开始即中止


def test_denial_does_not_abort_siblings():
    async def execute(name, args):
        if name == "artifact.get":
            raise ToolPermDenied("denied", reason_code="POLICY.TAINT", hint="需人工复核")
        return {"ok": True, "result": {"name": name}}

    calls = [ScheduledCall("c1", "artifact.get", {}), ScheduledCall("c2", "skill.load", {})]
    outcomes, _ = asyncio.run(execute_batch(
        calls, execute=execute, is_safe=_is_safe, parallel=True, max_parallel=2))
    assert outcomes[0].denied is True
    assert outcomes[1].aborted is False and outcomes[1].raw["ok"] is True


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
        task=TaskCard(tenant_id=1, assignee=AgentId.A3, goal="并行查询",
                      skill=SkillRef(skill_id="project.capture"),
                      budget=Budget(max_turns=4, max_total_tokens=10000),
                      trace_id="t"),
    )


def test_multistep_parallel_reads_and_ordered_tool_messages():
    seen_meta: list[dict | None] = []
    barrier = {"started": 0}
    both = asyncio.Event()

    async def fake_llm(**kw):
        seen_meta.append(kw.get("request_meta"))
        if len(seen_meta) == 1:
            return _Res(tool_calls=[
                {"id": "c1", "type": "function",
                 "function": {"name": "artifact.get", "arguments": '{"file_ref":"a"}'}},
                {"id": "c2", "type": "function",
                 "function": {"name": "skill.load", "arguments": '{"skill_id":"s"}'}},
            ])
        return _Res(content='{"ok": true, "citations": [{"ref": "x"}]}')

    async def exec_tool(name, args):
        barrier["started"] += 1
        if barrier["started"] == 2:
            both.set()
        await asyncio.wait_for(both.wait(), timeout=1.0)
        return {"ok": True, "result": {"tool": name}}

    runner = MultiStepRunner(
        "a3_project", system_prompt="SYS",
        tools_spec=[{"type": "function", "function": {"name": "artifact.get"}},
                    {"type": "function", "function": {"name": "skill.load"}}],
        execute_tool=exec_tool, required_fields=["ok"], llm_call=fake_llm,
        parallel_mode="on")
    res = asyncio.run(runner.run(SkillRef(skill_id="project.capture"), _ctx()))
    assert res.ok is True
    assert seen_meta[1]["scheduler_mode"] == "parallel"
    assert seen_meta[1]["parallel_group_sizes"] == [2]
    tool_msgs = [tc for tc in res.tool_calls or []]
    assert [t["tool"] for t in tool_msgs] == ["artifact.get", "skill.load"]


def test_multistep_plan_mode_blocks_write_tool():
    seen: list[str] = []

    async def fake_llm(**kw):
        if not seen:
            seen.append("first")
            return _Res(tool_calls=[{
                "id": "w1", "type": "function",
                "function": {"name": "crm.opportunity.update", "arguments": '{"opp_id":1}'},
            }])
        return _Res(content='{"ok": true, "citations": [{"ref": "x"}]}')

    async def exec_tool(name, args):
        raise AssertionError("计划模式写工具不得进入执行器")

    runner = MultiStepRunner(
        "a3_project", system_prompt="SYS",
        tools_spec=[{"type": "function", "function": {"name": "crm.opportunity.update"}}],
        execute_tool=exec_tool, required_fields=["ok"], llm_call=fake_llm,
        plan_mode=True)
    res = asyncio.run(runner.run(SkillRef(skill_id="project.capture"), _ctx()))
    traces = res.tool_calls or []
    assert traces and traces[0]["skipped"] == "plan_write_forbidden"
