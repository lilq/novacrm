"""Web/API 应用安全基线（AI_SECURITY §4.1）：安全响应头、CORS 白名单、Origin 双检、来源 IP。

为什么放在应用层而不是只放 nginx：nginx 只覆盖经过它的流量；容器网络内的直连（健康检查、
内部调用、未来的网关迁移）不会经过 nginx，响应头与 Origin 校验必须在 API 进程内同样成立。
静态站点（SPA）由 nginx 直接返回，其响应头在 `deploy/nginx/nginx.conf` 同步配置。

口径：
- 无 Cookie 会话（Bearer in header），CSRF 面天然收敛；仍对状态变更方法做 Origin 白名单双检
  （设计 §4.1 明确要求，且能拦住未来误引入 Cookie 会话后的回归）。
- CORS 仅在配置 `NOVA_ALLOWED_ORIGINS` 时启用，且精确匹配、禁止通配。
- HSTS 仅在 HTTPS 请求上发送（HTTP 上发送会被浏览器忽略，但避免误配到内网明文端口）。
"""
from __future__ import annotations

from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .config import get_settings

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "object-src 'none'"
)


def allowed_origins() -> list[str]:
    """配置化精确 origin 白名单；拒绝通配（配置错误在启动时由 assert_cors_config 拦截）。"""
    raw = get_settings().allowed_origins or ""
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


def assert_cors_config() -> None:
    origins = allowed_origins()
    if any("*" in o for o in origins):
        raise RuntimeError("NOVA_ALLOWED_ORIGINS 禁止通配 '*'（SECURITY §4.1：精确白名单）")


def client_ip(headers: Headers, fallback: str | None = None) -> str:
    """真实客户端 IP。

    反向代理（nginx）写入 X-Real-IP；只有 `NOVA_TRUST_PROXY=1` 时才采信——API 端口若直接
    暴露公网，采信客户端头会让攻击者伪造 IP 绕过限流与撞库计数。X-Forwarded-For 可能被
    客户端追加，仅作为最后兜底并取最左值（nginx 会覆盖为真实链路）。
    """
    if get_settings().trust_proxy:
        real = (headers.get("x-real-ip") or "").strip()
        if real:
            return real
        xff = (headers.get("x-forwarded-for") or "").strip()
        if xff:
            return xff.split(",")[0].strip()
    return (fallback or "").strip() or "unknown"


def _request_scheme(scope: dict) -> str:
    if get_settings().trust_proxy:
        for key, value in scope.get("headers", []):
            if key == b"x-forwarded-proto":
                return value.decode("latin-1").split(",")[0].strip().lower()
    return scope.get("scheme", "http")


def _host(scope: dict) -> str:
    for key, value in scope.get("headers", []):
        if key == b"host":
            return value.decode("latin-1").strip().lower()
    return ""


def _origin_allowed(scope: dict) -> bool:
    headers = Headers(scope=scope)
    origin = headers.get("origin")
    if origin is None:
        return True  # 非浏览器客户端（移动端/服务端）不带 Origin；凭据仍在 Authorization 头
    origin = origin.strip().rstrip("/")
    if not origin or origin == "null":
        return False
    configured = allowed_origins()
    if configured:
        return origin in configured
    # 浏览器声明的同源请求：反向代理（Vite/nginx）会改写 Host，不能只靠 Host 比对
    fetch_site = headers.get("sec-fetch-site")
    if fetch_site in ("same-origin", "none"):
        return True
    parts = urlsplit(origin)
    # 未配置白名单：只允许与当前 Host 完全一致的 origin（同源）
    if parts.scheme in ("http", "https") and parts.netloc.lower() == _host(scope):
        return True
    # 开发环境：Vite 代理改写 Host，localhost/127.0.0.1 视为本机同源（生产不放开）
    if get_settings().env != "prod" and parts.hostname in ("localhost", "127.0.0.1", "::1"):
        return True
    return False


class SecurityHeadersMiddleware:
    """统一安全响应头（纯 ASGI，避免 BaseHTTPMiddleware 对流式响应/断连的干扰）。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        path = scope.get("path", "")
        is_api = path.startswith("/api/")

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                defaults = {
                    "X-Content-Type-Options": "nosniff",
                    "X-Frame-Options": "DENY",
                    "Referrer-Policy": "same-origin",
                    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
                    "Cross-Origin-Opener-Policy": "same-origin",
                    "X-XSS-Protection": "0",
                }
                # Swagger/ReDoc 依赖内联脚本与 CDN，严格 CSP 会打不开；生产已关闭这两个路由
                if not path.startswith(("/docs", "/redoc", "/openapi")):
                    defaults["Content-Security-Policy"] = CSP_POLICY
                if _request_scheme(scope) == "https" or get_settings().env == "prod":
                    defaults["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
                for key, value in defaults.items():
                    if key not in headers:
                        headers[key] = value
                if is_api and "Cache-Control" not in headers:
                    # 接口响应可能含客户/金额等敏感字段：禁止浏览器与中间缓存落盘
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_wrapper)


class WriteRateLimitMiddleware:
    """写操作限流（SECURITY §4.2）：每成员每资源 60/min（可配置），超限 429 + Retry-After。

    为什么在中间件而不是逐路由依赖：写端点数量多且会继续增长，逐路由挂依赖必然遗漏；
    这里用 access token 的 sub 作主体键（不查库、不建立租户上下文），认证路由与预检请求除外。
    令牌无效/缺失时放行给后续认证层返回 401，避免把「未认证」误报成「限流」。
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method", "").upper() not in _UNSAFE_METHODS:
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if not path.startswith("/api/v1/") or path.startswith("/api/v1/auth/"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        auth = headers.get("authorization") or ""
        if not auth.startswith("Bearer "):
            return await self.app(scope, receive, send)
        from .ratelimit import allow as rate_allow, write_scope
        from .security import decode_access_token

        payload = decode_access_token(auth.removeprefix("Bearer ").strip())
        sub = (payload or {}).get("sub")
        limit = get_settings().write_rate_per_min
        if not sub or limit <= 0:
            return await self.app(scope, receive, send)
        try:
            ok, retry_after = await rate_allow(f"write:{sub}:{write_scope(path)}", rate_per_min=limit)
        except Exception:  # noqa: BLE001 — 缓存故障由认证层的会话校验统一 fail-closed，不在此处 500
            return await self.app(scope, receive, send)
        if ok:
            return await self.app(scope, receive, send)
        from .metrics import SECURITY_CONTROL_REJECTS

        SECURITY_CONTROL_REJECTS.inc("write_rate")
        response = JSONResponse(
            status_code=429,
            content={"detail": {"code": "COMMON.RATE_LIMITED",
                                "message": f"写操作过于频繁（{limit}/min），请稍后重试"}},
            headers={"Retry-After": str(retry_after)},
        )
        await response(scope, receive, send)


class OriginGuardMiddleware:
    """状态变更请求的 Origin 双检（SECURITY §4.1 CSRF 条款）。

    Bearer 方案下跨站请求无法自动携带 Authorization，但 Origin 校验仍是纵深防御：
    它能拦住「未来误加 Cookie 会话」「浏览器扩展/同站子域被接管」两类回归。
    缺失 Origin（移动端、服务端调用）放行——此时不存在浏览器自动附带凭据的路径。
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method", "").upper() not in _UNSAFE_METHODS:
            return await self.app(scope, receive, send)
        if _origin_allowed(scope):
            return await self.app(scope, receive, send)
        response = JSONResponse(
            status_code=403,
            content={"detail": {"code": "SECURITY.ORIGIN_REJECTED",
                                "message": "请求来源不在白名单内"}},
        )
        await response(scope, receive, send)
