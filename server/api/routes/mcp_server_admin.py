"""对外 MCP client 管理（P2-4；签发/列表/吊销——租户管理员，maker 口径为单人签发 + 审计留痕）。

口径（TOOLS §12 / W3 T39 落库）：
- token 明文只在签发响应出现一次，库中仅存 sha256（sys_oauth_client）
- scope 固定 ["kb.read"]（只读子集；写侧与 crm.* scope 随 W3 全量 OAuth 2.1 AS）
- 每「本租户成员持有」的 active client 上限 5（防凭证泛滥）
- 签发/吊销均落哈希链审计（MCPGATEWAY/mcp_client.*）
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select as _select
from sqlalchemy import text as _t
from sqlalchemy.ext.asyncio import AsyncSession

from infra.audit_chain import audit_write
from infra.db import provide_session
from infra.snowflake import new_id
from modules.identity.models import SysMembership, SysMembershipRole, SysRole
from modules.identity.service import PrincipalContext

from ..deps import actor_of, require_principal
from ..mcp_gateway import ALLOWED_SCOPES, _MAX_CLIENTS_PER_TENANT, hash_token, new_client_credential

router = APIRouter(prefix="/mcp-server", tags=["mcp-server"])


async def _tenant_admin(session: AsyncSession, principal: PrincipalContext) -> bool:
    roles = (await session.execute(
        _select(SysRole.code).join(SysMembershipRole, SysMembershipRole.role_id == SysRole.id)
        .where(SysMembershipRole.membership_id == principal.membership_id))).scalars().all()
    return "tenant_admin" in roles or "*" in roles


class ClientBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    subject_user_id: int  # 绑定主体（权限 = 该用户的 KB 权限；须为在职成员）
    rate_limit_per_min: int = Field(default=30, ge=1, le=120)


@router.post("/clients")
async def create_client(body: ClientBody, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """签发对外只读 client（租户管理员）：返回明文 token（仅此一次）。"""
    if not await _tenant_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "MCP client 管理仅租户管理员"})
    uid, uname = actor_of(principal)
    # 主体须为本租户在职成员（status=1 正式；2 禁用/3 离职不可绑定——权限随主体实时校验）
    member = (await session.execute(_t(
        "SELECT 1 FROM sys_membership WHERE tenant_id = :t AND user_id = :u "
        "AND deleted_at IS NULL AND status = 1"), {"t": principal.tenant_id, "u": body.subject_user_id})).first()
    if member is None:
        raise HTTPException(status_code=422, detail={"code": "MCP.SUBJECT_INVALID",
                                                     "message": "绑定主体须为本租户在职成员"})
    active = (await session.execute(_t(
        "SELECT count(*) FROM sys_oauth_client c WHERE c.status = 'active' AND c.revoked_at IS NULL "
        "AND EXISTS (SELECT 1 FROM sys_membership m WHERE m.tenant_id = :t AND m.user_id = c.subject_user_id "
        "            AND m.deleted_at IS NULL AND m.status = 1)"),
        {"t": principal.tenant_id})).scalar()
    if int(active or 0) >= _MAX_CLIENTS_PER_TENANT:
        raise HTTPException(status_code=422, detail={"code": "MCP.CLIENT_LIMIT",
                                                     "message": f"active client 已达上限（{_MAX_CLIENTS_PER_TENANT}）"})
    client_id, token = new_client_credential()
    cid = new_id()
    await session.execute(_t(
        "INSERT INTO sys_oauth_client (id, client_id, client_secret_hash, name, subject_user_id, "
        "scopes, status, rate_limit_per_min, reviewer_id, gmt_create_time) "
        "VALUES (:id, :cid, :h, :n, :u, CAST(:sc AS text[]), 'active', :rl, :rv, now())"),
        {"id": cid, "cid": client_id, "h": hash_token(token), "n": body.name[:128],
         "u": body.subject_user_id, "sc": list(ALLOWED_SCOPES),
         "rl": body.rate_limit_per_min, "rv": uid})
    await audit_write(session, principal.tenant_id, category="MCPGATEWAY", action="mcp_client.create",
                      actor_id=uid, actor_name=uname, target_type="sys_oauth_client",
                      target_id=client_id,
                      after={"name": body.name, "subject_user_id": body.subject_user_id,
                             "scopes": list(ALLOWED_SCOPES),
                             "rate_limit_per_min": body.rate_limit_per_min})
    await session.commit()
    return {"code": "OK", "data": {"client_id": client_id, "token": token,
                                   "scopes": list(ALLOWED_SCOPES),
                                   "endpoint": "/api/v1/mcp-server/mcp",
                                   "note": "token 仅本次返回，请立即妥善保存"}}


@router.get("/clients")
async def list_clients(session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """本租户可见的 client 台账（主体归属本租户成员；无明文/哈希回显）。"""
    if not await _tenant_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "MCP client 管理仅租户管理员"})
    rows = (await session.execute(_t(
        "SELECT c.client_id, c.name, c.subject_user_id, c.scopes, c.status, "
        "       c.rate_limit_per_min, c.revoked_at, c.gmt_create_time "
        "FROM sys_oauth_client c WHERE EXISTS (SELECT 1 FROM sys_membership m "
        "      WHERE m.tenant_id = :t AND m.user_id = c.subject_user_id "
        "      AND m.deleted_at IS NULL AND m.status = 1) "
        "ORDER BY c.gmt_create_time DESC LIMIT 50"),
        {"t": principal.tenant_id})).mappings().all()
    return {"code": "OK", "data": [{"client_id": r["client_id"], "name": r["name"],
                                    "subject_user_id": str(r["subject_user_id"]),
                                    "scopes": list(r["scopes"]), "status": r["status"],
                                    "rate_limit_per_min": r["rate_limit_per_min"],
                                    "revoked": r["revoked_at"] is not None,
                                    "time": str(r["gmt_create_time"])} for r in rows]}


class RevokeBody(BaseModel):
    client_id: str


@router.post("/clients/rotate")
async def rotate_client(body: RevokeBody, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """轮换 token：新 token 生效，旧 token 在 24h 宽限期内仍可用（避免客户端中断）。"""
    if not await _tenant_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "MCP client 管理仅租户管理员"})
    uid, uname = actor_of(principal)
    row = (await session.execute(_t(
        "SELECT id, client_id, client_secret_hash, name, subject_user_id FROM sys_oauth_client "
        "WHERE client_id = :c AND status = 'active' AND revoked_at IS NULL"),
        {"c": body.client_id})).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    _, token = new_client_credential()
    await session.execute(_t(
        "UPDATE sys_oauth_client SET previous_secret_hash = client_secret_hash, "
        "previous_expires_at = :exp, client_secret_hash = :h WHERE id = :id"),
        {"exp": datetime.now(UTC) + timedelta(hours=24), "h": hash_token(token), "id": row["id"]})
    await audit_write(session, principal.tenant_id, category="MCPGATEWAY", action="mcp_client.rotate",
                      actor_id=uid, actor_name=uname, target_type="sys_oauth_client",
                      target_id=body.client_id,
                      before={"name": row["name"], "subject_user_id": str(row["subject_user_id"])},
                      after={"grace_hours": 24})
    await session.commit()
    return {"code": "OK", "data": {"client_id": body.client_id, "token": token,
                                   "previous_token_grace_hours": 24,
                                   "note": "token 仅本次返回；旧 token 24h 后失效"}}


@router.post("/clients/revoke")
async def revoke_client(body: RevokeBody, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """吊销（立即生效——网关每次请求实查 status/revoked_at）。"""
    if not await _tenant_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "MCP client 管理仅租户管理员"})
    uid, uname = actor_of(principal)
    row = (await session.execute(_t(
        "SELECT id, name, subject_user_id FROM sys_oauth_client WHERE client_id = :c "
        "AND status = 'active' AND revoked_at IS NULL"), {"c": body.client_id})).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    await session.execute(_t(
        "UPDATE sys_oauth_client SET status = 'revoked', revoked_at = now() WHERE id = :id"),
        {"id": row["id"]})
    await audit_write(session, principal.tenant_id, category="MCPGATEWAY", action="mcp_client.revoke",
                      actor_id=uid, actor_name=uname, target_type="sys_oauth_client",
                      target_id=body.client_id,
                      before={"name": row["name"], "subject_user_id": str(row["subject_user_id"])},
                      after={"status": "revoked"})
    await session.commit()
    return {"code": "OK", "data": {"client_id": body.client_id, "status": "revoked"}}
