"""FastAPI 应用工厂（TECH §1.3 api/：REST /api/v1 + /ws）。"""

from __future__ import annotations

import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware

from .router import api_router
from .ws_gateway import ws_endpoint
from .deps import ws_auth
from .bigint_safe import BigintSafeMiddleware
from infra.log import get_logger, setup_logging
from infra.metrics import MetricsMiddleware
from infra.config import get_settings
from infra.http_security import (
    OriginGuardMiddleware,
    SecurityHeadersMiddleware,
    WriteRateLimitMiddleware,
    allowed_origins,
    assert_cors_config,
)
from infra.security import assert_production_secrets

log = get_logger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from infra.db import assert_rls_ready

    setup_logging(get_settings().log_level)
    log.info("api starting", env=get_settings().env, role=get_settings().role)
    # 生产弱密钥断言（AI_SECURITY §3/§7.1）：默认 JWT/字段加密/对象存储密钥不得进生产，失败即拒启
    assert_production_secrets()
    assert_cors_config()  # 禁止 "*" 通配（§4.1 精确白名单）
    # I7 启动断言（ITERATIONS §10）：应用角色不得 BYPASSRLS/超管，租户表必须全部 FORCE RLS——
    # 生产不满足即拒绝启动；开发只告警。断言失败不能降级成「查得到全部」。
    rls = await assert_rls_ready()
    log.info("rls status", **rls)
    # W3 Skill 注册表：把 Git 技能同步进 ai_skill（首次最高版本 active；后续新版本 candidate）。
    # 迁移窗口/离线环境失败只告警——运行期 resolve_skill 会标记 legacy 回退 filesystem。
    # 阶段 3.4：runner 三态开关需要开关读取器——`ai/` 不能 import `modules/*`（分层红线），
    # 只能在启动时注入（worker 侧在 worker/main.py 同样注入）。
    from infra.model_call import configure_flag_reader
    from modules.identity.service import is_flag_value

    # 注入「原始值」读取器而非 is_flag_on：三态开关（off/shadow/on）不能被
    # 「平台级 ∪ 租户级任一开即 on」压平，且平台默认开后租户需要能显式回退（实施计划 3.4）。
    configure_flag_reader(is_flag_value)
    try:
        from ai.skill_registry import sync_registry
        from infra.db import get_session_factory

        async with get_session_factory()() as _s:
            synced = await sync_registry(_s)
        log.info("skill registry synced", **synced)
    except Exception as exc:  # noqa: BLE001 — 不因治理表未迁移阻断 API 启动
        await log.awarning("skill registry sync skipped", error=str(exc))
    # 密钥登记（SECURITY §7.1）：把实际使用的 key 物化为有 owner/轮换期限的登记行；
    # 生产缺登记或 owner 为空即拒绝启动（「无 owner 的 key 不允许存在」）。
    try:
        from infra.db import get_session_factory
        from modules.security import service as sec_svc

        async with get_session_factory()() as _ks:
            added = await sec_svc.ensure_default_keys(_ks)
            await _ks.commit()
            key_problems = await sec_svc.assert_key_registry(_ks)
        log.info("key registry checked", added=added, problems=len(key_problems))
        if key_problems and get_settings().env == "prod":
            raise RuntimeError("密钥登记不完整：" + "；".join(key_problems))
    except RuntimeError:
        raise
    except Exception as exc:  # noqa: BLE001 — 迁移窗口内不阻断 API；生产入口脚本应先跑迁移
        if get_settings().env == "prod":
            raise
        await log.awarning("key registry check skipped", error=str(exc))

    # 嵌入模型后台预热（线程池——同步 torch 加载不阻塞 loop；A-06/首字 SLA）：
    # 首个 KB 检索/答案层调用不再付 ~4s 冷加载
    import asyncio as _asyncio

    from infra.embedding import warmup as _embed_warmup

    _asyncio.get_running_loop().run_in_executor(None, _embed_warmup)

    # P2-4：session_manager 生命周期（挂载到外部 ASGI 必须显式运行 session_manager）
    mcp_lcm = None
    if get_settings().mcp_server_enabled:
        from .mcp_gateway import gateway_lifespan

        mcp_lcm = gateway_lifespan()
        await mcp_lcm.__aenter__()
    try:
        yield
    finally:
        if mcp_lcm is not None:
            await mcp_lcm.__aexit__(None, None, None)
    from infra.db import dispose_engine
    from infra.cache import close_valkey
    from infra.otel import shutdown_otel

    shutdown_otel()  # flush 最后一批 span，避免 BatchSpanProcessor 退出时丢数据
    await dispose_engine()
    await close_valkey()
    log.info("api stopped")


def create_app() -> FastAPI:
    # 生产关闭 OpenAPI 文档：接口清单/参数结构是攻击面测绘的起点（ASVS 14.3.2）
    _prod = get_settings().env == "prod"
    app = FastAPI(title="NovaCRM API", version="0.1.0-i0", lifespan=lifespan,
                  docs_url=None if _prod else "/docs",
                  redoc_url=None if _prod else "/redoc",
                  openapi_url=None if _prod else "/openapi.json")

    @app.middleware("http")
    async def eval_sandbox_middleware(request, call_next):
        """`X-Eval-Sandbox: 1` → 本次请求写路径落 shadow_* 表（AI_EVAL §7.2）。

        未携带/值非法 = 正常业务语义；沙箱标记不改变鉴权与业务规则，只改落库目标。
        """
        from ai.evals.sandbox import parse_sandbox_header, sandbox_scope

        if parse_sandbox_header(request.headers.get("X-Eval-Sandbox")):
            with sandbox_scope(enabled=True):
                return await call_next(request)
        return await call_next(request)


    # 雪花 ID JS 端丢精度防护：>2^53 的整数输出为字符串（前端按字符串消费 id）。
    # 注意：必须包在 CORS 等之前、直接加到 app（middleware 栈顺序 = 后加先执行）
    app.add_middleware(BigintSafeMiddleware)
    # 观测（I7）：请求量 / 时延计数。nginx 不对外转发 /metrics，Prometheus 在容器网络内直接抓取
    app.add_middleware(MetricsMiddleware)
    # 安全基线（AI_SECURITY §4.1/§4.2）：Origin 双检、写操作限流在内，安全头在外（错误响应也要带安全头）
    app.add_middleware(OriginGuardMiddleware)
    app.add_middleware(WriteRateLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    # CORS 必须最外层；仅在配置了精确白名单时启用（空 = 同源部署，不发送 CORS 头）
    origins = allowed_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,  # Bearer 方案不使用 Cookie 凭据
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Tenant-Id", "X-Requested-With",
                           "X-MFA-Code", "X-Device-Id", "X-Eval-Sandbox"],
            expose_headers=["Retry-After"],
            max_age=600,
        )

    from fastapi import Response

    from infra import metrics as metrics_mod

    @app.get("/metrics", include_in_schema=False)
    async def metrics_endpoint(request: Request):
        """Prometheus 抓取端点：进程内指标 + 跨租户聚合快照（SECURITY DEFINER 汇总函数，只出聚合数）。

        内部服务认证（§7.3）：配置 `NOVA_METRICS_TOKEN` 后必须携带 Bearer / X-Metrics-Token；
        生产未配置令牌时直接 404（不暴露观测面），dev 保持匿名可抓取以便本地调试。
        """
        settings = get_settings()
        token = settings.metrics_token
        if token:
            supplied = (request.headers.get("x-metrics-token")
                        or request.headers.get("authorization", "").removeprefix("Bearer ").strip())
            if not secrets.compare_digest(supplied, token):
                return JSONResponse(status_code=401, content={"detail": {"code": "AUTH.UNAUTHENTICATED"}})
        elif settings.env == "prod":
            return JSONResponse(status_code=404, content={"detail": {"code": "COMMON.NOT_FOUND"}})
        return Response(content=await metrics_mod.render_all(), media_type="text/plain; version=0.0.4; charset=utf-8")

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request, exc: RequestValidationError):
        # 错误脱敏（BUILD_ARCHITECTURE §9）：剥离 input/url/ctx（ctx 含异常对象不可序列化），
        # 只留定位与信息；field_validator 的中文 msg 前缀「Value error, 」一并去掉
        errors = []
        for e in exc.errors()[:5]:
            msg = str(e.get("msg", "")).removeprefix("Value error, ").removeprefix("Assertion failed, ")
            errors.append({"loc": e.get("loc"), "msg": msg, "type": e.get("type")})
        # 与 HTTPException(detail={...}) 同构，前端统一走 detail 路径取 errors
        return JSONResponse(status_code=422, content={"detail": {"code": "COMMON.INVALID", "errors": errors}})

    from modules.crm.service import NotFound as CrmNotFound

    @app.exception_handler(CrmNotFound)
    async def crm_not_found_handler(request, exc: Exception):
        # 详情类 GET（线索/客户/商机）对不存在或他租户的 id 抛 NotFound，此前没有映射 → 500。
        # 越权与不存在必须同样表现为 404（GATE-1 G1-1 口径；I7 RLS 后跨租户 id 也走到这里）
        return JSONResponse(status_code=404, content={"detail": {"code": "COMMON.NOT_FOUND"}})

    from ai.skill_registry import SkillNotAvailable

    @app.exception_handler(SkillNotAvailable)
    async def skill_not_available_handler(request, exc: SkillNotAvailable):
        """Skill 生命周期/租户 overlay 的 fail-closed 出口（未 active/隔离/被关闭/待重确认）。"""
        status = 404 if exc.code == "SKILL.NOT_FOUND" else 403
        return JSONResponse(status_code=status,
                            content={"detail": {"code": exc.code, "errors": [str(exc)],
                                                **exc.detail}})

    @app.exception_handler(Exception)
    async def unhandled_handler(request, exc: Exception):
        log.error("unhandled", path=str(request.url), error=str(exc), exc_info=True)
        return JSONResponse(status_code=500, content={"code": "COMMON.INTERNAL", "message": "内部错误"})

    # WebSocket（TECH §7〔T13〕：/ws，Valkey pub/sub 扇出 + Stream 补发 24h）
    # 注意：WebSocket 必须模块级 import——main.py 启用 `from __future__ import annotations`，
    # 函数内 import 会让 get_type_hints 解析不到注解，参数被当 query 校验（403/1008）。
    @app.websocket("/ws")
    async def websocket_handler(ws: WebSocket):
        await ws_endpoint(ws, ws_auth)

    app.include_router(api_router)

    # P2-4：对外只读 MCP Server（TOOLS §12 最小只读子集）——开关默认关；
    # 开启前须评估 nginx 暴露面（/api/ 已反代 → /api/v1/mcp-server/mcp 随开随通）
    if get_settings().mcp_server_enabled:
        from .mcp_gateway import mount as mount_mcp_gateway

        mount_mcp_gateway(app)

    return app


app = create_app()
