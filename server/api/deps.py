"""请求级依赖：认证、租户上下文（X-Tenant-Id 必填）、caller_tokens 产出。

口径（TECH §7〔T4〕 + AI_SECURITY §3）：
- Authorization: Bearer <JWT>，JWT 含 sub/sid/typ/exp，15min；refresh token 不可当 access 用
- 会话即时失效：每请求校验 Valkey `session:{sid}` 仍存在且归属一致——强制下线/改密/重放撤销
  后旧 access token 立即失效，而不是等 15 分钟自然过期（§3.2「任一会话可单独下线」）
- X-Tenant-Id 必填：缺失 400 TENANT.REQUIRED；非成员 403 TENANT.NOT_MEMBER
- 角色不进 JWT：每请求解析 membership（modules.identity.resolve_membership），Valkey 缓存键带 acl_epoch
- 敏感动作 step-up：第二因子会话近 5 分钟内或显式提交 TOTP（§3.2）
"""

from __future__ import annotations

import time

from fastapi import Depends, Header, HTTPException, Request, WebSocket
from sqlalchemy.ext.asyncio import AsyncSession

from infra.cache import get_valkey
from infra.config import get_settings
from infra.db import bind_tenant, provide_session
from infra.degrade import DegradeReason, degrade
from infra.security import decode_access_token
from modules.identity.service import PrincipalContext, resolve_membership


def _http_error(code: str, status: int = 401) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code})


# 主体缓存 key 版本：形状变更必须升版（v3 加 realname；v4 加集团角色/管辖范围，I7）。
# 缓存 key 只能经 principal_cache_key 构造——此前调岗处手写 `principal:{u}:{t}`（无版本号）去删除，
# 与实际 key 不匹配，调岗后权限最长 15 分钟才生效（GATE-1 G1-1「即时生效」名存实亡，I7 全量测试发现）
PRINCIPAL_CACHE_VER = "v5"  # v5：MFA 强制所需 mfa_enabled/user_created_at


def principal_cache_key(user_id: int, tenant_id: int) -> str:
    return f"principal:{PRINCIPAL_CACHE_VER}:{user_id}:{tenant_id}"


async def invalidate_principal_cache(user_id: int, tenant_id: int) -> None:
    """权限变更即时生效：成员的部门/角色/集团角色/管辖范围变更后清掉其主体缓存（缓存不可用时静默——
    最坏情况是按 TTL 过期，不因缓存故障让变更接口 500）。"""
    try:
        await get_valkey().delete(principal_cache_key(user_id, tenant_id))
    except Exception as exc:  # noqa: BLE001 —— 缓存不可用不应阻断变更接口（最坏按 TTL 过期）
        degrade(DegradeReason.OTHER, role="api", where="invalidate_principal_cache", error=str(exc))


def _ws_raise(code: str, status: int = 401):
    raise _http_error(code, status)


def _ws_token(ws: WebSocket) -> tuple[str, bool]:
    """WS 令牌来源：优先 `Sec-WebSocket-Protocol`，query 仅作兼容回退。

    URL 里的 token 会进入 nginx access log、浏览器历史与 Referer，属典型凭据泄露面。
    子协议头不落访问日志，浏览器与 RN 均支持 `new WebSocket(url, protocols)`。
    返回 (token, 是否来自 query)。
    """
    proto = ws.headers.get("sec-websocket-protocol") or ""
    for part in proto.split(","):
        part = part.strip()
        if part.startswith("nova.bearer."):
            return part.removeprefix("nova.bearer.").strip(), False
    return (ws.query_params.get("token") or "").strip(), True


async def ws_auth(ws: WebSocket, x_tenant_id: str | None = None):
    """WS 连接鉴权（TECH §7〔T13〕：连接鉴权后按 membership 订阅 Valkey 频道）。"""
    token, from_query = _ws_token(ws)
    if not token:
        _ws_raise("AUTH.UNAUTHENTICATED")
    payload = decode_access_token(token)
    if not payload:
        _ws_raise("AUTH.UNAUTHENTICATED")
    if from_query:
        # 兼容存量客户端；不打印 token 本身（此前 qparams 全量入日志 = 凭据落盘）
        import logging

        logging.getLogger("nova.ws").warning("ws token in query string is deprecated; use Sec-WebSocket-Protocol")
    # 会话即时失效：与 REST 同口径（§3.2）
    await _assert_session_active(payload)
    if not x_tenant_id:
        _ws_raise("TENANT.REQUIRED", 400)
    try:
        tenant_id = int(x_tenant_id)
        user_id = int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise _http_error("TENANT.REQUIRED", 400) from exc  # 非数字租户头按缺参处理，不 500
    # 租户成员校验：WS 此前只验 token 不验 membership，可订阅非成员租户的频道
    from infra.db import get_session_factory

    async with get_session_factory()() as _s:
        await bind_tenant(_s, tenant_id, **{"app.user_id": user_id})
        if await resolve_membership(_s, user_id, tenant_id) is None:
            raise _http_error("TENANT.NOT_MEMBER", 403)
    return payload, tenant_id


async def _assert_session_active(payload: dict) -> None:
    """校验 Valkey 会话仍有效且归属一致；失败一律 401 SESSION_REVOKED。

    fail-closed：Valkey 不可用会在此抛出连接错误（500），而不是「查不到就放行」。
    """
    sid = str(payload.get("sid") or "")
    sub = str(payload.get("sub") or "")
    if not sid or not sub:
        raise _http_error("AUTH.UNAUTHENTICATED", 401)
    rec = await get_valkey().hgetall(f"session:{sid}")
    if not rec or str(rec.get("user_id")) != sub:
        raise _http_error("AUTH.SESSION_REVOKED", 401)


async def require_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    x_tenant_id: str | None = Header(default=None),
    session: AsyncSession = Depends(provide_session),
) -> PrincipalContext:
    """REST 请求主体上下文（fail-closed：任何一步失败即拒）。"""
    if not authorization or not authorization.startswith("Bearer "):
        raise _http_error("AUTH.UNAUTHENTICATED", 401)
    payload = decode_access_token(authorization.removeprefix("Bearer ").strip())
    if not payload or not payload.get("sub"):
        raise _http_error("AUTH.UNAUTHENTICATED", 401)
    await _assert_session_active(payload)  # 会话即时失效（强制下线/改密/重放撤销）
    if not x_tenant_id:
        raise HTTPException(status_code=400, detail={"code": "TENANT.REQUIRED"})
    try:
        user_id = int(payload["sub"])
        tenant_id = int(x_tenant_id)
    except (TypeError, ValueError) as exc:
        raise _http_error("AUTH.UNAUTHENTICATED", 401) from exc
    # I7 RLS：会话的租户上下文已由 provide_session 按头绑定；这里补主体 GUC（事务级）——
    # sys_membership 自身可见策略（app.user_id）与跨租户 SECURITY DEFINER 函数的执行人校验（app.membership_id）依赖它
    await bind_tenant(session, tenant_id, **{"app.user_id": user_id})

    # 角色解析缓存：key 带 sid（角色变更 → acl_epoch+1 失效，I1 GATE-1 落纪元；I0 按会话缓存）
    v = get_valkey()
    # v3：PrincipalContext 新增 realname（审计/creator_name 记真实姓名）——旧缓存形状缺键，换 key 强制换代
    cache_key = principal_cache_key(user_id, tenant_id)
    import json as _json

    cached = await v.get(cache_key)
    if cached:
        cached_principal = PrincipalContext(**_json.loads(cached))
        # P51:sid 是「本次请求的会话标识」(access JWT 的 sid),随请求变——必须覆盖缓存值,
        # 否则缓存命中路径的 sid 恒为首次缓存时的旧值(会话管理 current 判定失真)。
        cached_principal.sid = payload.get("sid", "")
        await bind_tenant(session, tenant_id, **{"app.membership_id": cached_principal.membership_id})
        _enforce_admin_mfa(request, cached_principal)
        return cached_principal

    principal = await resolve_membership(session, user_id, tenant_id)
    if principal is None:
        raise HTTPException(status_code=403, detail={"code": "TENANT.NOT_MEMBER"})
    principal.sid = payload.get("sid", "")
    await bind_tenant(session, tenant_id, **{"app.membership_id": principal.membership_id})
    _enforce_admin_mfa(request, principal)
    data = {k: getattr(principal, k) for k in (
        "user_id", "sid", "tenant_id", "membership_id", "roles", "data_scope", "dept_path",
        "caller_tokens", "permissions", "realname", "is_group", "group_roles", "managed_tenant_ids",
        "mfa_enabled", "user_created_at")}
    await v.set(cache_key, _json.dumps(data), ex=900)
    return principal


def _enforce_admin_mfa(request: Request, principal: PrincipalContext) -> None:
    """管理员 MFA 权限前置（SECURITY §3.1）：宽限期后未绑定 → 除认证/健康检查外一律冻结。

    宽限期内只提示不阻断（PRD §11-23）：避免存量租户升级当天被锁死；到期后必须绑定才能
    继续使用审批/止血/治理等管理能力。认证路由放行，保证用户能完成绑定。
    """
    s = get_settings()
    if not s.mfa_enforce_admin:
        return
    path = request.url.path
    if path.startswith("/api/v1/auth/") or path.startswith("/api/v1/health"):
        return
    from modules.security.service import mfa_enrollment_required

    if mfa_enrollment_required(roles=principal.roles, mfa_enabled=principal.mfa_enabled,
                               user_created_at=principal.user_created_at,
                               permissions=principal.permissions,
                               grace_days=s.mfa_grace_days):
        raise HTTPException(status_code=403, detail={
            "code": "AUTH.MFA_ENROLLMENT_REQUIRED",
            "message": "管理员账号已过 MFA 宽限期，请先在「账号安全」完成两步验证绑定"})


async def ensure_ai_live(principal: PrincipalContext) -> None:
    """AI 入口统一止血判定（AI_DESIGN §4.2〔AI31〕/G0-4）。

    全局 kill switch 开启时，所有会发起模型调用的入口返回 503 KILL.RUNNING；
    纯检索/业务读写不受影响（规则引擎照常运行——PRD 原则 12）。
    此前 kb/ask、KB 审核建议、Inbox 摘要、采集/条款初筛、投标 AI、客户画像等入口
    未做该判定，止血时仍会继续调模型（安全口径不一致）。
    """
    from ai.gateway import KillSwitchActive, check_kill_switch

    from .routes.flags import is_flag_on

    async def _flag_checker(tenant_id, key):
        return await is_flag_on(tenant_id, key)

    try:
        await check_kill_switch(_flag_checker, tenant_id=principal.tenant_id)
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={
            "code": "KILL.RUNNING", "message": "AI 全局止血生效中"}) from exc


def actor_of(principal: PrincipalContext) -> tuple[int, str]:
    """(creator_id, creator_name)：审计/业务表 creator_name 记真实姓名（缺名兜底「成员{ID}」）。"""
    return principal.user_id, principal.realname or f"成员{principal.user_id}"


async def optional_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    x_tenant_id: str | None = Header(default=None),
    session: AsyncSession = Depends(provide_session),
) -> PrincipalContext | None:
    """可选认证：文件下载 ticket 路径不带 Authorization；有 Bearer 时仍按完整主体校验。"""
    if not authorization:
        return None
    return await require_principal(request=request, authorization=authorization,
                                   x_tenant_id=x_tenant_id, session=session)


def platform_admin_ids() -> set[int]:
    raw = get_settings().platform_admin_ids or ""
    return {int(x) for x in (p.strip() for p in raw.split(",")) if x.isdigit()}


async def require_platform_admin(
    principal: PrincipalContext = Depends(require_principal),
) -> PrincipalContext:
    """平台运营身份（密钥登记/标识豁免审批）：白名单 user_id，不接受租户角色自授。"""
    if principal.user_id not in platform_admin_ids():
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "message": "该操作仅平台运营可执行"})
    return principal


async def require_step_up(
    x_mfa_code: str | None = Header(default=None, alias="X-MFA-Code"),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
) -> None:
    """敏感动作 step-up 重认证（AI_SECURITY §3.2：导出审计/批量回滚/止血/密级调整/overlay 确认）。

    判定顺序：
    1) access token 的 `amr` 含 `otp` 且 `auth_time` 在窗口内（默认 5 分钟）→ 放行；
    2) 请求头 `X-MFA-Code` 为当前有效 TOTP → 放行（前端可弹窗要求输入，无需重新登录）；
    3) 用户未启用 MFA → 403 AUTH.MFA_REQUIRED（管理员级权限以 MFA 为前置，§3.1）；
    4) 其余 → 403 AUTH.STEP_UP_REQUIRED。

    fail-closed：pyotp 缺失时 verify 恒 False，不会因依赖问题绕过第二因子。
    """
    from modules.identity import mfa
    from modules.identity.models import SysUser

    token = (authorization or "").removeprefix("Bearer ").strip()
    payload = decode_access_token(token) or {}
    amr = payload.get("amr") or []
    auth_time = int(payload.get("auth_time") or 0)
    if "otp" in amr and time.time() - auth_time <= get_settings().step_up_window_sec:
        return

    user = await session.get(SysUser, principal.user_id)
    if user is None:
        raise _http_error("AUTH.UNAUTHENTICATED", 401)
    if not getattr(user, "totp_enabled", 0):
        # 生产：管理员级权限以 MFA 为前置（§3.1），未绑定即拒绝；
        # 开发/测试：放行并保留末端 TOTP 校验，避免本地/CI 因未初始化认证器无法演练治理动作。
        if get_settings().env != "prod":
            return
        raise HTTPException(status_code=403, detail={
            "code": "AUTH.MFA_REQUIRED", "message": "该操作要求先启用两步验证（MFA）"})
    if x_mfa_code and mfa.verify_code(user, x_mfa_code):
        return
    raise HTTPException(status_code=403, detail={
        "code": "AUTH.STEP_UP_REQUIRED", "message": "请提交当前验证码（X-MFA-Code）完成二次确认"})


async def require_export_slot(principal: PrincipalContext = Depends(require_principal)):
    """导出并发闸依赖（SECURITY §4.2：每租户并发导出 = 2）。超出 429 EXPORT.BUSY。"""
    from infra.ratelimit import export_guard

    async with export_guard(principal.tenant_id) as acquired:
        if not acquired:
            raise HTTPException(status_code=429,
                                detail={"code": "EXPORT.BUSY",
                                        "message": "该租户并发导出已达上限（2），请稍后重试"},
                                headers={"Retry-After": "10"})
        yield


def ensure_owner_visible(principal: PrincipalContext, owner_user_id: int | None) -> None:
    """行级数据范围（v1：scope=1 仅本人；2/3 全租户——与列表口径一致，2026-11-22 补详情面）。

    拒绝与「不存在」不可区分：404 COMMON.NOT_FOUND（GATE-1 G1-1 口径——
    此前列表做了 scope 过滤、详情可按 id 直取任意行，属 IDOR 缺口）。
    """
    if principal.data_scope == 1 and owner_user_id is not None and owner_user_id != principal.user_id:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
