"""认证路由：注册（P47）/ 登录 / 刷新（TECH §7〔T4〕 + AI_SECURITY §3）。

安全口径：
- 登录按「账号 + IP」二维计数（§4.2）；失败锁定沿用账号维度，IP 维度拦截撞库扩散
- 注册按 IP 限流；邮箱冲突不区分「已注册/不可用」语义（§4.3 防枚举的当前可实现形态）
- access token 携带 `amr/auth_time`，供 step-up 判定；refresh token 不可当 access 使用
"""

from __future__ import annotations

import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from infra.config import get_settings
from infra.db import bind_tenant, provide_session
from infra.http_security import client_ip
from infra.ratelimit import allow as rate_allow
from infra.security import issue_access_token, issue_refresh_token
from modules.identity import service as identity
from modules.identity.models import SysMembership, SysTenant
from modules.security import service as sec
from sqlalchemy import select

from ..deps import invalidate_principal_cache, require_principal

router = APIRouter(prefix="/auth", tags=["auth"])

# 常见弱口令（ASVS 2.1.7：至少拦截已泄露/高频口令；完整泄露库 k-anonymity 查询为 I8 项）
_COMMON_PASSWORDS = {
    "password", "password1", "password123", "12345678", "123456789", "1234567890",
    "qwerty123", "abc12345", "admin123", "letmein1", "welcome1", "iloveyou",
    "passw0rd", "p@ssw0rd", "11111111", "88888888", "a1234567", "1qaz2wsx",
}


class RegisterBody(BaseModel):
    tenant_name: str = Field(min_length=2, max_length=64)
    admin_email: str = Field(max_length=255)
    admin_password: str = Field(min_length=8, max_length=128)  # ≥8 位含字母数字（SECURITY §3）
    admin_name: str = Field(max_length=64, default="管理员")


class LoginBody(BaseModel):
    email: str
    password: str
    mfa_code: str | None = Field(default=None, max_length=32)  # TOTP 6 位 / 恢复码 10 位


def _check_password_strength(pw: str) -> None:
    if not any(ch.isdigit() for ch in pw) or not any(ch.isalpha() for ch in pw):
        raise HTTPException(status_code=400, detail={"code": "AUTH.WEAK_PASSWORD"})
    if pw.strip().lower() in _COMMON_PASSWORDS:
        # 不返回「这个口令在弱口令库」以外的信息；原因可公开（不涉及账号存在性）
        raise HTTPException(status_code=400, detail={"code": "AUTH.WEAK_PASSWORD",
                                                     "message": "该口令过于常见，请更换"})


@router.post("/register", status_code=201)
async def register(body: RegisterBody, request: Request, session: AsyncSession = Depends(provide_session)):
    """自助注册（P47 注册引导；OPS §2.1：1 个邮箱限 1 个试用租户）。"""
    ip = client_ip(request.headers, request.client.host if request.client else None)
    for key, limit in ((f"register_ip:{ip}", get_settings().register_ip_rate_per_min),
                       (f"register_email:{body.admin_email.lower()}", 3)):
        ok, retry_after = await rate_allow(key, rate_per_min=limit)
        if not ok:
            return Response(status_code=429, headers={"Retry-After": str(retry_after)},
                            media_type="application/json",
                            content='{"detail":{"code":"AUTH.RATE_LIMITED"}}')
    _check_password_strength(body.admin_password)
    try:
        tenant, user, membership = await identity.register_tenant_with_admin(
            session, body.tenant_name, body.admin_email, body.admin_password, body.admin_name
        )
    except identity.LoginError as exc:
        # 邮箱已存在：统一 409 通用文案（不返回「已注册」字样之外的账号信息），
        # 且不再让异常落到 500（此前重复注册返回内部错误，属错误语义缺陷）
        raise HTTPException(status_code=409, detail={"code": "AUTH.REGISTER_CONFLICT",
                                                     "message": "该邮箱不可用于注册，请更换或直接登录"}) from exc
    await session.commit()
    return {"code": "OK", "data": {"tenant_id": tenant.id, "user_id": user.id, "membership_id": membership.id}}


async def _record_login_lockout(session: AsyncSession, email: str, ip: str) -> None:
    """撞库锁定写 SEC-P2；任何异常回滚，不影响登录响应（审计失败不能改变安全语义）。"""
    try:
        user = (await session.execute(select(identity.SysUser).where(
            identity.SysUser.email == email))).scalar_one_or_none()
        if user is None:
            return
        # sys_membership 的自身可见策略依赖 app.user_id（未绑定则查不到任何行）
        await bind_tenant(session, None, **{"app.user_id": user.id})
        ms = (await session.execute(select(identity.SysMembership).where(
            identity.SysMembership.user_id == user.id,
            identity.SysMembership.deleted_at.is_(None)).limit(1))).scalar_one_or_none()
        if ms is None:
            return
        await bind_tenant(session, ms.tenant_id)
        await sec.record_security_event(
            session, ms.tenant_id, severity="SEC-P2", category="auth.lockout",
            title=f"账号连续登录失败触发锁定：{email[:80]}",
            detail={"email": email[:255], "ip": ip}, source="auth")
        await session.commit()
    except Exception:
        await session.rollback()


@router.post("/login")
async def login(body: LoginBody, request: Request, response: Response, session: AsyncSession = Depends(provide_session)):
    settings = get_settings()
    ip = client_ip(request.headers, request.client.host if request.client else None)
    # 三维计数中的账号/设备指纹维度由客户端头可选提供；无则退化到账号+IP（§4.2）
    device = (request.headers.get("x-device-id") or "").strip()[:128]
    rate_keys = [(f"login:{body.email.lower()}", settings.login_rate_per_min),
                 (f"login_ip:{ip}", settings.login_ip_rate_per_min)]
    if device:
        rate_keys.append((f"login_dev:{device}", settings.login_rate_per_min))
    for key, limit in rate_keys:
        ok, retry_after = await rate_allow(key, rate_per_min=limit)
        if not ok:
            response.headers["Retry-After"] = str(retry_after)
            raise HTTPException(status_code=429, detail={"code": "AUTH.RATE_LIMITED"})
    try:
        user, sid = await identity.authenticate(session, body.email, body.password, ip)
    except identity.TenantLockError as exc:
        # 撞库锁定入安全事件台账（SEC-P2）：账号维度触发，租户取该用户的首个成员关系
        await _record_login_lockout(session, body.email, ip)
        response.headers["Retry-After"] = str(exc.retry_after)
        raise HTTPException(status_code=429, detail={"code": "AUTH.LOCKED", "retry_after": exc.retry_after}) from exc
    except identity.LoginError as exc:
        # IP 维度失败计数：单账号被锁后攻击者换账号继续撞库时仍受限（账号锁不覆盖该形态）。
        # 计数超限必须真正拒绝，否则只是「记账」不构成防线。
        ip_ok, ip_retry = await rate_allow(f"login_fail_ip:{ip}",
                                           rate_per_min=max(settings.login_ip_rate_per_min * 2, 60))
        if not ip_ok:
            response.headers["Retry-After"] = str(ip_retry)
            raise HTTPException(status_code=429, detail={"code": "AUTH.RATE_LIMITED"}) from exc
        raise HTTPException(status_code=401, detail={"code": exc.code}) from exc
    # P51 MFA：已启用 TOTP 的用户必须带验证码登录（±1 窗口容差）；缺失 → 401 MFA_REQUIRED
    if user.totp_enabled and not _PYOTP_AVAILABLE:
        # 不静默绕过：MFA 已启用但校验库缺失 = 可观测故障（503），与 P1-01「显式降级」同口径
        raise HTTPException(status_code=503, detail={"code": "AUTH.MFA_UNAVAILABLE"})
    totp = _totp_now(user)
    mfa_ok = False
    used_recovery = False
    if user.totp_enabled:
        code = (body.mfa_code or "").strip()
        if totp is not None and code and totp.verify(code, valid_window=1):
            mfa_ok = True
        elif code and await sec.consume_recovery_code(session, user.id, code):
            # 恢复码：一次性、只存哈希；使用后立即失效（§3.1）
            mfa_ok = True
            used_recovery = True
        else:
            raise HTTPException(status_code=401, detail={"code": "AUTH.MFA_REQUIRED",
                                                         "message": "该账号已启用两步验证，请输入认证器验证码或恢复码"})
    if used_recovery:
        # §3.1：恢复码使用后立即强制重新绑定——清空 TOTP 密钥并作废其余恢复码；
        # 管理员因此会命中 MFA 冻结，必须先完成新绑定才能继续业务操作（认证路由放行）。
        user.totp_enabled = 0
        user.totp_secret_cipher = None
        await sec.revoke_recovery_codes(session, user.id)
    await session.commit()
    # amr/auth_time 供 step-up：本次登录是否完成了第二因子 + 认证时刻
    amr = ["pwd", "otp"] if mfa_ok else ["pwd"]
    auth_time = int(time.time())
    access = issue_access_token(user.id, sid, amr=amr, auth_time=auth_time)
    jti = uuid.uuid4().hex
    refresh = issue_refresh_token(user.id, sid, jti, amr=amr, auth_time=auth_time)
    # P51 会话管理（TECH §7〔T4〕一次性刷新）：会话索引在 Valkey——session:{sid} 存当前有效 jti
    # 与设备信息；user_sessions:{user_id} 集合是枚举索引（改密/强制下线遍历用）。家族撤销 =
    # jti 不匹配（旧 token 重放）即删会话。刷新后续期 30 天，与既有 TTL 口径一致。
    await _sess_store(sid, user.id, jti, request, None)
    if used_recovery:
        # 恢复码可能是在凭证已泄露的背景下使用的：除本次登录外，全部旧会话下线
        from infra.cache import get_valkey

        _v = get_valkey()
        _sids = [s.decode() if isinstance(s, bytes) else s
                 for s in await _v.smembers(f"user_sessions:{user.id}")]
        for _old in _sids:
            if _old != sid:
                await _v.delete(f"session:{_old}")
                await _v.srem(f"user_sessions:{user.id}", _old)
    # I7 RLS：「我所属的租户」是跨租户读——不设 app.tenant_id，靠 sys_membership 的自身可见策略
    # （user_id = app.user_id）只读出本人的成员关系行
    await bind_tenant(session, None, **{"app.user_id": user.id})
    tenants = (
        await session.execute(select(SysTenant).join(SysMembership, SysMembership.tenant_id == SysTenant.id).where(SysMembership.user_id == user.id, SysMembership.deleted_at.is_(None)))
    ).scalars().all()
    if used_recovery:
        # 主体缓存里 mfa_enabled 仍是旧值；不清缓存会让管理员在 TTL 内绕过「恢复码后强制重绑」冻结
        for t in tenants:
            await invalidate_principal_cache(user.id, t.id)
    return {
        "code": "OK",
        "data": {
            "access_token": access,
            "refresh_token": refresh,
            "expires_in": 900,
            "mfa_rebind_required": used_recovery,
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
    settings = get_settings()
    payload = None
    for key in (settings.jwt_secret, settings.jwt_secret_previous):
        if not key:
            continue
        try:
            payload = pyjwt.decode(token, key, algorithms=["HS256"])
            break
        except pyjwt.PyJWTError:
            continue
    if payload is None:
        raise HTTPException(status_code=401, detail={"code": "AUTH.UNAUTHENTICATED"})
    if payload.get("typ") != "refresh" or not payload.get("jti"):
        raise HTTPException(status_code=401, detail={"code": "AUTH.UNAUTHENTICATED"})
    sub, sid, jti = int(payload["sub"]), payload["sid"], payload["jti"]

    # 账号状态复核：refresh 是 30 天长效凭据，禁用/离职账号不能靠旧 refresh 继续续期
    # （成员状态机「只改状态不删数据」要求访问权随状态即时收敛，PRD 原则 8 / R17）
    if session is not None:  # 单测以 session=None 注入纯缓存路径；生产请求始终有 DB 会话
        user = await session.get(identity.SysUser, sub)
        if user is None or user.status != 0:
            await get_valkey().delete(f"session:{sid}")
            raise HTTPException(status_code=401, detail={"code": "AUTH.SESSION_REVOKED"})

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
    # 延续登录时的因子等级与认证时刻（step-up 语义不因 refresh 丢失）
    amr = payload.get("amr") or None
    auth_time = int(payload["auth_time"]) if payload.get("auth_time") else None
    access = issue_access_token(sub, sid, amr=amr, auth_time=auth_time)
    new_refresh = issue_refresh_token(sub, sid, new_jti, amr=amr, auth_time=auth_time)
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
    # 10 个一次性恢复码：明文只返回这一次，库内只存 HMAC（§3.1）
    recovery_codes = await sec.generate_recovery_codes(session, user.id)
    await session.commit()
    await invalidate_principal_cache(user.id, principal.tenant_id)  # 解除 MFA 冻结不必等缓存过期
    return {"code": "OK", "data": {"enabled": True, "recovery_codes": recovery_codes}}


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
    await sec.revoke_recovery_codes(session, user.id)
    await session.commit()
    await invalidate_principal_cache(user.id, principal.tenant_id)
    return {"code": "OK", "data": {"enabled": False}}


@router.get("/mfa/recovery-codes")
async def recovery_code_status(session: AsyncSession = Depends(provide_session),
                               principal: identity.PrincipalContext = Depends(require_principal)):
    """剩余可用恢复码数量（不返回明文）。"""
    return {"code": "OK", "data": {"remaining": await sec.count_recovery_codes(session, principal.user_id)}}


@router.post("/mfa/recovery-codes")
async def regenerate_recovery_codes(body: dict, session: AsyncSession = Depends(provide_session),
                                    principal: identity.PrincipalContext = Depends(require_principal)):
    """重新生成恢复码（需当前 TOTP；旧未用码立即作废）。"""
    user = await session.get(identity.SysUser, principal.user_id)
    totp = _totp_now(user) if user else None
    if user is None or not user.totp_enabled or totp is None:
        raise HTTPException(status_code=400, detail={"code": "AUTH.MFA_NOT_ENABLED"})
    code = str(body.get("code") or "")
    if not totp.verify(code, valid_window=1):
        raise HTTPException(status_code=400, detail={"code": "AUTH.MFA_CODE_WRONG"})
    codes = await sec.generate_recovery_codes(session, user.id)
    await session.commit()
    return {"code": "OK", "data": {"recovery_codes": codes}}


# ---------------- 密码重置（防枚举 + 一次性令牌 + 全端下线） ----------------

def _smtp_send(to: str, subject: str, body: str) -> None:
    """标准库 SMTP 发送（同步阻塞，调用方放线程池）。"""
    import smtplib
    from email.message import EmailMessage

    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10) as client:
        if s.smtp_starttls:
            client.starttls()
        if s.smtp_user:
            client.login(s.smtp_user, s.smtp_password)
        client.send_message(msg)


async def _deliver_reset_token(email: str, token: str) -> None:
    """重置令牌发送通道：配置 SMTP 即真实发信；未配置时生产不落令牌、开发写 warning。

    防枚举口径：无论邮箱是否存在，调用方都返回同一文案；这里只处理「存在账号」的分支。
    """
    import asyncio
    from urllib.parse import quote

    from infra.log import get_logger

    s = get_settings()
    link = f"{s.app_public_url.rstrip('/')}/reset-password?token={quote(token)}"
    log = get_logger("auth")
    if s.smtp_host:
        try:
            await asyncio.to_thread(
                _smtp_send, email, "NovaCRM 密码重置",
                f"您好，请在 30 分钟内打开以下链接重置密码（一次性，使用后失效）：\n{link}\n\n"
                f"如非本人操作，请忽略本邮件。")
            return
        except Exception as exc:  # noqa: BLE001 — 发送失败不得泄露账号存在性
            log.error("password reset mail failed", error=str(exc))
            return
    if s.env == "prod":
        log.warning("password reset requested but SMTP is not configured")
    else:
        # 开发环境把令牌写进结构化日志（仅邮箱+令牌，不含密码）；生产不落令牌
        log.warning("dev password reset token (do not use in prod)", email=email, token=token)


class ForgotBody(BaseModel):
    email: str = Field(min_length=3, max_length=255)


@router.post("/password/forgot", status_code=202)
async def password_forgot(body: ForgotBody, request: Request, session: AsyncSession = Depends(provide_session)):
    """找回密码：无论邮箱是否存在都返回同一 202 文案（§4.3 防枚举）。"""
    ip = client_ip(request.headers, request.client.host if request.client else None)
    for key, limit in ((f"forgot_ip:{ip}", 10), (f"forgot_email:{body.email.lower()}", 3)):
        ok, retry = await rate_allow(key, rate_per_min=limit)
        if not ok:
            return Response(status_code=429, headers={"Retry-After": str(retry)},
                            media_type="application/json",
                            content='{"detail":{"code":"AUTH.RATE_LIMITED"}}')
    user = (await session.execute(select(identity.SysUser).where(
        identity.SysUser.email == body.email))).scalar_one_or_none()
    if user is not None and user.status == 0:
        token = await sec.issue_password_reset(session, user.id, ip)
        await session.commit()
        await _deliver_reset_token(body.email, token)
    return {"code": "OK", "data": {"accepted": True,
                                   "message": "如果该邮箱可用，重置指引已发送"}}


class ResetPasswordBody(BaseModel):
    token: str = Field(min_length=16, max_length=512)
    new_password: str = Field(min_length=8, max_length=128)


@router.post("/password/reset")
async def password_reset(body: ResetPasswordBody, request: Request,
                         session: AsyncSession = Depends(provide_session)):
    """消费一次性重置令牌 → 改密 → 全端下线（旧会话/刷新令牌立即失效）。"""
    ip = client_ip(request.headers, request.client.host if request.client else None)
    ok, retry = await rate_allow(f"reset_ip:{ip}", rate_per_min=10)
    if not ok:
        raise HTTPException(status_code=429, detail={"code": "AUTH.RATE_LIMITED",
                                                     "retry_after": retry})
    _check_password_strength(body.new_password)
    user_id = await sec.consume_password_reset(session, body.token, body.new_password)
    if user_id is None:
        raise HTTPException(status_code=400, detail={"code": "AUTH.RESET_INVALID",
                                                     "message": "重置链接无效或已过期"})
    await session.commit()
    from infra.cache import get_valkey

    v = get_valkey()
    sids = [s.decode() if isinstance(s, bytes) else s
            for s in await v.smembers(f"user_sessions:{user_id}")]
    for sid in sids:
        await v.delete(f"session:{sid}")
    await v.delete(f"user_sessions:{user_id}")
    # 重置成功即清除失败锁定计数，避免用户改完密码仍被 15 分钟锁定
    user = await session.get(identity.SysUser, user_id)
    if user and user.email:
        await v.delete(f"login_fail:{user.email}")
    return {"code": "OK", "data": {"changed": True, "revoked_sessions": len(sids)}}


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
