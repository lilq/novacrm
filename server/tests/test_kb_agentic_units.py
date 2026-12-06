"""V3-P0-1 Agentic RAG 纯函数/降级单测（不依赖 DB 与真模型）。"""
import json
from types import SimpleNamespace

import pytest

from infra.llm_gateway import LlmUnavailable
from modules.kb import agentic


def test_merge_hits_keeps_higher_fused_and_dedups():
    pool: dict[str, dict] = {}
    agentic._merge_hits(pool, [
        {"chunk_id": "1", "fused": 0.4, "doc_id": "a"},
        {"chunk_id": "2", "fused": 0.9, "doc_id": "b"},
    ])
    agentic._merge_hits(pool, [
        {"chunk_id": "1", "fused": 0.7, "doc_id": "a"},
        {"chunk_id": "3", "fused": 0.5, "doc_id": "c"},
    ])
    assert set(pool) == {"1", "2", "3"}
    assert pool["1"]["fused"] == 0.7


def test_judge_sufficiency_multihop_requires_two_docs():
    hits = [{"chunk_id": "1", "doc_id": "a", "fused": 0.8}]
    passed, reason = agentic._judge_sufficiency(["q1", "q2"], hits, need_multi_hop=True)
    assert passed is False and "只覆盖 1 个文档" in reason

    hits.append({"chunk_id": "2", "doc_id": "b", "fused": 0.6})
    passed, reason = agentic._judge_sufficiency(["q1", "q2"], hits, need_multi_hop=True)
    assert passed is True and "覆盖 2 个文档" in reason


def test_judge_sufficiency_rejects_empty_or_weak():
    assert agentic._judge_sufficiency(["q"], [], need_multi_hop=False)[0] is False
    weak = [{"chunk_id": "1", "doc_id": "a", "fused": 0.1}]
    assert agentic._judge_sufficiency(["q"], weak, need_multi_hop=False)[0] is False


@pytest.mark.asyncio
async def test_plan_degrades_to_single_query_when_llm_unavailable(monkeypatch):
    async def boom(**kwargs):
        raise LlmUnavailable("down")

    monkeypatch.setattr(agentic, "chat_completion", boom)
    subs, spaces, degraded, tin, tout, trace = await agentic._plan(
        None, tenant_id=1, query="客户去年买了什么", space_key="bid_lib")
    assert subs == ["客户去年买了什么"]
    assert spaces == ["bid_lib"]
    assert degraded is True
    assert tin == tout == 0 and trace is None


@pytest.mark.asyncio
async def test_plan_caps_and_filters_spaces(monkeypatch):
    async def fake(**kwargs):
        return SimpleNamespace(
            content=json.dumps({"need_multi_hop": True,
                                "subqueries": ["q1", "q2", "q3", "q4"],
                                "spaces": ["bid_lib", "bogus", "tech_lib"]}),
            tokens_in=10, tokens_out=5, trace_id="trace-1")

    monkeypatch.setattr(agentic, "chat_completion", fake)
    subs, spaces, degraded, tin, tout, trace = await agentic._plan(
        None, tenant_id=1, query="原问题", space_key=None)
    assert subs == ["q1", "q2", "q3"]
    assert spaces == ["bid_lib", "tech_lib"]
    assert degraded is False
    assert (tin, tout, trace) == (10, 5, "trace-1")
