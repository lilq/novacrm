"""对外只读 MCP Server（P2-4：TOOLS §12 治理规格的最小只读子集提前落地）。

范围与治理对齐（TOOLS §12 / GATE-3）：
- 只读三工具 kb_search / kb_get / kb_stats——写操作与 crm.* scope 留 W3 全量（OAuth 2.1 AS）
- scope 闭集 {"kb.read"}（§5.4 禁通配）；密级上限 DATA_CLASS_MAX=2（§12 不返回 L3/L4）
- 禁任意 SQL：工具面固定三条路径，权限过滤复刻 kb.search 的召回 SQL 语义（obj_principals
  ∩ caller_tokens + state=active + data_class≤上限）——不新增任何旁路查询
- 限速 (tenant, client, 分钟)（§12）；逐调用留痕 mcp_call_log（args 只落摘要/截断）
- 禁 token passthrough：token 只在本网关校验层消费，不进入 KB/LLM 调用链
- 部署 = 挂载于 api 容器 /api/v1/mcp-server/mcp（Streamable HTTP，官方 SDK 2.3）；
  开关 NOVA_MCP_SERVER_ENABLED 默认关——开启前须评估 nginx 暴露面与 OPS §1.2 登记
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import secrets
import time
from contextlib import asynccontextmanager

from mcp.server.mcpserver import MCPServer
from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from infra.cache import get_valkey
from infra.log import get_logger

log = get_logger("mcp_gateway")

ALLOWED_SCOPES = ("kb.read",)   # scope 闭集（TOOLS §5.4 禁通配；写侧随 W3 扩）
DATA_CLASS_MAX = 2              # 不返回 L3/L4（TOOLS §12）
RATE_LIMIT_DEFAULT = 30         # 次/分钟/(tenant, client)
_MAX_CLIENTS_PER_TENANT = 5
_TOKEN_PREFIX = "nvm_"


class ClientContext:
    """middleware → 工具的请求级上下文（contextvar 传递；含租户与已收敛的主体令牌）。"""

    tenant_id: int
    client_id: str
    user_id: int
    scopes: list[str]
    caller_tokens: list[str]

    def __init__(self, tenant_id: int, client_id: str, user_id: int,
                 scopes: list[str], caller_tokens: list[str]) -> None:
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.user_id = user_id
        self.scopes = scopes
        self.caller_tokens = caller_tokens


_client_ctx: contextvars.ContextVar[ClientContext | None] = \
    contextvars.ContextVar("mcp_client_ctx", default=None)


def hash_token(token: str) -> str:
    """token → sha256（高熵随机 token 用快速哈希——无爆破面，泄漏防护口径）。"""
    return hashlib.sha256(token.encode()).hexdigest()


def new_client_credential() -> tuple[str, str]:
    """签发 (client_id, token 明文)；明文只在签发响应出现一次，库中仅存 hash。"""
    return f"nova_{secrets.token_hex(4)}", _TOKEN_PREFIX + secrets.token_hex(24)


def _denied(code: str, status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status,
                        content={"detail": {"code": code, "errors": [message]}})


async def resolve_client(session, token: str) -> dict | None:
    """token → client 台账行（sha256 查找；active 且未吊销才返回）。

    轮换宽限（AI_INSIGHT_GOVERNANCE_DESIGN §4.7）：新 token 生效后，旧 token 在
    previous_expires_at 之前仍可解析；过期即失效，不保留长期旧凭证。
    """
    row = (await session.execute(text(
        "SELECT id, client_id, subject_user_id, scopes, status, rate_limit_per_min, revoked_at "
        "FROM sys_oauth_client WHERE client_secret_hash = :h "
        "   OR (previous_secret_hash = :h AND previous_expires_at > now())"),
        {"h": hash_token(token)})).mappings().first()
    if row is None or row["status"] != "active" or row["revoked_at"] is not None:
        return None
    return dict(row)


async def build_context(session, row: dict, tenant_id: int) -> ClientContext | None:
    """client + X-Tenant-Id → 请求上下文：scope 闭集校验 + 主体 membership 实时校验（fail-closed：
    主体被禁用/离职 → 立即拒，token 不自带任何长期授权）。"""
    from modules.identity.service import kb_tokens, resolve_membership

    scopes = list(row["scopes"] or [])
    if not scopes or any(s not in ALLOWED_SCOPES for s in scopes):
        return None
    principal = await resolve_membership(session, int(row["subject_user_id"]), tenant_id)
    if principal is None or principal.tenant_id != tenant_id:
        return None
    return ClientContext(tenant_id=tenant_id, client_id=row["client_id"],
                         user_id=int(row["subject_user_id"]), scopes=scopes,
                         caller_tokens=kb_tokens(principal))


class GatewayAuthMiddleware(BaseHTTPMiddleware):
    """token → 上下文 + 限速（middleware 层只做鉴权与限速；留痕随工具调用落 mcp_call_log）。"""

    async def dispatch(self, request: Request, call_next):
        auth = request.headers.get("authorization", "")
        token = auth.removeprefix("Bearer ").strip()
        if not token.startswith(_TOKEN_PREFIX):
            return _denied("MCP.UNAUTHENTICATED", 401, "缺少有效的 MCP client token（nvm_ 前缀）")
        tenant_header = request.headers.get("x-tenant-id", "")
        if not tenant_header.isdigit():
            return _denied("TENANT.REQUIRED", 400, "X-Tenant-Id 必填")
        # 整个鉴权在租户会话内完成：sys_oauth_client 无 RLS 任意会话可读；主体 membership
        # 是 RLS 表——平台级会话读不到任何行（恒 403），必须先按 X-Tenant-Id 绑定租户
        from infra.db import tenant_session

        async with tenant_session(int(tenant_header)) as session:
            row = await resolve_client(session, token)
            if row is None:
                return _denied("MCP.UNAUTHENTICATED", 401, "token 无效或已吊销")
            ctx = await build_context(session, row, int(tenant_header))
            if ctx is None:
                return _denied("MCP.SCOPE_OR_SUBJECT_INVALID", 403,
                               "scope 越界或主体在本租户无有效 membership")
        rate = int(row["rate_limit_per_min"] or RATE_LIMIT_DEFAULT)
        minute = int(time.time() // 60)
        key = f"mcp:rl:{ctx.tenant_id}:{ctx.client_id}:{minute}"
        try:
            n = int(await get_valkey().incrby(key, 1))
            await get_valkey().expire(key, 65)
        except Exception as exc:  # noqa: BLE001 — 限流器故障 fail-open（成本面非安全闸）
            await log.awarning("mcp gateway rate limiter degraded", error=str(exc))
            n = 0
        if n > rate:
            return _denied("MCP.RATE_LIMITED", 429, f"超过每分钟 {rate} 次调用上限")
        token_cvar = _client_ctx.set(ctx)
        try:
            return await call_next(request)
        finally:
            _client_ctx.reset(token_cvar)


def _require_read_ctx() -> ClientContext:
    """工具入口上下文断言（未过 middleware / scope 越界 → 拒）。"""
    ctx = _client_ctx.get()
    if ctx is None or "kb.read" not in ctx.scopes:
        raise PermissionError("kb.read scope required")
    return ctx


async def _log_call(ctx: ClientContext, tool: str, args: dict, *, refused: bool,
                    hits: int, latency_ms: int, error: str | None = None) -> None:
    """逐调用留痕（mcp_call_log；独立短事务——留痕失败不影响工具结果）。"""
    from infra.db import tenant_session
    from infra.snowflake import new_id

    digest = hashlib.sha256(json.dumps(args, ensure_ascii=False, sort_keys=True,
                                       default=str).encode()).hexdigest()[:32]
    try:
        async with tenant_session(ctx.tenant_id) as session:
            await session.execute(text(
                "INSERT INTO mcp_call_log (id, tenant_id, client_id, tool, args_digest, args_query, "
                "refused, result_hits, data_class_max, latency_ms, error, gmt_create_time) "
                "VALUES (:id, :t, :c, :tl, :ad, :aq, :rf, :rh, :dc, :lm, :er, now())"),
                {"id": new_id(), "t": ctx.tenant_id, "c": ctx.client_id, "tl": tool[:64],
                 "ad": digest, "aq": (str(args.get("query") or args.get("doc_id") or ""))[:255],
                 "rf": refused, "rh": min(int(hits), 32767), "dc": DATA_CLASS_MAX,
                 "lm": min(int(latency_ms), 2147483647), "er": (error or "")[:500] or None})
            await session.commit()
    except Exception as exc:  # noqa: BLE001 — 留痕失败仅告警（工具结果不受影响）
        await log.awarning("mcp call log failed", tenant=ctx.tenant_id, tool=tool, error=str(exc))


mcp = MCPServer("nova-kb-readonly")


@mcp.tool()
async def kb_search(query: str, space_key: str | None = None, k: int = 5) -> dict:
    """按关键词+语义混合检索租户知识库（只读；命中带 data_class 注解，引用请回溯原文档）。"""
    ctx = _require_read_ctx()
    from modules.kb.service import search as kb_search_svc

    k = min(max(int(k), 1), 8)
    t0 = time.monotonic()
    async with tenant_session_of(ctx) as session:
        out = await kb_search_svc(session, ctx.tenant_id, ctx.user_id, query,
                                  space_key=space_key, k=k,
                                  caller_tokens=ctx.caller_tokens,
                                  data_class_max=DATA_CLASS_MAX)
    hits = [{"doc_id": str(h["doc_id"]), "title": h["title"], "space_key": h["space_key"],
             "quote": h["quote"], "score": round(float(h["fused"]), 4),
             "data_class": h["data_class"], "source_trust": h["source_trust"]}
            for h in out.get("hits", [])]
    refused = bool(out.get("refused"))
    await _log_call(ctx, "kb_search", {"query": query, "space_key": space_key, "k": k},
                    refused=refused, hits=len(hits), latency_ms=int((time.monotonic() - t0) * 1000))
    return {"refused": refused, "refuse_reason": out.get("refuse_reason"),
            "hits": hits, "note": "只读检索结果——片段为原文摘录，引用请注明来源文档"}


@mcp.tool()
async def kb_get(doc_id: int) -> dict:
    """按文档 ID 获取知识文档元数据与开头片段（只读；权限与密级过滤同 kb_search 语义）。"""
    ctx = _require_read_ctx()
    t0 = time.monotonic()
    async with tenant_session_of(ctx) as session:
        # 权限语义复刻 kb.search guards（L768-774）：文档可见 = 存在主体可见的 chunk
        doc = (await session.execute(text(
            "SELECT d.id, d.title, d.space_key, d.doc_type, d.doc_version, d.state, "
            "       d.source_trust, d.data_class, d.chunk_count, d.valid_from, d.valid_to, "
            "       d.gmt_modify_time "
            "FROM kb_document d WHERE d.id = :id AND d.tenant_id = :t AND d.deleted_at IS NULL "
            "AND d.state = 'active' AND d.data_class <= :dc "
            "AND EXISTS (SELECT 1 FROM kb_chunk c WHERE c.doc_id = d.id "
            "            AND c.doc_version = d.doc_version AND c.deleted_at IS NULL "
            "            AND c.obj_principals && CAST(:tokens AS text[]) "
            "            AND c.data_class <= :dc)"),
            {"id": int(doc_id), "t": ctx.tenant_id, "dc": DATA_CLASS_MAX,
             "tokens": list(ctx.caller_tokens)})).mappings().first()
        if doc is None:
            await _log_call(ctx, "kb_get", {"doc_id": doc_id}, refused=True, hits=0,
                            latency_ms=int((time.monotonic() - t0) * 1000))
            return {"refused": True, "refuse_reason": "文档不存在或对当前主体不可见"}
        chunks = (await session.execute(text(
            "SELECT seq, text FROM kb_chunk WHERE doc_id = :id AND doc_version = :v "
            "AND tenant_id = :t AND deleted_at IS NULL AND obj_principals && CAST(:tokens AS text[]) "
            "AND data_class <= :dc ORDER BY seq LIMIT 3"),
            {"id": int(doc_id), "v": doc["doc_version"], "t": ctx.tenant_id, "dc": DATA_CLASS_MAX,
             "tokens": list(ctx.caller_tokens)})).mappings().all()
    await _log_call(ctx, "kb_get", {"doc_id": doc_id}, refused=False,
                    hits=len(chunks), latency_ms=int((time.monotonic() - t0) * 1000))
    return {"refused": False, "doc": {k: str(v) for k, v in dict(doc).items()},
            "chunks": [{"seq": c["seq"], "text": (c["text"] or "")[:800]} for c in chunks]}


@mcp.tool()
async def kb_stats() -> dict:
    """知识库统计（只读；按当前主体可见范围聚合——空间 × 文档数）。"""
    ctx = _require_read_ctx()
    t0 = time.monotonic()
    async with tenant_session_of(ctx) as session:
        rows = (await session.execute(text(
            "SELECT d.space_key, count(*) AS docs FROM kb_document d "
            "WHERE d.tenant_id = :t AND d.deleted_at IS NULL AND d.state = 'active' "
            "AND d.data_class <= :dc "
            "AND EXISTS (SELECT 1 FROM kb_chunk c WHERE c.doc_id = d.id "
            "            AND c.doc_version = d.doc_version AND c.deleted_at IS NULL "
            "            AND c.obj_principals && CAST(:tokens AS text[]) "
            "            AND c.data_class <= :dc) "
            "GROUP BY d.space_key ORDER BY docs DESC"),
            {"t": ctx.tenant_id, "dc": DATA_CLASS_MAX,
             "tokens": list(ctx.caller_tokens)})).all()
    await _log_call(ctx, "kb_stats", {}, refused=False, hits=len(rows),
                    latency_ms=int((time.monotonic() - t0) * 1000))
    return {"refused": False, "total": sum(int(r[1]) for r in rows),
            "spaces": [{"space_key": r[0], "docs": int(r[1])} for r in rows]}


def tenant_session_of(ctx: ClientContext):
    """工具内租户会话（RLS 绑定；延迟 import 避免 gateway→infra.db 的启动环）。"""
    from infra.db import tenant_session

    return tenant_session(ctx.tenant_id)


def mount(app) -> None:  # noqa: ANN001 — FastAPI 实例
    """把只读 MCP Server 挂到 FastAPI（NOVA_MCP_SERVER_ENABLED=true 时由 main 调用）。

    注意：挂载到外部 ASGI 必须同时运行 gateway_lifespan（session_manager 的 TaskGroup
    需要显式启动——否则请求报 Task group is not initialized）。
    """
    sub = mcp.streamable_http_app()  # Starlette app（path=/mcp）
    sub.add_middleware(GatewayAuthMiddleware)
    app.mount("/api/v1/mcp-server", sub, name="mcp-gateway")
    log.info("mcp gateway mounted", path="/api/v1/mcp-server/mcp",
             tools=["kb_search", "kb_get", "kb_stats"], data_class_max=DATA_CLASS_MAX)


@asynccontextmanager
async def gateway_lifespan():
    """session_manager 生命周期（api/main lifespan 在开关开启时嵌套运行）。"""
    async with mcp.session_manager.run():
        yield


__all__ = ["ALLOWED_SCOPES", "DATA_CLASS_MAX", "RATE_LIMIT_DEFAULT", "ClientContext",
           "hash_token", "new_client_credential", "resolve_client", "build_context",
           "GatewayAuthMiddleware", "mcp", "mount", "gateway_lifespan",
           "_MAX_CLIENTS_PER_TENANT"]
