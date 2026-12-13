"""MCP 连接管理与 OAuth/Consent/健康（V3-P1-7）。"""
from __future__ import annotations

import json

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


@router.get("/servers/{server_id}/agent-grants")
async def list_agent_grants(server_id: int, session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    """CC14 per-agent 授权列表（Agent 只能调用被授权的 server/scope）。"""
    await _require_admin(session, principal)
    rows = (await session.execute(sql_text(
        "SELECT agent_id, scopes, revoked_at, gmt_create_time FROM ai_mcp_agent_grant "
        "WHERE tenant_id = :t AND server_id = :s ORDER BY agent_id"),
        {"t": principal.tenant_id, "s": server_id})).mappings().all()
    return {"code": "OK", "data": {"grants": [{
        "agent_id": r["agent_id"], "scopes": list(r["scopes"] or []),
        "active": r["revoked_at"] is None,
        "time": r["gmt_create_time"].isoformat() if r["gmt_create_time"] else None,
    } for r in rows]}}


class AgentGrantBody(BaseModel):
    agent_id: str = Field(min_length=1, max_length=64)
    scopes: list[str] = Field(min_length=1, max_length=3)


@router.post("/servers/{server_id}/agent-grants")
async def upsert_agent_grant(server_id: int, body: AgentGrantBody,
                             session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    scopes = sorted(set(body.scopes))
    if not set(scopes).issubset({"tools", "resources", "prompts"}):
        raise HTTPException(status_code=422, detail={"code": "MCP.SCOPE_INVALID",
                                                     "message": "scopes 只允许 tools/resources/prompts"})
    from infra.snowflake import new_id

    await session.execute(sql_text(
        "INSERT INTO ai_mcp_agent_grant (id, tenant_id, agent_id, server_id, scopes, granted_by) "
        "VALUES (:id, :t, :a, :s, CAST(:scopes AS jsonb), :by) "
        "ON CONFLICT (tenant_id, agent_id, server_id) DO UPDATE SET scopes = EXCLUDED.scopes, "
        "revoked_at = NULL, granted_by = EXCLUDED.granted_by, gmt_modify_time = now()"),
        {"id": new_id(), "t": principal.tenant_id, "a": body.agent_id, "s": server_id,
         "scopes": json.dumps(scopes), "by": principal.user_id})
    await session.commit()
    return {"code": "OK", "data": {"server_id": server_id, "agent_id": body.agent_id,
                                   "scopes": scopes, "active": True}}


@router.delete("/servers/{server_id}/agent-grants/{agent_id}")
async def revoke_agent_grant(server_id: int, agent_id: str,
                             session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    res = await session.execute(sql_text(
        "UPDATE ai_mcp_agent_grant SET revoked_at = now(), gmt_modify_time = now() "
        "WHERE tenant_id = :t AND server_id = :s AND agent_id = :a AND revoked_at IS NULL"),
        {"t": principal.tenant_id, "s": server_id, "a": agent_id})
    await session.commit()
    if not res.rowcount:
        raise HTTPException(status_code=404, detail={"code": "MCP.GRANT_NOT_FOUND"})
    return {"code": "OK", "data": {"server_id": server_id, "agent_id": agent_id,
                                   "active": False}}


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
