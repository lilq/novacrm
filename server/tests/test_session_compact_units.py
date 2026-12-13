"""HM10 LLM 压缩单测（默认 off；shadow/on 语义）——纯内存假体，不依赖 DB/真模型。"""
from __future__ import annotations

import asyncio

import pytest

from ai.runlog import session_compact as sc
from ai.runlog.session_recorder import KIND_SESSION_SUMMARY, SessionEventRecorder


class _FakeRecorder:
    """最小 recorder 替身：load_events/append 走内存。"""

    def __init__(self, events):
        self._events = list(events)
        self.appended: list[tuple[str, dict]] = []
        self.session_id = "s-test"

    async def load_events(self):
        return list(self._events)

    async def append(self, kind, payload, **kw):
        self.appended.append((kind, payload))
        return (kind, payload)

    async def compact_if_needed(self, **kw):
        return None  # off 路径在单测中不触发（事件数不足）


def _events(n_msgs: int):
    from ai.runlog.session_recorder import KIND_ASSISTANT_MESSAGE, KIND_USER_MESSAGE, SessionEvent

    events = []
    seq = 0
    for i in range(n_msgs):
        seq += 1
        events.append(SessionEvent(seq=seq, tenant_id=1, membership_id=1, session_id="s",
                                   kind=KIND_USER_MESSAGE,
                                   payload={"role": "user", "content": f"诉求 {i}，预算 50 万 {i}",
                                            "ts": "t"}, ts=None))
        seq += 1
        events.append(SessionEvent(seq=seq, tenant_id=1, membership_id=1, session_id="s",
                                   kind=KIND_ASSISTANT_MESSAGE,
                                   payload={"role": "assistant", "content": f"答复 {i}", "ts": "t"},
                                   ts=None))
    return events


def test_number_recall_metric():
    assert sc._number_recall("预算 50 万，工期 3 天", "预算 50 万") == (1, 2)
    assert sc._number_recall("无数字", "x") == (0, 0)


def test_off_backend_keeps_deterministic(monkeypatch):
    monkeypatch.setenv("NOVA_SUMMARIZE_BACKEND", "off")
    rec = _FakeRecorder(_events(45))

    async def _flag(t, k):
        return None

    ev = asyncio.run(sc.maybe_compact(rec, tenant_id=1, flag_reader=_flag))
    assert ev is None  # off + 事件足够 → 走 recorder.compact_if_needed（假体返回 None）
    assert rec.appended == []


def test_shadow_writes_deterministic_live_and_llm_only_to_metrics(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_SUMMARIZE_BACKEND", "shadow")
    monkeypatch.setattr(sc, "METRICS_PATH", tmp_path / "shadow.jsonl")
    rec = _FakeRecorder(_events(45))

    async def _flag(t, k):
        return "shadow"

    async def fake_llm(**kw):
        class R:
            content = "诉求摘要：预算 50 万"
        return R()

    import infra.llm_gateway as gw

    monkeypatch.setattr(gw, "chat_completion", fake_llm)
    ev = asyncio.run(sc.maybe_compact(rec, tenant_id=1, flag_reader=_flag))
    assert ev is not None
    kind, payload = rec.appended[-1]
    assert kind == KIND_SESSION_SUMMARY and payload["producer"] == "deterministic"
    metrics = (tmp_path / "shadow.jsonl").read_text(encoding="utf-8").strip().splitlines()
    entry = __import__("json").loads(metrics[-1])
    assert entry["backend"] == "shadow"
    assert entry["llm_chars"] > 0 and entry["number_recall_llm"] is not None
    assert entry["number_recall_det"] is not None and entry["llm_latency_ms"] >= 0


def test_on_backend_uses_llm_summary_with_fallback(monkeypatch):
    monkeypatch.setenv("NOVA_SUMMARIZE_BACKEND", "on")
    rec = _FakeRecorder(_events(45))

    async def _flag(t, k):
        return "on"

    async def fake_llm_ok(**kw):
        class R:
            content = "LLM 要点摘要"
        return R()

    async def fake_llm_boom(**kw):
        raise RuntimeError("endpoint down")

    import infra.llm_gateway as gw

    monkeypatch.setattr(gw, "chat_completion", fake_llm_ok)
    ev = asyncio.run(sc.maybe_compact(rec, tenant_id=1, flag_reader=_flag))
    assert rec.appended[-1][1]["producer"] == "llm"
    assert rec.appended[-1][1]["summary"] == "LLM 要点摘要"

    rec2 = _FakeRecorder(_events(45))
    monkeypatch.setattr(gw, "chat_completion", fake_llm_boom)
    asyncio.run(sc.maybe_compact(rec2, tenant_id=1, flag_reader=_flag))
    kind, payload = rec2.appended[-1]
    assert kind == KIND_SESSION_SUMMARY and payload["producer"] == "deterministic"
    assert payload.get("llm_fallback") is True  # 失败回落确定性摘要（不留空摘要）
