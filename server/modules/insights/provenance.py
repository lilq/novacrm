"""AI 内容 provenance 与改写率（AI_INSIGHT_GOVERNANCE_DESIGN §4.9）。

口径：只记录「AI 草稿 → 人工终稿」的事实，不把 AI 生成内容计为人工活动。
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from modules.insights.governance_models import AiContentProvenance


def edit_distance(before: str, after: str, max_len: int = 2000) -> int:
    """字符级 Levenshtein（截断到 max_len，避免长文本 O(n*m) 拖垮请求）。"""
    a = str(before or "")[:max_len]
    b = str(after or "")[:max_len]
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(cur[j - 1] + 1, prev[j] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


async def record(session: AsyncSession, tenant_id: int, *, obj_type: str, obj_id: int,
                 field_name: str, run_id: int | None = None, ai_generated: bool = True,
                 human_edited: bool = False, before: str | None = None, after: str | None = None,
                 accepted_at: datetime | None = None, skill_id: str | None = None,
                 skill_version: str | None = None, model: str | None = None,
                 actor: tuple[int, str] | None = None) -> AiContentProvenance:
    uid, uname = actor or (0, "system")
    distance = edit_distance(before or "", after or "") if human_edited else 0
    row = AiContentProvenance(
        id=new_id(), tenant_id=tenant_id, obj_type=obj_type[:64], obj_id=int(obj_id),
        field_name=field_name[:64], run_id=run_id, ai_generated=bool(ai_generated),
        human_edited=bool(human_edited), edit_distance=distance,
        accepted_at=accepted_at or (datetime.now(UTC) if human_edited else None),
        skill_id=skill_id, skill_version=skill_version, model=model,
        creator_id=uid, creator_name=uname,
    )
    session.add(row)
    await session.flush()
    return row


async def metrics(session: AsyncSession, tenant_id: int, *, days: int = 30) -> dict:
    since = datetime.now(UTC) - timedelta(days=max(1, days))
    rows = (await session.execute(select(
        func.count().label("total"),
        func.count().filter(AiContentProvenance.ai_generated.is_(True)).label("ai_generated"),
        func.count().filter(AiContentProvenance.human_edited.is_(True)).label("human_edited"),
        func.avg(AiContentProvenance.edit_distance).label("avg_edit_distance"),
    ).where(AiContentProvenance.tenant_id == tenant_id,
           AiContentProvenance.deleted_at.is_(None),
           AiContentProvenance.gmt_create_time >= since))).mappings().first()
    total = int(rows["total"] or 0)
    ai_generated = int(rows["ai_generated"] or 0)
    human_edited = int(rows["human_edited"] or 0)
    return {
        "period_days": days,
        "total": total,
        "ai_generated": ai_generated,
        "human_edited": human_edited,
        "rewrite_rate": round(human_edited / ai_generated, 4) if ai_generated else None,
        "first_pass_accept_rate": round((ai_generated - human_edited) / ai_generated, 4)
        if ai_generated else None,
        "avg_edit_distance": round(float(rows["avg_edit_distance"] or 0), 2) if human_edited else None,
    }


__all__ = ["edit_distance", "metrics", "record"]
