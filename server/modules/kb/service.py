"""知识库服务（I3；AI_KB_DESIGN §4/§5/§6，批次 2 补生命周期与检索契约）。

入库：解析 → 结构感知切分 → embedding（dev 档，1024 维）→ 写 chunk（tsv 服务端生成）
状态闸：competitor/policy 空间 → proposed 入待审区（maker-checker 双人审，KB §12）；其余 active。
生命周期：review（approve/reject）→ 版本化更新（doc_version+1，旧版「可查不可检」）→ 软删失效。
检索（kb.search，CONTRACTS §3.4）：
  - 三路召回：关键词（pg_jieba + ts_rank_cd，〔T63〕）/ 向量（HNSW 余弦，iterative_scan DB 级已开〔N98〕）/
    元数据精确直查（文档标题精确匹配）
  - 权限过滤在召回 SQL 内（〔K1〕禁召回后过滤）：tenant ∧ state=active ∧ deleted NULL ∧
    doc_version 当前版 ∧ obj_principals && caller_tokens；重排后再复核一次（dropped_unauth 留痕告警）
  - RRF → 候选 min(200, 5k)=40 → rerank（A-06 真载体：Qwen3-Reranker-0.6B @ llama.cpp rerank
    端点〔§2-8 定案〕；超时/不可达 → RRF 序透传 + rerank_degraded=true 显式降级不伪造）→
    融合权重 0.45·rerank + 0.25·相似度 + 0.10·新近度
    + 0.10·source_trust + 0.10·被采纳率（KB §6.1）→ top k=8
  - τ=0.35 拒答（作用于向量路原始相似度）；缓存键含 caller_token_set_fingerprint，TTL 300s；
    单用户 60s 窗检索 ≤6 次（v1 以 kb_search_log 计数等价「单 run ≤6 检索」，登记 ADR-033）
"""

from __future__ import annotations

import asyncio

import hashlib
import json
import os
import re
from pathlib import Path
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import insert, select, text as sql_text, update
from sqlalchemy.ext.asyncio import AsyncSession

from infra.cache import get_valkey
from infra.embedding import embed_profile, embed_query, embed_texts
from infra.log import get_logger
from infra.snowflake import new_id
from modules.identity.models import SysAuditLog
from .chunker import split_chunks
from .classify import effective_data_class
from .models import KbChunk, KbDocument, KbFeedback, KbSearchLog, KbSpace, SysFile

log = get_logger("kb")

SPACES = {
    "corp_manual": "企业知识",
    "bid_lib": "标书库",
    "tech_lib": "技术库",
    "competitor": "竞对情报",
    "manual_upload": "个人上传",
    "policy": "制度库",
    "precedent": "先例库",
}

# 强制双人审核的空间（KB §12：policy/competitor）
REVIEW_REQUIRED_SPACES = {"competitor", "policy"}

# 空间默认可见范围（KB §3.1/§11）：企业/标书/技术/制度先例=租户公开；竞对=管理层；个人=仅上传者
# 注：obj_principals 与 caller_tokens 用「任一交集」匹配，因此不能同时写 p:t 与角色令牌——
# 写 p:t 等于对全租户公开，角色限制会失效。
SPACE_ACL = {
    "corp_manual": "tenant",
    "bid_lib": "tenant",
    "tech_lib": "tenant",
    "policy": "tenant",
    "precedent": "tenant",
    "competitor": "managers",
    "manual_upload": "creator",
}
MANAGER_ROLES = ("sales_manager", "tenant_admin", "bid_head")

# 空间默认来源可信度（KB §6.1）：竞对是外部来源，先例是自动派生，其余为租户撰写
SPACE_SOURCE_TRUST = {
    "competitor": "external",
    "precedent": "auto_derived",
}


def _space_principals(tenant_id: int, space_key: str, creator_id: int | None = None) -> list[str]:
    """空间级 v1 ACL：个人空间仅上传者；竞对仅管理层 + 上传者；其余租户公开。"""
    scope = SPACE_ACL.get(space_key, "tenant")
    if scope == "creator":
        return [f"p:u:{creator_id}"] if creator_id else []
    if scope == "managers":
        tokens = [f"p:r:{role}" for role in MANAGER_ROLES]
        if creator_id:
            tokens.append(f"p:u:{creator_id}")
        return tokens
    return [f"p:t:{tenant_id}"]


def _default_source_trust(space_key: str) -> str:
    return SPACE_SOURCE_TRUST.get(space_key, "tenant_authored")

TOP_K = 8
REFUSE_COSINE_TAU = 0.35  # 向量 top1 余弦拒答阈值（AI_DESIGN §7.3 步⑥ / CONTRACTS §3.4；A-06 由 TAU 改名：KB §6.1 的 0.35 是 external 来源权重，同名同值不同义）
CANDIDATE_POOL = 40  # min(200, 5k)（KB §5.1）
CACHE_TTL = 300  # 检索缓存 5 分钟（KB §6.3）
SEARCH_LIMIT_PER_MIN = 6  # 「单 run 检索 ≤6」的 v1 窗口等价（ADR-033）

# source_trust → 融合权重取值（KB §6.1）
SOURCE_TRUST_WEIGHT = {
    "platform_curated": 1.0,
    "business_record": 1.0,
    "tenant_authored": 0.8,
    "auto_derived": 0.6,
    "external": 0.35,
}


class KbError(Exception):
    code = "KB.INVALID"

    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.errors = [msg]


class KbNotFound(Exception):
    """与「不存在」不可区分（GATE-1 口径，IDOR 安全）。"""

    code = "COMMON.NOT_FOUND"


class KbRateLimit(Exception):
    code = "KB.RATE_LIMIT"


def _audit(
    session: AsyncSession, tenant_id: int, actor: tuple[int, str], action: str,
    target_id: int | None, before: dict | None = None, after: dict | None = None,
) -> None:
    """KB 写审计（与 crm._audit 同模式；category=KB，append-only）。"""
    uid, uname = actor
    session.add(
        SysAuditLog(
            id=new_id(), tenant_id=tenant_id, category="KB", actor_type=1,
            actor_id=uid, actor_name=uname, action=action,
            target_type="kb_document", target_id=str(target_id) if target_id else None,
            before=before, after=after,
        )
    )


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
    sp_id = new_id()
    await session.execute(
        insert(KbSpace).values(id=sp_id, tenant_id=tenant_id, space_key=space_key,
                               name=SPACES[space_key], creator_id=0, creator_name="system")
    )
    await session.flush()
    return sp_id  # type: ignore[return-value]


def _tenant_principals(tenant_id: int) -> list[str]:
    """v1 文档级 ACL：租户内公开（完整 obj_principals 展开随 I7 完整 ACL）。"""
    return [f"p:t:{tenant_id}"]


def _chunks_to_vectors(chunks: list) -> list[list[float]]:
    return embed_texts([c.text for c in chunks])


def _tsquery_tokens(query: str) -> str:
    """关键词路 tsquery 构造（OR 语义，召回过严修复保留自工作区改动）。

    必须消毒：to_tsquery 把 & | ! ( ) : ' * 等当运算符，用户问句里出现即语法错误 → 500；
    这里只保留字种字符（字母数字+CJK），按空白/标点切分，OR 连接，上限 12 个词。
    """
    toks = [t for t in re.findall(r"[0-9A-Za-z\u4e00-\u9fff]+", query) if t]
    toks = toks[:12]
    return " | ".join(toks) if toks else query


async def _write_chunks(
    session: AsyncSession, *, tenant_id: int, doc_id: int, doc_version: int,
    chunks: list, vectors: list[list[float]], source_trust: str,
    actor: tuple[int, str], obj_principals: list[str], data_class: int = 2,
) -> None:
    """chunk 落库 + PG 专有列（vector/tsv）SQL 层写（ADR-032：ORM 不映射这两个类型）。"""
    uid, uname = actor
    chunk_ids: list[int] = []
    for seq, (blk, vec) in enumerate(zip(chunks, vectors), start=1):
        cid = new_id()
        chunk_ids.append(cid)
        session.add(KbChunk(
            id=cid, tenant_id=tenant_id, doc_id=doc_id, doc_version=doc_version, seq=seq,
            text=blk.text, text_tokens=len(blk.text), heading_path=blk.heading_path or None,
            block_kind=blk.block_kind, embed_profile=embed_profile(),
            source_trust=source_trust, data_class=data_class, obj_principals=obj_principals,
            creator_id=uid, creator_name=uname,
        ))
    await session.flush()
    for cid, vec in zip(chunk_ids, vectors):
        await session.execute(
            sql_text("UPDATE kb_chunk SET embedding = CAST(:v AS vector), tsv = to_tsvector('jiebacfg', text) WHERE id = :c"),
            {"v": "[" + ",".join(f"{x:.6f}" for x in vec) + "]", "c": cid},
        )
    await session.flush()


async def ingest_document(
    session: AsyncSession, tenant_id: int, actor: tuple[int, str], *,
    space_key: str, title: str, content: str, doc_type: str = "md",
    file_id: int | None = None, source_trust: str | None = None,
    data_class: int = 2, force_state: str | None = None,
    obj_principals: list[str] | None = None,
) -> dict:
    """文档入库：sha 幂等 → 切分 → embedding → chunk 落库；competitor/policy 空间进待审区。

    - source_trust 缺省按空间推导（竞对=external、先例=auto_derived、其余 tenant_authored）；
    - data_class 1–4（L4 允许入库但不参与任何检索/prompt，网关密级闸会拒）；
      自动判定与人工申报取 max（只能上调，TOOLS §6.1〔D43〕）；
    - obj_principals：显式指定文档/chunk ACL（先例库锚定审批可见集合时使用）；
      缺省按空间推导；
    - force_state=proposed 供 AI `kb.write` 使用：AI 建档一律待审，不因空间是 active 而直接生效。
    """
    if space_key not in SPACES:
        raise KbError(f"非法空间 {space_key}（可用：{list(SPACES)}）")
    if data_class not in (1, 2, 3, 4):
        raise KbError("data_class 必须为 1–4")
    # 密级自动判定（词表/正则；只上调）：限制检测窗口，避免超大原文拖慢入库
    effective_dc, dc_reasons = effective_data_class(data_class, content[:200_000])
    data_class = effective_dc
    content_sha = hashlib.sha256(content.encode()).hexdigest()
    dup = (
        await session.execute(
            sql_text("SELECT id, state, data_class FROM kb_document WHERE tenant_id=:t AND space_key=:k "
                     "AND content_sha=:s AND deleted_at IS NULL"),
            {"t": tenant_id, "k": space_key, "s": content_sha},
        )
    ).first()
    if dup:
        # 幂等命中：返回既有文档真实状态（此前返回 state="dup" 这个非状态机值，调用方无法判断待审/生效）
        return {"doc_id": str(dup[0]), "duplicate": True, "chunks": 0,
                "state": dup[1], "data_class": int(dup[2] or 2)}

    await ensure_space(session, tenant_id, space_key)
    uid, uname = actor
    doc_id = new_id()
    chunks = split_chunks(content)
    if not chunks:
        raise KbError("切分后无有效内容块（文档过短或纯标题）")
    vectors = await asyncio.to_thread(_chunks_to_vectors, chunks)
    state = force_state or ("proposed" if space_key in REVIEW_REQUIRED_SPACES else "active")
    trust = source_trust or _default_source_trust(space_key)
    principals = obj_principals or _space_principals(tenant_id, space_key, uid)
    ext = {"data_class_reasons": dc_reasons[:5]} if dc_reasons else {}

    session.add(KbDocument(
        id=doc_id, tenant_id=tenant_id, space_key=space_key, title=title,
        doc_type=doc_type, doc_version=1, state=state, source_trust=trust,
        content_sha=content_sha, chunk_count=len(chunks), file_id=file_id,
        data_class=data_class, obj_principals=principals, ext=ext,
        creator_id=uid, creator_name=uname,
    ))
    await _write_chunks(session, tenant_id=tenant_id, doc_id=doc_id, doc_version=1,
                        chunks=chunks, vectors=vectors, source_trust=trust,
                        actor=actor, obj_principals=principals, data_class=data_class)
    _audit(session, tenant_id, actor, "kb.document.create", doc_id,
           after={"title": title, "space_key": space_key, "state": state, "chunks": len(chunks),
                  "source_trust": trust, "data_class": data_class, "data_class_reasons": dc_reasons[:5]})
    await session.commit()
    await _invalidate_search_cache(tenant_id)  # 新文档可检——旧「拒答」缓存必须失效
    log.info("kb ingested", tenant=tenant_id, doc=str(doc_id), chunks=len(chunks),
             state=state, trust=trust, data_class=data_class)
    return {"doc_id": str(doc_id), "duplicate": False, "chunks": len(chunks), "state": state,
            "data_class": data_class, "data_class_reasons": dc_reasons[:5]}


async def _get_doc(session: AsyncSession, tenant_id: int, doc_id: int) -> KbDocument:
    doc = (
        await session.execute(
            select(KbDocument).where(KbDocument.tenant_id == tenant_id, KbDocument.id == doc_id,
                                     KbDocument.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if doc is None:
        raise KbNotFound(f"文档不存在：{doc_id}")
    return doc


async def get_document(session: AsyncSession, tenant_id: int, doc_id: int) -> KbDocument:
    """路由层取文档（权限前置检查用；不存在抛 KbNotFound，与「无权」不可区分）。"""
    return await _get_doc(session, tenant_id, doc_id)


async def list_documents(
    session: AsyncSession, tenant_id: int, *, space_key: str | None = None,
    state: str | None = None, page: int = 1, page_size: int = 50,
    caller_tokens: list[str] | None = None,
) -> tuple[list[dict], int]:
    """文档列表（P37/P38/P39 共用）：可按空间/状态过滤（state=proposed 即待审区视图）。

    caller_tokens：调用者主体令牌（与检索同一套 ACL）；缺省回退租户令牌仅为兼容旧调用，
    新调用必须显式传入——个人空间与竞对情报不能靠列表接口泄露元数据。"""
    tokens = caller_tokens if caller_tokens is not None else _tenant_principals(tenant_id)
    conds = ["d.tenant_id = :t", "d.deleted_at IS NULL",
             "d.obj_principals && CAST(:tokens AS text[])"]
    params: dict = {"t": tenant_id, "tokens": tokens}
    if space_key:
        conds.append("d.space_key = :space")
        params["space"] = space_key
    if state:
        conds.append("d.state = :state")
        params["state"] = state
    where = " AND ".join(conds)
    total = (await session.execute(
        sql_text(f"SELECT count(*) FROM kb_document d WHERE {where}"), params)).scalar_one()
    params["off"] = (page - 1) * page_size
    params["lim"] = min(page_size, 200)
    rows = (await session.execute(sql_text(
        f"SELECT d.id, d.space_key, d.title, d.doc_type, d.doc_version, d.state, d.chunk_count, "
        f"d.source_trust, d.creator_id, d.creator_name, d.reviewer_id, d.review_note, d.reviewed_at, "
        f"d.valid_from, d.valid_to, d.gmt_create_time, d.gmt_modify_time FROM kb_document d WHERE {where} "
        f"ORDER BY d.id DESC LIMIT :lim OFFSET :off"
    ), params)).mappings().all()
    docs = [{"id": str(r["id"]), "space_key": r["space_key"], "title": r["title"],
             "doc_type": r["doc_type"], "doc_version": r["doc_version"], "state": r["state"],
             "chunk_count": r["chunk_count"], "source_trust": r["source_trust"],
             "creator_id": str(r["creator_id"]), "creator_name": r["creator_name"],
             "reviewer_id": str(r["reviewer_id"]) if r["reviewer_id"] else None,
             "review_note": r["review_note"], "reviewed_at": r["reviewed_at"],
             "valid_from": r["valid_from"], "valid_to": r["valid_to"],
             "time": r["gmt_create_time"], "updated": r["gmt_modify_time"]} for r in rows]
    return docs, total


async def review_document(
    session: AsyncSession, tenant_id: int, actor: tuple[int, str], doc_id: int,
    decision: str, note: str | None = None,
) -> dict:
    """待审区 maker-checker（KB §12）：审核人 ≠ 创建人；reject 必须带理由。"""
    doc = await _get_doc(session, tenant_id, doc_id)
    if doc.state != "proposed":
        raise KbError(f"仅待审（proposed）文档可审（当前 state={doc.state}）")
    if decision not in ("approve", "reject"):
        raise KbError("decision 仅支持 approve / reject")
    if doc.creator_id == actor[0]:
        raise KbError("maker-checker：创建人不可审核自己的文档（KB §12 双人闸）")
    if decision == "reject" and not (note or "").strip():
        raise KbError("驳回必须附理由（P38 反例回流）")
    doc.state = "active" if decision == "approve" else "rejected"
    doc.reviewer_id = actor[0]
    doc.reviewed_at = datetime.now(timezone.utc)
    doc.review_note = (note or "").strip()[:255] or None
    _audit(session, tenant_id, actor, "kb.document.review", doc.id,
           before={"state": "proposed"}, after={"state": doc.state, "decision": decision, "note": doc.review_note})
    await session.commit()
    await _invalidate_search_cache(tenant_id)  # approve 即入检索面；reject 清掉旧命中缓存
    return {"doc_id": str(doc.id), "state": doc.state}


async def update_document(
    session: AsyncSession, tenant_id: int, actor: tuple[int, str], doc_id: int,
    content: str, title: str | None = None,
) -> dict:
    """版本化更新：内容变 → doc_version+1（新切分新嵌入）；旧版本 chunk 保留——
    检索只命中当前版本（superseded「可查不可检」由此达成），旧版引用可回看并标 [已过期]。"""
    doc = await _get_doc(session, tenant_id, doc_id)
    content = content.strip()
    if len(content) < 30:
        raise KbError("新内容过短（≥30 字符）")
    content_sha = hashlib.sha256(content.encode()).hexdigest()
    if content_sha == doc.content_sha:
        return {"doc_id": str(doc.id), "duplicate": True, "version": doc.doc_version, "state": doc.state}

    chunks = split_chunks(content)
    if not chunks:
        raise KbError("切分后无有效内容块（文档过短或纯标题）")
    vectors = await asyncio.to_thread(_chunks_to_vectors, chunks)

    # 密级只上调（新正文出现更高密级特征 → 文档与全部新 chunk 一并升）
    new_dc, dc_reasons = effective_data_class(doc.data_class, content[:200_000])
    old_dc = doc.data_class

    old_version = doc.doc_version
    new_version = old_version + 1
    # rejected 修订后重回待审；proposed/active 保持原状态语义（active 更新直接生效是 v1 简化，ADR-033）
    old_state = doc.state
    new_state = "proposed" if doc.state == "rejected" else doc.state
    doc.content_sha = content_sha
    doc.doc_version = new_version
    doc.chunk_count = len(chunks)
    doc.state = new_state
    doc.data_class = new_dc
    if dc_reasons:
        doc.ext = {**(doc.ext or {}), "data_class_reasons": dc_reasons[:5]}
    if title:
        doc.title = title[:255]
    await _write_chunks(session, tenant_id=tenant_id, doc_id=doc.id, doc_version=new_version,
                        chunks=chunks, vectors=vectors, source_trust=doc.source_trust,
                        actor=actor, obj_principals=list(doc.obj_principals or _space_principals(tenant_id, doc.space_key, doc.creator_id)),
                        data_class=doc.data_class)
    _audit(session, tenant_id, actor, "kb.document.update", doc.id,
           before={"version": old_version, "state": old_state, "data_class": old_dc},
           after={"version": new_version, "state": new_state, "chunks": len(chunks),
                  "data_class": new_dc, "data_class_reasons": dc_reasons[:5]})
    await session.commit()
    await _invalidate_search_cache(tenant_id)
    return {"doc_id": str(doc.id), "duplicate": False, "version": new_version, "state": new_state}


async def invalidate_document(
    session: AsyncSession, tenant_id: int, actor: tuple[int, str], doc_id: int,
    *, purge: bool = False, erase_original: bool = False,
) -> dict:
    """失效（软删）：文档 + 全部 chunk 不可见、不可检（P39 失效看板出口）。

    purge=True 走删除权级联（AI_KB_DESIGN §9.1，个保法第 47 条）：
    chunk 正文/向量/关键词索引物理清除、检索日志中的片段引用剔除、反馈注释清除、
    检索缓存失效；chunk 行保留为墓碑（id/doc/version/删除时间与依据）。
    erase_original=True 同时删除原始文件（SeaweedFS/本地）。Langfuse trace 能力所限走
    90 天 TTL，在审计 after 中显式披露（不伪称已清除）。
    """
    doc = await _get_doc(session, tenant_id, doc_id)
    old_state = doc.state  # 审计 before 取改前值（修复前误记已改后的 invalidated）
    old_dc = doc.data_class
    now = datetime.now(timezone.utc)
    doc.state = "invalidated"
    doc.deleted_at = now
    await session.execute(
        update(KbChunk).where(KbChunk.tenant_id == tenant_id, KbChunk.doc_id == doc.id).values(deleted_at=now)
    )
    _audit(session, tenant_id, actor, "kb.document.invalidate", doc.id,
           before={"state": old_state, "data_class": old_dc}, after={"state": "invalidated"})
    tombstone: dict = {}
    if purge:
        # 1) 正文/向量/tsv 物理清除（行保留为墓碑；embedding/tsv 是 PG 专有列，走 SQL）
        purged = (await session.execute(sql_text(
            "UPDATE kb_chunk SET text = '', embedding = NULL, tsv = NULL "
            "WHERE tenant_id = :t AND doc_id = :d"
        ), {"t": tenant_id, "d": doc.id})).rowcount or 0
        # 2) 检索日志只保留元数据引用 → 剔除该文档的片段引用（hits 为 JSON 列，转 jsonb 过滤）
        await session.execute(sql_text("""
            UPDATE kb_search_log s SET hits = (
                SELECT COALESCE(jsonb_agg(e), '[]'::jsonb)
                FROM jsonb_array_elements(s.hits::jsonb) e
                WHERE e->>'doc_id' <> :doc
            )::json
            WHERE s.tenant_id = :t AND s.hits IS NOT NULL
              AND jsonb_typeof(s.hits::jsonb) = 'array'
              AND EXISTS (SELECT 1 FROM jsonb_array_elements(s.hits::jsonb) e
                          WHERE e->>'doc_id' = :doc)
        """), {"t": tenant_id, "doc": str(doc.id)})
        # 3) 反馈注释可能含原文引用 → 清除注释与提问（保留采纳计数口径）
        await session.execute(sql_text(
            "UPDATE kb_feedback SET comment = NULL, query = '[已按删除权清除]' "
            "WHERE tenant_id = :t AND doc_id = :d"
        ), {"t": tenant_id, "d": doc.id})
        # 4) 原文件（可选）：删除物理文件，sys_file 行保留为墓碑
        original_erased = False
        if erase_original and doc.file_id:
            sf = (await session.execute(select(SysFile).where(
                SysFile.tenant_id == tenant_id, SysFile.id == doc.file_id))).scalar_one_or_none()
            if sf is not None:
                path = sf.storage_path
                try:
                    if path and os.path.isfile(path):
                        os.remove(path)
                        original_erased = True
                except OSError as exc:  # 文件系统异常不阻断删除权落库；审计留痕
                    await log.awarning("kb purge original failed", tenant=tenant_id,
                                       doc=str(doc.id), error=str(exc))
                sf.storage_path = None
                sf.scan_detail = {**(sf.scan_detail or {}), "purged_at": now.isoformat()}
        tombstone = {
            "doc_id": str(doc.id), "doc_version": doc.doc_version, "chunks_purged": int(purged),
            "deleted_at": now.isoformat(), "basis": "PIPL-47 删除权",
            "original_erased": original_erased if erase_original else False,
            "trace_policy": "Langfuse trace 明文 90 天 TTL（OPS 留存口径，不在本事务内删除）",
        }
        _audit(session, tenant_id, actor, "kb.document.purge", doc.id,
               before={"state": old_state}, after=tombstone)
    await session.commit()
    await _invalidate_search_cache(tenant_id)
    return {"doc_id": str(doc.id), "state": "invalidated", "purged": purge, **tombstone}


async def get_document_detail(
    session: AsyncSession, tenant_id: int, actor: tuple[int, str], doc_id: int,
    *, is_reviewer: bool = False, caller_tokens: list[str] | None = None,
) -> dict:
    """文档详情（元数据 + 全文 chunk 序列；P38 审核 / P37 查看共用）。

    权限口径：
    - active/superseded：必须命中文档 obj_principals（个人空间仅本人、竞对仅管理层）；
    - proposed/rejected（未生效内容）：创建人（改稿）或审核人（审核决策要看内容）；
    - 其余（无权）与「不存在」不可区分（IDOR 安全）。"""
    tokens = caller_tokens if caller_tokens is not None else _tenant_principals(tenant_id)
    doc = await _get_doc(session, tenant_id, doc_id)
    visible = bool(set(doc.obj_principals or []) & set(tokens))
    if doc.state in ("proposed", "rejected"):
        if doc.creator_id != actor[0] and not is_reviewer:
            raise KbNotFound(f"文档不存在：{doc_id}")
    elif not visible and doc.creator_id != actor[0]:
        raise KbNotFound(f"文档不存在：{doc_id}")
    rows = (
        await session.execute(
            sql_text(
                "SELECT c.seq, c.text, c.heading_path, c.block_kind, c.doc_version "
                "FROM kb_chunk c WHERE c.tenant_id = :t AND c.doc_id = :d AND c.doc_version = :v "
                "AND c.deleted_at IS NULL AND c.obj_principals && CAST(:tokens AS text[]) "
                "ORDER BY c.seq"
            ),
            {"t": tenant_id, "d": doc_id, "v": doc.doc_version, "tokens": tokens},
        )
    ).mappings().all()
    return {
        "doc_id": str(doc.id), "space_key": doc.space_key, "title": doc.title,
        "doc_type": doc.doc_type, "doc_version": doc.doc_version, "state": doc.state,
        "source_trust": doc.source_trust, "data_class": doc.data_class,
        "creator_id": str(doc.creator_id),
        "creator_name": doc.creator_name, "reviewer_id": str(doc.reviewer_id) if doc.reviewer_id else None,
        "review_note": doc.review_note, "valid_from": doc.valid_from, "valid_to": doc.valid_to,
        "chunks": [
            {"seq": r["seq"], "text": r["text"], "heading_path": r["heading_path"] or [],
             "block_kind": r["block_kind"], "doc_version": r["doc_version"]}
            for r in rows
        ],
    }


async def get_chunk_text(
    session: AsyncSession, tenant_id: int, actor: tuple[int, str], doc_id: int, seq: int,
    doc_version: int | None = None, *, is_reviewer: bool = False,
    caller_tokens: list[str] | None = None,
) -> dict:
    """引用回原文（再鉴权）：租户 ∧ obj_principals ∧ 未删；
    非 active 文档仅创建人可看原文，审核人/管理员（is_reviewer）为审核决策放行；旧版本回看带 [已过期] 标注。"""
    tokens = caller_tokens if caller_tokens is not None else _tenant_principals(tenant_id)
    doc = await _get_doc(session, tenant_id, doc_id)
    visible = bool(set(doc.obj_principals or []) & set(tokens))
    if doc.state not in ("active", "superseded"):
        if doc.creator_id != actor[0] and not is_reviewer:
            raise KbNotFound(f"文档不存在：{doc_id}")
    elif not visible and doc.creator_id != actor[0]:
        raise KbNotFound(f"文档不存在：{doc_id}")
    version = doc_version or doc.doc_version
    row = (
        await session.execute(
            sql_text(
                "SELECT c.id, c.seq, c.text, c.heading_path, c.block_kind, c.doc_version, c.source_trust "
                "FROM kb_chunk c "
                "WHERE c.tenant_id = :t AND c.doc_id = :d AND c.doc_version = :v AND c.seq = :s "
                "AND c.deleted_at IS NULL AND c.obj_principals && CAST(:tokens AS text[])"
            ),
            {"t": tenant_id, "d": doc_id, "v": version, "s": seq, "tokens": tokens},
        )
    ).mappings().first()
    if row is None:
        raise KbNotFound("引用不存在或无权访问")
    stale = version != doc.doc_version
    return {
        "doc_id": str(doc.id), "title": doc.title, "doc_version": row["doc_version"],
        "current_version": doc.doc_version, "seq": row["seq"], "text": row["text"],
        "heading_path": row["heading_path"] or [], "block_kind": row["block_kind"],
        "state": doc.state,
        "stale_note": f"[已过期 v{row['doc_version']}，现行 v{doc.doc_version}]" if stale else None,
    }


async def add_feedback(
    session: AsyncSession, tenant_id: int, user_id: int, *,
    query: str, chunk_id: int, doc_id: int, doc_version: int,
    useful: bool, comment: str | None = None,
) -> dict:
    """问答反馈（P40）：采纳/不准确（useful）；chunk 级被采纳率进融合权重（KB §6.1）。"""
    ok = (
        await session.execute(
            sql_text("SELECT c.id FROM kb_chunk c JOIN kb_document d ON d.id = c.doc_id AND d.tenant_id = c.tenant_id "
                     "WHERE c.tenant_id = :t AND c.id = :c AND c.deleted_at IS NULL AND d.deleted_at IS NULL"),
            {"t": tenant_id, "c": chunk_id},
        )
    ).scalar_one_or_none()
    if ok is None:
        raise KbNotFound("引用不存在")
    await session.execute(insert(KbFeedback).values(
        id=new_id(), tenant_id=tenant_id, user_id=user_id, query=query[:500],
        doc_id=doc_id, doc_version=doc_version, chunk_id=chunk_id,
        useful=useful, comment=(comment or "")[:500] or None,
    ))
    await session.commit()
    return {"feedback": "ok"}


async def feedback_summary(session: AsyncSession, tenant_id: int) -> dict:
    """P40 统计面：采纳/不准确计数 + 最近「不准确」注记（反例回流的最小版）。"""
    counts = (
        await session.execute(
            sql_text("SELECT useful, count(*) AS n FROM kb_feedback WHERE tenant_id = :t GROUP BY useful"),
            {"t": tenant_id},
        )
    ).mappings().all()
    adopted = next((r["n"] for r in counts if r["useful"]), 0)
    rejected = next((r["n"] for r in counts if not r["useful"]), 0)
    notes = (
        await session.execute(
            sql_text("SELECT f.comment, f.gmt_create_time, d.title FROM kb_feedback f "
                     "JOIN kb_document d ON d.id = f.doc_id "
                     "WHERE f.tenant_id = :t AND NOT f.useful AND f.comment IS NOT NULL "
                     "ORDER BY f.gmt_create_time DESC LIMIT 20"),
            {"t": tenant_id},
        )
    ).mappings().all()
    total = adopted + rejected
    return {
        "adopted": adopted, "rejected": rejected,
        "adoption_rate": round(adopted / total, 4) if total else None,
        "recent_rejections": [{"comment": r["comment"], "title": r["title"], "time": r["gmt_create_time"]} for r in notes],
    }


# ---------------------------------------------------------------- 检索（kb.search 契约）

def _token_fingerprint(caller_tokens: list[str]) -> str:
    """缓存键含 caller_token_set_fingerprint（KB §6.3：权限集变 → 缓存必失效）。"""
    return hashlib.sha256(",".join(sorted(caller_tokens)).encode()).hexdigest()[:12]


async def _invalidate_search_cache(tenant_id: int) -> None:
    """文档变更/失效后清租户级检索缓存（v1 全清，键空间小可接受）。"""
    try:
        v = get_valkey()
        async for key in v.scan_iter(match=f"kb:search:{tenant_id}:*"):
            await v.delete(key)
    except Exception as exc:  # 缓存不可用不阻断写路径
        await log.awarning("kb cache invalidate failed", tenant=tenant_id, error=str(exc))


def _fuse_score(rerank_norm: float, sim: float, recency: float, trust: float, adoption: float) -> float:
    """融合权重（KB §6.1）：0.45·rerank + 0.25·相似度 + 0.10·新近度 + 0.10·source_trust + 0.10·被采纳率。"""
    return 0.45 * rerank_norm + 0.25 * sim + 0.10 * recency + 0.10 * trust + 0.10 * adoption


def _recency_days(created: datetime | None) -> float:
    if created is None:
        return 90.0
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - created).total_seconds() / 86400)


# 重排预算（A-06 / 〔K25〕）：原 300ms 在 40 条候选下必超时；本机 Qwen3-Reranker-0.6B
# Q8_0 全 GPU（-ngl 99）实测 40×500–800 字 P95 ≈0.8s（冷启 ~1.1s），取 2s 留冷启动/尖峰余量。
# 超时仍按 RRF 序透传并 rerank_degraded=true 留痕（不伪造）。可用 NOVA_RERANK_TIMEOUT_S 覆盖。
RERANK_TIMEOUT_S = float(os.environ.get("NOVA_RERANK_TIMEOUT_S") or 2.0)


async def _rerank(candidates: list[dict], query: str = "") -> tuple[list[dict], bool]:
    """交叉编码重排（A-06）：Qwen3-Reranker-0.6B（§2-8 模型定案），载体 = llama.cpp rerank 端点
    （GPU f16；TEI cpu 在 AMD/WSL 实证 MKL 崩溃、Infinity latest 的 transformers 不识 qwen3，
    llama-server --rerank 与主模型同载体形态）。超时/不可达 → 按 RRF 序透传并显式记降级
    （rerank_degraded=true 落 kb_search_log，不伪造为 false——ADR-033 口径）。"""
    if not candidates:
        return candidates, False
    ranked = sorted(candidates, key=lambda c: -c["rrf"])
    base_url = (os.environ.get("NOVA_RERANK_URL") or "http://172.30.0.1:8090").rstrip("/")
    key = os.environ.get("NOVA_RERANK_KEY") or ""
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        async with httpx.AsyncClient(timeout=RERANK_TIMEOUT_S) as client:
            resp = await client.post(f"{base_url}/v1/rerank", headers=headers, json={
                "model": "qwen3-reranker-0.6b",
                "query": query,
                "documents": [(c["row"]["text"] or "")[:1600] for c in ranked],
            })
        if resp.status_code != 200:
            return _degraded_rerank(ranked)
        results = resp.json().get("results", [])
        if len(results) != len(ranked):
            return _degraded_rerank(ranked)
        for c, item in zip(ranked, results):  # results[].index 与请求顺序一致（实测）
            c["rerank_norm"] = float(item.get("relevance_score", 0.0))
        return sorted(ranked, key=lambda c: -c["rerank_norm"]), False
    except (httpx.TimeoutException, httpx.HTTPError, ValueError):
        return _degraded_rerank(ranked)


def _degraded_rerank(ranked: list[dict]) -> tuple[list[dict], bool]:
    """降级重排：RRF 名次归一占位（真值不可得时不伪造，rerank_degraded=true 显式留痕）。"""
    for rank, c in enumerate(ranked):
        c["rerank_norm"] = 1.0 - rank / max(1, len(ranked))
    return ranked, True


async def search(
    session: AsyncSession, tenant_id: int, user_id: int, query: str, *,
    space_key: str | None = None, space_keys: list[str] | None = None,
    k: int = TOP_K, caller_tokens: list[str] | None = None,
    data_class_max: int = 3,
) -> dict:
    """混合检索：三路召回 → RRF → 候选 40 → rerank（真载体，降级显式留痕）→ 融合权重 → 复核权限 → top k → 日志/缓存。

    data_class_max：本次调用允许进入 prompt 的最高密级（默认 3 = L4 永不进入任何 prompt，
    TOOLS §6.1/AI_DESIGN §8.4.1）；由调用方按 skill/agent/tenant/端点四源取最小后传入。
    space_keys：多空间联合检索（标书起草需要 bid_lib+tech_lib；复盘需要 precedent+competitor）。
    """
    t0 = time.perf_counter()
    qhash = hashlib.sha256(query.encode()).hexdigest()[:16]
    tokens = caller_tokens or _tenant_principals(tenant_id)
    scope_key = space_key or (",".join(sorted(space_keys)) if space_keys else "*")
    cache_key = (f"kb:search:{tenant_id}:{scope_key}:{data_class_max}:"
                 f"{_token_fingerprint(tokens)}:{qhash}")

    # 检索上限（v1 等价「单 run ≤6」，ADR-033）：60s 窗口按租户×用户计数；系统调用（user_id=0，
    # 标书起草/审批预审/采集）不占用户配额，否则一次多空间起草就会把用户的 6 次额度打满。
    if user_id:
        recent = (
            await session.execute(
                sql_text("SELECT count(*) AS n FROM kb_search_log WHERE tenant_id = :t AND user_id = :u "
                         "AND gmt_create_time >= now() - interval '60 seconds'"),
                {"t": tenant_id, "u": user_id},
            )
        ).scalar_one()
        if recent >= SEARCH_LIMIT_PER_MIN:
            raise KbRateLimit(f"检索过于频繁：60 秒内最多 {SEARCH_LIMIT_PER_MIN} 次，请稍后再试")

    # 缓存（命中也写留痕行——kb_search_log 是回放口径的一部分）
    try:
        cached = await get_valkey().get(cache_key)
    except Exception:
        cached = None
    if cached:
        payload = json.loads(cached)
        payload["cache_hit"] = True
        payload["latency_ms"] = int((time.perf_counter() - t0) * 1000)
        # rerank_degraded 取缓存内真实值（修复前硬编码 True——留痕失真，违反「不静默降级」口径）
        await _log_search(session, tenant_id, user_id, query, qhash, payload,
                          vector_enabled=payload["vector_enabled"], latency=payload["latency_ms"],
                          cache_hit=True, rerank_degraded=bool(payload.get("rerank_degraded")),
                          dropped_unauth=0,
                          dropped_cross_profile=int(payload.get("dropped_cross_profile", 0)))
        return payload

    vector_enabled = False
    qvec = None
    try:
        # to_thread：sentence-transformers encode 是同步 torch 推理——直调会阻塞 event loop
        #（模型热时一句 ~50ms，冷加载 ~4s；预热在 api lifespan 已做，此处兜住漏网场景）
        qvec = await asyncio.to_thread(embed_query, query)
        vector_enabled = True
    except Exception as exc:  # 载体不可用 → 关键词路兜底（可解释降级）
        await log.awarning("vector path unavailable, keyword-only", error=str(exc))

    if space_key:
        cond = "AND d.space_key = :space"
    elif space_keys:
        cond = "AND d.space_key = ANY(:spaces)"
    else:
        cond = ""
    params: dict = {"t": tenant_id, "q": query, "k": CANDIDATE_POOL, "tokens": tokens,
                    "profile": embed_profile(), "dc_max": data_class_max}
    if space_key:
        params["space"] = space_key
    elif space_keys:
        params["spaces"] = list(space_keys)
    # 权限过滤在召回 SQL 内（〔K1〕）；只命中当前版本（旧版「可查不可检」）；
    # 有效期过滤（契约 §3.4：state=active ∧ valid_from/to；过期资质检索不可见随 I6 到期预警）；
    # 密级过滤（AI_DESIGN §8.4.1）：文档与 chunk 双重约束，L4 永不进入任何 prompt。
    guards = ("c.tenant_id = :t AND c.deleted_at IS NULL AND d.deleted_at IS NULL "
              "AND d.state = 'active' AND c.doc_version = d.doc_version "
              "AND (d.valid_from IS NULL OR d.valid_from <= now()) "
              "AND (d.valid_to IS NULL OR d.valid_to >= now()) "
              "AND c.obj_principals && CAST(:tokens AS text[]) "
              "AND d.data_class <= :dc_max AND c.data_class <= :dc_max "
              "AND c.embed_profile = :profile")  # 〔K33〕检索侧同 profile 谓词（A-06；跨档命中丢弃并计数）
    base_cols = ("c.id AS chunk_id, c.doc_id, c.doc_version, c.seq, c.text, c.heading_path, c.block_kind, "
                 "c.source_trust, c.data_class, d.title, d.space_key, d.gmt_create_time")

    # 路 1：关键词（jieba 分词 + ts_rank_cd；tsquery OR 连接，失败降级为空路而非 500）
    kw_rows: list = []
    tsq = _tsquery_tokens(query)
    try:
        kw_sql = sql_text(f"""
            SELECT {base_cols}, ts_rank_cd(c.tsv, to_tsquery('jiebacfg', :tsq)) AS score
            FROM kb_chunk c JOIN kb_document d ON d.id = c.doc_id AND d.tenant_id = c.tenant_id
            WHERE {guards} {cond} AND c.tsv @@ to_tsquery('jiebacfg', :tsq)
            ORDER BY score DESC LIMIT :k
        """)
        kw_rows = (await session.execute(kw_sql, dict(params, tsq=tsq))).mappings().all()
    except Exception as exc:
        await log.awarning("keyword path failed (tsquery)", error=str(exc), tsq=tsq)
        await session.rollback()

    # 路 2：向量（HNSW 余弦；embedding <=> :qv 为余弦距离 = 1 - 余弦相似度）
    # 会话级兜底（A-06 / N98）：库级 hnsw.iterative_scan 由迁移 b6f1c8a3e5d2 显式化，
    # 这里 SET LOCAL 再保险——连接池复用的会话在库级设置生效前的窗口也不退化为先扫后滤。
    if qvec is not None:
        await session.execute(sql_text(
            "SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true), "
            "set_config('hnsw.max_scan_tuples', '20000', true), set_config('hnsw.ef_search', '100', true)"))
    vec_rows: list = []
    if qvec is not None:
        vec_sql = sql_text(f"""
            SELECT {base_cols}, 1 - (c.embedding <=> CAST(:qv AS vector)) AS score,
                   (c.embedding <=> CAST(:qv AS vector)) AS _dist
            FROM kb_chunk c JOIN kb_document d ON d.id = c.doc_id AND d.tenant_id = c.tenant_id
            WHERE {guards} {cond}
            ORDER BY c.embedding <=> CAST(:qv AS vector) LIMIT :k
        """)
        params_v = dict(params, qv="[" + ",".join(f"{x:.6f}" for x in qvec) + "]")
        vec_rows = (await session.execute(vec_sql, params_v)).mappings().all()
        # 〔K33〕跨档丢弃计数：召回不满 pool 时才伴随计数（单 profile 常态为 0，多 profile 后 >0 即混检风险信号）
        dropped_cross_profile = 0
        if len(vec_rows) < CANDIDATE_POOL and vec_rows:
            worst = float(vec_rows[-1]["_dist"]) if "_dist" in dict(vec_rows[-1]) else None
            guards_cross = guards.replace("AND c.embed_profile = :profile", "AND c.embed_profile <> :profile")
            cross_sql = sql_text(f"""
                SELECT count(*) FROM kb_chunk c JOIN kb_document d ON d.id = c.doc_id AND d.tenant_id = c.tenant_id
                WHERE {guards_cross} {cond} AND c.embedding <=> CAST(:qv AS vector) <= :worst
            """)
            dropped_cross_profile = int((await session.execute(
                cross_sql, dict(params_v, worst=worst if worst is not None else 2.0))).scalar_one() or 0)
    else:
        dropped_cross_profile = 0

    # 路 3：元数据精确直查（文档标题精确命中——「问某文档」场景直达，KB §5.1）
    meta_rows = (await session.execute(sql_text(f"""
        SELECT {base_cols}, 1.0 AS score
        FROM kb_chunk c JOIN kb_document d ON d.id = c.doc_id AND d.tenant_id = c.tenant_id
        WHERE {guards} {cond} AND lower(d.title) = lower(:q)
        ORDER BY c.seq LIMIT :k
    """), params)).mappings().all()

    # RRF 融合（k=60 常数；三路各自排名）
    pool: dict[int, dict] = {}
    for path_rows, key in ((kw_rows, "kw"), (vec_rows, "vec"), (meta_rows, "meta")):
        for rank, row in enumerate(path_rows, start=1):
            item = pool.setdefault(row["chunk_id"], {
                "row": dict(row), "kw": 0.0, "vec": 0.0, "meta": 0.0, "cosine": None, "ts": 0.0})
            item[key] += 1.0 / (60 + rank)
            if key == "vec":
                item["cosine"] = float(row["score"])
            elif key == "kw":
                item["ts"] = max(item["ts"], float(row["score"]))
    for item in pool.values():
        item["rrf"] = item["kw"] + item["vec"] + item["meta"]

    candidates = sorted(pool.values(), key=lambda x: -x["rrf"])[:CANDIDATE_POOL]

    # 被采纳率（kb_feedback 聚合；冷启动 0）
    adoption: dict[int, float] = {}
    if candidates:
        fb = (await session.execute(sql_text(
            "SELECT chunk_id, sum(CASE WHEN useful THEN 1 ELSE 0 END) AS up, "
            "sum(CASE WHEN NOT useful THEN 1 ELSE 0 END) AS down FROM kb_feedback "
            "WHERE tenant_id = :t AND chunk_id = ANY(:ids) GROUP BY chunk_id"
        ), {"t": tenant_id, "ids": [c["row"]["chunk_id"] for c in candidates]})).mappings().all()
        for r in fb:
            tot = int(r["up"]) + int(r["down"])
            adoption[r["chunk_id"]] = (int(r["up"]) / tot) if tot else 0.0

    ranked, rerank_degraded = await _rerank(candidates, query)

    # 融合打分（KB §6.1 权重）
    for c in ranked:
        row = c["row"]
        sim = max(c.get("cosine") or 0.0, min(1.0, c.get("ts") or 0.0))
        recency = 1.0 / (1.0 + _recency_days(row.get("gmt_create_time")) / 90.0)
        trust = SOURCE_TRUST_WEIGHT.get(row.get("source_trust") or "tenant_authored", 0.8)
        c["sim"] = sim
        c["fused"] = _fuse_score(c["rerank_norm"], sim, recency, trust, adoption.get(row["chunk_id"], 0.0))

    # τ 拒答（作用于 RRF 前的向量原始相似度）：top1 < 0.35 且关键词/元数据路无命中
    top_vec = vec_rows[0]["score"] if vec_rows else 0.0
    tau_fail = vector_enabled and top_vec < REFUSE_COSINE_TAU and not kw_rows and not meta_rows
    top = [] if tau_fail else sorted(ranked, key=lambda c: -c["fused"])[:k]
    refused = tau_fail or not top

    # 重排后再实时复核权限（dropped_unauth > 0 告警）
    dropped_unauth = 0
    if top:
        ok_ids = {
            r["chunk_id"] for r in (await session.execute(sql_text(
                "SELECT c.id AS chunk_id FROM kb_chunk c JOIN kb_document d ON d.id = c.doc_id AND d.tenant_id = c.tenant_id "
                f"WHERE c.tenant_id = :t AND c.id = ANY(:ids) AND {guards}"
            ), {"t": tenant_id, "ids": [c["row"]["chunk_id"] for c in top], "tokens": tokens,
                "dc_max": data_class_max,
                "profile": embed_profile()})).mappings().all()
        }
        before = len(top)
        top = [c for c in top if c["row"]["chunk_id"] in ok_ids]
        dropped_unauth = before - len(top)
        if dropped_unauth > 0:
            await log.awarning("kb dropped_unauth after rerank", tenant=tenant_id, dropped=dropped_unauth)
        refused = refused or not top

    hits = []
    for item in top:
        row = item["row"]
        hits.append({
            "chunk_id": str(row["chunk_id"]), "doc_id": str(row["doc_id"]),
            "doc_version": row["doc_version"], "seq": row["seq"],
            "title": row["title"], "space_key": row["space_key"],
            "heading_path": row["heading_path"] or [],
            "block_kind": row["block_kind"],
            "source_trust": row["source_trust"], "data_class": row["data_class"],
            # quote 供 UI 摘要；text 供答案层逐字引用与 grounding（修复前只回 160 字，
            # 答案层只能看到片段开头，引用校验与拒答判定必然失真）
            "quote": (row["text"] or "")[:160],
            "text": (row["text"] or "")[:4000],
            "score_kw": round(item["kw"], 6), "score_vec": round(item["vec"], 6),
            "cosine": round(item["cosine"], 4) if item["cosine"] is not None else None,
            "fused": round(item["fused"], 4),
        })

    latency = int((time.perf_counter() - t0) * 1000)
    refuse_reason = None
    if refused:
        if vector_enabled:
            refuse_reason = f"知识库中没有与「{query[:30]}」相关的内容（top1 相似度 {top_vec:.2f} < 阈值 {REFUSE_COSINE_TAU}）"
        else:
            refuse_reason = f"知识库中没有与「{query[:30]}」相关的内容（关键词无命中；向量路暂不可用）"
    payload = {"refused": refused, "refuse_reason": refuse_reason, "hits": hits,
               "top_cosine": round(float(top_vec), 4) if vector_enabled else None,
               "vector_enabled": vector_enabled, "latency_ms": latency,
               "rerank_degraded": rerank_degraded, "cache_hit": False,
               "dropped_cross_profile": dropped_cross_profile}
    await _log_search(session, tenant_id, user_id, query, qhash, payload,
                      vector_enabled=vector_enabled, latency=latency, cache_hit=False,
                      rerank_degraded=rerank_degraded, dropped_unauth=dropped_unauth,
                      dropped_cross_profile=dropped_cross_profile)
    try:
        cache_payload = {kk: vv for kk, vv in payload.items() if kk not in ("cache_hit", "latency_ms")}
        await get_valkey().set(cache_key, json.dumps(cache_payload), ex=CACHE_TTL)
    except Exception:
        pass  # 缓存写失败不影响结果
    return payload


async def _log_search(
    session: AsyncSession, tenant_id: int, user_id: int, query: str, qhash: str, payload: dict,
    *, vector_enabled: bool, latency: int, cache_hit: bool, rerank_degraded: bool, dropped_unauth: int,
    dropped_cross_profile: int = 0,
) -> None:
    # 日志只留引用元数据（chunk_id/标题/分数）；chunk 全文可能很长，且属知识正文，
    # 不进检索留痕表（删除权/留存口径 KB §9.1）。
    log_hits = [{k: v for k, v in h.items() if k != "text"} for h in payload["hits"]]
    await session.execute(insert(KbSearchLog).values(
        id=new_id(), tenant_id=tenant_id, user_id=user_id, query=query, query_hash=qhash,
        hits=log_hits, returned=0 if payload["refused"] else len(payload["hits"]),
        refused=payload["refused"], refuse_reason=payload["refuse_reason"],
        vector_enabled=vector_enabled, latency_ms=latency,
        rerank_degraded=rerank_degraded, cache_hit=cache_hit, dropped_unauth=dropped_unauth,
        dropped_cross_profile=dropped_cross_profile,
    ))
    await session.commit()
