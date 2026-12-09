"""W2.1 PydanticAI 适配器单测（打桩网关，不触网、不依赖真实模型）。"""
from __future__ import annotations

import asyncio

import pytest

import infra.llm_gateway as gw
from ai.runtime import AcceptanceSpec, AgentId, RunContext, SkillRef, TaskCard
from ai.runners.pydantic_ai_model import GatewayModel
from ai.runners.pydantic_ai_runner import PydanticAIRunner


class _Res:
    def __init__(self, content: str = "", tool_calls=None) -> None:
        self.content = content
        self.tool_calls = tool_calls or []
        self.degraded = False
        self.model = "test-model"
        self.tokens_in = 5
        self.tokens_out = 3
        self.trace_id = "trace"


def _ctx(require_citations: bool = True) -> RunContext:
    task = TaskCard(tenant_id=1, assignee=AgentId.A3, goal="补全线索",
                    skill=SkillRef(skill_id="lead.evaluate"),
                    acceptance=AcceptanceSpec(require_citations=require_citations),
                    trace_id="trace-pa")
    return RunContext(tenant_id=1, actor_user_id=9, task=task)


def test_gateway_model_maps_messages_and_parses(monkeypatch):
    captured: dict = {}

    async def fake_llm(**kw):
        captured.update(kw)
        return _Res(content='{"a": "x"}')

    monkeypatch.setattr(gw, "chat_completion", fake_llm)

    from pydantic_ai.messages import ModelRequest, SystemPromptPart, UserPromptPart
    from pydantic_ai.models import ModelRequestParameters

    model = GatewayModel(tenant_id=1, route_key="*.evaluate", agent_id="a3_project")
    req = ModelRequest(parts=[SystemPromptPart("SYS"), UserPromptPart("你好")])
    resp = asyncio.run(model.request([req], None, ModelRequestParameters()))

    assert captured["tenant_id"] == 1
    assert captured["route_key"] == "*.evaluate"
    assert [{m["role"]: m["content"]} for m in captured["messages"]] == [
        {"system": "SYS"}, {"user": "你好"}]
    # 响应转为 TextPart
    assert any(getattr(p, "content", None) == '{"a": "x"}' for p in resp.parts)


def test_pydantic_ai_runner_end_to_end_with_stub(monkeypatch):
    async def fake_llm(**kw):
        return _Res(content='{"a": "x", "citations": [{"ref": "doc:1"}]}')

    monkeypatch.setattr(gw, "chat_completion", fake_llm)

    model = GatewayModel(tenant_id=1, route_key="*.evaluate", agent_id="a3_project")
    runner = PydanticAIRunner("a3_project", system_prompt="SYS", model=model, required_fields=["a"])
    res = asyncio.run(runner.run(SkillRef(skill_id="lead.evaluate"), _ctx()))

    assert res.ok is True
    assert res.data and res.data["a"] == "x"
    assert res.citations and res.citations[0]["ref"] == "doc:1"


def test_gateway_model_converts_tool_calls(monkeypatch):
    async def fake_llm(**kw):
        return _Res(tool_calls=[{"id": "c1", "type": "function",
                                 "function": {"name": "lookup", "arguments": '{"id":1}'}}])

    monkeypatch.setattr(gw, "chat_completion", fake_llm)

    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.models import ModelRequestParameters

    model = GatewayModel(tenant_id=1, route_key="*.evaluate", agent_id="a3_project")
    resp = asyncio.run(model.request([ModelRequest(parts=[UserPromptPart("hi")])], None,
                                     ModelRequestParameters()))
    from pydantic_ai.messages import ToolCallPart
    tc = [p for p in resp.parts if isinstance(p, ToolCallPart)]
    assert tc and tc[0].tool_name == "lookup"
