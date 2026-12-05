"""FastAPI 应用工厂（TECH §1.3 api/：REST /api/v1 + /ws）。"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .router import api_router
from .ws_gateway import ws_endpoint
from .deps import ws_auth
from .bigint_safe import BigintSafeMiddleware
from infra.log import get_logger, setup_logging
from infra.metrics import MetricsMiddleware
from infra.config import get_settings

log = get_logger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from infra.db import assert_rls_ready

    setup_logging(get_settings().log_level)
    log.info("api starting", env=get_settings().env, role=get_settings().role)
    # I7 启动断言（ITERATIONS §10）：应用角色不得 BYPASSRLS/超管，租户表必须全部 FORCE RLS——
    # 生产不满足即拒绝启动；开发只告警。断言失败不能降级成「查得到全部」。
    rls = await assert_rls_ready()
    log.info("rls status", **rls)
    # W3 Skill 注册表：把 Git 技能同步进 ai_skill（首次最高版本 active；后续新版本 candidate）。
    # 迁移窗口/离线环境失败只告警——运行期 resolve_skill 会标记 legacy 回退 filesystem。
    try:
        from ai.skill_registry import sync_registry
        from infra.db import get_session_factory

        async with get_session_factory()() as _s:
            synced = await sync_registry(_s)
        log.info("skill registry synced", **synced)
    except Exception as exc:  # noqa: BLE001 — 不因治理表未迁移阻断 API 启动
        await log.awarning("skill registry sync skipped", error=str(exc))
    # 嵌入模型后台预热（线程池——同步 torch 加载不阻塞 loop；A-06/首字 SLA）：
    # 首个 KB 检索/答案层调用不再付 ~4s 冷加载
    import asyncio as _asyncio

    from infra.embedding import warmup as _embed_warmup

    _asyncio.get_running_loop().run_in_executor(None, _embed_warmup)
    yield
    from infra.db import dispose_engine
    from infra.cache import close_valkey
    from infra.otel import shutdown_otel

    shutdown_otel()  # flush 最后一批 span，避免 BatchSpanProcessor 退出时丢数据
    await dispose_engine()
    await close_valkey()
    log.info("api stopped")


def create_app() -> FastAPI:
    app = FastAPI(title="NovaCRM API", version="0.1.0-i0", lifespan=lifespan)
    # 雪花 ID JS 端丢精度防护：>2^53 的整数输出为字符串（前端按字符串消费 id）。
    # 注意：必须包在 CORS 等之前、直接加到 app（middleware 栈顺序 = 后加先执行）
    app.add_middleware(BigintSafeMiddleware)
    # 观测（I7）：请求量 / 时延计数。nginx 不对外转发 /metrics，Prometheus 在容器网络内直接抓取
    app.add_middleware(MetricsMiddleware)

    from fastapi import Response

    from infra import metrics as metrics_mod

    @app.get("/metrics", include_in_schema=False)
    async def metrics_endpoint():
        """Prometheus 抓取端点：进程内指标 + 跨租户聚合快照（SECURITY DEFINER 汇总函数，只出聚合数）。"""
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

    return app


app = create_app()
