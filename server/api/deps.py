"""请求级依赖：认证、租户上下文（X-Tenant-Id 必填）、caller_tokens 产出。

口径（TECH §7〔T4〕）：
- Authorization: Bearer <JWT>，JWT 只含 sub/sid/exp，15min
- X-Tenant-Id 必填：缺失 400 TENANT.REQUIRED；非成员 403 TENANT.NOT_MEMBER
- 角色不进 JWT：每请求解析 membership（modules.identity.resolve_membership），Valkey 缓存键带 acl_epoch
"""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException, WebSocket
from sqlalchemy.ext.asyncio import AsyncSession

from infra.cache import get_valkey
from infra.db import bind_tenant, provide_session
from infra.security import decode_access_token
from modules.identity.service import PrincipalContext, resolve_membership


def _http_error(code: str, status: int = 401) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code})


# 主体缓存 key 版本：形状变更必须升版（v3 加 realname；v4 加集团角色/管辖范围，I7）。
# 缓存 key 只能经 principal_cache_key 构造——此前调岗处手写 `principal:{u}:{t}`（无版本号）去删除，
# 与实际 key 不匹配，调岗后权限最长 15 分钟才生效（GATE-1 G1-1「即时生效」名存实亡，I7 全量测试发现）
PRINCIPAL_CACHE_VER = "v4"


def principal_cache_key(user_id: int, tenant_id: int) -> str:
    return f"principal:{PRINCIPAL_CACHE_VER}:{user_id}:{tenant_id}"


async def invalidate_principal_cache(user_id: int, tenant_id: int) -> None:
    """权限变更即时生效：成员的部门/角色/集团角色/管辖范围变更后清掉其主体缓存（缓存不可用时静默——
    最坏情况是按 TTL 过期，不因缓存故障让变更接口 500）。"""
    try:
        await get_valkey().delete(principal_cache_key(user_id, tenant_id))
    except Exception:
        pass


def _ws_raise(code: str, status: int = 401):
    raise _http_error(code, status)


async def ws_auth(ws: WebSocket, x_tenant_id: str | None = None):
    """WS 连接鉴权（TECH §7〔T13〕：连接鉴权后按 membership 订阅 Valkey 频道）。"""
    token = (ws.query_params.get("token") or "").strip()
    if not token:
        _ws_raise("AUTH.UNAUTHENTICATED")
    payload = decode_access_token(token)
    if not payload:
        _ws_raise("AUTH.UNAUTHENTICATED")
    if not x_tenant_id:
        _ws_raise("TENANT.REQUIRED", 400)
    try:
        return payload, int(x_tenant_id)
    except ValueError as exc:
        raise _http_error("TENANT.REQUIRED", 400) from exc  # 非数字租户头按缺参处理，不 500


async def require_principal(
    authorization: str | None = Header(default=None),
    x_tenant_id: str | None = Header(default=None),
    session: AsyncSession = Depends(provide_session),
) -> PrincipalContext:
    """REST 请求主体上下文（fail-closed：任何一步失败即拒）。"""
    if not authorization or not authorization.startswith("Bearer "):
        raise _http_error("AUTH.UNAUTHENTICATED", 401)
    payload = decode_access_token(authorization.removeprefix("Bearer ").strip())
    if not payload:
        raise _http_error("AUTH.UNAUTHENTICATED", 401)
    if not x_tenant_id:
        raise HTTPException(status_code=400, detail={"code": "TENANT.REQUIRED"})
    user_id = int(payload["sub"])
    tenant_id = int(x_tenant_id)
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
        return cached_principal

    principal = await resolve_membership(session, user_id, tenant_id)
    if principal is None:
        raise HTTPException(status_code=403, detail={"code": "TENANT.NOT_MEMBER"})
    principal.sid = payload.get("sid", "")
    await bind_tenant(session, tenant_id, **{"app.membership_id": principal.membership_id})
    data = {k: getattr(principal, k) for k in ("user_id", "sid", "tenant_id", "membership_id", "roles", "data_scope", "dept_path", "caller_tokens", "permissions", "realname", "is_group", "group_roles", "managed_tenant_ids")}
    await v.set(cache_key, _json.dumps(data), ex=900)
    return principal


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


def ensure_owner_visible(principal: PrincipalContext, owner_user_id: int | None) -> None:
    """行级数据范围（v1：scope=1 仅本人；2/3 全租户——与列表口径一致，2026-11-22 补详情面）。

    拒绝与「不存在」不可区分：404 COMMON.NOT_FOUND（GATE-1 G1-1 口径——
    此前列表做了 scope 过滤、详情可按 id 直取任意行，属 IDOR 缺口）。
    """
    if principal.data_scope == 1 and owner_user_id is not None and owner_user_id != principal.user_id:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
