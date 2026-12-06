"""记忆摘要 / 反思产物（P2-2）。

设计口径：语义记忆只经 memory.extract 抽取链路产生（MEMORY §11），反思不得改写 agent_memory；
本模块把同一锚点上的多条 L2 软知识做**确定性聚合**成一份摘要（ai_memory_digest），供画像页/
详情页展示。只聚合 data_class ≤ L2 的键——L3 的 contact.* 不进共享摘要，避免摘要成为越权通道。
"""
from __future__ import annotations

import json

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id

from .service import TRUST_LABELS

ANCHOR_TYPES = {"customer": "crm_customer", "project": "crm_opportunity", "contact": "crm_contact"}
LABELS = {
    "customer.preference": "客户偏好",
    "customer.decision_note": "决策链",
    "project.commitment": "承诺事项",
    "contact.comm_pref": "沟通偏好",
    "user.reply_style": "回复风格",
}
MAX_ITEMS = 20


async def build_digest(session: AsyncSession, tenant_id: int, anchor_type: str, anchor_id: int) -> dict:
    if anchor_type not in ANCHOR_TYPES:
        raise ValueError("anchor_type 须为 customer/project/contact")
    needle = json.dumps([{"type": anchor_type, "id": str(anchor_id)}])
    rows = (await session.execute(text("""
        SELECT id, mem_key, value_text, trust_level, pinned
        FROM agent_memory
        WHERE tenant_id = :t AND status = 1 AND data_class <= 2
          AND anchor_refs @> CAST(:needle AS jsonb)
          AND (expires_at IS NULL OR expires_at > now())
          AND (valid_to IS NULL OR valid_to > now())
        ORDER BY pinned DESC, trust_level DESC, recorded_at DESC
        LIMIT :lim"""), {"t": tenant_id, "needle": needle, "lim": MAX_ITEMS})).mappings().all()
    items = [{"memory_id": str(r["id"]), "mem_key": r["mem_key"], "value_text": r["value_text"],
              "trust_level": int(r["trust_level"]), "trust_label": TRUST_LABELS.get(int(r["trust_level"]), ""),
              "pinned": bool(r["pinned"])} for r in rows]
    text_out = "\n".join(f"- [{LABELS.get(i['mem_key'], i['mem_key'])}] {i['value_text']}" for i in items)
    content = {"anchor_type": anchor_type, "anchor_id": str(anchor_id), "text": text_out, "items": items}
    if items:
        await session.execute(text("""
            INSERT INTO ai_memory_digest (id, tenant_id, anchor_type, anchor_id, content, memory_ids,
                                          data_class, gmt_create_time, gmt_modify_time)
            VALUES (:id, :t, :at, :aid, CAST(:c AS jsonb), :mids, 2, now(), now())
            ON CONFLICT (tenant_id, anchor_type, anchor_id)
            DO UPDATE SET content = EXCLUDED.content, memory_ids = EXCLUDED.memory_ids,
                          gmt_modify_time = now()"""),
            {"id": new_id(), "t": tenant_id, "at": anchor_type, "aid": int(anchor_id),
             "c": json.dumps(content, ensure_ascii=False), "mids": [int(i["memory_id"]) for i in items]})
    await session.flush()
    return content


async def get_digest(session: AsyncSession, tenant_id: int, anchor_type: str, anchor_id: int) -> dict:
    row = (await session.execute(text(
        "SELECT content, gmt_modify_time FROM ai_memory_digest "
        "WHERE tenant_id = :t AND anchor_type = :at AND anchor_id = :aid"),
        {"t": tenant_id, "at": anchor_type, "aid": int(anchor_id)})).mappings().first()
    if row is None:
        return {"anchor_type": anchor_type, "anchor_id": str(anchor_id), "text": "", "items": []}
    data = dict(row["content"] or {})
    data["updated_at"] = row["gmt_modify_time"]
    return data


async def refresh_tenant_digests(session: AsyncSession, tenant_id: int, limit: int = 200) -> int:
    """为有 L2 记忆的客户刷新摘要（作业调用；只覆盖客户锚点，项目/联系人按需生成）。"""
    rows = (await session.execute(text("""
        SELECT DISTINCT (a->>'id')::bigint AS aid
        FROM agent_memory m, jsonb_array_elements(m.anchor_refs) a
        WHERE m.tenant_id = :t AND m.status = 1 AND m.data_class <= 2
          AND a->>'type' = 'customer' AND (a->>'id') ~ '^[0-9]+$'
        LIMIT :lim"""), {"t": tenant_id, "lim": limit})).scalars().all()
    for aid in rows:
        await build_digest(session, tenant_id, "customer", int(aid))
    return len(rows)


__all__ = ["ANCHOR_TYPES", "build_digest", "get_digest", "refresh_tenant_digests"]
