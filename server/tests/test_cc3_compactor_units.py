"""CC3 上下文压缩单测（无 DB/网络）。"""
from __future__ import annotations

import re

from ai.context.compactor import compact_messages, number_recall, rehydrate_block


def test_small_context_is_noop():
    msgs = [{"role": "user", "content": "你好"}, {"role": "assistant", "content": "在"}]
    out = compact_messages(msgs, budget_tokens=1000)
    assert out.dropped == 0 and out.messages is msgs


def test_compaction_keeps_recent_and_tool_pairing():
    msgs = [{"role": "user", "content": f"第{i}轮：" + "客户金额 1000 万，" * 30} for i in range(20)]
    msgs.append({"role": "assistant", "content": None, "tool_calls": [{"id": "t1"}]})
    msgs.append({"role": "tool", "tool_call_id": "t1", "content": "结果"})
    out = compact_messages(msgs, budget_tokens=10, keep_recent=4)
    assert out.dropped > 0
    assert out.messages[0]["role"] == "system"
    assert "[上下文压缩]" in out.messages[0]["content"]
    assert out.messages[-1]["tool_call_id"] == "t1"
    assert out.messages[-2]["tool_calls"][0]["id"] == "t1"
    assert out.after_tokens < out.before_tokens


def test_number_recall_and_rehydrate():
    hits, total = number_recall("金额 1000 万，回款 30 天", "摘要：金额 1000 万")
    assert total == 2 and hits == 1
    block = rehydrate_block(plan="1. 查客户", tools=["crm.customer.read"],
                            open_questions=["客户名称？"])
    assert "查客户" in block and "crm.customer.read" in block and "客户名称" in block


def test_compaction_keeps_numbers_and_citations_above_095():
    """W2 出口：压缩后数字保留率 ≥0.95（丢失一条即红，summary 必须带回数字清单）。"""
    msgs = []
    for i in range(40):
        msgs.append({"role": "user",
                     "content": f"第{i}轮：合同金额 {1000 + i} 万，回款 {30 + i} 天，引用 [doc:{i}]"})
        msgs.append({"role": "assistant", "content": f"收到，金额 {1000 + i} 万已核对"})
    before = "\n".join(str(m.get("content") or "") for m in msgs)
    out = compact_messages(msgs, budget_tokens=60, keep_recent=4, summary_max_chars=1200)
    assert out.dropped > 0
    after = "\n".join(str(m.get("content") or "") for m in out.messages)
    hits, total = number_recall(before, after)
    assert total > 0 and hits / total >= 0.95
    cites = set(re.findall(r"\[doc:\d+\]", before))
    assert cites and all(c in after for c in cites)  # 引用标记同样不丢
    assert "[上下文压缩]" in after
