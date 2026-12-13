"""批量复核 API（AI_INSIGHT_GOVERNANCE_DESIGN §4.5）。

用途：采集条目/抽取字段/知识文档/报告外发章节的清单式复核。
决策与提交分离：decide 只记录选择，commit 只提交已批准项（幂等）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.identity.models import SysMembershipRole, SysRole
from modules.identity.service import PrincipalContext, is_flag_on
from modules.review import service as review_service

from ..deps import actor_of, require_principal

router = APIRouter(prefix="/reviews", tags=["reviews"])


async def _tenant_admin(session: AsyncSession, principal: PrincipalContext) -> bool:
    roles = (await session.execute(
        select(SysRole.code).join(SysMembershipRole, SysMembershipRole.role_id == SysRole.id)
        .where(SysMembershipRole.membership_id == principal.membership_id))).scalars().all()
    return "tenant_admin" in roles or "*" in roles


async def _require_admin(session: AsyncSession, principal: PrincipalContext) -> None:
    if not await _tenant_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "批量复核仅租户管理员"})


class BatchBody(BaseModel):
    kind: str = Field(min_length=1, max_length=32)
    source: str | None = Field(default=None, max_length=64)
    items: list[dict] = Field(min_length=1, max_length=500)


@router.post("/batches")
async def create_batch(body: BatchBody, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_batch_review"):
        raise HTTPException(status_code=403, detail={"code": "REVIEW.DISABLED",
                                                     "message": "批量复核未开启（ff_batch_review）"})
    await _require_admin(session, principal)
    try:
        out = await review_service.create_batch(session, principal.tenant_id, kind=body.kind,
                                                source=body.source, items=body.items,
                                                actor=actor_of(principal))
        await session.commit()
        return {"code": "OK", "data": out}
    except review_service.ReviewError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": str(exc)}) from exc


@router.get("/batches/{batch_id}")
async def get_batch(batch_id: int, session: AsyncSession = Depends(provide_session),
                    principal: PrincipalContext = Depends(require_principal)):
    try:
        return {"code": "OK", "data": await review_service.list_batch(
            session, principal.tenant_id, batch_id)}
    except review_service.ReviewError as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc


class DecideBody(BaseModel):
    items: list[dict] = Field(min_length=1, max_length=500)


@router.post("/batches/{batch_id}/decide")
async def decide_batch(batch_id: int, body: DecideBody, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    try:
        out = await review_service.decide(session, principal.tenant_id, batch_id, body.items,
                                          actor_of(principal))
        await session.commit()
        return {"code": "OK", "data": out}
    except review_service.ReviewError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)}) from exc


class CommitBody(BaseModel):
    item_keys: list[str] | None = None


@router.post("/batches/{batch_id}/commit")
async def commit_batch(batch_id: int, body: CommitBody, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    try:
        out = await review_service.commit(session, principal.tenant_id, batch_id,
                                          item_keys=body.item_keys, actor=actor_of(principal))
        await session.commit()
        return {"code": "OK", "data": out}
    except review_service.ReviewError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)}) from exc
