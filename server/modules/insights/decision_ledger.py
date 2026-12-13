"""人工改判台账（AI_INSIGHT_GOVERNANCE_DESIGN §4.10）。

用途：把 Plan 改判、评分覆盖、分类纠正沉淀为可复用证据；EV6/EV7 读取做失败聚类。
边界：只存 AI 值/人工值/理由/证据，不复制业务正文；L3/L4 内容不入台账。
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from modules.insights.governance_models import AiDecisionLedger


async def record(session: AsyncSession, tenant_id: int, *, obj_type: str, obj_id: int, kind: str,
                 ai_value: dict | None, human_value: dict | None, reason: str | None = None,
                 caveat: str | None = None, evidence: dict | None = None,
                 expires_at: datetime | None = None, taxonomy_version: str | None = None,
                 skill_id: str | None = None, skill_version: str | None = None,
                 actor: tuple[int, str] | None = None) -> AiDecisionLedger:
    uid, uname = actor or (0, "system")
    row = AiDecisionLedger(
        id=new_id(), tenant_id=tenant_id, obj_type=obj_type[:64], obj_id=int(obj_id),
        kind=kind[:64], ai_value=ai_value, human_value=human_value,
        reason=(reason or "")[:500] or None, caveat=(caveat or "")[:500] or None,
        evidence=evidence or {}, decided_by=uid, decided_at=datetime.now(UTC),
        expires_at=expires_at, taxonomy_version=taxonomy_version,
        skill_id=skill_id, skill_version=skill_version,
        creator_id=uid, creator_name=uname,
    )
    session.add(row)
    await session.flush()
    return row


async def list_entries(session: AsyncSession, tenant_id: int, *, obj_type: str | None = None,
                       obj_id: int | None = None, include_expired: bool = False,
                       limit: int = 50) -> list[dict]:
    q = select(AiDecisionLedger).where(
        AiDecisionLedger.tenant_id == tenant_id, AiDecisionLedger.deleted_at.is_(None))
    if obj_type:
        q = q.where(AiDecisionLedger.obj_type == obj_type)
    if obj_id is not None:
        q = q.where(AiDecisionLedger.obj_id == int(obj_id))
    if not include_expired:
        q = q.where((AiDecisionLedger.expires_at.is_(None)) |
                    (AiDecisionLedger.expires_at > datetime.now(UTC)))
    q = q.order_by(AiDecisionLedger.decided_at.desc()).limit(max(1, min(limit, 200)))
    rows = (await session.execute(q)).scalars().all()
    return [{
        "id": str(r.id), "obj_type": r.obj_type, "obj_id": str(r.obj_id), "kind": r.kind,
        "ai_value": r.ai_value, "human_value": r.human_value, "reason": r.reason,
        "caveat": r.caveat, "expires_at": r.expires_at.isoformat() if r.expires_at else None,
        "decided_by": str(r.decided_by) if r.decided_by else None,
        "decided_at": r.decided_at.isoformat() if r.decided_at else None,
    } for r in rows]


async def recurring(session: AsyncSession, tenant_id: int, *, days: int = 30, limit: int = 20) -> list[dict]:
    """按 (obj_type, kind) 统计近期改判频次，供 EV6/EV7 做改进候选。"""
    since = datetime.now(UTC) - timedelta(days=max(1, days))
    rows = (await session.execute(select(
        AiDecisionLedger.obj_type, AiDecisionLedger.kind, func.count().label("n"),
    ).where(AiDecisionLedger.tenant_id == tenant_id,
           AiDecisionLedger.deleted_at.is_(None),
           AiDecisionLedger.decided_at >= since).group_by(
        AiDecisionLedger.obj_type, AiDecisionLedger.kind).order_by(
        func.count().desc()).limit(max(1, min(limit, 100))))).mappings().all()
    return [{"obj_type": r["obj_type"], "kind": r["kind"], "count": int(r["n"])} for r in rows]


__all__ = ["list_entries", "record", "recurring"]
