"""工作记忆纯函数单测（P1-1；不依赖 Valkey/DB）。"""
from __future__ import annotations

from ai.working_memory import _compact, render_context, session_key


def test_session_key_isolated_by_tenant_and_membership():
    a = session_key(1, 10, "chat 01/..")
    b = session_key(1, 11, "chat 01/..")
    c = session_key(2, 10, "chat 01/..")
    assert a != b and a != c
    assert a.startswith("sess:1:10:") and "/" not in a and " " not in a


def test_render_context_keeps_recent_within_budget():
    record = {"summary": "", "messages": [
        {"role": "user", "content": "旧问题" * 200},
        {"role": "assistant", "content": "旧回答" * 200},
        {"role": "user", "content": "当前问题：客户偏好是什么"},
        {"role": "assistant", "content": "客户偏好钢结构"},
    ]}
    text = render_context(record, budget_tokens=80)
    assert "当前问题" in text or "客户偏好钢结构" in text
    assert "更早的对话已省略" in text


def test_compact_summarizes_old_turns_and_keeps_recent():
    msgs = [{"role": "user", "content": f"第{i}轮诉求" * 5} for i in range(41)]
    record = _compact({"summary": "", "messages": msgs})
    assert len(record["messages"]) == 12
    assert "用户：" in record["summary"] and "第0轮诉求" in record["summary"]


def test_render_context_includes_summary():
    text = render_context({"summary": "用户关注节能与工期", "messages": []}, budget_tokens=100)
    assert "用户关注节能与工期" in text
