"""MCP 连接管理与 OAuth/Consent/健康（V3-P1-7）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.identity.service import PrincipalContext
from modules.mcp import service as mcp

from ..deps import require_principal

router = APIRouter(prefix="/mcp", tags=["mcp"])


async def _roles(session: AsyncSession, principal: PrincipalContext) -> set[str]:
    return set((await session.execute(sql_text(
        "SELECT r.code FROM sys_role r JOIN sys_membership_role mr ON mr.role_id = r.id "
        "WHERE mr.membership_id = :m AND mr.deleted_at IS NULL"),
        {"m": principal.membership_id})).scalars().all())


async def _require_admin(session: AsyncSession, principal: PrincipalContext) -> None:
    roles = await _roles(session, principal)
    if "tenant_admin" not in roles and "*" not in roles:
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "MCP 连接仅租户管理员可管理"})


@router.get("/servers")
async def list_servers(session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    roles = await _roles(session, principal)
    admin = "tenant_admin" in roles or "*" in roles
    items = await mcp.list_servers(session, principal.tenant_id)
    for it in items:
        if not admin:
            it["endpoint_url"] = None
    return {"code": "OK", "data": {"items": items, "admin": admin}}


class ConsentBody(BaseModel):
    scopes: list[str] = Field(min_length=1, max_length=8)
    tool_allowlist: list[str] = Field(min_length=1, max_length=50)


@router.post("/servers/{server_id}/consent")
async def consent(server_id: int, body: ConsentBody,
                  session: AsyncSession = Depends(provide_session),
                  principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    try:
        out = await mcp.consent(session, principal.tenant_id, principal.user_id, server_id,
                                body.scopes, body.tool_allowlist)
    except mcp.McpGrantError as exc:
        raise HTTPException(status_code=422, detail={"code": "MCP.GRANT_INVALID", "errors": [str(exc)]}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.delete("/servers/{server_id}/consent")
async def revoke(server_id: int, session: AsyncSession = Depends(provide_session),
                 principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    out = await mcp.revoke(session, principal.tenant_id, server_id)
    await session.commit()
    return {"code": "OK", "data": out}


@router.post("/servers/{server_id}/health")
async def health(server_id: int, session: AsyncSession = Depends(provide_session),
                 principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    try:
        out = await mcp.health_check(session, principal.tenant_id, server_id)
    except mcp.McpGrantError as exc:
        raise HTTPException(status_code=409, detail={"code": "MCP.NOT_GRANTED", "errors": [str(exc)]}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


class OAuthStartBody(BaseModel):
    redirect_uri: str | None = Field(default=None, max_length=512)


@router.post("/servers/{server_id}/oauth/start")
async def oauth_start(server_id: int, body: OAuthStartBody,
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    try:
        out = await mcp.oauth_start(session, principal.tenant_id, principal.user_id, server_id,
                                    body.redirect_uri)
    except mcp.McpGrantError as exc:
        raise HTTPException(status_code=422, detail={"code": "MCP.OAUTH_INVALID", "errors": [str(exc)]}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


class OAuthCallbackBody(BaseModel):
    state: str = Field(min_length=8, max_length=128)
    code: str | None = Field(default=None, max_length=2048)


@router.post("/oauth/callback")
async def oauth_callback(body: OAuthCallbackBody, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    try:
        out = await mcp.oauth_callback(session, principal.tenant_id, body.state, body.code)
    except mcp.McpGrantError as exc:
        raise HTTPException(status_code=422, detail={"code": "MCP.OAUTH_INVALID", "errors": [str(exc)]}) from exc
    await session.commit()
    return {"code": "OK", "data": out}
