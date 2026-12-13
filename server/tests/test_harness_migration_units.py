"""W1 留痕补强单测（AI_HARNESS_MIGRATION_DESIGN §2）：HM4 死循环守卫 / HM5 失败 attempt /
HM6 请求快照 / HM9 流式中断定格——纯内存假体，不触网、不依赖 DB（记账与观测经 monkeypatch 捕获）。
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

import ai.routes_registry as rr
import infra.llm_gateway as gw
from ai.runlog.attempt_events import attach_token, detach_token
from ai.runlog.events import (
    KIND_LLM_ATTEMPT, KIND_LOOP_BREAK, KIND_REQUEST_HEADER, KIND_STREAM_INTERRUPTED,
)
from ai.runlog.fold import fold_events
from ai.runlog.recorder import InMemoryRunLog, RunRecorder
from ai.runtime import AgentId, Budget, RunContext, SkillRef, TaskCard
from ai.runners.multi_step import MultiStepRunner


# ── 通用假体 ────────────────────────────────────────────────────────────────

def _endpoint(eid: str, **kw) -> dict:
    ep = {
        "endpoint_id": eid, "kind": "prod", "provider": "test", "ctx_window": 32768,
        "out_max": 2048, "capabilities": ["chat", "structured_json", "streaming"],
        "serving": "local", "data_policy_fit": "cloud_allowed", "status": "active",
        "model": "test-model", "base_url": f"http://{eid}.test/v1", "data_class_max": 3,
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
    yield
    gw._reset_endpoint_health()


def _chat_response(content: str = "ok") -> httpx.Response:
    body = {"choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 4}}
    return httpx.Response(200, json=body)


class _Res:
    def __init__(self, *, content: str = "", tool_calls=None) -> None:
        self.content = content
        self.tool_calls = tool_calls or []
        self.degraded = False
        self.model = "test-model"
        self.tokens_in = 2
        self.tokens_out = 1
        self.trace_id = "trace"


def _ctx(max_turns: int = 8) -> RunContext:
    task = TaskCard(tenant_id=1, assignee=AgentId.A3, goal="goal",
                    skill=SkillRef(skill_id="project.capture"),
                    budget=Budget(max_turns=max_turns, max_total_tokens=100000),
                    trace_id="trace-ms")
    return RunContext(tenant_id=1, actor_user_id=9, task=task)


def _tool_call(cid: str, name: str, args: str = '{"id": 1}') -> dict:
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": args}}


# ── HM4：同参重复调用守卫 ───────────────────────────────────────────────────

def test_loop_guard_reminds_then_breaks():
    """≥3 次同参调用注入确定性提醒（零 token）；≥5 次熔断终止并落 LOOP_BREAK。"""
    async def fake_llm(**kw):
        return _Res(tool_calls=[_tool_call("c", "kb.search")])

    executed: list[tuple[str, dict]] = []

    async def exec_tool(name, args):
        executed.append((name, args))
        return {"ok": True, "result": {}}

    log = InMemoryRunLog()
    rec = RunRecorder(tenant_id=1, run_id=100, trace_id="t", sink=log, backend="shadow")
    runner = MultiStepRunner("a4_intel", system_prompt="SYS",
                             tools_spec=[{"type": "function", "function": {"name": "kb.search"}}],
                             execute_tool=exec_tool, llm_call=fake_llm, runlog=rec)
    res = asyncio.run(runner.run(SkillRef(skill_id="intel.collect"), _ctx(max_turns=8)))

    assert executed == [("kb.search", {"id": 1})] * 4  # 第 5 次同参调用在执行前被熔断拦截
    assert res.degraded is True
    assert res.needs_human_reason and "熔断" in res.needs_human_reason
    breaks = [e for e in log.events if e.kind == KIND_LOOP_BREAK]
    assert len(breaks) == 1 and breaks[0].payload["dup_count"] == 5


def test_loop_guard_injects_reminder_message():
    """提醒是确定性模板消息注入（不调模型、不采信模型自述）。"""
    seen_messages: list[list[dict]] = []

    async def fake_llm(**kw):
        seen_messages.append(list(kw.get("messages") or []))
        return _Res(tool_calls=[_tool_call("c", "kb.search")])

    async def exec_tool(name, args):
        return {"ok": True, "result": {}}

    runner = MultiStepRunner("a4_intel", system_prompt="SYS",
                             tools_spec=[{"type": "function", "function": {"name": "kb.search"}}],
                             execute_tool=exec_tool, llm_call=fake_llm)
    asyncio.run(runner.run(SkillRef(skill_id="s"), _ctx(max_turns=8)))
    reminders = [m for msgs in seen_messages for m in msgs
                 if m.get("role") == "system" and "[loop-guard]" in str(m.get("content"))]
    assert len(reminders) >= 1  # 第 3 次同参调用后注入
    assert "连续调用" in reminders[0]["content"]


# ── HM5/HM6：attempt 与请求快照经网关观测落 runlog ──────────────────────────

def test_gateway_emits_request_header_and_attempts(monkeypatch):
    """429 退避重试后成功：REQUEST_HEADER ×1 + LLM_ATTEMPT（retryable→ok）；折叠进诊断区。"""
    _patch_routing(monkeypatch, [_endpoint("ep_primary")])

    async def _noop(**kw):
        return None

    monkeypatch.setattr(gw, "_preflight_budget", _noop)
    monkeypatch.setattr(gw, "_record_llm_call", _noop)

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, json={"error": "rate"}, headers={"retry-after": "0"})
        return _chat_response("done")

    real_client = httpx.AsyncClient

    class PatchedClient(real_client):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    log = InMemoryRunLog()
    rec = RunRecorder(tenant_id=1, run_id=100, trace_id="t", sink=log, backend="shadow")
    token = attach_token(rec)
    try:
        result = asyncio.run(gw.chat_completion(tenant_id=1, route_key="*.evaluate",
                                                system="s", user_content="u", run_id=100))
    finally:
        detach_token(token)

    assert result.content == "done" and calls["n"] == 2
    kinds = [e.kind for e in log.events]
    assert kinds.count(KIND_REQUEST_HEADER) == 1
    assert kinds.count(KIND_LLM_ATTEMPT) == 2
    headers = [e.payload for e in log.events if e.kind == KIND_REQUEST_HEADER]
    assert headers[0]["route_key"] == "*.evaluate" and headers[0]["tool_schema_set_hash"]
    attempts = [e.payload for e in log.events if e.kind == KIND_LLM_ATTEMPT]
    assert [a["outcome"] for a in attempts] == ["retryable_error", "ok"]
    assert attempts[0]["error_class"] == "rate_limited"
    # 折叠：请求快照与 attempt 进 RunView 诊断区，且失败 attempt 标 degraded
    view = fold_events([e for e in log.events])
    assert len(view.request_headers) == 1 and len(view.llm_attempts) == 2


def test_observer_failure_does_not_break_business(monkeypatch):
    """观察者异常一律吞掉（shadow 语义）：留痕失败不得阻断业务调用。"""
    _patch_routing(monkeypatch, [_endpoint("ep_primary")])

    async def _noop(**kw):
        return None

    monkeypatch.setattr(gw, "_preflight_budget", _noop)
    monkeypatch.setattr(gw, "_record_llm_call", _noop)

    async def bad_observer(payload):
        raise RuntimeError("observer down")

    real_client = httpx.AsyncClient

    class PatchedClient2(real_client):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(lambda r: _chat_response("ok"))
            super().__init__(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient2)

    token = gw.set_attempt_observer(bad_observer)
    try:
        result = asyncio.run(gw.chat_completion(tenant_id=1, route_key="*.evaluate",
                                                system="s", user_content="u"))
    finally:
        gw.reset_attempt_observer(token)
    assert result.content == "ok"


# ── HM9：流式中断定格 ────────────────────────────────────────────────────────

def _sse_response(deltas: list[str]) -> httpx.Response:
    lines = ["data: " + json.dumps({"choices": [{"delta": {"content": d}}]}, ensure_ascii=False)
             for d in deltas]
    lines.append("data: [DONE]")
    return httpx.Response(200, content=("\n\n".join(lines) + "\n\n").encode(),
                          headers={"content-type": "text/event-stream"})


@pytest.mark.asyncio
async def test_stream_disconnect_records_delivered_prefix(monkeypatch):
    """客户端断开（aclose → GeneratorExit）：已交付前缀定格记账，token 缺失记 None 不填 0。"""
    _patch_routing(monkeypatch, [_endpoint("ep_primary")], route_key="chat.assistant")

    async def _noop(**kw):
        return None

    monkeypatch.setattr(gw, "_preflight_budget", _noop)
    recorded: list[dict] = []

    async def capture_record(**kw):
        recorded.append(kw)

    monkeypatch.setattr(gw, "_record_llm_call", capture_record)

    real_client = httpx.AsyncClient

    class PatchedClient(real_client):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(
                lambda r: _sse_response(["你", "好", "，世"]))
            super().__init__(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    log = InMemoryRunLog()
    rec = RunRecorder(tenant_id=1, run_id=100, trace_id="t", sink=log, backend="shadow")
    token = attach_token(rec)
    delivered = []
    agen = gw.stream_chat_completion(tenant_id=1, route_key="chat.assistant",
                                     system="s", user_content="u", run_id=100)
    try:
        async for ev in agen:
            if not ev.get("final"):
                delivered.append(ev["delta"])
                if len(delivered) == 3:
                    break  # 模拟客户端在第 3 个增量后断开
    finally:
        await agen.aclose()
        detach_token(token)

    assert delivered == ["你", "好", "，世"]
    assert len(recorded) == 1
    row = recorded[0]
    assert row["interrupted"] is True
    assert row["delivered_chars"] == len("你好，世")
    assert row["tokens_in"] is None and row["tokens_out"] is None  # 缺失记 None 不填 0
    assert row["cost_num"] is None
    interrupts = [e for e in log.events if e.kind == KIND_STREAM_INTERRUPTED]
    assert len(interrupts) == 1 and interrupts[0].payload["delivered_chars"] == len("你好，世")


@pytest.mark.asyncio
async def test_stream_normal_completion_records_not_interrupted(monkeypatch):
    """正常完成：interrupted=False、delivered_chars=完整内容；无 STREAM_INTERRUPTED 事件。"""
    _patch_routing(monkeypatch, [_endpoint("ep_primary")], route_key="chat.assistant")

    async def _noop(**kw):
        return None

    monkeypatch.setattr(gw, "_preflight_budget", _noop)
    recorded: list[dict] = []

    async def capture_record(**kw):
        recorded.append(kw)

    monkeypatch.setattr(gw, "_record_llm_call", capture_record)

    real_client = httpx.AsyncClient

    class PatchedClient(real_client):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(
                lambda r: _sse_response(["你", "好"]))
            super().__init__(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    log = InMemoryRunLog()
    rec = RunRecorder(tenant_id=1, run_id=100, trace_id="t", sink=log, backend="shadow")
    token = attach_token(rec)
    try:
        async for _ev in gw.stream_chat_completion(tenant_id=1, route_key="chat.assistant",
                                                   system="s", user_content="u", run_id=100):
            pass
    finally:
        detach_token(token)

    assert len(recorded) == 1
    assert recorded[0]["interrupted"] is False
    assert recorded[0]["delivered_chars"] == 2
    assert not [e for e in log.events if e.kind == KIND_STREAM_INTERRUPTED]
