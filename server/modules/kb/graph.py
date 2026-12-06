"""知识图谱索引与多跳扩展（V3-P2-2）。

- 索引：对 kb_chunk 文本做确定性实体/关系抽取（机构、引号术语、共现/要求/属于），
  落 kb_graph_edge（source_doc_id/source_chunk_id 可回指原文）。
- 扩展：Agentic RAG 检索后取命中片段的实体，返回 1 跳邻居术语，用于补检查询改写
  （不直接绕开 kb.search 的权限与密级过滤）。
"""
from __future__ import annotations

import re

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from modules.kb.models import KbChunk

_QUOTED = re.compile(r"[「『《\"]([\u4e00-\u9fa5A-Za-z0-9\-_]{2,30})[」』》\"]")
_ORG = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9]{2,30}(?:有限公司|集团|股份公司|设计院|研究院|事务所|中心))")
_REQUIRE = re.compile(r"(资质|证书|认证|许可证|业绩|保证金|检测报告|安全生产)")
_IS_A = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9]{2,20})(?:属于|是)([\u4e00-\u9fa5A-Za-z0-9]{2,20})")


def extract_entities(text: str, limit: int = 12) -> list[str]:
    """实体抽取：引号术语 + 机构后缀；去重保序。"""
    out: list[str] = []
    for m in _QUOTED.finditer(text or ""):
        out.append(m.group(1))
    for m in _ORG.finditer(text or ""):
        out.append(m.group(1))
    seen: set[str] = set()
    uniq: list[str] = []
    for e in out:
        e = e.strip()
        if e and e not in seen:
            seen.add(e)
            uniq.append(e)
        if len(uniq) >= limit:
            break
    return uniq


def extract_edges(text: str, limit: int = 12) -> list[dict]:
    entities = extract_entities(text)
    edges: list[dict] = []
    for ent in entities:
        if _REQUIRE.search(text or ""):
            edges.append({"from_type": "concept", "from_id": ent[:128], "relation": "requires",
                          "to_type": "concept", "to_id": "资质要求", "weight": 0.55})
    for m in _IS_A.finditer(text or ""):
        edges.append({"from_type": "concept", "from_id": m.group(1)[:128], "relation": "is_a",
                      "to_type": "concept", "to_id": m.group(2)[:128], "weight": 0.5})
    for i in range(len(entities)):
        for j in range(i + 1, min(len(entities), i + 4)):
            edges.append({"from_type": "concept", "from_id": entities[i][:128], "relation": "co_occurs",
                          "to_type": "concept", "to_id": entities[j][:128], "weight": 0.4})
    # 去重
    seen: set[tuple] = set()
    out: list[dict] = []
    for e in edges:
        key = (e["from_type"], e["from_id"], e["relation"], e["to_type"], e["to_id"])
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
        if len(out) >= limit:
            break
    return out


async def _upsert(session: AsyncSession, tenant_id: int, e: dict, *, doc_id: int, chunk_id: int,
                  actor: tuple[int, str]) -> None:
    await session.execute(text(
        "INSERT INTO kb_graph_edge (id, tenant_id, from_type, from_id, relation, to_type, to_id, "
        "weight, source_doc_id, source_chunk_id, status, creator_id, creator_name) "
        "VALUES (:id, :t, :ft, :fi, :r, :tt, :ti, :w, :d, :c, 1, :m, :mn) "
        "ON CONFLICT (tenant_id, from_type, from_id, relation, to_type, to_id) "
        "WHERE deleted_at IS NULL AND status = 1 "
        "DO UPDATE SET weight = EXCLUDED.weight, source_doc_id = EXCLUDED.source_doc_id, "
        "source_chunk_id = EXCLUDED.source_chunk_id, gmt_modify_time = now()"),
        {"id": new_id(), "t": tenant_id, "ft": e["from_type"], "fi": e["from_id"], "r": e["relation"],
         "tt": e["to_type"], "ti": e["to_id"], "w": e.get("weight", 0.5), "d": doc_id,
         "c": chunk_id, "m": actor[0], "mn": actor[1]})


async def index_chunks(session: AsyncSession, tenant_id: int, *, doc_id: int | None = None,
                       limit: int = 500, actor: tuple[int, str] = (0, "system")) -> dict:
    """为文档（或全租户片段）建图：同一 chunk 重跑幂等（边 upsert）。"""
    q = select(KbChunk).where(KbChunk.tenant_id == tenant_id, KbChunk.deleted_at.is_(None))
    if doc_id is not None:
        q = q.where(KbChunk.doc_id == doc_id)
    rows = (await session.execute(q.order_by(KbChunk.id).limit(max(1, min(limit, 2000))))).scalars().all()
    chunks = edges = 0
    for c in rows:
        es = extract_edges(c.text or "")
        if not es:
            continue
        chunks += 1
        for e in es:
            await _upsert(session, tenant_id, e, doc_id=c.doc_id, chunk_id=c.id, actor=actor)
            edges += 1
    return {"chunks": chunks, "edges": edges, "scanned": len(rows)}


async def list_edges(session: AsyncSession, tenant_id: int, *, doc_id: int | None = None,
                     limit: int = 100) -> list[dict]:
    cond = " AND source_doc_id = :d" if doc_id is not None else ""
    rows = (await session.execute(text(
        "SELECT id, from_type, from_id, relation, to_type, to_id, weight, source_doc_id, "
        "source_chunk_id, gmt_create_time FROM kb_graph_edge "
        f"WHERE tenant_id = :t AND deleted_at IS NULL AND status = 1{cond} "
        "ORDER BY id DESC LIMIT :lim"),
        {"t": tenant_id, "d": doc_id, "lim": max(1, min(limit, 500))})).mappings().all()
    return [dict(r) for r in rows]


async def expand_from_hits(session: AsyncSession, tenant_id: int, hits: list[dict],
                           limit: int = 4) -> list[dict]:
    """从命中的 chunk 文本取实体 → 1 跳邻居术语（供补检查询改写）。"""
    terms: list[str] = []
    for h in hits[:8]:
        terms.extend(extract_entities(str(h.get("quote") or "")))
    terms = list(dict.fromkeys(terms))[:12]
    if not terms:
        return []
    rows = (await session.execute(text(
        "SELECT from_id, relation, to_id, weight FROM kb_graph_edge "
        "WHERE tenant_id = :t AND deleted_at IS NULL AND status = 1 "
        "AND (from_id = ANY(:terms) OR to_id = ANY(:terms)) "
        "ORDER BY weight DESC LIMIT :lim"), {"t": tenant_id, "terms": terms, "lim": max(1, limit * 4)}
    )).mappings().all()
    out: list[dict] = []
    seen: set[str] = set()
    for r in rows:
        other = r["to_id"] if r["from_id"] in terms else r["from_id"]
        if other in terms or other in seen:
            continue
        seen.add(other)
        out.append({"entity": other, "relation": r["relation"], "weight": float(r["weight"])})
        if len(out) >= limit:
            break
    return out
