"""CC20 草稿工作区 API：列出草稿、写入草稿、发布前提升（复制到正式命名空间）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.ledger import AgentRun
from infra.db import provide_session
from infra.workspace import list_drafts, list_tenant_drafts, promote, put_draft
from modules.identity.service import PrincipalContext

from ..deps import require_principal

router = APIRouter(prefix="/ai/workspaces", tags=["ai-workspace"])


class DraftBody(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    content: str = Field(min_length=1, max_length=200_000)
    mime: str = Field(default="text/markdown", max_length=64)


class PromoteBody(BaseModel):
    storage_key: str = Field(min_length=1, max_length=500)
    name: str = Field(min_length=1, max_length=128)
    target_purpose: str = Field(default="artifacts", max_length=64)


async def _enabled(tenant_id: int) -> bool:
    from modules.identity.service import is_flag_on

    return await is_flag_on(tenant_id, "ff_draft_workspace")


async def _owned_run(session: AsyncSession, tenant_id: int, run_id: int,
                     principal: PrincipalContext) -> AgentRun:
    row = (await session.execute(select(AgentRun).where(
        AgentRun.tenant_id == tenant_id, AgentRun.id == run_id,
        AgentRun.deleted_at.is_(None)))).scalars().first()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "RUN.NOT_FOUND"})
    is_admin = principal.data_scope >= 3 or "tenant_admin" in (principal.roles or [])
    if row.creator_id not in (None, principal.user_id) and not is_admin:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED"})
    return row


@router.get("")
async def recent_drafts(limit: int = Query(default=30, ge=1, le=100),
                        principal: PrincipalContext = Depends(require_principal)):
    """本租户最近的工作区草稿（「草稿来源」只读面；发布仍逐笔走 promote/既有治理）。"""
    if not await _enabled(principal.tenant_id):
        return {"code": "OK", "data": {"enabled": False, "drafts": []}}
    return {"code": "OK", "data": {"enabled": True,
                                   "drafts": await list_tenant_drafts(principal.tenant_id,
                                                                      limit=limit)}}


@router.get("/{run_id}")
async def drafts(run_id: int, session: AsyncSession = Depends(provide_session),
                 principal: PrincipalContext = Depends(require_principal)):
    if not await _enabled(principal.tenant_id):
        return {"code": "OK", "data": {"enabled": False, "drafts": []}}
    await _owned_run(session, principal.tenant_id, run_id, principal)
    return {"code": "OK", "data": {"enabled": True,
                                   "drafts": await list_drafts(principal.tenant_id, run_id)}}


@router.post("/{run_id}/drafts", status_code=201)
async def add_draft(run_id: int, body: DraftBody, session: AsyncSession = Depends(provide_session),
                    principal: PrincipalContext = Depends(require_principal)):
    if not await _enabled(principal.tenant_id):
        raise HTTPException(status_code=403, detail={"code": "WORKSPACE.DISABLED"})
    await _owned_run(session, principal.tenant_id, run_id, principal)
    out = await put_draft(tenant_id=principal.tenant_id, run_id=run_id, name=body.name,
                          content=body.content.encode("utf-8"), mime=body.mime)
    return {"code": "OK", "data": out}


@router.post("/{run_id}/promote")
async def promote_draft(run_id: int, body: PromoteBody,
                        session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    if not await _enabled(principal.tenant_id):
        raise HTTPException(status_code=403, detail={"code": "WORKSPACE.DISABLED"})
    await _owned_run(session, principal.tenant_id, run_id, principal)
    try:
        out = await promote(tenant_id=principal.tenant_id, run_id=run_id,
                            storage_key=body.storage_key, name=body.name,
                            target_purpose=body.target_purpose,
                            approver=principal.realname or str(principal.user_id))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail={"code": "WORKSPACE.DRAFT_NOT_FOUND",
                                                     "message": str(exc)}) from exc
    return {"code": "OK", "data": out}
