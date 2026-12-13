"""CC8 拒绝原因回传 / 拒设计数熔断单测。"""
from __future__ import annotations

import asyncio

import pytest

from ai.runtime import AgentId, Budget, RunContext, SkillRef, TaskCard
from ai.runners.multi_step import MultiStepRunner
from ai.tools.registry import ToolCallContext, get_registry
from ai.tools.spec import ToolPermDenied


def test_policy_denial_carries_reason_code_and_hint():
    reg = get_registry()
    ctx = ToolCallContext(run_id=1, tenant_id=1, user_id=1, permissions={})
    with pytest.raises(ToolPermDenied) as ei:
        asyncio.run(reg.call(ctx, "crm.lead.read", {"lead_id": "1"}))
    assert ei.value.reason_code
    assert ei.value.hint


def test_skill_whitelist_denial_carries_hint():
    reg = get_registry()
    ctx = ToolCallContext(run_id=2, tenant_id=1, user_id=1,
                          permissions={"*": ["*"]},
                          skill_tools_allow={"other.tool"})
    with pytest.raises(ToolPermDenied) as ei:
        asyncio.run(reg.call(ctx, "crm.lead.read", {"lead_id": "1"}))
    assert ei.value.reason_code == "SKILL.TOOL_NOT_ALLOWED"
    assert "白名单" in (ei.value.hint or "")


def test_multistep_breaks_after_denial_budget():
    class _Res:
        def __init__(self, n: int):
            self.content = ""
            self.tool_calls = [{
                "id": f"c{n}", "type": "function",
                "function": {"name": "crm.lead.read", "arguments": f'{{"lead_id":"{n}"}}'},
            }]
            self.degraded = False
            self.model = "m"
            self.tokens_in = 1
            self.tokens_out = 1

    seen_messages: list[list[dict]] = []
    counter = {"n": 0}

    async def fake_llm(**kw):
        counter["n"] += 1
        seen_messages.append(list(kw.get("messages") or []))
        return _Res(counter["n"])

    async def exec_tool(name, args):
        raise ToolPermDenied("denied by test", reason_code="PERM_DENIED",
                             hint="缺少权限，请走审批")

    ctx = RunContext(
        tenant_id=1, actor_user_id=9,
        task=TaskCard(tenant_id=1, assignee=AgentId.A3, goal="x",
                      skill=SkillRef(skill_id="project.capture"),
                      budget=Budget(max_turns=12, max_total_tokens=100000),
                      trace_id="t"),
    )
    runner = MultiStepRunner("a3_project", system_prompt="SYS",
                             tools_spec=[{"type": "function", "function": {"name": "crm.lead.read"}}],
                             execute_tool=exec_tool, llm_call=fake_llm)
    res = asyncio.run(runner.run(SkillRef(skill_id="project.capture"), ctx))
    assert res.ok is False
    assert res.degraded is True
    assert "权限拒绝超限" in (res.needs_human_reason or "")
    assert any("[permission-denied]" in str(m.get("content"))
               for msgs in seen_messages for m in msgs)
