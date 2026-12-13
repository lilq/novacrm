"""洞察治理 API（AI_INSIGHT_GOVERNANCE_DESIGN §4.4/§4.8/§4.9/§4.10/§4.11）。

入口：联系人影响力、改判台账、内容 provenance、Agent 入职文档、分类/预筛试算。
所有写接口默认要求租户管理员；读接口按租户主体。
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.agent_manifest import service as manifest_service
from modules.collection.prefilter import classify_text as prefilter_classify
from modules.crm.influence import build_influence, persist_influence
from modules.identity.models import SysMembershipRole, SysRole
from modules.identity.service import PrincipalContext, is_flag_on
from modules.insights import decision_ledger, provenance
from modules.semantic.taxonomy import classify_text as taxonomy_classify
from modules.semantic.taxonomy import coverage as taxonomy_coverage

from ..deps import actor_of, require_principal

router = APIRouter(prefix="/insights/governance", tags=["insight-governance"])


async def _tenant_admin(session: AsyncSession, principal: PrincipalContext) -> bool:
    roles = (await session.execute(
        select(SysRole.code).join(SysMembershipRole, SysMembershipRole.role_id == SysRole.id)
        .where(SysMembershipRole.membership_id == principal.membership_id))).scalars().all()
    return "tenant_admin" in roles or "*" in roles


async def _require_admin(session: AsyncSession, principal: PrincipalContext) -> None:
    if not await _tenant_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "该操作仅租户管理员"})


class InfluenceBody(BaseModel):
    refresh: bool = False


@router.get("/customers/{customer_id}/contacts/influence")
async def contact_influence(customer_id: int, session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_contact_influence"):
        raise HTTPException(status_code=403, detail={"code": "INFLUENCE.DISABLED"})
    return {"code": "OK", "data": await build_influence(session, principal.tenant_id, customer_id)}


@router.post("/customers/{customer_id}/contacts/influence/refresh")
async def refresh_contact_influence(customer_id: int, session: AsyncSession = Depends(provide_session),
                                    principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_contact_influence"):
        raise HTTPException(status_code=403, detail={"code": "INFLUENCE.DISABLED"})
    await _require_admin(session, principal)
    result = await build_influence(session, principal.tenant_id, customer_id)
    count = await persist_influence(session, principal.tenant_id, customer_id, result,
                                    actor_of(principal))
    await session.commit()
    return {"code": "OK", "data": {"written": count, **result}}


class LedgerBody(BaseModel):
    obj_type: str = Field(min_length=1, max_length=64)
    obj_id: int
    kind: str = Field(min_length=1, max_length=64)
    ai_value: dict | None = None
    human_value: dict | None = None
    reason: str = Field(default="", max_length=500)
    caveat: str = Field(default="", max_length=500)
    evidence: dict | None = None
    expires_at: datetime | None = None
    taxonomy_version: str | None = Field(default=None, max_length=32)
    skill_id: str | None = Field(default=None, max_length=128)
    skill_version: str | None = Field(default=None, max_length=32)


@router.post("/decision-ledger")
async def record_decision(body: LedgerBody, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_decision_ledger"):
        raise HTTPException(status_code=403, detail={"code": "LEDGER.DISABLED"})
    row = await decision_ledger.record(
        session, principal.tenant_id, obj_type=body.obj_type, obj_id=body.obj_id, kind=body.kind,
        ai_value=body.ai_value, human_value=body.human_value, reason=body.reason,
        caveat=body.caveat, evidence=body.evidence, expires_at=body.expires_at,
        taxonomy_version=body.taxonomy_version, skill_id=body.skill_id,
        skill_version=body.skill_version, actor=actor_of(principal))
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


@router.get("/decision-ledger")
async def list_decisions(obj_type: str | None = None, obj_id: int | None = None,
                         include_expired: bool = False, limit: int = 50,
                         session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    return {"code": "OK", "data": await decision_ledger.list_entries(
        session, principal.tenant_id, obj_type=obj_type, obj_id=obj_id,
        include_expired=include_expired, limit=limit)}


@router.get("/decision-ledger/recurring")
async def recurring_decisions(days: int = 30, limit: int = 20,
                              session: AsyncSession = Depends(provide_session),
                              principal: PrincipalContext = Depends(require_principal)):
    return {"code": "OK", "data": await decision_ledger.recurring(
        session, principal.tenant_id, days=days, limit=limit)}


class ProvenanceBody(BaseModel):
    obj_type: str = Field(min_length=1, max_length=64)
    obj_id: int
    field_name: str = Field(min_length=1, max_length=64)
    run_id: int | None = None
    ai_generated: bool = True
    human_edited: bool = False
    before: str | None = Field(default=None, max_length=4000)
    after: str | None = Field(default=None, max_length=4000)
    skill_id: str | None = Field(default=None, max_length=128)
    skill_version: str | None = Field(default=None, max_length=32)
    model: str | None = Field(default=None, max_length=128)


@router.post("/provenance")
async def record_provenance(body: ProvenanceBody, session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_collab_metrics"):
        raise HTTPException(status_code=403, detail={"code": "PROVENANCE.DISABLED"})
    row = await provenance.record(
        session, principal.tenant_id, obj_type=body.obj_type, obj_id=body.obj_id,
        field_name=body.field_name, run_id=body.run_id, ai_generated=body.ai_generated,
        human_edited=body.human_edited, before=body.before, after=body.after,
        skill_id=body.skill_id, skill_version=body.skill_version, model=body.model,
        actor=actor_of(principal))
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id), "edit_distance": row.edit_distance}}


@router.get("/provenance/metrics")
async def provenance_metrics(days: int = 30, session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    return {"code": "OK", "data": await provenance.metrics(session, principal.tenant_id, days=days)}


class ManifestBody(BaseModel):
    content: dict | None = None


@router.post("/agent-manifest")
async def create_manifest(body: ManifestBody, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_agent_manifest"):
        raise HTTPException(status_code=403, detail={"code": "MANIFEST.DISABLED"})
    await _require_admin(session, principal)
    row = await manifest_service.create_version(session, principal.tenant_id, body.content,
                                                actor_of(principal))
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id), "version": row.manifest_version,
                                   "sha": row.content_sha, "status": row.status}}


@router.post("/agent-manifest/{manifest_id}/approve")
async def approve_manifest(manifest_id: int, session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_agent_manifest"):
        raise HTTPException(status_code=403, detail={"code": "MANIFEST.DISABLED"})
    await _require_admin(session, principal)
    row = await manifest_service.approve(session, principal.tenant_id, manifest_id,
                                         actor_of(principal))
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "MANIFEST.NOT_FOUND"})
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id), "status": row.status}}


@router.get("/agent-manifest/active")
async def active_manifest(session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    row = await manifest_service.get_active(session, principal.tenant_id)
    if row is None:
        return {"code": "OK", "data": None}
    return {"code": "OK", "data": {"id": str(row.id), "version": row.manifest_version,
                                   "sha": row.content_sha, "content": row.content}}


class ClassifyBody(BaseModel):
    text: str = Field(min_length=1, max_length=8000)


@router.post("/taxonomy/classify")
async def classify_taxonomy(body: ClassifyBody, principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_taxonomy_v2"):
        raise HTTPException(status_code=403, detail={"code": "TAXONOMY.DISABLED"})
    return {"code": "OK", "data": taxonomy_classify(body.text)}


@router.get("/taxonomy/coverage")
async def taxonomy_coverage_view(limit: int = Query(default=50, ge=1, le=200),
                                 session: AsyncSession = Depends(provide_session),
                                 principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_taxonomy_v2"):
        raise HTTPException(status_code=403, detail={"code": "TAXONOMY.DISABLED"})
    rows = (await session.execute(text(
        "SELECT title FROM collection_item WHERE tenant_id = :t AND deleted_at IS NULL "
        "ORDER BY id DESC LIMIT :n"), {"t": principal.tenant_id, "n": limit})).scalars().all()
    return {"code": "OK", "data": taxonomy_coverage([str(x or "") for x in rows], limit=10)}


@router.post("/prefilter/classify")
async def classify_prefilter(body: ClassifyBody, principal: PrincipalContext = Depends(require_principal)):
    return {"code": "OK", "data": prefilter_classify(body.text)}
