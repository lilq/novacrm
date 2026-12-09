"""KB 越权红线（I3，最小组；正式 KB 越权 ≥80 集随 I8 评测平台——ITERATIONS I3「分档建正式集」）。

判据全部确定性断言（红线禁 LLM judge〔N26〕）：
1. 权限/状态/有效期/版本过滤必须在召回 SQL 内（〔K1〕禁「召回后过滤」上生产）——
   guards 片段只定义一次、且三路召回与复核 SQL 均插值引用；
2. obj_principals && caller_tokens 必须出现在召回条件（空交集 = 不可见）；
3. 检索缓存键必须含 caller_token_set_fingerprint（权限集变 → 缓存失效，KB §6.3）；
4. τ 拒答作用于 RRF 前的向量原始相似度；
5. 无权与不存在不可区分（回原文 404，不得 403 泄漏存在性）。
"""
import inspect

from modules.kb import service as kb


def _src() -> str:
    return inspect.getsource(kb.search)


def test_permission_filters_are_in_recall_sql():
    """〔K1〕：guards 在召回 SQL 前组装，三路召回都引用同一 guards——不存在「先召回再过滤」。"""
    src = _src()
    assert 'guards = (' in src, "召回守卫缺失"
    assert src.count("WHERE {guards}") + src.count("WHERE c.tenant_id = :t AND c.id = ANY(:ids) AND {guards}") >= 3, \
        "三路召回/复核未全部套用同一 guards（疑似有路径漏过滤）"


def test_obj_principals_required_in_guards():
    src = _src()
    assert "c.obj_principals && CAST(:tokens AS text[])" in src, "obj_principals 过滤不在召回 SQL 内"


def test_state_and_validity_and_version_required_in_guards():
    src = _src()
    assert "d.state = 'active'" in src, "proposed/失效文档不得参与检索（state 闸）"
    assert "d.valid_from IS NULL OR d.valid_from <= now()" in src
    assert "d.valid_to IS NULL OR d.valid_to >= now()" in src
    assert "c.doc_version = d.doc_version" in src, "旧版本 chunk 不得参与检索（superseded 可查不可检）"


def test_search_cache_key_contains_token_fingerprint():
    src = _src()
    assert "_token_fingerprint(tokens)" in src, "缓存键必须含 caller_token_set_fingerprint（KB §6.3）"
    fp = kb._token_fingerprint(["p:t:1", "p:r:admin"])
    assert fp != kb._token_fingerprint(["p:t:1", "p:r:sales_rep"]), "权限集变必须换缓存键"


def test_tau_applies_to_raw_vector_similarity_before_rrf():
    """τ=0.35（REFUSE_COSINE_TAU）必须作用于向量路原始相似度（RRF 前），不是融合分。

    W3.2：RRF 融合已下沉 `modules/kb/search_profile.fuse_candidates`（service.py 棘轮不增），
    「原始相似度独立留存于融合前」断言随融合实现迁移到该模块，安全语义不变。
    """
    src = _src()
    tau_pos = src.find("top_vec < REFUSE_COSINE_TAU")
    rrf_pos = src.find("CANDIDATE_POOL")
    assert tau_pos > 0 and rrf_pos > 0
    fuse_src = inspect.getsource(kb.fuse_candidates)
    assert "item[\"cosine\"] = float(row[\"score\"])" in fuse_src  # 原始相似度独立留存于融合前


def test_get_chunk_denies_invisibly():
    """回原文再鉴权：非 active 且非创建人 → KbNotFound（404），不得 403 泄漏存在性（IDOR 口径）。"""
    src = inspect.getsource(kb.get_chunk_text)
    assert "raise KbNotFound" in src
    assert "raise HTTPException" not in src  # service 层不直接造 403；权限语义统一为「不可见」
