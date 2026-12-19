"""报告制品 API（AI_INSIGHT_GOVERNANCE_DESIGN §4.1/§4.6）。

入口：生成/列表/详情/版本/复核/批准/发布/发布尝试/重生成。
权限：生成/批准/发布仅租户管理员（report.manage 的 v1 简化）；复核同权限。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.identity.models import SysMembershipRole, SysRole
from modules.identity.service import PrincipalContext, is_flag_on
from modules.report import publish as publish_service
from modules.report import service as report_service
from modules.review import service as review_service
from modules.review.models import AiReviewBatch

from ..deps import actor_of, require_principal
from ..report_assembly import generate_weekly_report

router = APIRouter(prefix="/insight-reports", tags=["reports"])


async def _latest_batch(session: AsyncSession, tenant_id: int, source: str):
    return (await session.execute(select(AiReviewBatch).where(
        AiReviewBatch.tenant_id == tenant_id,
        AiReviewBatch.source == source).order_by(AiReviewBatch.id.desc()).limit(1))).scalars().first()


async def _tenant_admin(session: AsyncSession, principal: PrincipalContext) -> bool:
    roles = (await session.execute(
        select(SysRole.code).join(SysMembershipRole, SysMembershipRole.role_id == SysRole.id)
        .where(SysMembershipRole.membership_id == principal.membership_id))).scalars().all()
    return "tenant_admin" in roles or "*" in roles


async def _require_admin(session: AsyncSession, principal: PrincipalContext) -> None:
    if not await _tenant_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "报告管理仅租户管理员"})


class GenerateBody(BaseModel):
    period: str | None = Field(default=None, max_length=32)
    refresh: bool = True
    fact_bundle_id: int | None = None


@router.post("/weekly/generate")
async def generate_weekly(body: GenerateBody, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_report_artifact"):
        raise HTTPException(status_code=403, detail={"code": "REPORT.DISABLED",
                                                     "message": "报告制品未开启（ff_report_artifact）"})
    await _require_admin(session, principal)
    try:
        out = await generate_weekly_report(
            session, principal.tenant_id, actor_of(principal), period=body.period,
            refresh=body.refresh, fact_bundle_id=body.fact_bundle_id)
        await session.commit()
        return {"code": "OK", "data": out}
    except RuntimeError as exc:
        if str(exc) == "KILL.RUNNING":
            raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                         "message": "AI 全局止血生效中"}) from exc
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc


@router.get("")
async def list_reports(kind: str | None = None, limit: int = 20,
                       session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    reports = await report_service.list_reports(session, principal.tenant_id, kind=kind, limit=limit)
    out = []
    for report in reports:
        revision = await report_service.get_revision(session, principal.tenant_id, report.current_revision_id)
        item = report_service.report_view(report, revision)
        item.pop("content_md", None)
        item.pop("content_json", None)
        out.append(item)
    return {"code": "OK", "data": out}


@router.get("/{report_id}")
async def get_report(report_id: int, session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    report = await report_service.get_report(session, principal.tenant_id, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail={"code": "REPORT.NOT_FOUND"})
    revision = await report_service.get_revision(session, principal.tenant_id, report.current_revision_id)
    data = report_service.report_view(report, revision)
    if revision is not None:
        source = report_service.report_source(report.id, revision.revision_no)
        batch = await _latest_batch(session, principal.tenant_id, source)
        if batch is not None:
            data["review_batch_id"] = str(batch.id)
    return {"code": "OK", "data": data}


@router.get("/{report_id}/revisions")
async def list_revisions(report_id: int, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    report = await report_service.get_report(session, principal.tenant_id, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail={"code": "REPORT.NOT_FOUND"})
    revisions = await report_service.list_revisions(session, principal.tenant_id, report_id)
    return {"code": "OK", "data": [{
        "revision": r.revision_no, "content_sha": r.content_sha, "generated_by": r.generated_by,
        "skill_id": r.skill_id, "skill_version": r.skill_version, "model": r.model,
        "degraded": r.degraded, "degraded_reason": r.degraded_reason,
        "fact_bundle_id": str(r.fact_bundle_id) if r.fact_bundle_id else None,
        "time": r.gmt_create_time.isoformat() if r.gmt_create_time else None,
    } for r in revisions]}


class ReviewBody(BaseModel):
    items: list[dict] = Field(min_length=1, max_length=200)
    commit: bool = True
    approve: bool = False


@router.post("/{report_id}/review")
async def review_report(report_id: int, body: ReviewBody, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    report = await report_service.get_report(session, principal.tenant_id, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail={"code": "REPORT.NOT_FOUND"})
    revision = await report_service.get_revision(session, principal.tenant_id, report.current_revision_id)
    if revision is None:
        raise HTTPException(status_code=422, detail={"code": "REPORT.NO_REVISION"})
    source = report_service.report_source(report.id, revision.revision_no)
    batch = await _latest_batch(session, principal.tenant_id, source)
    if batch is None:
        raise HTTPException(status_code=422, detail={"code": "REPORT.NO_REVIEW_BATCH"})
    batch_id = batch.id
    try:
        decided = await review_service.decide(session, principal.tenant_id, batch_id, body.items,
                                              actor_of(principal))
        committed = {"committed": 0, "pending": 0}
        if body.commit:
            committed = await review_service.commit(session, principal.tenant_id, batch_id,
                                                    item_keys=None, actor=actor_of(principal))
        if body.approve and committed.get("pending", 0) == 0:
            report = await report_service.approve_report(session, principal.tenant_id, report,
                                                         actor_of(principal))
        await session.commit()
        return {"code": "OK", "data": {"batch_id": str(batch_id), "decided": decided,
                                       "commit": committed, "report_status": report.status}}
    except review_service.ReviewError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)}) from exc


@router.post("/{report_id}/approve")
async def approve_report(report_id: int, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    report = await report_service.get_report(session, principal.tenant_id, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail={"code": "REPORT.NOT_FOUND"})
    report = await report_service.approve_report(session, principal.tenant_id, report, actor_of(principal))
    await session.commit()
    return {"code": "OK", "data": {"report_id": str(report.id), "status": report.status}}


class RejectBody(BaseModel):
    reason: str = Field(default="", max_length=500)


@router.post("/{report_id}/reject")
async def reject_report(report_id: int, body: RejectBody, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    report = await report_service.get_report(session, principal.tenant_id, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail={"code": "REPORT.NOT_FOUND"})
    report = await report_service.reject_report(session, principal.tenant_id, report,
                                                actor_of(principal), reason=body.reason)
    await session.commit()
    return {"code": "OK", "data": {"report_id": str(report.id), "status": report.status}}


class PublishBody(BaseModel):
    channels: list[str] = Field(default_factory=lambda: ["inbox"], max_length=5)
    dry_run: bool = False
    report_url: str = Field(default="", max_length=500)


@router.post("/{report_id}/publish")
async def publish_report(report_id: int, body: PublishBody, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    report = await report_service.get_report(session, principal.tenant_id, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail={"code": "REPORT.NOT_FOUND"})
    revision = await report_service.get_revision(session, principal.tenant_id, report.current_revision_id)
    if revision is None:
        raise HTTPException(status_code=422, detail={"code": "REPORT.NO_REVISION"})
    # CC13 REPORT_PUBLISH Hook：密级/敏感词/渠道白名单（deny 即拒绝外发，可读原因）
    from .flags import is_flag_on

    if await is_flag_on(principal.tenant_id, "ff_lifecycle_hooks"):
        from ai.hooks import run_hooks

        hr = await run_hooks("REPORT_PUBLISH", None, {
            "report_id": str(report.id), "title": report.title,
            "content": revision.content_md,
            "channel": (body.channels or [""])[0]})
        if hr.decision == "deny":
            raise HTTPException(status_code=403, detail={
                "code": "HOOK.DENY", "message": hr.reason, "hook": hr.hook})
    try:
        out = await publish_service.publish_report(
            session, principal.tenant_id, report, revision, channels=body.channels,
            report_url=body.report_url, dry_run=body.dry_run, actor=actor_of(principal))
        if not body.dry_run and any(a.get("status") == "sent" for a in out.get("attempts") or []):
            await report_service.mark_published(session, principal.tenant_id, report, revision,
                                                actor_of(principal))
            # CC20：发布时把该 revision 的 run 级工作区草稿提升到正式工件命名空间
            if await is_flag_on(principal.tenant_id, "ff_draft_workspace") and revision.run_id:
                try:
                    from infra.audit_chain import audit_write
                    from infra.workspace import list_drafts, promote, report_draft_name

                    name = report_draft_name(report.id, revision.revision_no)
                    drafts = await list_drafts(principal.tenant_id, int(revision.run_id))
                    draft = next((d for d in drafts if d.get("name") == name), None)
                    if draft is not None:
                        promoted = await promote(
                            tenant_id=principal.tenant_id, run_id=int(revision.run_id),
                            storage_key=str(draft.get("storage_key") or ""), name=name,
                            target_purpose="report_publish",
                            approver=principal.realname or str(principal.user_id))
                        await audit_write(
                            session, principal.tenant_id, category="REPORT",
                            action="report.workspace_promote", actor_id=principal.user_id,
                            actor_name=principal.realname or str(principal.user_id),
                            target_type="ai_report", target_id=str(report.id),
                            after={"name": name, "storage_key": promoted["storage_key"],
                                   "promoted_from": promoted["promoted_from"]})
                        out["published_artifact"] = promoted
                except Exception as exc:  # noqa: BLE001 —— 提升失败不撤销已发送外发
                    out["workspace_promote_error"] = str(exc)[:200]
        await session.commit()
        return {"code": "OK", "data": out}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc


@router.get("/{report_id}/publish-attempts")
async def publish_attempts(report_id: int, session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    return {"code": "OK", "data": await publish_service.list_attempts(
        session, principal.tenant_id, report_id)}


class RegenerateBody(BaseModel):
    fact_bundle_id: int | None = None
    period: str | None = Field(default=None, max_length=32)


@router.post("/{report_id}/regenerate")
async def regenerate_report(report_id: int, body: RegenerateBody,
                            session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_report_artifact"):
        raise HTTPException(status_code=403, detail={"code": "REPORT.DISABLED"})
    await _require_admin(session, principal)
    try:
        out = await generate_weekly_report(
            session, principal.tenant_id, actor_of(principal), period=body.period,
            refresh=False, fact_bundle_id=body.fact_bundle_id)
        await session.commit()
        return {"code": "OK", "data": out}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc
