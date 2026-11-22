"""知识库服务（I3）：入库链路与混合检索（AI_KB_DESIGN §5）。

入库：解析 → 结构感知切分 → embedding（dev 档，1024 维）→ 写 chunk（tsv 服务端生成）
检索（kb.search）：
  - 关键词路：pg_jieba 分词 + ts_rank_cd（不是 BM25，TECH 〔T63〕）
  - 向量路：HNSW 余弦（hnsw.iterative_scan 已在 DB 层开启——生产注意 N98 P0）
  - 权限过滤在召回 SQL 内（state=active ∧ tenant ∧ deleted NULL；〔K1〕禁止召回后过滤）
  - RRF 融合 → top k（默认 8）→ 引用（doc/page/quote）→ τ=0.35 拒答 → kb_search_log
"""

from __future__ import annotations

import hashlib
import json
import time

from sqlalchemy import text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.embedding import embed_profile, embed_query, embed_texts
from infra.log import get_logger
from infra.snowflake import new_id
from .chunker import split_chunks
from .models import KbChunk, KbDocument, KbSearchLog, KbSpace

log = get_logger("kb")

SPACES = {
    "corp_manual": "企业知识",
    "bid_lib": "标书库",
    "tech_lib": "技术库",
    "competitor": "竞对情报",
    "manual_upload": "个人上传",
}

TOP_K = 8
TAU = 0.35  # 向量 top1 余弦拒答阈值（KB §6.1，作用于原始相似度）


class KbError(Exception):
    code = "KB.INVALID"

    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.errors = [msg]


async def ensure_space(session: AsyncSession, tenant_id: int, space_key: str) -> KbSpace:
    """懒创建空间（v1 五类固定空间）。"""
    if space_key not in SPACES:
        raise KbError(f"非法空间 {space_key}（可用：{list(SPACES)}）")
    sp = (
        await session.execute(
            sql_text("SELECT id, name FROM kb_space WHERE tenant_id = :t AND space_key = :k AND deleted_at IS NULL"),
            {"t": tenant_id, "k": space_key},
        )
    ).first()
    if sp:
        return sp  # type: ignore[return-value]
    from sqlalchemy import insert

    sp_id = new_id()
    await session.execute(
        insert(KbSpace).values(id=sp_id, tenant_id=tenant_id, space_key=space_key,
                               name=SPACES[space_key], creator_id=0, creator_name="system")
    )
    await session.flush()
    return sp_id


def _chunks_to_vectors(chunks: list) -> list[list[float]]:
    return embed_texts([c.text for c in chunks])


async def ingest_document(
    session: AsyncSession, tenant_id: int, actor: tuple[int, str], *,
    space_key: str, title: str, content: str, doc_type: str = "md",
    file_id: int | None = None, source_trust: str = "tenant_authored",
) -> dict:
    """文档入库：sha 幂等 → 切分 → embedding → chunk 落库（tsv 写时生成）。"""
    import uuid

    content_sha = hashlib.sha256(content.encode()).hexdigest()
    dup = (
        await session.execute(
            sql_text("SELECT id FROM kb_document WHERE tenant_id=:t AND space_key=:k AND content_sha=:s AND deleted_at IS NULL"),
            {"t": tenant_id, "k": space_key, "s": content_sha},
        )
    ).scalar_one_or_none()
    if dup:
        return {"doc_id": str(dup), "duplicate": True, "chunks": 0}

    await ensure_space(session, tenant_id, space_key)
    uid, uname = actor
    doc_id = new_id()
    chunks = split_chunks(content)
    if not chunks:
        raise KbError("切分后无有效内容块（文档过短或纯标题）")
    vectors = _chunks_to_vectors(chunks)

    session.add(KbDocument(
        id=doc_id, tenant_id=tenant_id, space_key=space_key, title=title,
        doc_type=doc_type, doc_version=1, state="active", source_trust=source_trust,
        content_sha=content_sha, chunk_count=len(chunks), file_id=file_id,
        creator_id=uid, creator_name=uname,
    ))
    profile = embed_profile()
    chunk_ids: list[int] = []
    for seq, (blk, vec) in enumerate(zip(chunks, vectors), start=1):
        cid = new_id()
        chunk_ids.append(cid)
        session.add(KbChunk(
            id=cid, tenant_id=tenant_id, doc_id=doc_id, doc_version=1, seq=seq,
            text=blk.text, text_tokens=len(blk.text), heading_path=blk.heading_path or None,
            block_kind=blk.block_kind, embed_profile=profile,
            source_trust=source_trust, creator_id=uid, creator_name=uname,
        ))
    await session.flush()
    # embedding（vector(1024)）与 tsv（tsvector）为 PG 专有类型：SQL 层写（ORM 不映射）
    for cid, vec in zip(chunk_ids, vectors):
        await session.execute(
            sql_text("UPDATE kb_chunk SET embedding = CAST(:v AS vector), tsv = to_tsvector('jiebacfg', text) WHERE id = :c"),
            {"v": "[" + ",".join(f"{x:.6f}" for x in vec) + "]", "c": cid},
        )
    await session.flush()
    await session.commit()
    log.info("kb ingested", tenant=tenant_id, doc=str(doc_id), chunks=len(chunks))
    return {"doc_id": str(doc_id), "duplicate": False, "chunks": len(chunks)}


async def search(
    session: AsyncSession, tenant_id: int, user_id: int, query: str, *,
    space_key: str | None = None, k: int = TOP_K,
) -> dict:
    """混合检索：向量路 + 关键词路 → RRF → 拒答（τ）→ 引用 → 日志。"""
    t0 = time.perf_counter()
    qhash = hashlib.sha256(query.encode()).hexdigest()[:16]
    vector_enabled = False
    qvec = None
    try:
        qvec = embed_query(query)
        vector_enabled = True
    except Exception as exc:  # 载体不可用 → 关键词路兜底（可解释降级）
        log.awarning("vector path unavailable, keyword-only", error=str(exc))

    from sqlalchemy import insert

    cond = ("AND space_key = :space" if space_key else "")
    params: dict = {"t": tenant_id, "q": query, "k": k}

    # 关键词路（jieba 分词 + ts_rank_cd；权限过滤在召回 SQL 内）
    kw_sql = sql_text(f"""
        SELECT c.id AS chunk_id, c.doc_id, c.doc_version, c.seq, c.text, c.heading_path, c.block_kind,
               d.title, d.space_key,
               ts_rank_cd(c.tsv, plainto_tsquery('jiebacfg', :q)) AS score
        FROM kb_chunk c JOIN kb_document d ON d.id = c.doc_id AND d.doc_version = c.doc_version
        WHERE c.tenant_id = :t AND c.deleted_at IS NULL AND d.deleted_at IS NULL AND d.state = 'active'
          {cond.replace("space_key", "d.space_key")}
          AND c.tsv @@ plainto_tsquery('jiebacfg', :q)
        ORDER BY score DESC LIMIT :k
    """)
    kw_rows = (await session.execute(kw_sql, params)).mappings().all()

    # 向量路（HNSW 余弦；embedding <=> :qv 为余弦距离 = 1 - 余弦相似度）
    vec_rows = []
    if qvec is not None:
        vec_sql = sql_text(f"""
            SELECT c.id AS chunk_id, c.doc_id, c.doc_version, c.seq, c.text, c.heading_path, c.block_kind,
                   d.title, d.space_key,
                   1 - (c.embedding <=> CAST(:qv AS vector)) AS score
            FROM kb_chunk c JOIN kb_document d ON d.id = c.doc_id AND d.doc_version = c.doc_version
            WHERE c.tenant_id = :t AND c.deleted_at IS NULL AND d.deleted_at IS NULL AND d.state = 'active'
              {cond.replace("space_key", "d.space_key")}
            ORDER BY c.embedding <=> CAST(:qv AS vector) LIMIT :k
        """)
        params_v = dict(params, qv="[" + ",".join(f"{x:.6f}" for x in qvec) + "]")
        vec_rows = (await session.execute(vec_sql, params_v)).mappings().all()

    # RRF 融合（k=60 标准常数）
    rrf: dict[int, dict] = {}
    for rank, row in enumerate(kw_rows, start=1):
        rrf.setdefault(row["chunk_id"], {"row": row, "kw": 0.0, "vec": 0.0})
        rrf[row["chunk_id"]]["kw"] += 1.0 / (60 + rank)
    for rank, row in enumerate(vec_rows, start=1):
        rrf.setdefault(row["chunk_id"], {"row": row, "kw": 0.0, "vec": 0.0})
        rrf[row["chunk_id"]]["vec"] += 1.0 / (60 + rank)
    ranked = sorted(rrf.values(), key=lambda x: -(x["kw"] + x["vec"]))[:k]

    # τ 拒答：向量路 top1 余弦 < 0.35 且关键词无命中 → 拒答（KB §6.1）
    top_vec = vec_rows[0]["score"] if vec_rows else 0.0
    refused = vector_enabled and (not ranked or top_vec < TAU)
    hits = []
    for item in ranked:
        row = item["row"]
        hits.append({
            "chunk_id": str(row["chunk_id"]), "doc_id": str(row["doc_id"]),
            "doc_version": row["doc_version"], "seq": row["seq"],
            "title": row["title"], "space_key": row["space_key"],
            "heading_path": row["heading_path"] or [],
            "block_kind": row["block_kind"],
            "quote": (row["text"] or "")[:160],
            "score_kw": round(item["kw"], 6), "score_vec": round(item["vec"], 6),
            "cosine": round(float(row["score"]), 4) if "score" in row else None,
        })

    latency = int((time.perf_counter() - t0) * 1000)
    refuse_reason = None
    if refused:
        refuse_reason = f"知识库中没有与「{query[:30]}」相关的内容（top1 相似度 {top_vec:.2f} < 阈值 {TAU}）"
    await session.execute(insert(KbSearchLog).values(
        id=new_id(), tenant_id=tenant_id, user_id=user_id, query=query, query_hash=qhash,
        hits=hits, returned=len(hits) if not refused else 0, refused=refused,
        refuse_reason=refuse_reason, vector_enabled=vector_enabled, latency_ms=latency,
    ))
    await session.commit()
    return {"refused": refused, "refuse_reason": refuse_reason, "hits": hits,
            "top_cosine": round(float(top_vec), 4) if vector_enabled else None,
            "vector_enabled": vector_enabled, "latency_ms": latency}
