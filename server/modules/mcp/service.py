"""MCP 租户授权 / OAuth consent / 健康检查（V3-P1-7）。

两段闸不变：平台预审 approved + 租户授权有效；本模块只管理第二段闸与连接健康。
consent 的 scopes/tool_allowlist 必须是平台预审面的子集（fail-closed）。
"""
from __future__ import annotations

import os
import secrets
from datetime import UTC, datetime
from urllib.parse import urlencode

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id


class McpGrantError(ValueError):
    pass


async def _server(session: AsyncSession, server_id: int) -> dict:
    row = (await session.execute(text(
        "SELECT id, name, endpoint_url, transport, scope, allowed_tools, status, quarantine_reason "
        "FROM ai_mcp_server WHERE id = :sid"), {"sid": server_id})).mappings().first()
    if row is None:
        raise McpGrantError("MCP server 不存在")
    return dict(row)


async def list_servers(session: AsyncSession, tenant_id: int) -> list[dict]:
    rows = (await session.execute(text(
        "SELECT s.id, s.name, s.endpoint_url, s.transport, s.scope, s.allowed_tools, s.status, "
        "s.quarantine_reason, g.scopes AS grant_scopes, g.tool_allowlist, g.consent_at, "
        "g.health_status, g.last_health_at, g.revoked_at "
        "FROM ai_mcp_server s LEFT JOIN ai_mcp_tenant_grant g "
        "ON g.server_id = s.id AND g.tenant_id = :t "
        "ORDER BY s.id"), {"t": tenant_id})).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["granted"] = (bool(d.get("consent_at")) and d.get("revoked_at") is None
                        and bool(d.get("tool_allowlist")) and d.get("status") == "approved")
        out.append(d)
    return out


async def _upsert_grant(session: AsyncSession, tenant_id: int, server_id: int, granted_by: int,
                        **fields) -> str:
    row = (await session.execute(text(
        "SELECT id FROM ai_mcp_tenant_grant WHERE tenant_id = :t AND server_id = :s"),
        {"t": tenant_id, "s": server_id})).scalar_one_or_none()
    if row is None:
        gid = new_id()
        await session.execute(text(
            "INSERT INTO ai_mcp_tenant_grant (id, tenant_id, server_id, granted_by, revoked_at, "
            "scopes, tool_allowlist, consent_at, health_status, last_health_at, oauth_state, "
            "oauth_authorization_url, gmt_create_time) "
            "VALUES (:id, :t, :s, :g, NULL, :sc, CAST(:ta AS jsonb), :ca, :hs, :lh, :os, :ou, now())"),
            {"id": gid, "t": tenant_id, "s": server_id, "g": granted_by,
             "sc": fields.get("scopes") or [], "ta": _json(fields.get("tool_allowlist") or []),
             "ca": fields.get("consent_at"), "hs": fields.get("health_status") or "unknown",
             "lh": fields.get("last_health_at"), "os": fields.get("oauth_state"),
             "ou": fields.get("oauth_authorization_url")})
        return str(gid)
    sets, params = [], {"id": row, "t": tenant_id}
    for col in ("scopes", "tool_allowlist", "consent_at", "health_status", "last_health_at",
                "oauth_state", "oauth_authorization_url"):
        if col in fields:
            sets.append(f"{col} = :{col}" + ("::jsonb" if col == "tool_allowlist" else ""))
            params[col] = _json(fields[col]) if col == "tool_allowlist" else fields[col]
    if "revoked_at" in fields:
        sets.append("revoked_at = :revoked_at")
        params["revoked_at"] = fields["revoked_at"]
    if sets:
        await session.execute(text(
            f"UPDATE ai_mcp_tenant_grant SET {', '.join(sets)} WHERE id = :id AND tenant_id = :t"),
            params)
    return str(row)


def _json(v) -> str:
    import json

    return json.dumps(v, ensure_ascii=False)


async def consent(session: AsyncSession, tenant_id: int, actor_id: int, server_id: int,
                  scopes: list[str], tool_allowlist: list[str]) -> dict:
    srv = await _server(session, server_id)
    if srv["status"] != "approved":
        raise McpGrantError(f"server 未过平台预审（status={srv['status']}）")
    allowed_scopes = set(srv.get("scope") or [])
    allowed_tools = set(srv.get("allowed_tools") or [])
    if not scopes or not set(scopes) <= allowed_scopes:
        raise McpGrantError(f"scopes 必须是预审面 {sorted(allowed_scopes)} 的非空子集")
    if not tool_allowlist or not set(tool_allowlist) <= allowed_tools:
        raise McpGrantError(f"tool_allowlist 必须是预审工具 {sorted(allowed_tools)} 的非空子集")
    gid = await _upsert_grant(session, tenant_id, server_id, actor_id, scopes=scopes,
                              tool_allowlist=tool_allowlist, consent_at=datetime.now(UTC),
                              health_status="unknown", revoked_at=None)
    return {"grant_id": gid, "server_id": str(server_id), "granted": True,
            "scopes": scopes, "tool_allowlist": tool_allowlist}


async def revoke(session: AsyncSession, tenant_id: int, server_id: int) -> dict:
    rs = await session.execute(text(
        "UPDATE ai_mcp_tenant_grant SET revoked_at = now() "
        "WHERE tenant_id = :t AND server_id = :s AND revoked_at IS NULL"),
        {"t": tenant_id, "s": server_id})
    return {"server_id": str(server_id), "revoked": bool(rs.rowcount)}


async def health_check(session: AsyncSession, tenant_id: int, server_id: int) -> dict:
    srv = await _server(session, server_id)
    granted = (await session.execute(text(
        "SELECT 1 FROM ai_mcp_tenant_grant WHERE tenant_id = :t AND server_id = :s "
        "AND revoked_at IS NULL AND consent_at IS NOT NULL LIMIT 1"),
        {"t": tenant_id, "s": server_id})).scalar_one_or_none()
    if not granted:
        raise McpGrantError("未授权：先完成 consent 再做健康检查")
    status = "unreachable"
    detail = None
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=5.0) as client:
            resp = await client.get(srv["endpoint_url"])
            status = "healthy" if resp.status_code < 500 else "degraded"
            detail = f"HTTP {resp.status_code}"
    except Exception as exc:
        detail = str(exc)[:200]
    await _upsert_grant(session, tenant_id, server_id, 0, health_status=status,
                        last_health_at=datetime.now(UTC))
    return {"server_id": str(server_id), "health": status, "detail": detail}


async def oauth_start(session: AsyncSession, tenant_id: int, actor_id: int, server_id: int,
                      redirect_uri: str | None = None) -> dict:
    srv = await _server(session, server_id)
    if srv["status"] != "approved":
        raise McpGrantError("server 未过平台预审，不能发起 OAuth")
    state = secrets.token_urlsafe(24)
    base = os.environ.get("NOVA_MCP_OAUTH_AUTHORIZE_URL") or (
        str(srv["endpoint_url"]).rstrip("/") + "/oauth/authorize")
    params = {"response_type": "code", "state": state,
              "client_id": os.environ.get("NOVA_MCP_OAUTH_CLIENT_ID", "novacrm"),
              "redirect_uri": redirect_uri or os.environ.get("NOVA_MCP_OAUTH_REDIRECT_URI", "")}
    url = base + "?" + urlencode({k: v for k, v in params.items() if v})
    await _upsert_grant(session, tenant_id, server_id, actor_id, oauth_state=state,
                        oauth_authorization_url=url)
    return {"server_id": str(server_id), "authorization_url": url, "state": state}


async def oauth_callback(session: AsyncSession, tenant_id: int, state: str, code: str | None) -> dict:
    row = (await session.execute(text(
        "SELECT id, server_id FROM ai_mcp_tenant_grant WHERE tenant_id = :t AND oauth_state = :s LIMIT 1"),
        {"t": tenant_id, "s": state})).mappings().first()
    if row is None:
        raise McpGrantError("OAuth state 无效或已使用")
    await session.execute(text(
        "UPDATE ai_mcp_tenant_grant SET oauth_state = NULL, consent_at = COALESCE(consent_at, now()), "
        "health_status = 'unknown' WHERE id = :id AND tenant_id = :t"), {"id": row["id"], "t": tenant_id})
    return {"server_id": str(row["server_id"]), "code_received": bool(code), "consented": True}
