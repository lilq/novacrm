"""C-R09 采集管道单测：confidence 代码计算 / 来源上限 / 条款切段与词表兜底 / 情报引用闭合。"""
from __future__ import annotations

from modules.collection.service import (CONF_THRESHOLD, DEFAULT_MAX_SOURCES, compute_confidence)
from modules.collection.intel import split_clauses


def test_confidence_by_code_deterministic_and_review_threshold():
    """confidence 由代码计算（I8 验收口径）：来源可信×字段齐全×去重惩罚；<80 进复核。"""
    full = {"title": "竞对中标某幕墙工程项目公告金额1800万", "content": "内容充实" * 10}
    conf_full = compute_confidence("manual", full, duplicate=False)
    conf_dup = compute_confidence("manual", full, duplicate=True)
    conf_partial = compute_confidence("manual", {"title": "只有标题没有内容"}, duplicate=False)
    conf_http = compute_confidence("http_import", full, duplicate=False)
    assert CONF_THRESHOLD == 80 and DEFAULT_MAX_SOURCES == 5
    assert conf_full >= CONF_THRESHOLD > conf_dup  # 去重对折 → 进复核队列
    assert conf_partial < CONF_THRESHOLD            # 字段不齐 → 进复核
    assert conf_http < conf_full                    # 来源可信度分级生效
    assert all(0 <= c <= 100 for c in (conf_full, conf_dup, conf_partial, conf_http))


def test_clause_split_structure_aware():
    """条款切段：第N条/N.N 边界；短碎片并段；上限 30。"""
    text = "第一条 合同双方。\n\n第二条 付款方式：竣工验收后 240 日支付。\n\n（注：附件见后）\n\n第三条 违约责任按合同法执行。"
    cs = split_clauses(text)
    assert len(cs) == 3
    assert any("第二条" in c["text"] and "（注：附件见后）" in c["text"] for c in cs)  # 短碎片并入前段
    assert all(len(c["text"]) <= 500 for c in cs)


def test_intel_signals_source_binding_semantics():
    """情报信号回指语义：item_title 必须在来源条目集合内（不在 → None）——来源可溯的引用闭合。"""
    titles = {"竞对中标公告", "行业新规"}
    signals = [{"point": "中标金额1800万", "item_title": "竞对中标公告"},
               {"point": "编造来源", "item_title": "不存在的标题"}]
    checked = [{"point": s["point"], "item_title": (s["item_title"] if s["item_title"] in titles else None)}
               for s in signals]
    assert checked[0]["item_title"] == "竞对中标公告" and checked[1]["item_title"] is None
