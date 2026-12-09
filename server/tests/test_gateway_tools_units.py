"""W2.0 一级：网关非流式工具调用透传 + `tool_calls` 解析。

覆盖：
- `chat_completion(messages=..., tools=..., tool_choice=...)` 把三者透传进请求体；
- 响应里的 `choices[0].message.tool_calls` 被解析进 `LlmResult.tool_calls`；
- 向后兼容：仅 system+user 的老调用路径不变（由既有 fallback 测试覆盖）。

用 httpx.MockTransport 打桩（与 test_gateway_fallback_units 同法），不触网、不依赖 DB/模型。
"""
from __future__ import annotations

import asyncio
import json

import httpx

import ai.routes_registry as rr
import infra.llm_gateway as gw


def _endpoint(eid: str, **kw) -> dict:
    ep = {
        "endpoint_id": eid,
        "kind": "prod",
        "provider": "test",
        "ctx_window": 32768,
        "out_max": 2048,
        "capabilities": ["chat", "structured_json"],
        "serving": "local",
        "data_policy_fit": "cloud_allowed",
        "status": "active",
        "model": "test-model",
        "base_url": f"http://{eid}.test/v1",
        "data_class_max": 3,
        "tier": "local",
        "byok": False,
    }
    ep.update(kw)
    return ep


def test_tools_passthrough_and_tool_calls_parsed(monkeypatch):
    ep = _endpoint("ep_tools")
    monkeypatch.setattr(rr, "load_endpoints", lambda: [ep])
    monkeypatch.setattr(rr, "load_routes", lambda: (
        {"route_key": "router.classify", "requires": ["chat"], "candidates": ["ep_tools"]},
    ))

    async def _noop(**kw):
        return None

    monkeypatch.setattr(gw, "_preflight_budget", _noop)
    monkeypatch.setattr(gw, "_record_llm_call", _noop)

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.read()
        payload = {
            "choices": [{"message": {"content": None, "tool_calls": [
                {"id": "call_1", "type": "function",
                 "function": {"name": "crm.lead.read", "arguments": "{\"id\": 1}"}},
            ]}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2},
        }
        return httpx.Response(200, json=payload)

    real_client = httpx.AsyncClient

    class PatchedClient(real_client):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    res = asyncio.run(gw.chat_completion(
        tenant_id=1,
        route_key="router.classify",
        messages=[{"role": "user", "content": "read lead 1"}],
        tools=[{"type": "function", "function": {"name": "crm.lead.read", "parameters": {}}}],
        tool_choice="auto",
        kind="eval",
    ))

    # 响应解析
    assert res.tool_calls and res.tool_calls[0]["id"] == "call_1"
    assert res.tool_calls[0]["function"]["name"] == "crm.lead.read"
    assert res.content == ""  # content 为 None 时归一为空串

    # 请求透传
    body = json.loads(captured["body"])
    assert body["messages"][0]["content"] == "read lead 1"
    assert body["tools"][0]["function"]["name"] == "crm.lead.read"
    assert body["tool_choice"] == "auto"
