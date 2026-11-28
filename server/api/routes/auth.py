"""认证路由：注册（P47）/ 登录 / 刷新（TECH §7〔T4〕）。"""

from __future__ import annotations

import uuid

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
    mfa_code: str | None = Field(default=None, max_length=8)  # P51 MFA：已启用者必填（401 提示后重试）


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
    # P51 MFA：已启用 TOTP 的用户必须带验证码登录（±1 窗口容差）；缺失 → 401 MFA_REQUIRED
    if user.totp_enabled and not _PYOTP_AVAILABLE:
        # 不静默绕过：MFA 已启用但校验库缺失 = 可观测故障（503），与 P1-01「显式降级」同口径
        raise HTTPException(status_code=503, detail={"code": "AUTH.MFA_UNAVAILABLE"})
    totp = _totp_now(user)
    if totp is not None and user.totp_enabled:
        code = (body.mfa_code or "").strip()
        if not code or not totp.verify(code, valid_window=1):
            raise HTTPException(status_code=401, detail={"code": "AUTH.MFA_REQUIRED",
                                                         "message": "该账号已启用两步验证，请输入认证器验证码"})
    await session.commit()
    access = issue_access_token(user.id, sid)
    jti = uuid.uuid4().hex
    refresh = issue_refresh_token(user.id, sid, jti)
    # P51 会话管理（TECH §7〔T4〕一次性刷新）：会话索引在 Valkey——session:{sid} 存当前有效 jti
    # 与设备信息；user_sessions:{user_id} 集合是枚举索引（改密/强制下线遍历用）。家族撤销 =
    # jti 不匹配（旧 token 重放）即删会话。刷新后续期 30 天，与既有 TTL 口径一致。
    await _sess_store(sid, user.id, jti, request, None)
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
    """一次性刷新（TECH §7〔T4〕 + SECURITY §3：refresh 30 天 + 一次性 + 重放撤销）。

    P51 会话管理：refresh token 携带 jti（本轮有效标识，存 Valkey session:{sid}.jti）。
    - jti 与服务端一致 → rotate（新 jti 写回，旧 token 立即失效）
    - jti 不一致（旧 token 重放）→ 撤销该会话（DEL session + SREM 索引），401 SESSION.REVOKED——
      「重放检测」即一次性语义；整家族撤销随会话粒度（一个 sid = 一个设备会话）
    - 无 jti 的存量 token（上线前签发）→ 401，重新登录一次即完成切换"""
    import time as _time
    import uuid as _uuid

    import jwt as pyjwt

    from infra.cache import get_valkey
    from infra.config import get_settings

    token = body.get("refresh_token", "")
    try:
        payload = pyjwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except pyjwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail={"code": "AUTH.UNAUTHENTICATED"}) from exc
    if payload.get("typ") != "refresh" or not payload.get("jti"):
        raise HTTPException(status_code=401, detail={"code": "AUTH.UNAUTHENTICATED"})
    sub, sid, jti = int(payload["sub"]), payload["sid"], payload["jti"]

    v = get_valkey()
    rec = await v.hgetall(f"session:{sid}")
    if not rec or str(rec.get("user_id")) != str(sub):
        raise HTTPException(status_code=401, detail={"code": "AUTH.UNAUTHENTICATED"})
    if rec.get("jti") != jti:
        # 重放旧 token：撤销该会话（一次性语义的防线；客户端下次任意 token 都 401）
        await v.delete(f"session:{sid}")
        await v.srem(f"user_sessions:{sub}", sid)
        raise HTTPException(status_code=401, detail={"code": "AUTH.SESSION_REVOKED"})

    new_jti = _uuid.uuid4().hex
    await v.hset(f"session:{sid}", mapping={"jti": new_jti, "last_refreshed": int(_time.time())})
    await v.expire(f"session:{sid}", 30 * 86400)
    await v.expire(f"user_sessions:{sub}", 30 * 86400)
    access = issue_access_token(sub, sid)
    new_refresh = issue_refresh_token(sub, sid, new_jti)
    return {"code": "OK", "data": {"access_token": access, "refresh_token": new_refresh, "expires_in": 900}}


# ---------------- P51 会话管理与改密（TECH §7〔T4〕一次性刷新 / SECURITY §3） ----------------

async def _sess_store(sid: str, user_id: int, jti: str, request: Request, tenant_id: str | None) -> None:
    """登录时落会话索引（Valkey）：session:{sid} 明细 + user_sessions:{uid} 枚举集合。"""
    import time as _time

    from infra.cache import get_valkey

    ua = (request.headers.get("user-agent") or "")[:200]
    v = get_valkey()
    await v.hset(f"session:{sid}", mapping={
        "user_id": user_id, "jti": jti, "ua": ua,
        "ip": (request.client.host if request.client else "") or "",
        "login_at": int(_time.time()), "tenant_id": tenant_id or "",
    })
    await v.expire(f"session:{sid}", 30 * 86400)
    await v.sadd(f"user_sessions:{user_id}", sid)
    await v.expire(f"user_sessions:{user_id}", 30 * 86400)


async def _sess_revoke(v, sid: str, user_id: int | str) -> bool:
    """撤销单个会话：DEL 明细 + SREM 索引。返回是否确有该会话。"""
    removed = await v.delete(f"session:{sid}")
    await v.srem(f"user_sessions:{user_id}", sid)
    return bool(removed)


@router.get("/sessions")
async def list_sessions(principal: identity.PrincipalContext = Depends(require_principal)):
    """本人会话列表（P51）：设备 / IP / 登录与最近刷新时间；授权只以服务端为准。"""
    import time as _time

    from infra.cache import get_valkey

    v = get_valkey()
    sids = [s.decode() if isinstance(s, bytes) else s for s in await v.smembers(f"user_sessions:{principal.user_id}")]
    items = []
    now = int(_time.time())
    for sid in sids:
        rec = await v.hgetall(f"session:{sid}")
        if not rec:
            await v.srem(f"user_sessions:{principal.user_id}", sid)  # 过期残留清理
            continue
        login_at = int(rec.get("login_at") or 0)
        refreshed = int(rec.get("last_refreshed") or 0)
        items.append({
            "sid": sid, "current": sid == getattr(principal, "sid", None),
            "ua": rec.get("ua") or "", "ip": rec.get("ip") or "",
            "login_at": login_at, "last_refreshed": refreshed,
            "expires_in_days": max(0, 30 - (now - (refreshed or login_at)) // 86400),
        })
    items.sort(key=lambda x: -(x["last_refreshed"] or x["login_at"]))
    return {"code": "OK", "data": items}


@router.post("/sessions/{sid}/revoke")
async def revoke_session(sid: str, principal: identity.PrincipalContext = Depends(require_principal)):
    """强制下线单个会话（P51；本人会话只能操作自己的——sid 校验归属后删除）。"""
    from infra.cache import get_valkey

    v = get_valkey()
    rec = await v.hgetall(f"session:{sid}")
    if not rec or str(rec.get("user_id")) != str(principal.user_id):
        raise HTTPException(status_code=404, detail={"code": "AUTH.SESSION_NOT_FOUND"})
    await _sess_revoke(v, sid, principal.user_id)
    return {"code": "OK", "data": {"revoked": sid}}


@router.post("/sessions/revoke-all")
async def revoke_all_sessions(principal: identity.PrincipalContext = Depends(require_principal)):
    """强制下线全部其他会话（P51；改密自动执行同口径，本端点供手动触发）。"""
    from infra.cache import get_valkey

    v = get_valkey()
    sids = [s.decode() if isinstance(s, bytes) else s for s in await v.smembers(f"user_sessions:{principal.user_id}")]
    revoked = [sid for sid in sids if sid != principal.sid and await _sess_revoke(v, sid, principal.user_id)]
    return {"code": "OK", "data": {"revoked": revoked}}


class ChangePasswordBody(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


@router.post("/change-password")
async def change_password(body: ChangePasswordBody, request: Request,
                          session: AsyncSession = Depends(provide_session),
                          principal: identity.PrincipalContext = Depends(require_principal)):
    """改密（P51；SECURITY §3）：旧密码校验 + 强度校验 → 更新 hash → 吊销除当前会话外全部会话。

    强制下线是改密的既定语义：旧凭据可能已泄露；当前会话保持，其余设备需重新登录。"""
    from infra.cache import get_valkey

    _check_password_strength(body.new_password)
    user = await session.get(identity.SysUser, principal.user_id)
    if user is None or not identity.verify_password(body.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail={"code": "AUTH.OLD_PASSWORD_WRONG"})
    user.password_hash = identity.hash_password(body.new_password)
    await session.commit()

    v = get_valkey()
    sids = [s.decode() if isinstance(s, bytes) else s for s in await v.smembers(f"user_sessions:{principal.user_id}")]
    revoked = [sid for sid in sids if sid != principal.sid and await _sess_revoke(v, sid, principal.user_id)]
    return {"code": "OK", "data": {"changed": True, "revoked_sessions": revoked}}



@router.get("/me")
async def me(session: AsyncSession = Depends(provide_session),
             principal: identity.PrincipalContext = Depends(require_principal)):
    """当前主体（I7）：角色 / 数据范围 / 是否集团账户 / 集团角色与管辖范围 + P51 MFA 状态。

    供前端决定导航与操作入口的呈现；**授权判定仍只以服务端为准**——隐藏入口不等于拦截。"""
    user = await session.get(identity.SysUser, principal.user_id)
    return {"code": "OK", "data": {
        "user_id": principal.user_id, "membership_id": principal.membership_id, "realname": principal.realname,
        "tenant_id": principal.tenant_id, "roles": sorted(principal.roles), "data_scope": principal.data_scope,
        "is_group": principal.is_group, "group_roles": sorted(principal.group_roles),
        "managed_tenant_ids": principal.managed_tenant_ids,
        "mfa_enabled": bool(user and user.totp_enabled)}}


# ---------------- P51 完整版：MFA（TOTP）与隐私同意记录 ----------------
# 设计出处：PRD §5.0.2〔R82〕MFA 前置 / 〔R63〕隐私与同意「逐项状态查看与撤回、留痕导出」 /
# v2.2「I8 待落 MFA」。TOTP secret 按〔T11〕三列制加密存（AES-GCM，租户键派生）。

CONSENT_TYPES = ("track", "ocr", "asr", "contacts", "privacy_policy")


try:
    import pyotp  # noqa: F401  P1-01 同款口径：可选依赖缺失不得 500 主链
    _PYOTP_AVAILABLE = True
except Exception:  # ImportError / 版本不兼容
    _PYOTP_AVAILABLE = False


def _totp_now(user_row) -> "object":  # pyotp.TOTP | None
    """解密并构造 TOTP 实例；未绑定或依赖缺失返回 None（调用方按 MFA_UNAVAILABLE 显式拦）。"""
    if not _PYOTP_AVAILABLE or not user_row.totp_secret_cipher:
        return None
    from infra.security import decrypt_field

    secret = decrypt_field(0, user_row.totp_secret_cipher)  # 平台键（租户 0）——secret 跨租户一致
    return pyotp.TOTP(secret)


@router.post("/mfa/setup", status_code=201)
async def mfa_setup(request: Request, session: AsyncSession = Depends(provide_session),
                    principal: identity.PrincipalContext = Depends(require_principal)):
    """生成 TOTP 密钥（未启用态）：返回 otpauth:// URI 供认证器绑定；enable 校验通过后才生效。"""
    import pyotp

    user = await session.get(identity.SysUser, principal.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    if user.totp_enabled:
        raise HTTPException(status_code=409, detail={"code": "AUTH.MFA_ALREADY_ENABLED"})
    secret = pyotp.random_base32()
    from infra.security import encrypt_field

    user.totp_secret_cipher = encrypt_field(0, secret)
    await session.commit()
    uri = pyotp.totp.TOTP(secret).provisioning_uri(name=user.email or f"user-{user.id}",
                                                   issuer_name="NovaCRM")
    return {"code": "OK", "data": {"otpauth_uri": uri, "secret": secret}}


@router.post("/mfa/enable")
async def mfa_enable(body: dict, session: AsyncSession = Depends(provide_session),
                     principal: identity.PrincipalContext = Depends(require_principal)):
    """确认启用 MFA：用认证器当前验证码校验（±1 窗口容差）→ totp_enabled=1。"""
    import pyotp

    user = await session.get(identity.SysUser, principal.user_id)
    totp = _totp_now(user) if user else None
    if user is None or totp is None:
        raise HTTPException(status_code=400, detail={"code": "AUTH.MFA_NOT_SETUP"})
    code = str(body.get("code") or "")
    if not totp.verify(code, valid_window=1):
        raise HTTPException(status_code=400, detail={"code": "AUTH.MFA_CODE_WRONG"})
    user.totp_enabled = 1
    await session.commit()
    return {"code": "OK", "data": {"enabled": True}}


@router.post("/mfa/disable")
async def mfa_disable(body: dict, session: AsyncSession = Depends(provide_session),
                      principal: identity.PrincipalContext = Depends(require_principal)):
    """关闭 MFA：需当前验证码（防会话被劫持后静默关闭）。"""
    user = await session.get(identity.SysUser, principal.user_id)
    totp = _totp_now(user) if user else None
    if user is None or not user.totp_enabled or totp is None:
        raise HTTPException(status_code=400, detail={"code": "AUTH.MFA_NOT_ENABLED"})
    code = str(body.get("code") or "")
    if not totp.verify(code, valid_window=1):
        raise HTTPException(status_code=400, detail={"code": "AUTH.MFA_CODE_WRONG"})
    user.totp_enabled = 0
    user.totp_secret_cipher = None
    await session.commit()
    return {"code": "OK", "data": {"enabled": False}}


@router.get("/consents")
async def list_consents(session: AsyncSession = Depends(provide_session),
                        principal: identity.PrincipalContext = Depends(require_principal)):
    """隐私同意逐项状态（〔R63〕）：当前态 = 各类型最近一条事件 + 轨迹同意兼容 sys_membership.track_consent_at。"""
    import uuid as _uuid

    from sqlalchemy import text as sql_text

    rows = (await session.execute(sql_text(
        "SELECT DISTINCT ON (consent_type) consent_type, action, version, gmt_create_time "
        "FROM sys_consent WHERE user_id = :u ORDER BY consent_type, gmt_create_time DESC"),
        {"u": principal.user_id})).mappings().all()
    latest = {r["consent_type"]: r for r in rows}
    # 轨迹同意的存量状态（sys_membership.track_consent_at——I7 轨迹链路既有事实）
    track_granted = bool(getattr(principal, "track_consent_at", None))
    items = []
    for t in CONSENT_TYPES:
        if t == "track" and "track" not in latest and track_granted:
            items.append({"consent_type": t, "action": "grant", "granted": True,
                          "version": "v1", "time": None, "source": "legacy_track_consent"})
            continue
        r = latest.get(t)
        items.append({"consent_type": t, "action": r["action"] if r else None,
                      "granted": bool(r and r["action"] == "grant"),
                      "version": r["version"] if r else None,
                      "time": r["gmt_create_time"].isoformat() if r else None, "source": "consent_log"})
    return {"code": "OK", "data": {"items": items, "types": list(CONSENT_TYPES)}}


@router.post("/consents/{consent_type}/{action}")
async def write_consent(consent_type: str, action: str, request: Request,
                        session: AsyncSession = Depends(provide_session),
                        principal: identity.PrincipalContext = Depends(require_principal)):
    """同意/撤回留痕（append-only；撤回即停采集并删已采集数据——轨迹类由 /track 撤回链路执行）。"""
    from infra.snowflake import new_id

    if consent_type not in CONSENT_TYPES or action not in ("grant", "revoke"):
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["类型或动作非法"]})
    session.add(identity.SysConsent(id=new_id(), user_id=principal.user_id,
                                    consent_type=consent_type, action=action))
    await session.commit()
    return {"code": "OK", "data": {"consent_type": consent_type, "action": action}}
