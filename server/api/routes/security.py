"""平台安全基线路由（AI_SECURITY §5.3/§5.4/§7.1/§8.2）。

- 安全事件台账：租户管理员可读/人工上报；平台运营可跨租户查看（按 X-Tenant-Id 仍受 RLS）
- 数据出域台账：租户管理员只读 + 24h 汇总
- 标识豁免：平台运营双人登记（发起 ≠ 确认），有失效期，撤销即时生效
- 密钥登记：平台运营维护；无 owner 不允许登记
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import bind_tenant, provide_session
from modules.identity.service import PrincipalContext
from modules.security import service as sec
from modules.security.models import DataEgressEvent, KeyRegistry, LabelingWaiver, SecurityEvent

from ..deps import actor_of, platform_admin_ids, require_platform_admin, require_principal, require_step_up

router = APIRouter(prefix="/security", tags=["security"])


def _require_tenant_admin(principal: PrincipalContext) -> None:
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "message": "仅租户管理员可访问安全台账"})


def _event_dto(r: SecurityEvent) -> dict:
    return {"id": str(r.id), "severity": r.severity, "category": r.category, "title": r.title,
            "detail": r.detail, "source": r.source, "status": r.status,
            "detected_at": r.detected_at, "responded_at": r.responded_at,
            "notified_at": r.notified_at, "closed_at": r.closed_at,
            "owner_user_id": str(r.owner_user_id) if r.owner_user_id else None,
            "actor_id": str(r.actor_id) if r.actor_id else None, "actor_name": r.actor_name}


def _egress_dto(r: DataEgressEvent) -> dict:
    return {"id": str(r.id), "actor_id": str(r.actor_id) if r.actor_id else None,
            "actor_name": r.actor_name, "action": r.action, "object_type": r.object_type,
            "object_id": r.object_id, "row_count": r.row_count, "data_class": r.data_class,
            "destination": r.destination, "labeling_applied": r.labeling_applied,
            "detail": r.detail, "time": r.gmt_create_time}


def _waiver_dto(r: LabelingWaiver) -> dict:
    return {"id": str(r.id), "artifact_type": r.artifact_type, "contract_ref": r.contract_ref,
            "applied_by": str(r.applied_by), "legal_approved_by": str(r.legal_approved_by)
            if r.legal_approved_by else None, "status": r.status,
            "effective_from": r.effective_from, "effective_to": r.effective_to,
            "revoked_by": str(r.revoked_by) if r.revoked_by else None,
            "revoked_at": r.revoked_at, "note": r.note, "time": r.gmt_create_time}


@router.get("/events")
async def list_events(severity: str | None = Query(default=None, pattern=r"^SEC-P[0-2]$"),
                      status: str | None = Query(default=None, pattern=r"^(open|investigating|contained|closed)$"),
                      limit: int = Query(default=100, ge=1, le=500),
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    _require_tenant_admin(principal)
    rows = await sec.list_security_events(session, principal.tenant_id, severity=severity,
                                          status=status, limit=limit)
    by_sev = {s: 0 for s in sec.SEVERITIES}
    for r in rows:
        by_sev[r.severity] = by_sev.get(r.severity, 0) + 1
    return {"code": "OK", "data": {"items": [_event_dto(r) for r in rows], "by_severity": by_sev}}


class EventBody(BaseModel):
    severity: str = Field(pattern=r"^SEC-P[0-2]$")
    category: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=255)
    detail: dict = Field(default_factory=dict)


@router.post("/events", status_code=201)
async def report_event(body: EventBody, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """人工上报安全事件（租户管理员）。自动来源由服务端写入，不接受客户端伪造 source。"""
    _require_tenant_admin(principal)
    uid, uname = actor_of(principal)
    # P0/P1 的站内信通知由 record_security_event 统一执行（自动来源与人工上报同口径），
    # 这里不再二次调用，避免同一事件重复通知。
    row = await sec.record_security_event(
        session, principal.tenant_id, severity=body.severity, category=body.category,
        title=body.title, detail={**body.detail, "reported_by": uname}, source="manual",
        actor_id=uid, actor_name=uname)
    await session.commit()
    return {"code": "OK", "data": _event_dto(row)}


class EventStatusBody(BaseModel):
    status: str = Field(pattern=r"^(open|investigating|contained|closed)$")
    owner_user_id: int | None = None


@router.patch("/events/{event_id}")
async def update_event(event_id: int, body: EventStatusBody,
                       session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    _require_tenant_admin(principal)
    row = await sec.set_security_event_status(session, principal.tenant_id, event_id,
                                              body.status, body.owner_user_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    await session.commit()
    return {"code": "OK", "data": _event_dto(row)}


@router.get("/egress")
async def list_egress(action: str | None = None, limit: int = Query(default=100, ge=1, le=500),
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    _require_tenant_admin(principal)
    rows = await sec.list_egress(session, principal.tenant_id, action=action, limit=limit)
    return {"code": "OK", "data": {"items": [_egress_dto(r) for r in rows],
                                   "thresholds": {"objects": sec.EGRESS_OBJECT_THRESHOLD,
                                                  "rows": sec.EGRESS_ROW_THRESHOLD},
                                   "as_of": datetime.now(UTC).isoformat()}}


class EgressConfirmBody(BaseModel):
    scope: str = Field(pattern=r"^(report\.export|bid\.export|audit\.evidence_export|file\.download)$")


@router.post("/egress/confirm", status_code=201)
async def confirm_egress_export(body: EgressConfirmBody,
                                principal: PrincipalContext = Depends(require_principal)):
    """批量出域第二人确认（§5.3）：另一位租户管理员本人领取一次性令牌（10 分钟）。

    导出人无法自审：consume 时校验确认人 ≠ 导出人；令牌一次性、按 scope 隔离。
    """
    _require_tenant_admin(principal)
    try:
        token = await sec.issue_egress_confirm(principal.tenant_id, body.scope, principal.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc
    return {"code": "OK", "data": {"confirm_token": token, "expires_in": 600, "scope": body.scope}}


@router.get("/waivers")
async def list_waivers(tenant_id: int | None = Query(default=None),
                       session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """租户管理员看本租户；平台运营可用 tenant_id 指定租户（RLS 需切租户上下文）。"""
    target = principal.tenant_id
    if tenant_id is not None:
        if principal.user_id not in platform_admin_ids():
            raise HTTPException(status_code=403, detail={"code": "PERM.DENIED"})
        target = tenant_id
        await bind_tenant(session, target)
    else:
        _require_tenant_admin(principal)
    rows = await sec.list_waivers(session, target)
    return {"code": "OK", "data": [_waiver_dto(r) for r in rows]}


class WaiverBody(BaseModel):
    tenant_id: int
    artifact_type: str = Field(min_length=2, max_length=64)
    contract_ref: str = Field(min_length=4, max_length=255)
    effective_to: datetime
    note: str | None = Field(default=None, max_length=1000)


@router.post("/waivers", status_code=201)
async def create_waiver(body: WaiverBody, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_platform_admin)):
    """平台侧发起豁免（待确认）。tenant_id 显式指定——平台运营不在租户上下文内用 X-Tenant-Id 顶替。"""
    await bind_tenant(session, body.tenant_id)  # RLS WITH CHECK 需要目标租户上下文
    row = await sec.create_waiver(session, body.tenant_id, artifact_type=body.artifact_type,
                                  contract_ref=body.contract_ref, applied_by=principal.user_id,
                                  effective_to=body.effective_to, note=body.note)
    await session.commit()
    return {"code": "OK", "data": _waiver_dto(row)}


class WaiverConfirmBody(BaseModel):
    tenant_id: int


@router.post("/waivers/{waiver_id}/confirm")
async def confirm_waiver(waiver_id: int, body: WaiverConfirmBody,
                         _step_up: None = Depends(require_step_up),
                         session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_platform_admin)):
    await bind_tenant(session, body.tenant_id)
    try:
        row = await sec.confirm_waiver(session, body.tenant_id, waiver_id, principal.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": _waiver_dto(row)}


@router.post("/waivers/{waiver_id}/revoke")
async def revoke_waiver(waiver_id: int, body: WaiverConfirmBody,
                        _step_up: None = Depends(require_step_up),
                        session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_platform_admin)):
    await bind_tenant(session, body.tenant_id)
    row = await sec.revoke_waiver(session, body.tenant_id, waiver_id, principal.user_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    await session.commit()
    return {"code": "OK", "data": _waiver_dto(row)}


@router.get("/keys")
async def list_keys(session: AsyncSession = Depends(provide_session),
                    principal: PrincipalContext = Depends(require_platform_admin)):
    rows = await sec.list_keys(session)
    return {"code": "OK", "data": [{
        "id": str(r.id), "purpose": r.purpose, "key_ref": r.key_ref, "owner_role": r.owner_role,
        "status": r.status, "last_rotated": r.last_rotated, "rotate_before": r.rotate_before,
        "escrow_ceremony_id": r.escrow_ceremony_id, "detail": r.detail} for r in rows]}


class KeyBody(BaseModel):
    purpose: str = Field(min_length=2, max_length=64)
    key_ref: str = Field(min_length=2, max_length=255)
    owner_role: str = Field(min_length=2, max_length=64)
    rotate_before: datetime | None = None
    escrow_ceremony_id: str | None = Field(default=None, max_length=128)


@router.post("/keys", status_code=201)
async def register_key(body: KeyBody, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_platform_admin)):
    exists = (await session.execute(
        select(KeyRegistry).where(KeyRegistry.purpose == body.purpose))).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status_code=409, detail={"code": "KEY.EXISTS",
                                                     "message": "该 purpose 已登记，请使用轮换接口"})
    try:
        row = await sec.register_key(session, purpose=body.purpose, key_ref=body.key_ref,
                                     owner_role=body.owner_role, rotate_before=body.rotate_before,
                                     escrow_ceremony_id=body.escrow_ceremony_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id), "purpose": row.purpose}}


class KeyRotateBody(BaseModel):
    rotate_before: datetime | None = None


@router.post("/keys/{key_id}/rotate")
async def rotate_key(key_id: int, body: KeyRotateBody,
                     session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_platform_admin)):
    row = await sec.rotate_key(session, key_id, rotate_before=body.rotate_before)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id), "last_rotated": row.last_rotated,
                                   "rotate_before": row.rotate_before}}


@router.get("/posture")
async def posture(session: AsyncSession = Depends(provide_session),
                  principal: PrincipalContext = Depends(require_principal)):
    """安全态势摘要（管理台首屏）：未关闭事件、24h 出域、生效豁免、密钥到期。"""
    _require_tenant_admin(principal)
    now = datetime.now(UTC)
    since = now - timedelta(hours=24)
    sla_cutoff = now - timedelta(minutes=30)
    open_events = int((await session.execute(
        select(func.count()).select_from(SecurityEvent).where(
            SecurityEvent.tenant_id == principal.tenant_id,
            SecurityEvent.status != "closed"))).scalar_one() or 0)
    events_24h = int((await session.execute(
        select(func.count()).select_from(SecurityEvent).where(
            SecurityEvent.tenant_id == principal.tenant_id,
            SecurityEvent.detected_at >= since))).scalar_one() or 0)
    egress_24h = int((await session.execute(
        select(func.count()).select_from(DataEgressEvent).where(
            DataEgressEvent.tenant_id == principal.tenant_id,
            DataEgressEvent.gmt_create_time >= since))).scalar_one() or 0)
    active_waivers = int((await session.execute(
        select(func.count()).select_from(LabelingWaiver).where(
            LabelingWaiver.tenant_id == principal.tenant_id,
            LabelingWaiver.status == 1))).scalar_one() or 0)
    # SEC-P0/P1 响应时限（§8.2：30 分钟内响应、2 小时内定级）——逾期数量供管理台告警
    overdue = int((await session.execute(
        select(func.count()).select_from(SecurityEvent).where(
            SecurityEvent.tenant_id == principal.tenant_id,
            SecurityEvent.severity.in_(("SEC-P0", "SEC-P1")),
            SecurityEvent.status == "open",
            SecurityEvent.detected_at < sla_cutoff))).scalar_one() or 0)
    return {"code": "OK", "data": {"open_events": open_events, "events_24h": events_24h,
                                   "egress_24h": egress_24h, "active_waivers": active_waivers,
                                   "sla_overdue_30m": overdue}}
