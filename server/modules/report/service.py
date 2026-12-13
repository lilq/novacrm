"""报告制品服务（AI_INSIGHT_GOVERNANCE_DESIGN §4.1）。

边界：只做报告/版本/状态/复核批次的确定性读写；不 import `ai/`、不调用模型。
LLM 叙事由组装层生成后传入 `add_revision`。
"""
from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.audit_chain import audit_write
from infra.snowflake import new_id
from modules.report.models import AiFactBundle, AiReport, AiReportRevision
from modules.review import service as review_service

REPORT_STATUSES = ("draft", "in_review", "approved", "published", "archived", "superseded", "discarded")


def _now() -> datetime:
    return datetime.now(UTC)


def report_source(report_id: int, revision_no: int) -> str:
    return f"report:{report_id}:rev{revision_no}"


async def create_fact_bundle(session: AsyncSession, tenant_id: int, *, kind: str, payload: dict,
                             payload_sha: str, data_quality: dict, as_of: datetime,
                             period_start: date | None = None, period_end: date | None = None,
                             run_id: int | None = None, actor: tuple[int, str] | None = None) -> AiFactBundle:
    uid, uname = actor or (0, "system")
    bundle = AiFactBundle(
        id=new_id(), tenant_id=tenant_id, kind=kind[:64], period_start=period_start,
        period_end=period_end, payload=payload, payload_sha=payload_sha,
        data_quality=data_quality, as_of=as_of, run_id=run_id,
        creator_id=uid, creator_name=uname,
    )
    session.add(bundle)
    await session.flush()
    return bundle


async def get_or_create_report(session: AsyncSession, tenant_id: int, *, kind: str,
                               period_start: date, period_end: date, title: str,
                               actor: tuple[int, str]) -> AiReport:
    report = (await session.execute(select(AiReport).where(
        AiReport.tenant_id == tenant_id, AiReport.kind == kind,
        AiReport.period_start == period_start, AiReport.period_end == period_end,
        AiReport.deleted_at.is_(None)))).scalars().first()
    if report is not None:
        return report
    uid, uname = actor
    report = AiReport(
        id=new_id(), tenant_id=tenant_id, kind=kind[:64], period_start=period_start,
        period_end=period_end, title=title[:255], status="draft",
        creator_id=uid, creator_name=uname,
    )
    session.add(report)
    await session.flush()
    return report


async def add_revision(session: AsyncSession, tenant_id: int, report: AiReport, *, content_md: str,
                       content_json: dict, content_sha: str, fact_bundle: AiFactBundle | None,
                       generated_by: str, skill_id: str | None = None, skill_version: str | None = None,
                       model: str | None = None, degraded: bool = False,
                       degraded_reason: str | None = None, run_id: int | None = None,
                       actor: tuple[int, str] | None = None) -> AiReportRevision:
    uid, uname = actor or (0, "system")
    max_no = (await session.execute(select(func.max(AiReportRevision.revision_no)).where(
        AiReportRevision.tenant_id == tenant_id, AiReportRevision.report_id == report.id,
        AiReportRevision.deleted_at.is_(None)))).scalar() or 0
    revision = AiReportRevision(
        id=new_id(), tenant_id=tenant_id, report_id=report.id, revision_no=int(max_no) + 1,
        content_md=content_md, content_json=content_json, content_sha=content_sha,
        fact_bundle_id=fact_bundle.id if fact_bundle else None,
        generated_by=generated_by[:16], skill_id=skill_id, skill_version=skill_version,
        model=model, degraded=degraded, degraded_reason=degraded_reason, run_id=run_id,
        creator_id=uid, creator_name=uname,
    )
    session.add(revision)
    await session.flush()
    report.current_revision_id = revision.id
    report.status = "in_review" if report.status in ("draft", "discarded") else report.status
    report.modifier_id, report.modifier_name = uid, uname
    await audit_write(session, tenant_id, category="REPORT", action="report.generate",
                      actor_id=uid, actor_name=uname, target_type="ai_report",
                      target_id=str(report.id), run_id=run_id,
                      after={"revision": revision.revision_no, "content_sha": content_sha,
                             "generated_by": generated_by, "degraded": degraded})
    await session.flush()
    return revision


async def create_report_review_batch(session: AsyncSession, tenant_id: int, report: AiReport,
                                     revision: AiReportRevision, *,
                                     actor: tuple[int, str]) -> dict:
    """把报告中的指标/结论/亮点转成可勾选复核项（部分批准）。"""
    content = revision.content_json or {}
    items: list[dict] = []
    source = report_source(report.id, revision.revision_no)
    for key, metric in (content.get("metrics") or {}).items():
        if not isinstance(metric, dict) or metric.get("this") is None:
            continue
        items.append({
            "item_key": review_service.stable_item_key("report_publish", source, f"metric:{key}"),
            "item_type": "metric", "summary": f"指标 {key}：本周 {metric.get('this')} / 上周 {metric.get('last')}",
            "evidence": {"metric": key, "this": metric.get("this"), "last": metric.get("last")},
            "recommended_action": "approve", "risk": "low",
            "payload": {"metric": key},
        })
    for i, claim in enumerate(content.get("claims") or []):
        text = str(claim.get("text") or "")[:120]
        items.append({
            "item_key": review_service.stable_item_key("report_publish", source, f"claim:{i}:{text}"),
            "item_type": "claim", "summary": text or f"结论 {i + 1}",
            "evidence": {"evidence_key": claim.get("evidence_key")},
            "recommended_action": "approve", "risk": "medium",
            "payload": {"claim_index": i},
        })
    for item in (content.get("entities") or {}).get("top_opportunities") or []:
        items.append({
            "item_key": review_service.stable_item_key("report_publish", source, f"highlight:{item.get('id')}"),
            "item_type": "highlight", "summary": f"亮点商机：{item.get('name')}（{item.get('score')}）",
            "evidence": {"obj_id": item.get("id"), "score": item.get("score")},
            "recommended_action": "approve", "risk": "low",
            "payload": {"obj_id": item.get("id")},
        })
    out = await review_service.create_batch(session, tenant_id, kind="report_publish",
                                            source=source, items=items, actor=actor)
    return out


async def approve_report(session: AsyncSession, tenant_id: int, report: AiReport,
                         actor: tuple[int, str]) -> AiReport:
    uid, uname = actor
    report.status = "approved"
    report.approved_by = uid
    report.approved_at = _now()
    report.modifier_id, report.modifier_name = uid, uname
    await audit_write(session, tenant_id, category="REPORT", action="report.approve",
                      actor_id=uid, actor_name=uname, target_type="ai_report", target_id=str(report.id),
                      after={"status": "approved", "revision_id": str(report.current_revision_id)})
    await session.flush()
    return report


async def reject_report(session: AsyncSession, tenant_id: int, report: AiReport,
                        actor: tuple[int, str], reason: str | None = None) -> AiReport:
    uid, uname = actor
    report.status = "draft"
    report.modifier_id, report.modifier_name = uid, uname
    await audit_write(session, tenant_id, category="REPORT", action="report.reject",
                      actor_id=uid, actor_name=uname, target_type="ai_report", target_id=str(report.id),
                      after={"status": "draft", "reason": (reason or "")[:500]})
    await session.flush()
    return report


async def mark_published(session: AsyncSession, tenant_id: int, report: AiReport, revision: AiReportRevision,
                         actor: tuple[int, str]) -> AiReport:
    uid, uname = actor
    report.status = "published"
    report.latest_published_revision_id = revision.id
    report.modifier_id, report.modifier_name = uid, uname
    await audit_write(session, tenant_id, category="REPORT", action="report.publish",
                      actor_id=uid, actor_name=uname, target_type="ai_report", target_id=str(report.id),
                      after={"status": "published", "revision": revision.revision_no})
    await session.flush()
    return report


async def get_report(session: AsyncSession, tenant_id: int, report_id: int) -> AiReport | None:
    return (await session.execute(select(AiReport).where(
        AiReport.id == report_id, AiReport.tenant_id == tenant_id,
        AiReport.deleted_at.is_(None)))).scalars().first()


async def get_revision(session: AsyncSession, tenant_id: int, revision_id: int | None) -> AiReportRevision | None:
    if not revision_id:
        return None
    return (await session.execute(select(AiReportRevision).where(
        AiReportRevision.id == revision_id, AiReportRevision.tenant_id == tenant_id,
        AiReportRevision.deleted_at.is_(None)))).scalars().first()


async def list_revisions(session: AsyncSession, tenant_id: int, report_id: int) -> list[AiReportRevision]:
    return list((await session.execute(select(AiReportRevision).where(
        AiReportRevision.report_id == report_id, AiReportRevision.tenant_id == tenant_id,
        AiReportRevision.deleted_at.is_(None)).order_by(AiReportRevision.revision_no.desc()))).scalars().all())


async def list_reports(session: AsyncSession, tenant_id: int, *, kind: str | None = None,
                       limit: int = 20) -> list[AiReport]:
    q = select(AiReport).where(AiReport.tenant_id == tenant_id, AiReport.deleted_at.is_(None))
    if kind:
        q = q.where(AiReport.kind == kind)
    q = q.order_by(AiReport.period_start.desc(), AiReport.gmt_create_time.desc()).limit(max(1, min(limit, 100)))
    return list((await session.execute(q)).scalars().all())


def report_view(report: AiReport, revision: AiReportRevision | None) -> dict:
    return {
        "report_id": str(report.id), "kind": report.kind, "title": report.title,
        "period_start": report.period_start.isoformat(), "period_end": report.period_end.isoformat(),
        "status": report.status,
        "current_revision": revision.revision_no if revision else None,
        "content_sha": revision.content_sha if revision else None,
        "degraded": revision.degraded if revision else None,
        "degraded_reason": revision.degraded_reason if revision else None,
        "generated_by": revision.generated_by if revision else None,
        "content_md": revision.content_md if revision else "",
        "content_json": revision.content_json if revision else {},
    }


__all__ = ["REPORT_STATUSES", "add_revision", "approve_report", "create_fact_bundle",
           "create_report_review_batch", "get_or_create_report", "get_report", "get_revision",
           "list_reports", "list_revisions", "mark_published", "reject_report", "report_source",
           "report_view"]
