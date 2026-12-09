"""W2.0 二级：流式 `delta.tool_calls` 累积与末帧输出（不触网，MockTransport 构造 SSE）。"""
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
        "capabilities": ["chat", "structured_json", "streaming"],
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


def _sse_tool_calls() -> bytes:
    lines = [
        "data: " + json.dumps({"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "c1", "function": {"name": "lookup", "arguments": "{\"id\":"}}]}}]}),
        "data: " + json.dumps({"choices": [{"delta": {"tool_calls": [
            {"index": 0, "function": {"arguments": "1}"}}]}}]}),
        "data: " + json.dumps({"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}),
        "data: [DONE]",
    ]
    return ("\n\n".join(lines) + "\n\n").encode()


def test_stream_accumulates_tool_calls(monkeypatch):
    monkeypatch.setenv("NOVA_EVAL_MODE", "1")  # kind=eval，跳过 accrue
    monkeypatch.setattr(rr, "load_endpoints", lambda: [_endpoint("ep_s")])
    monkeypatch.setattr(rr, "load_routes", lambda: (
        {"route_key": "chat.assistant", "requires": ["chat", "streaming"], "candidates": ["ep_s"]},
    ))

    async def _noop(**kw):
        return None

    monkeypatch.setattr(gw, "_preflight_budget", _noop)
    monkeypatch.setattr(gw, "_record_llm_call", _noop)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_sse_tool_calls(),
                              headers={"content-type": "text/event-stream"})

    real_client = httpx.AsyncClient

    class PatchedClient(real_client):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    async def collect():
        return [ev async for ev in gw.stream_chat_completion(
            tenant_id=1, route_key="chat.assistant",
            messages=[{"role": "user", "content": "use tool"}],
            tools=[{"type": "function", "function": {"name": "lookup"}}], tool_choice="auto")]

    events = asyncio.run(collect())
    final = events[-1]
    assert final["final"] is True
    assert final["tool_calls"] and final["tool_calls"][0]["id"] == "c1"
    assert final["tool_calls"][0]["function"]["name"] == "lookup"
    assert final["tool_calls"][0]["function"]["arguments"] == '{"id":1}'
