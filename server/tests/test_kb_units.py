"""KB 批次 2 纯函数单测（I3；不需要 DB/模型——embedding 懒加载不在此触发）。

覆盖：tsquery 消毒（防运算符注入 500）、融合权重（KB §6.1 数值口径）、新近度衰减。
"""
from __future__ import annotations

import pytest

from datetime import datetime, timedelta, timezone

from modules.kb.service import (
    CANDIDATE_POOL,
    SOURCE_TRUST_WEIGHT,
    REFUSE_COSINE_TAU,
    TOP_K,
    _fuse_score,
    _recency_days,
    _token_fingerprint,
    _tsquery_tokens,
)
from modules.kb.chunker import split_chunks


def test_contract_numbers():
    # KB §5.1/§6.1 契约值不得漂移
    assert TOP_K == 8
    assert REFUSE_COSINE_TAU == 0.35
    assert CANDIDATE_POOL == 40  # min(200, 5k)


def test_tsquery_tokens_sanitizes_operators():
    # tsquery 运算符注入不得进 SQL（否则 to_tsquery 语法错误 → 关键词路 500）
    out = _tsquery_tokens("幕墙&龙骨|安装!(测试)'：偏差*")
    parts = out.split(" | ")
    assert all(all(ch not in p for ch in "&|!()':*") for p in parts)  # 运算符全部剔除
    assert parts == ["幕墙", "龙骨", "安装", "测试", "偏差"]  # OR 连接语义保留

def test_tsquery_tokens_splits_mixed_and_caps():
    out = _tsquery_tokens("补充条款999 抗震位移角")
    assert out == "补充条款999 | 抗震位移角"
    many = " ".join(f"词{i}" for i in range(30))
    assert len(_tsquery_tokens(many).split(" | ")) == 12  # 上限 12 词

def test_tsquery_tokens_empty_fallback():
    assert _tsquery_tokens("！！！ ？？") == "！！！ ？？"  # 无有效词时原样返回（由 try/except 兜底）


def test_fuse_score_weights_match_kb_61():
    # 0.45·rerank + 0.25·sim + 0.10·recency + 0.10·trust + 0.10·adoption
    s = _fuse_score(1.0, 1.0, 1.0, 1.0, 1.0)
    assert abs(s - 1.0) < 1e-9
    s2 = _fuse_score(0.0, 0.0, 0.0, 0.0, 0.0)
    assert s2 == 0.0
    # 单项贡献
    base = _fuse_score(0.0, 0.0, 0.0, 0.0, 0.0)
    assert abs(_fuse_score(1.0, 0.0, 0.0, 0.0, 0.0) - base - 0.45) < 1e-9
    assert abs(_fuse_score(0.0, 1.0, 0.0, 0.0, 0.0) - 0.25) < 1e-9
    assert abs(_fuse_score(0.0, 0.0, 1.0, 0.0, 0.0) - 0.10) < 1e-9


def test_source_trust_weight_table():
    # KB §6.1 取值；缺失词表不得 KeyError（service 侧 get default 0.8 由调用点保证）
    assert SOURCE_TRUST_WEIGHT["platform_curated"] == 1.0
    assert SOURCE_TRUST_WEIGHT["tenant_authored"] == 0.8
    assert SOURCE_TRUST_WEIGHT["external"] == 0.35


def test_recency_days_bounds():
    assert _recency_days(None) == 90.0
    now = datetime.now(timezone.utc)
    assert _recency_days(now) < 0.01
    assert abs(_recency_days(now - timedelta(days=30)) - 30.0) < 0.1
    # 朴素 datetime（无 tz）按 UTC 处理，不得抛异常
    naive = datetime(2020, 1, 1)
    assert _recency_days(naive) > 2000


def test_token_fingerprint_order_insensitive_and_stable():
    a = _token_fingerprint(["p:t:1", "p:r:admin"])
    b = _token_fingerprint(["p:r:admin", "p:t:1"])
    c = _token_fingerprint(["p:t:1", "p:r:sales_rep"])
    assert a == b  # 排序归一（同一权限集不同顺序 → 同一缓存键）
    assert a != c  # 权限集变 → 缓存必失效（KB §6.3）


def _para(n: int, seed: str = "正文内容句子。") -> str:
    return (seed * (n // len(seed) + 1))[:n]


# ---------------- 切分（KB §4.4；回归 F6/F7） ----------------

def test_chunker_table_atomic_mid_document():
    """表格（文档中部）原子化：block_kind=2 且不跨块切断。"""
    doc = f"# 标题\n\n{_para(320)}\n\n| 列A | 列B |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n\n{_para(320)}"
    kinds = [b.block_kind for b in split_chunks(doc)]
    assert kinds.count(2) == 1


def test_chunker_table_atomic_at_document_end():
    """回归 F6：文档以表格结尾时表格同样原子化（修复前被 flush 成普通块 kind=1）。"""
    doc = f"# 标题\n\n{_para(320)}\n\n| 列A | 列B |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n"
    blocks = split_chunks(doc)
    assert any(b.block_kind == 2 for b in blocks)
    # 表格整块保留（不被切散、不与正文粘连）
    tbl = next(b for b in blocks if b.block_kind == 2)
    assert tbl.text.startswith("|")


def test_chunker_merge_respects_upper_bound():
    """回归 F7：过短块合并不得超过 800 字上限（KB §4.4 单块 300–800）。"""
    doc = f"# H\n\n{_para(290, '甲')}\n\n{_para(799, '乙')}。\n"
    sizes = [len(b.text) for b in split_chunks(doc)]
    assert all(s <= 800 for s in sizes), f"超限块：{sizes}"


def test_chunker_no_punctuation_hard_split():
    """回归 F7b：无句读超长串（代码/URL/base64）保底硬切，整块不得超 800。"""
    doc = "# H\n\n" + "x" * 2000 + "\n"
    sizes = [len(b.text) for b in split_chunks(doc)]
    assert sizes and all(s <= 800 for s in sizes), f"超限块：{sizes}"


# ── A-06 检索三修单测 ──────────────────────────────────────────────

def test_tau_renamed_with_authoritative_source():
    """τ 出处修正：REFUSE_COSINE_TAU（AI_DESIGN §7.3/CONTRACTS §3.4）——KB §6.1 的 0.35 是
    external 来源权重，同名同值不同义的定时炸弹（附录 B）就此拆除。"""
    import modules.kb.service as svc
    assert svc.REFUSE_COSINE_TAU == 0.35
    assert not hasattr(svc, "TAU"), "旧名 TAU 应已移除（避免双名并存）"


def test_search_guards_include_embed_profile():
    """〔K33〕检索侧谓词：召回 SQL 的 guards 必须含 embed_profile 等值过滤。"""
    import inspect

    import modules.kb.service as svc
    src = inspect.getsource(svc.search)
    assert "c.embed_profile = :profile" in src, "检索 guards 缺同 profile 谓词"


@pytest.mark.asyncio
async def test_rerank_degrades_when_tei_absent(monkeypatch):
    """TEI 不可达 → 显式降级（degraded=True、RRF 序透传）——不得伪造 rerank_degraded=false。"""
    import httpx
    import modules.kb.service as svc

    monkeypatch.setenv("NOVA_RERANK_URL", "http://127.0.0.1:1")  # 必然拒连
    cands = [{"rrf": 0.5, "row": {"text": "甲"}}, {"rrf": 0.9, "row": {"text": "乙"}},
             {"rrf": 0.7, "row": {"text": "丙"}}]
    ranked, degraded = await svc._rerank(list(cands), query="q")
    assert degraded is True
    assert [c["row"]["text"] for c in ranked] == ["乙", "丙", "甲"], "降级路径应保持 RRF 序"


@pytest.mark.asyncio
async def test_rerank_orders_by_tei_scores(monkeypatch):
    """TEI 可用 → 按 rerank 分重排且 degraded=False（300ms 超时桩直接返回分数）。"""
    import modules.kb.service as svc

    class FakeResp:
        status_code = 200

        def json(self):
            # llama.cpp /v1/rerank 契约：results[].index 按请求顺序、relevance_score 0-1
            return {"results": [{"index": 0, "relevance_score": 0.2},
                                {"index": 1, "relevance_score": 0.9},
                                {"index": 2, "relevance_score": 0.5}]}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **k):
            return FakeResp()

    import httpx as _hx
    monkeypatch.setattr(_hx, "AsyncClient", FakeClient)
    cands = [{"rrf": 0.5, "row": {"text": "甲"}}, {"rrf": 0.9, "row": {"text": "乙"}},
             {"rrf": 0.7, "row": {"text": "丙"}}]
    ranked, degraded = await svc._rerank(list(cands), query="q")
    assert degraded is False
    # 分数按请求顺序（ranked = RRF 序 [乙,丙,甲]）对应：乙=0.2、丙=0.9、甲=0.5 → 排序 [丙,甲,乙]
    assert [c["row"]["text"] for c in ranked] == ["丙", "甲", "乙"], "应按 rerank 分数降序"
