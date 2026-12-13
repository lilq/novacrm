"""批量复核服务（AI_INSIGHT_GOVERNANCE_DESIGN §4.5）。

语义：
- 稳定 item_key = sha256(kind:source:external_id_or_title)，重跑同一批不产生重复项；
- 部分批准：只提交 decision ∈ approve/edit 且未 committed 的项；
- 决策带 base_version 时做乐观校验，冲突返回 REVIEW.STALE；
- 本模块只做批次/条目状态，不直接写业务表；业务入库由调用方按返回项执行。
"""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from modules.review.models import AiReviewBatch, AiReviewItem

DECISIONS = ("pending", "approve", "reject", "edit")
COMMITTABLE = ("approve", "edit")


class ReviewError(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def stable_item_key(kind: str, source: str | None, external_id: str) -> str:
    raw = f"{kind}:{source or ''}:{external_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


async def create_batch(session: AsyncSession, tenant_id: int, *, kind: str, source: str | None,
                       items: list[dict], actor: tuple[int, str]) -> dict:
    if not items:
        raise ReviewError("REVIEW.EMPTY", "复核批次至少需要 1 个条目")
    uid, uname = actor
    batch = AiReviewBatch(
        id=new_id(), tenant_id=tenant_id, kind=kind[:32], source=(source or "")[:64] or None,
        status="open", total=0, creator_id=uid, creator_name=uname,
    )
    session.add(batch)
    await session.flush()
    seen: set[str] = set()
    created = 0
    for raw in items:
        summary = str(raw.get("summary") or "").strip()
        if not summary:
            continue
        item_key = str(raw.get("item_key") or "").strip()
        if not item_key:
            item_key = stable_item_key(kind, source, str(raw.get("external_id") or summary))
        if item_key in seen:
            continue
        seen.add(item_key)
        session.add(AiReviewItem(
            id=new_id(), tenant_id=tenant_id, batch_id=batch.id, item_key=item_key[:64],
            item_type=str(raw.get("item_type") or "candidate")[:32],
            summary=summary[:500], evidence=raw.get("evidence") or {},
            recommended_action=(str(raw.get("recommended_action") or "approve")[:16]),
            risk=(str(raw.get("risk") or "low")[:16]),
            score=float(raw["score"]) if raw.get("score") is not None else None,
            decision="pending", base_version=raw.get("base_version"),
            payload=raw.get("payload") or {}, creator_id=uid, creator_name=uname,
        ))
        created += 1
    batch.total = created
    await session.flush()
    return {"batch_id": str(batch.id), "total": created, "kind": batch.kind, "source": batch.source}


async def list_batch(session: AsyncSession, tenant_id: int, batch_id: int) -> dict:
    batch = (await session.execute(select(AiReviewBatch).where(
        AiReviewBatch.id == batch_id, AiReviewBatch.tenant_id == tenant_id,
        AiReviewBatch.deleted_at.is_(None)))).scalars().first()
    if batch is None:
        raise ReviewError("REVIEW.NOT_FOUND", "复核批次不存在")
    items = (await session.execute(select(AiReviewItem).where(
        AiReviewItem.batch_id == batch_id, AiReviewItem.tenant_id == tenant_id,
        AiReviewItem.deleted_at.is_(None)).order_by(AiReviewItem.id))).scalars().all()
    return {
        "batch_id": str(batch.id), "kind": batch.kind, "source": batch.source,
        "status": batch.status, "total": batch.total,
        "items": [{
            "item_key": i.item_key, "item_type": i.item_type, "summary": i.summary,
            "evidence": i.evidence, "recommended_action": i.recommended_action, "risk": i.risk,
            "score": i.score, "decision": i.decision, "reason": i.reason,
            "decided_by": str(i.decided_by) if i.decided_by else None,
            "committed_at": i.committed_at.isoformat() if i.committed_at else None,
        } for i in items],
    }


async def decide(session: AsyncSession, tenant_id: int, batch_id: int, decisions: list[dict],
                 actor: tuple[int, str]) -> dict:
    if not decisions:
        raise ReviewError("REVIEW.EMPTY", "至少提交 1 条决策")
    uid, uname = actor
    batch = (await session.execute(select(AiReviewBatch).where(
        AiReviewBatch.id == batch_id, AiReviewBatch.tenant_id == tenant_id,
        AiReviewBatch.deleted_at.is_(None)))).scalars().first()
    if batch is None:
        raise ReviewError("REVIEW.NOT_FOUND", "复核批次不存在")
    keys = [str(d.get("item_key") or "") for d in decisions if d.get("item_key")]
    rows = (await session.execute(select(AiReviewItem).where(
        AiReviewItem.batch_id == batch_id, AiReviewItem.tenant_id == tenant_id,
        AiReviewItem.item_key.in_(keys), AiReviewItem.deleted_at.is_(None)))).scalars().all()
    by_key = {r.item_key: r for r in rows}
    updated = 0
    for d in decisions:
        key = str(d.get("item_key") or "")
        item = by_key.get(key)
        if item is None:
            continue
        decision = str(d.get("decision") or "pending").lower()
        if decision not in DECISIONS:
            raise ReviewError("REVIEW.INVALID_DECISION", f"非法决策：{decision}")
        base = d.get("base_version")
        if base is not None and int(base) != int(item.version):
            raise ReviewError("REVIEW.STALE", f"条目 {key} 已被他人更新")
        item.decision = decision
        item.reason = (str(d.get("reason") or "")[:500]) or None
        item.decided_by = uid
        item.decided_at = _now()
        if d.get("patch") and isinstance(d["patch"], dict):
            item.payload = {**(item.payload or {}), **d["patch"]}
        updated += 1
    await session.flush()
    return {"batch_id": str(batch.id), "updated": updated}


async def commit(session: AsyncSession, tenant_id: int, batch_id: int, *,
                 item_keys: list[str] | None, actor: tuple[int, str]) -> dict:
    """提交已批准项；幂等：已 committed 的项不再重复返回。"""
    uid, uname = actor
    q = select(AiReviewItem).where(
        AiReviewItem.batch_id == batch_id, AiReviewItem.tenant_id == tenant_id,
        AiReviewItem.decision.in_(COMMITTABLE), AiReviewItem.committed_at.is_(None),
        AiReviewItem.deleted_at.is_(None))
    if item_keys:
        q = q.where(AiReviewItem.item_key.in_(item_keys))
    rows = (await session.execute(q)).scalars().all()
    now = _now()
    for item in rows:
        item.committed_at = now
        item.modifier_id = uid
        item.modifier_name = uname
    await session.flush()
    pending = (await session.execute(select(func.count()).select_from(AiReviewItem).where(
        AiReviewItem.batch_id == batch_id, AiReviewItem.tenant_id == tenant_id,
        AiReviewItem.decision == "pending", AiReviewItem.deleted_at.is_(None)))).scalar() or 0
    batch = (await session.execute(select(AiReviewBatch).where(
        AiReviewBatch.id == batch_id, AiReviewBatch.tenant_id == tenant_id))).scalars().first()
    if batch is not None:
        batch.status = "open" if pending else "committed"
    return {
        "batch_id": str(batch_id), "committed": len(rows),
        "pending": int(pending),
        "items": [{"item_key": i.item_key, "item_type": i.item_type, "decision": i.decision,
                   "payload": i.payload} for i in rows],
    }


__all__ = ["COMMITTABLE", "DECISIONS", "ReviewError", "commit", "create_batch", "decide",
           "list_batch", "stable_item_key"]
