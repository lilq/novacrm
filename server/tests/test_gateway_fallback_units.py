"""网关多端点 fallback / 熔断 / 密级闸（替代 LiteLLM 所需能力的回归）。

背景（BUILD_DECISIONS ADR-048）：不引入 LiteLLM，网关自研；但「多模型切换」是真实需求
（本地 llama-server / vLLM + 云 API），因此补齐 LiteLLM 原本提供的三件事：
1) 候选端点按序 fallback（能力门 + 密级门 + serving 约束不放松）；
2) 连续失败熔断，冷却期内跳过该端点；
3) 每次调用的降级归因（llm_calls.degraded / degraded_reason）。
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

import ai.routes_registry as rr
import infra.llm_gateway as gw
from ai.routes_registry import RouteError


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
    }
    ep.update(kw)
    return ep


def _patch_routing(monkeypatch, endpoints: list[dict], route_key: str = "*.evaluate") -> None:
    monkeypatch.setattr(rr, "load_endpoints", lambda: endpoints)
    monkeypatch.setattr(rr, "load_routes", lambda: (
        {"route_key": route_key, "requires": ["chat"],
         "candidates": [e["endpoint_id"] for e in endpoints]},
    ))


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    gw._reset_endpoint_health()

    async def _noop(**kw):
        return None

    monkeypatch.setattr(gw, "_preflight_budget", _noop)
    monkeypatch.setattr(gw, "_record_llm_call", _noop)
    yield
    gw._reset_endpoint_health()


def test_kill_switch_blocks_gateway_calls(monkeypatch):
    """网关步骤 0：kill switch 开启时任何调用（含后台管道）都不得触达模型。"""
    _patch_routing(monkeypatch, [_endpoint("ep_primary")])

    async def resolver(tenant_id, key):
        return key == "ff_kill_switch"

    monkeypatch.setattr(gw, "_flag_resolver", resolver)
    with pytest.raises(gw.LlmUnavailable) as exc:
        asyncio.run(gw.chat_completion(tenant_id=1, route_key="*.evaluate",
                                       system="s", user_content="u"))
    assert "KILL.RUNNING" in str(exc.value)


def test_chat_falls_back_to_next_candidate(monkeypatch):
    """主候选不可用 → 自动切下一候选，成功调用标记 degraded 并记录原因。"""
    _patch_routing(monkeypatch, [_endpoint("ep_primary"), _endpoint("ep_backup")])
    calls: list[str] = []

    async def fake_call(**kw):
        calls.append(kw["endpoint_id"])
        if kw["endpoint_id"] == "ep_primary":
            raise gw.LlmUnavailable("primary down")
        return gw.LlmResult(content="ok", run_id=1, endpoint_id=kw["endpoint_id"], model="m",
                            tokens_in=1, tokens_out=1, latency_ms=1,
                            degraded=kw["degraded"], degraded_reason=kw["degraded_reason"])

    monkeypatch.setattr(gw, "_chat_call", fake_call)
    result = asyncio.run(gw.chat_completion(tenant_id=1, route_key="*.evaluate",
                                            system="s", user_content="u"))
    assert calls == ["ep_primary", "ep_backup"]
    assert result.endpoint_id == "ep_backup"
    assert result.degraded is True
    assert "ep_primary" in (result.degraded_reason or "")


def test_circuit_opens_after_three_failures(monkeypatch):
    """连续 3 次失败 → 端点熔断；冷却期内不再发起调用（全挂即失败，不伪造成功）。"""
    _patch_routing(monkeypatch, [_endpoint("ep_only")])
    attempts: list[int] = []

    async def fake_call(**kw):
        attempts.append(1)
        raise gw.LlmUnavailable("down")

    monkeypatch.setattr(gw, "_chat_call", fake_call)
    for _ in range(3):
        with pytest.raises(gw.LlmUnavailable):
            asyncio.run(gw.chat_completion(tenant_id=1, route_key="*.evaluate",
                                           system="s", user_content="u"))
    assert len(attempts) == 3
    with pytest.raises(gw.LlmUnavailable) as exc:
        asyncio.run(gw.chat_completion(tenant_id=1, route_key="*.evaluate",
                                       system="s", user_content="u"))
    assert len(attempts) == 3, "熔断期内不得再发起 HTTP 调用"
    assert "circuit_open" in str(exc.value)


def test_data_class_gate_skips_low_endpoint(monkeypatch):
    """L3 调用跳过 data_class_max=L2 的端点；L4 时全部候选超限 → fail-closed。"""
    _patch_routing(monkeypatch, [
        _endpoint("ep_low", data_class_max=2),
        _endpoint("ep_high", data_class_max=3),
    ])
    seen: list[str] = []

    async def fake_call(**kw):
        seen.append(kw["endpoint_id"])
        return gw.LlmResult(content="ok", run_id=1, endpoint_id=kw["endpoint_id"], model="m",
                            tokens_in=1, tokens_out=1, latency_ms=1,
                            degraded=kw["degraded"], degraded_reason=kw["degraded_reason"])

    monkeypatch.setattr(gw, "_chat_call", fake_call)
    result = asyncio.run(gw.chat_completion(tenant_id=1, route_key="*.evaluate",
                                            system="s", user_content="u", call_data_class=3))
    assert seen == ["ep_high"]
    assert result.endpoint_id == "ep_high"

    with pytest.raises(RouteError, match="无满足密级的端点"):
        asyncio.run(gw.chat_completion(tenant_id=1, route_key="*.evaluate",
                                       system="s", user_content="u", call_data_class=4))


def test_api_key_env_per_endpoint(monkeypatch):
    """多云端点各自密钥：端点声明 api_key_env，避免只能共用一个 NOVA_LLM_CLOUD_KEY。"""
    monkeypatch.setenv("NOVA_TEST_CLOUD_KEY", "sk-test")
    assert gw._llm_api_key({"kind": "prod", "api_key_env": "NOVA_TEST_CLOUD_KEY"}) == "sk-test"
    # 未声明时回退默认变量（未设置 = 空串，由上游 401 触发 fallback/告警）
    assert gw._llm_api_key({"kind": "prod"}) == ""


def _sse(content: str, usage: dict | None = None) -> bytes:
    lines = ["data: " + json.dumps({"choices": [{"delta": {"content": content}}]}, ensure_ascii=False)]
    if usage:
        lines.append("data: " + json.dumps({"choices": [], "usage": usage}))
    lines.append("data: [DONE]")
    return ("\n\n".join(lines) + "\n\n").encode()


def test_stream_falls_back_before_first_token(monkeypatch):
    """流式首帧前失败 → 切下一候选；末帧带 degraded 标记。"""
    _patch_routing(monkeypatch, [
        _endpoint("ep_a", base_url="http://a.test/v1"),
        _endpoint("ep_b", base_url="http://b.test/v1"),
    ], route_key="chat.assistant")

    real_client = httpx.AsyncClient

    class PatchedClient(real_client):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    def handler(request: httpx.Request) -> httpx.Response:
        if "a.test" in str(request.url):
            return httpx.Response(500, content=b"boom")
        return httpx.Response(200, content=_sse("你好", {"prompt_tokens": 3, "completion_tokens": 2}),
                              headers={"content-type": "text/event-stream"})

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    async def collect():
        return [ev async for ev in gw.stream_chat_completion(
            tenant_id=1, route_key="chat.assistant", system="s", user_content="u")]

    events = asyncio.run(collect())
    deltas = [e["delta"] for e in events if not e.get("final")]
    final = events[-1]
    assert deltas == ["你好"]
    assert final["endpoint_id"] == "ep_b"
    assert final["degraded"] is True
    assert "ep_a" in (final["degraded_reason"] or "")


def test_stream_does_not_switch_after_first_delta(monkeypatch):
    """已输出增量后中断 → 不换端点（AI_DESIGN §8.4.3），直接抛错由调用方标 partial。"""
    _patch_routing(monkeypatch, [
        _endpoint("ep_a", base_url="http://a.test/v1"),
        _endpoint("ep_b", base_url="http://b.test/v1"),
    ], route_key="chat.assistant")

    hits: list[str] = []

    class BrokenStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices": [{"delta": {"content": "hi"}}]}\n\n'
            raise httpx.ReadError("broken mid-stream")

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        return httpx.Response(200, stream=BrokenStream(),
                              headers={"content-type": "text/event-stream"})

    real_client = httpx.AsyncClient

    class PatchedClient(real_client):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    async def collect():
        return [ev async for ev in gw.stream_chat_completion(
            tenant_id=1, route_key="chat.assistant", system="s", user_content="u")]

    with pytest.raises(gw.LlmUnavailable, match="同一 turn 不允许换端点"):
        asyncio.run(collect())
    assert len(hits) == 1, "首帧后不得再请求备用端点"
