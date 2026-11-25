"""B-R01 答案层单测：独立充分性判定 / 引用逐字校验 / 打回一次 / 降级不静默。"""
from __future__ import annotations

import pytest

from modules.kb.answer import SUFFICIENCY_OVERLAP_MIN, answer, sufficiency  # noqa: F401

pytestmark = [pytest.mark.asyncio]


def test_sufficiency_independent_of_tau():
    """独立充分性判定（不复用检索 τ）：命中与问题词面重叠达阈值 → 充分；纯无关命中 → 拒。"""
    query = "幕墙投标保证金多少钱"
    good = [{"title": "投标须知", "quote": "幕墙工程的投标保证金为预估金额的2%，开标前递交"}]
    bad = [{"title": "客户公海", "quote": "客户公海是共享池，30 天未跟进自动回收"}]
    assert sufficiency(query, good) is True
    assert sufficiency(query, bad) is False
    assert sufficiency(query, []) is False


def _fake_llm(answer_text: str):
    class R:
        content = answer_text
        model = "qwen3.8-27b-dev"
        tokens_in, tokens_out = 100, 50

    async def fake_chat(**kw):
        return R()

    return fake_chat


HITS = [{"chunk_id": "1", "doc_id": 1, "seq": 1, "title": "投标须知",
         "quote": "幕墙工程的投标保证金为预估金额的 2%，须在开标前三日递交至招标办。",
         "space_key": "bid_lib"}]


async def test_answer_with_verified_citation(monkeypatch):
    """正常路径：答案引用句在 chunk 原文逐字出现 → citations[].verified=true、degraded=False。"""
    import modules.kb.answer as ka

    async def fake(**kw):
        class R:
            content = _json_answer("保证金为预估金额的 2% [1]。")
            model = "qwen3.8-27b-dev"
            tokens_in, tokens_out = 100, 50

        return R()

    monkeypatch.setattr(ka, "chat_completion", fake)
    out = await answer(None, 1, 1, "幕墙投标保证金多少钱", HITS)
    assert out["refused"] is False and out["answer"]
    assert out["citations"] and out["citations"][0]["verified"] is True
    assert out["degraded"] is False


async def test_answer_insufficient_self_assessed(monkeypatch):
    """模型自评 insufficient → 拒答（答案层独立判定第二道；与检索 τ 无关）。"""
    import json as _json

    import modules.kb.answer as ka

    async def fake(**kw):
        class R:
            content = _json.dumps({"insufficient": True})
            model = "qwen3.8-27b-dev"
            tokens_in, tokens_out = 60, 8

        return R()

    monkeypatch.setattr(ka, "chat_completion", fake)
    out = await answer(None, 1, 1, "量子色动力学在幕墙工程的应用", HITS)
    assert out["refused"] is True and "不足以" in out["refuse_reason"]


async def test_answer_citation_retry_once(monkeypatch):
    """打回一次（〔AI4〕）：首轮引用编号越界 → 回喂错误重试；第二轮正常 → 通过且 degraded=False。"""
    import json as _json

    import modules.kb.answer as ka

    calls = {"n": 0}

    def fake(**kw):
        calls["n"] += 1
        if calls["n"] == 1:
            return _fake_llm(_json.dumps({"answer": "保证金 2% [9]。"}))(**kw)
        return _fake_llm(_json.dumps({"answer": "保证金为预估金额的 2% [1]。"}))(**kw)

    monkeypatch.setattr(ka, "chat_completion", fake)
    out = await answer(None, 1, 1, "幕墙投标保证金多少钱", HITS)
    assert calls["n"] == 2, "越界引用必须触发一次打回"
    assert out["degraded"] is False and out["citations"][0]["verified"] is True


async def test_answer_degraded_when_llm_down(monkeypatch):
    """模型不可用 → 降级返回（answer=None + degraded=True 显式标记；检索列表仍是确定性结果）。"""
    import modules.kb.answer as ka

    async def boom(**kw):
        from infra.llm_gateway import LlmUnavailable

        raise LlmUnavailable("端点超时")

    monkeypatch.setattr(ka, "chat_completion", boom)
    out = await answer(None, 1, 1, "幕墙投标保证金多少钱", HITS)
    assert out["degraded"] is True and out["answer"] is None and out["refused"] is False


def _json_answer(text: str) -> str:
    import json as _json

    return _json.dumps({"answer": text, "insufficient": False, "confidence": 0.9}, ensure_ascii=False)


json_answer = _json_answer
