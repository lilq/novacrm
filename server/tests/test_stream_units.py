"""流式网关单测（A-05）：首字真值 / 治理先于首字 / final 汇总帧 / local_only 断言。"""
from __future__ import annotations

import json

import httpx
import pytest

from ai.contracts import ContractError
from ai.routes_registry import RouteError
from infra.llm_gateway import stream_chat_completion


def _sse_response(deltas: list[str], usage: dict | None = None) -> httpx.Response:
    """构造 OpenAI 兼容 SSE 响应体。"""
    lines = []
    for d in deltas:
        lines.append("data: " + json.dumps({"choices": [{"delta": {"content": d}}]}, ensure_ascii=False))
    if usage:
        lines.append("data: " + json.dumps({"choices": [], "usage": usage}))
    lines.append("data: [DONE]")
    return httpx.Response(200, content=("\n\n".join(lines) + "\n\n").encode(),
                          headers={"content-type": "text/event-stream"})


@pytest.fixture()
def sse_client(monkeypatch):
    """注入 MockTransport 的 AsyncClient 替身（网关硬编码构造参数，包装而不是改生产签名）。"""
    holder: dict = {"handler": None}

    real_client = httpx.AsyncClient

    class PatchedClient(real_client):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    def handler(request: httpx.Request) -> httpx.Response:
        return holder["handler"](request)

    def install(fn):
        holder["handler"] = fn
        monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    return install


@pytest.mark.asyncio
async def test_stream_first_token_is_true_value(sse_client):
    """首字真值：first_token_ms ≤ latency_ms 且在首帧即产生（非流式的「首字≈总时延」假象不再出现）。"""
    sse_client(lambda req: _sse_response(["你好", "，世界"], usage={"prompt_tokens": 10, "completion_tokens": 4}))
    events = []
    async for ev in stream_chat_completion(tenant_id=0, route_key="chat.assistant",
                                           system="s", user_content="u"):
        events.append(ev)
    deltas = [e for e in events if not e.get("final")]
    final = events[-1]
    assert [e["delta"] for e in deltas] == ["你好", "，世界"]
    assert final["final"] is True
    assert final["content"] == "你好，世界"
    assert final["tokens_out"] == 4
    # 首字真值三重断言：≥0（mock 环境亚毫秒合法）、≤总时延、与 deltas[0] 事件携带值一致
    ft = final["first_token_ms"]
    assert 0 <= ft <= final["latency_ms"]
    assert deltas[0]["first_token_ms"] == ft


@pytest.mark.asyncio
async def test_governance_before_first_token(sse_client):
    """治理先于首字：路由非法时在产出任何 delta 之前抛错（一个 delta 都不落）。"""
    got: list[dict] = []
    with pytest.raises(RouteError):
        async for ev in stream_chat_completion(tenant_id=0, route_key="chat.nonsense",
                                               system="s", user_content="u"):
            got.append(ev)
    assert got == [], "非法路由不应产出任何增量"


@pytest.mark.asyncio
async def test_local_only_serving_rejected_before_stream(sse_client):
    """local_only 租户 × 非 local 端点：流式路径同样 fail-closed（G2-4），且零 delta。"""
    got: list[dict] = []
    with pytest.raises(ContractError):
        async for ev in stream_chat_completion(tenant_id=0, route_key="chat.assistant",
                                               system="s", user_content="u", require_serving="cloud"):
            got.append(ev)
    assert got == []


@pytest.mark.asyncio
async def test_route_key_required():
    """流式出口只收路由键：route_key=None 在首个 delta 前被路由器拒（无 endpoint_id 逃生口）。"""
    with pytest.raises(RouteError):
        await stream_chat_completion(tenant_id=0, system="s", user_content="u",
                                     route_key=None).__anext__()
