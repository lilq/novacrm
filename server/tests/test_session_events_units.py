"""HM1 会话事件流单测（纯函数部分）：派生/遮蔽/fork 继承/摘要——不依赖 DB/Valkey。"""
from __future__ import annotations

from datetime import UTC, datetime

from ai.runlog.session_fold import (
    append_pair, build_deterministic_summary, derive_messages,
)
from ai.runlog.session_recorder import (
    KIND_ASSISTANT_MESSAGE, KIND_SESSION_FORK, KIND_SESSION_SUMMARY, KIND_SYSTEM_NOTE,
    KIND_USER_MESSAGE, SessionEvent,
)

T0 = datetime(2026, 12, 13, 10, 0, 0, tzinfo=UTC)


def _ev(seq: int, kind: str, payload: dict) -> SessionEvent:
    return SessionEvent(seq=seq, tenant_id=1, membership_id=2, session_id="s1",
                        kind=kind, payload=payload, ts=T0)


def test_derive_messages_basic_order():
    events = [
        _ev(1, KIND_USER_MESSAGE, {"role": "user", "content": "你好", "ts": "t1"}),
        _ev(2, KIND_ASSISTANT_MESSAGE, {"role": "assistant", "content": "你好，需要什么帮助？", "ts": "t2"}),
        _ev(3, KIND_USER_MESSAGE, {"role": "user", "content": "查一下商机", "ts": "t3"}),
    ]
    view = derive_messages(events)
    assert [m["role"] for m in view.messages] == ["user", "assistant", "user"]
    assert view.messages[2]["content"] == "查一下商机"
    assert view.event_count == 3 and view.updated_at == "t3"
    assert view.record()["messages"] == view.messages


def test_derive_shadows_compacted_range_but_keeps_events():
    """压缩 = 遮蔽不删除：summary 区间内的旧消息不再出现，但事件仍在（event_count 不减）。"""
    events = [
        _ev(1, KIND_USER_MESSAGE, {"role": "user", "content": "旧话题一", "ts": "t1"}),
        _ev(2, KIND_ASSISTANT_MESSAGE, {"role": "assistant", "content": "旧答复", "ts": "t2"}),
        _ev(3, KIND_SESSION_SUMMARY, {"summary": "更早对话摘要：旧话题", "producer": "deterministic",
                                      "shadowed": {"start_seq": 1, "end_seq": 2}}),
        _ev(4, KIND_USER_MESSAGE, {"role": "user", "content": "新话题", "ts": "t4"}),
    ]
    view = derive_messages(events)
    assert view.event_count == 4 and view.shadowed_count == 2
    assert [m["content"] for m in view.messages] == ["新话题"]
    assert "旧话题" in view.summary


def test_derive_excludes_attempts_and_fork_markers():
    events = [
        _ev(1, KIND_USER_MESSAGE, {"role": "user", "content": "q", "ts": "t1"}),
        _ev(2, "ASSISTANT_ATTEMPT", {"role": "assistant", "content": "失败的生成不进历史", "ts": "t2"}),
        _ev(3, KIND_SESSION_FORK, {"forked_from": "s0", "at_seq": 1}),
        _ev(4, KIND_ASSISTANT_MESSAGE, {"role": "assistant", "content": "a", "ts": "t4"}),
    ]
    view = derive_messages(events)
    assert [m["content"] for m in view.messages] == ["q", "a"]


def test_derive_fork_inherited_prefix_replays():
    """fork 子会话：inherited 前缀 + SESSION_FORK 标记 → 派生历史与原会话前缀一致。"""
    prefix = [
        _ev(1, KIND_USER_MESSAGE, {"role": "user", "content": "报价方案 A？", "ts": "t1"}),
        _ev(2, KIND_ASSISTANT_MESSAGE, {"role": "assistant", "content": "方案 A 是……", "ts": "t2"}),
    ]
    child = [SessionEvent(seq=e.seq, tenant_id=e.tenant_id, membership_id=e.membership_id,
                          session_id="s-child", kind=e.kind,
                          payload={**e.payload, "inherited": True}, ts=e.ts)
             for e in prefix]
    child.append(_ev(3, KIND_SESSION_FORK, {"forked_from": "s1", "at_seq": 2}))
    child.append(_ev(4, KIND_USER_MESSAGE, {"role": "user", "content": "换成方案 B 呢？", "ts": "t3"}))
    view = derive_messages(child)
    assert [m["content"] for m in view.messages] == ["报价方案 A？", "方案 A 是……", "换成方案 B 呢？"]


def test_system_note_enters_history():
    """确定性提醒（HM4）/注入背景（HM11）是真实发生的上下文 → 进派生历史。"""
    events = [
        _ev(1, KIND_USER_MESSAGE, {"role": "user", "content": "q", "ts": "t1"}),
        _ev(2, KIND_SYSTEM_NOTE, {"role": "system", "content": "[loop-guard] 提醒", "ts": "t2"}),
    ]
    view = derive_messages(events)
    assert view.messages[1]["role"] == "system" and "[loop-guard]" in view.messages[1]["content"]


def test_build_summary_and_append_pair():
    det = build_deterministic_summary([("user", "想推进商机" * 100), ("assistant", "已记录")])
    assert det.startswith("用户：") and len(det) <= 2000
    record = {"summary": "", "messages": [{"role": "user", "content": "旧", "ts": "t"}],
              "updated_at": None}
    record2 = append_pair(record, "新问题", "新答复")
    assert [m["content"] for m in record2["messages"]] == ["旧", "新问题", "新答复"]
    assert record2["updated_at"]
    assert record["messages"][0]["content"] == "旧"  # 纯函数不改输入
