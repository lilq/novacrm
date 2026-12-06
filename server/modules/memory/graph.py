"""时序记忆关系图（V3-P1-2）。

边 = (tenant, from_type/from_id, relation, to_type/to_id) + 双时态 valid_from/valid_to。
用途：记忆检索 1 跳扩展（谁与谁相关）、关系时间线、人工纠错（失效边）。

约束：边只做导航，**不参与授权**——命中后仍回到 memory.search 的锚点鉴权与 RLS。
"""
from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id

RELATIONS = frozenset({
    "works_at", "owns", "manages", "decision_maker_of", "contact_of",
    "competitor_of", "related_to", "requires", "is_a", "co_occurs",
})

_EDGE_SELECT = (
    "SELECT id, from_type, from_id, relation, to_type, to_id, valid_from, valid_to, "
    "confidence, source_memory_id, status, gmt_create_time "
    "FROM agent_memory_edge WHERE tenant_id = :t AND deleted_at IS NULL"
)


async def upsert_edge(session: AsyncSession, tenant_id: int, *, from_type: str, from_id: str,
                      relation: str, to_type: str, to_id: str,
                      valid_from: datetime | None = None, valid_to: datetime | None = None,
                      confidence: float | None = 0.6, source_memory_id: int | None = None,
                      actor: tuple[int, str] = (0, "system")) -> dict:
    """幂等写入：同 (from, relation, to) 的 active 边更新有效期/置信度，不重复插入。"""
    if relation not in RELATIONS:
        raise ValueError(f"未知关系类型 {relation}（允许：{sorted(RELATIONS)}）")
    existing = (await session.execute(text(
        _EDGE_SELECT + " AND from_type=:ft AND from_id=:fi AND relation=:r "
        "AND to_type=:tt AND to_id=:ti AND status=1 LIMIT 1"),
        {"t": tenant_id, "ft": from_type, "fi": from_id, "r": relation,
         "tt": to_type, "ti": to_id})).mappings().first()
    if existing:
        await session.execute(text(
            "UPDATE agent_memory_edge SET valid_from=COALESCE(:vf, valid_from), "
            "valid_to=:vt, confidence=COALESCE(:c, confidence), modifier_id=:m, modifier_name=:mn, "
            "gmt_modify_time=now() WHERE id=:id AND tenant_id=:t"),
            {"vf": valid_from, "vt": valid_to, "c": confidence, "m": actor[0], "mn": actor[1],
             "id": existing["id"], "t": tenant_id})
        return {"id": str(existing["id"]), "created": False}
    eid = new_id()
    await session.execute(text(
        "INSERT INTO agent_memory_edge (id, tenant_id, from_type, from_id, relation, to_type, to_id, "
        "valid_from, valid_to, confidence, source_memory_id, status, creator_id, creator_name) "
        "VALUES (:id, :t, :ft, :fi, :r, :tt, :ti, :vf, :vt, :c, :sm, 1, :m, :mn)"),
        {"id": eid, "t": tenant_id, "ft": from_type, "fi": from_id, "r": relation,
         "tt": to_type, "ti": to_id, "vf": valid_from, "vt": valid_to, "c": confidence,
         "sm": source_memory_id, "m": actor[0], "mn": actor[1]})
    return {"id": str(eid), "created": True}


async def list_edges(session: AsyncSession, tenant_id: int, *, anchor_type: str, anchor_id: str,
                     include_inactive: bool = False, limit: int = 50) -> list[dict]:
    cond = "" if include_inactive else " AND status = 1 AND (valid_to IS NULL OR valid_to > now())"
    rows = (await session.execute(text(
        _EDGE_SELECT + f" AND ((from_type=:at AND from_id=:ai) OR (to_type=:at AND to_id=:ai)){cond} "
        "ORDER BY gmt_create_time DESC LIMIT :lim"),
        {"t": tenant_id, "at": anchor_type, "ai": str(anchor_id), "lim": max(1, min(limit, 200))}
    )).mappings().all()
    return [dict(r) for r in rows]


async def neighbors(session: AsyncSession, tenant_id: int, anchors: list[dict],
                    limit: int = 8) -> list[dict]:
    """1 跳邻居锚点（去重、排除自身）。"""
    out: dict[tuple[str, str], dict] = {}
    for a in anchors[:8]:
        rows = await list_edges(session, tenant_id, anchor_type=str(a.get("type")),
                                anchor_id=str(a.get("id")), limit=20)
        for r in rows:
            src = (str(r["from_type"]), str(r["from_id"]))
            dst = (str(r["to_type"]), str(r["to_id"]))
            me = (str(a.get("type")), str(a.get("id")))
            other = dst if src == me else src
            if other == me:
                continue
            out.setdefault(other, {"type": other[0], "id": other[1],
                                   "relation": r["relation"], "via": me[0] + ":" + me[1]})
            if len(out) >= limit:
                return list(out.values())
    return list(out.values())


async def invalidate_edge(session: AsyncSession, tenant_id: int, edge_id: int,
                          actor: tuple[int, str]) -> bool:
    rs = await session.execute(text(
        "UPDATE agent_memory_edge SET status=2, modifier_id=:m, modifier_name=:mn, gmt_modify_time=now() "
        "WHERE id=:id AND tenant_id=:t AND deleted_at IS NULL AND status=1"),
        {"id": edge_id, "t": tenant_id, "m": actor[0], "mn": actor[1]})
    return bool(rs.rowcount)


_PERSON_ROLE = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9]{2,20}?)(?:是|为|担任)([\u4e00-\u9fa5A-Za-z0-9]{2,30}?)(?:的)?"
    r"(负责人|决策人|联系人|采购负责人|技术负责人|项目经理)")
_COMPETITOR = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9]{2,30}?)(?:与|和|对标)([\u4e00-\u9fa5A-Za-z0-9]{2,30}?)"
                         r"(?:是)?(竞争对手|竞对)")
_ORG = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9]{2,30}(?:有限公司|集团|股份公司|设计院|研究院|事务所))")


def extract_edges(text: str, *, anchor: dict | None = None, max_edges: int = 8) -> list[dict]:
    """从一段记忆/跟进文本抽取关系边（确定性正则，不调模型）。

    返回 [{from_type, from_id, relation, to_type, to_id, confidence}]。
    锚点（当前对象）优先作为 from；未识别时用文本中的机构实体。
    """
    edges: list[dict] = []
    base = anchor or {}
    for m in _PERSON_ROLE.finditer(text or ""):
        person, org, role = m.group(1), m.group(2), m.group(3)
        edges.append({"from_type": base.get("type") or "person", "from_id": str(base.get("id") or person),
                      "relation": "decision_maker_of" if "决策" in role or "负责" in role else "contact_of",
                      "to_type": "org", "to_id": org, "confidence": 0.6})
    for m in _COMPETITOR.finditer(text or ""):
        edges.append({"from_type": "org", "from_id": m.group(1), "relation": "competitor_of",
                      "to_type": "org", "to_id": m.group(2), "confidence": 0.55})
    orgs = [m.group(1) for m in _ORG.finditer(text or "")]
    if len(orgs) >= 2:
        edges.append({"from_type": "org", "from_id": orgs[0], "relation": "related_to",
                      "to_type": "org", "to_id": orgs[1], "confidence": 0.45})
    if base and orgs:
        edges.append({"from_type": str(base.get("type")), "from_id": str(base.get("id")),
                      "relation": "related_to", "to_type": "org", "to_id": orgs[0], "confidence": 0.5})
    # 去重 + 上限
    seen: set[tuple] = set()
    out: list[dict] = []
    for e in edges:
        key = (e["from_type"], e["from_id"], e["relation"], e["to_type"], e["to_id"])
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
        if len(out) >= max_edges:
            break
    return out


async def extract_and_upsert(session: AsyncSession, tenant_id: int, *, text: str,
                             anchor: dict | None, source_memory_id: int | None,
                             actor: tuple[int, str]) -> list[dict]:
    out = []
    for e in extract_edges(text, anchor=anchor):
        res = await upsert_edge(session, tenant_id, **e, source_memory_id=source_memory_id,
                                valid_from=datetime.now(UTC), actor=actor)
        out.append({**e, **res})
    return out
