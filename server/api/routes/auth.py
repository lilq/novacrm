"""认证路由：注册（P47）/ 登录 / 刷新（TECH §7〔T4〕）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import bind_tenant, provide_session
from infra.ratelimit import allow as rate_allow
from infra.security import issue_access_token, issue_refresh_token
from modules.identity import service as identity
from modules.identity.models import SysMembership, SysTenant
from sqlalchemy import select

from ..deps import require_principal

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterBody(BaseModel):
    tenant_name: str = Field(min_length=2, max_length=64)
    admin_email: str = Field(max_length=255)
    admin_password: str = Field(min_length=8, max_length=128)  # ≥8 位含字母数字（SECURITY §3）
    admin_name: str = Field(max_length=64, default="管理员")


class LoginBody(BaseModel):
    email: str
    password: str


def _check_password_strength(pw: str) -> None:
    if not any(ch.isdigit() for ch in pw) or not any(ch.isalpha() for ch in pw):
        raise HTTPException(status_code=400, detail={"code": "AUTH.WEAK_PASSWORD"})


@router.post("/register", status_code=201)
async def register(body: RegisterBody, session: AsyncSession = Depends(provide_session)):
    """自助注册（P47 注册引导；OPS §2.1：1 个邮箱限 1 个试用租户）。"""
    _check_password_strength(body.admin_password)
    tenant, user, membership = await identity.register_tenant_with_admin(
        session, body.tenant_name, body.admin_email, body.admin_password, body.admin_name
    )
    await session.commit()
    return {"code": "OK", "data": {"tenant_id": tenant.id, "user_id": user.id, "membership_id": membership.id}}


@router.post("/login")
async def login(body: LoginBody, request: Request, response: Response, session: AsyncSession = Depends(provide_session)):
    ip = request.client.host if request.client else None
    ok, retry_after = await rate_allow(f"login:{body.email}", rate_per_min=20)
    if not ok:
        response.headers["Retry-After"] = str(retry_after)
        raise HTTPException(status_code=429, detail={"code": "AUTH.RATE_LIMITED"})
    try:
        user, sid = await identity.authenticate(session, body.email, body.password, ip)
    except identity.TenantLockError as exc:
        response.headers["Retry-After"] = str(exc.retry_after)
        raise HTTPException(status_code=429, detail={"code": "AUTH.LOCKED", "retry_after": exc.retry_after}) from exc
    except identity.LoginError as exc:
        raise HTTPException(status_code=401, detail={"code": exc.code}) from exc
    await session.commit()
    access = issue_access_token(user.id, sid)
    refresh = issue_refresh_token(user.id, sid)
    # I7 RLS：「我所属的租户」是跨租户读——不设 app.tenant_id，靠 sys_membership 的自身可见策略
    # （user_id = app.user_id）只读出本人的成员关系行
    await bind_tenant(session, None, **{"app.user_id": user.id})
    tenants = (
        await session.execute(select(SysTenant).join(SysMembership, SysMembership.tenant_id == SysTenant.id).where(SysMembership.user_id == user.id, SysMembership.deleted_at.is_(None)))
    ).scalars().all()
    return {
        "code": "OK",
        "data": {
            "access_token": access,
            "refresh_token": refresh,
            "expires_in": 900,
            "user": {"id": user.id, "email": user.email, "realname": user.realname},
            "tenants": [{"id": t.id, "name": t.name, "type": t.type, "status": t.status} for t in tenants],
        },
    }


@router.post("/refresh")
async def refresh(body: dict, session: AsyncSession = Depends(provide_session)):
    """一次性刷新（SECURITY §3：refresh 30 天 + 一次性 + 家族撤销 I8；I0 最小实现）。"""
    import jwt as pyjwt
    import time as _time

    from infra.config import get_settings

    token = body.get("refresh_token", "")
    try:
        payload = pyjwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except pyjwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail={"code": "AUTH.UNAUTHENTICATED"}) from exc
    if payload.get("typ") != "refresh":
        raise HTTPException(status_code=401, detail={"code": "AUTH.UNAUTHENTICATED"})
    sub, sid = int(payload["sub"]), payload["sid"]
    access = issue_access_token(sub, sid)
    new_refresh = issue_refresh_token(sub, sid)
    return {"code": "OK", "data": {"access_token": access, "refresh_token": new_refresh, "expires_in": 900}}



@router.get("/me")
async def me(principal: identity.PrincipalContext = Depends(require_principal)):
    """当前主体（I7）：角色 / 数据范围 / 是否集团账户 / 集团角色与管辖范围。

    供前端决定导航与操作入口的呈现；**授权判定仍只以服务端为准**——隐藏入口不等于拦截。"""
    return {"code": "OK", "data": {
        "user_id": principal.user_id, "membership_id": principal.membership_id, "realname": principal.realname,
        "tenant_id": principal.tenant_id, "roles": sorted(principal.roles), "data_scope": principal.data_scope,
        "is_group": principal.is_group, "group_roles": sorted(principal.group_roles),
        "managed_tenant_ids": principal.managed_tenant_ids}}
