"""MCP 客户端底座（B-G01，TOOLS §12 / 设计 v2.2 §6.11；一期仅客户端〔R61〕）。

两段式启用闸（缺任一 = 拒，**未授权调用 = 0** 的 GATE 验收）：
  ①平台预审：ai_mcp_server 行 status=approved（transport 仅 streamable_http〔D33〕禁 stdio）
  ②租户授权：ai_mcp_tenant_grant 有效行（revoked_at IS NULL）
指纹钉扎与漂移隔离（〔D24〕）：
  - 基线：预审时登记 fingerprint_sha256 = sha256(canonical(tools 面 name/description/inputSchema/outputSchema))
    （2026-11-28 核查修复：补 outputSchema——工具输出结构漂移此前不可检测，与设计
    AI_TOOLS_MCP_DESIGN §494「canonicalize(name,description,inputSchema,outputSchema)」对齐；
    变更指纹口径属预审事件，已登记 server 需平台复审重算基线）
  - 每次调用前重取 tools 面 → 指纹不一致 → server 自动 status=quarantined（复审期 effect
    强制 CONFIRM_WRITE）并拒本次调用
- 仅 Streamable HTTP（官方 SDK v2 streamable_http_client）；禁 stdio；禁 token passthrough
  （Authorization 只放平台侧 server 凭据，不透传用户 token）
"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .log import get_logger

log = get_logger("mcp")


class McpError(RuntimeError):
    pass


def fingerprint(tools: list[dict]) -> str:
    """工具面指纹 = sha256(canonical(name, description, inputSchema, outputSchema) 排序拼接）。"""
    norm = sorted(
        (t.get("name", ""), t.get("description", ""),
         json.dumps(t.get("inputSchema", {}), sort_keys=True, ensure_ascii=False),
         json.dumps(t.get("outputSchema", {}), sort_keys=True, ensure_ascii=False))
        for t in tools
    )
    return hashlib.sha256(json.dumps(norm, ensure_ascii=False).encode("utf-8")).hexdigest()


async def _quarantine_persist(server_id: int) -> None:
    """隔离态落库：独立连接/独立事务立即提交（KI1 修复，2026-11-27 核查 P2-02）。

    此前隔离 UPDATE 走调用方 session——调用异常回滚时隔离态一并丢失（同会话可见、
    跨会话回滚竞态）。ai_mcp_server 是平台预审清单（无 tenant_id，不进 RLS 体系，
    迁移 e3b7c1d9f5a2 登记），独立连接直写安全。"""
    from .db import get_engine

    engine = get_engine()
    try:
        async with engine.begin() as conn:
            await conn.execute(text(
                "UPDATE ai_mcp_server SET status = 'quarantined', quarantine_reason = "
                "'工具面指纹漂移（behavior 变更未经平台复审）' WHERE id = :sid"), {"sid": server_id})
    except Exception as exc:  # 隔离写失败不阻断「拒调用」主语义——留告警供运维补偿  # noqa: BLE001
        await log.aerror("mcp quarantine persist failed（隔离态未落库）", server=server_id, error=str(exc))


async def _record_fingerprint_event(tenant_id: int, server_id: int) -> None:
    """MCP 工具面漂移写安全事件（SEC-P1，§7/§8.2）。

    独立连接 + 独立事务：调用方随后会因 drift 抛错并回滚，安全事件不能随之消失。
    RLS 需要租户上下文，故在同一事务内 set_config。
    """
    from .db import get_engine
    from .snowflake import new_id

    engine = get_engine()
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            await conn.execute(text(
                "INSERT INTO security_event (id, tenant_id, severity, category, title, detail, source, status) "
                "VALUES (:id, :t, 'SEC-P1', 'mcp.fingerprint_drift', :title, "
                "CAST(:detail AS jsonb), 'mcp_client', 'open')"),
                {"id": new_id(), "t": tenant_id,
                 "title": f"MCP server {server_id} 工具面指纹漂移，已隔离",
                 "detail": json.dumps({"server_id": server_id}, ensure_ascii=False)})
    except Exception as exc:  # noqa: BLE001 — 台账写失败不改变「拒绝调用」主语义
        await log.aerror("mcp drift security_event write failed", server=server_id, error=str(exc))


async def _granted_server(session: AsyncSession, tenant_id: int, server_id: int,
                          *, agent_id: str | None = None,
                          need_scope: str | None = None) -> dict:
    """两段闸查询：预审 approved ∧ 租户授权有效；任一不满足 → McpError（未授权调用 = 0）。

    CC14：need_scope（tools/resources/prompts）与 per-agent 授权在这里一并 fail-closed。
    """
    row = (await session.execute(text(
        "SELECT s.id, s.name, s.endpoint_url, s.transport, s.fingerprint_sha256, s.scope, "
        "s.allowed_tools, s.status, s.quarantine_reason "
        "FROM ai_mcp_server s JOIN ai_mcp_tenant_grant g ON g.server_id = s.id "
        "WHERE s.id = :sid AND g.tenant_id = :t AND g.revoked_at IS NULL "
        "AND s.status = 'approved' LIMIT 1"),
        {"sid": server_id, "t": tenant_id})).mappings().first()
    if row is None:
        raise McpError(f"MCP server {server_id} 未授权或未过平台预审（两段式闸：预审 approved + 租户授权）")
    if need_scope and need_scope not in set(row.get("scope") or []):
        raise McpError(f"MCP server {server_id} 预审 scope 未包含 {need_scope}（当前 {row.get('scope')}）")
    if agent_id:
        grant = (await session.execute(text(
            "SELECT scopes FROM ai_mcp_agent_grant WHERE tenant_id = :t AND agent_id = :a "
            "AND server_id = :sid AND revoked_at IS NULL LIMIT 1"),
            {"t": tenant_id, "a": agent_id, "sid": server_id})).mappings().first()
        if grant is None:
            raise McpError(f"Agent {agent_id} 未获 server {server_id} 授权（per-agent grant 缺失）")
        if need_scope and need_scope not in set(grant.get("scopes") or []):
            raise McpError(f"Agent {agent_id} 的授权 scope 不含 {need_scope}")
    return dict(row)


async def call_tool(session: AsyncSession, *, tenant_id: int, server_id: int,
                    tool_name: str, arguments: dict, timeout_s: float = 30.0,
                    agent_id: str | None = None) -> dict:
    """受治理的 MCP 工具调用：两段闸 → 指纹复核（漂移即隔离并拒） → Streamable HTTP 调用。

    C-W02 适配 mcp 2.3.0：句柄为 2 元组（旧版 3 元组的第三位已并入）、timeout 参数移除——
    整体调用以 asyncio.wait_for 兜底（依赖漂移属〔E50〕模型/依赖侧变更面，G1 用例锁回归）。"""
    srv = await _granted_server(session, tenant_id, server_id, agent_id=agent_id,
                                need_scope="tools")
    if srv["transport"] != "streamable_http":
        raise McpError(f"仅 streamable_http 合法（〔D33〕禁 stdio；发现 {srv['transport']}）")
    # 逐工具 allowlist（fail-closed）：空 = 平台尚未逐工具预审，任何工具都不得调用
    allowed_tools = set(srv.get("allowed_tools") or [])
    if not allowed_tools:
        raise McpError(f"MCP server {server_id} 未登记 allowed_tools（平台须逐工具预审；空 = 全拒）")
    if tool_name not in allowed_tools:
        raise McpError(f"工具 {tool_name} 不在 server {server_id} 的预审 allowlist（{sorted(allowed_tools)}）")
    from mcp.client.streamable_http import streamable_http_client
    from mcp import ClientSession

    # 出站走 Smokescreen（compose egress 白名单内网段——容器网络层面强制，代码不旁路）

    async def _once() -> dict:
        import httpx as _httpx

        # trust_env=False（B-R03 同口径：GATE-0 出站显式配置——容器 HTTP_PROXY 是隐式旁路，
        # 拾取它会导致内网 MCP 源连接被代理拒绝；出站管控由 Smokescreen 网络层强制，代码不旁路）
        client = _httpx.AsyncClient(trust_env=False, timeout=timeout_s)
        streams = streamable_http_client(srv["endpoint_url"], http_client=client)
        # 2.x 返回 TransportStreams 双元组；兼容旧版三元组（第三方位忽略）。
        # 拒绝语义在 streams 上下文**外**抛（P2-02 实测：anyio TaskGroup 会把上下文内异常包成
        # ExceptionGroup，McpError 语义被「unhandled errors in a TaskGroup」吞掉——演练断言失真）
        drift: str | None = None
        fingerprint_drift = False
        result = None
        async with streams as handles:
            read, write = handles[0], handles[1]
            async with ClientSession(read, write) as cs:
                await cs.initialize()
                tools = (await cs.list_tools()).tools
                current_fp = fingerprint([{"name": t.name, "description": t.description or "",
                                           "inputSchema": getattr(t, "inputSchema", {}) or {},
                                           "outputSchema": getattr(t, "outputSchema", {}) or {}} for t in tools])
                if current_fp != srv["fingerprint_sha256"]:
                    # KI1 修复（P2-02）：隔离写独立连接/独立事务立即提交——调用方回滚不再丢失隔离态
                    await _quarantine_persist(server_id)
                    fingerprint_drift = True
                    await log.awarning("mcp fingerprint drift → quarantined", server=server_id)
                    drift = "MCP 工具面指纹漂移——server 已自动 quarantined（〔D24〕漂移隔离；复审后解封）"
                elif tool_name not in {t.name for t in tools}:
                    drift = f"工具 {tool_name} 不在该 server 的 tools 面（预审范围外调用拒）"
                elif drift is None:
                    result = await cs.call_tool(tool_name, arguments)
        if drift:
            if fingerprint_drift:
                await _record_fingerprint_event(tenant_id, server_id)
            raise McpError(drift)
        return {"content": [getattr(c, "text", None) or getattr(c, "data", None) for c in result.content],
                "is_error": bool(getattr(result, "is_error", False))}

    import asyncio

    return await asyncio.wait_for(_once(), timeout=timeout_s)


# ── CC14 resources / prompts（只读；与 call_tool 同一两段闸 + per-agent 授权）────

async def read_resource(session: AsyncSession, *, tenant_id: int, server_id: int, uri: str,
                        timeout_s: float = 30.0, agent_id: str | None = None) -> dict:
    """读取 MCP resource：scope 必须含 resources；结果按外部内容处理（调用方抬 taint）。"""
    srv = await _granted_server(session, tenant_id, server_id, agent_id=agent_id,
                                need_scope="resources")
    if srv["transport"] != "streamable_http":
        raise McpError(f"仅 streamable_http 合法（〔D33〕；发现 {srv['transport']}）")
    import asyncio

    import httpx as _httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async def _once() -> dict:
        client = _httpx.AsyncClient(trust_env=False, timeout=timeout_s)
        streams = streamable_http_client(srv["endpoint_url"], http_client=client)
        async with streams as handles:
            async with ClientSession(handles[0], handles[1]) as cs:
                await cs.initialize()
                res = await cs.read_resource(uri)
        contents = []
        for c in res.contents:
            contents.append({"uri": str(getattr(c, "uri", uri)),
                             "mime_type": getattr(c, "mimeType", None),
                             "text": getattr(c, "text", None) or getattr(c, "blob", None)})
        return {"contents": contents, "taint": 1}

    return await asyncio.wait_for(_once(), timeout=timeout_s)


async def get_prompt(session: AsyncSession, *, tenant_id: int, server_id: int, name: str,
                     arguments: dict | None = None, timeout_s: float = 30.0,
                     agent_id: str | None = None) -> dict:
    """获取 MCP prompt 模板：scope 必须含 prompts；参数只做透传（不执行）。"""
    srv = await _granted_server(session, tenant_id, server_id, agent_id=agent_id,
                                need_scope="prompts")
    if srv["transport"] != "streamable_http":
        raise McpError(f"仅 streamable_http 合法（〔D33〕；发现 {srv['transport']}）")
    import asyncio

    import httpx as _httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async def _once() -> dict:
        client = _httpx.AsyncClient(trust_env=False, timeout=timeout_s)
        streams = streamable_http_client(srv["endpoint_url"], http_client=client)
        async with streams as handles:
            async with ClientSession(handles[0], handles[1]) as cs:
                await cs.initialize()
                res = await cs.get_prompt(name, arguments or {})
        return {"description": res.description, "messages": [{
            "role": getattr(m, "role", None),
            "content": getattr(getattr(m, "content", None), "text", None) or str(m.content),
        } for m in res.messages], "taint": 1}

    return await asyncio.wait_for(_once(), timeout=timeout_s)


# ── HM13 多 MCP 连接器：前缀消歧（AI_HARNESS_MIGRATION_DESIGN §5.3）────────────
# MCP 2026-07-28 规范要点（AI_TOOLS_MCP_DESIGN §2 已登记）：聚合多 Server 需前缀消歧
# （serverInfo.name 不保证唯一）。暴露面形态：`mcp_{alias}_{tool}`；alias 为平台登记的
# 短名（小写字母数字 ≤24，不含下划线），与 DB server_id 经 ai_mcp_server.alias 映射。
# v1 落地 = 命名契约 + 解析助手（多 server 挂载时 handler 侧按本契约展开工具面）。

MCP_TOOL_PREFIX = "mcp_"
MCP_ALIAS_MAX = 24

import re as _re

_ALIAS_RE = _re.compile(r"^[a-z][a-z0-9]{0,%d}$" % (MCP_ALIAS_MAX - 1))


def is_valid_alias(alias: str) -> bool:
    return bool(_ALIAS_RE.match(alias or ""))


def prefixed_tool_name(server_alias: str, tool_name: str) -> str:
    """`alias + tool` → `mcp_{alias}_{tool}`（tool 内部下划线保留；非法 alias 拒绝）。"""
    if not is_valid_alias(server_alias):
        raise McpError(
            f"非法 server alias: {server_alias!r}（小写字母数字 ≤{MCP_ALIAS_MAX}，不含下划线——"
            "保证 mcp_<alias>_<tool> 首个 `_` 即分隔点，无歧义）")
    tool = str(tool_name or "").strip()
    if not _re.match(r"^[A-Za-z0-9_.-]{1,128}$", tool):
        raise McpError(f"非法 MCP 工具名: {tool_name!r}")
    return f"{MCP_TOOL_PREFIX}{server_alias}_{tool}"


def split_prefixed_tool_name(name: str) -> tuple[str, str] | None:
    """`mcp_{alias}_{tool}` → (alias, tool)；非前缀形态返回 None（不猜）。"""
    if not name.startswith(MCP_TOOL_PREFIX):
        return None
    rest = name[len(MCP_TOOL_PREFIX):]
    if "_" not in rest:
        return None
    alias, tool = rest.split("_", 1)
    if not is_valid_alias(alias) or not tool:
        return None
    return alias, tool


__all__ = [  # noqa: F822 —— 追加导出（既有 __all__ 若存在则由下方守护）
    "MCP_TOOL_PREFIX", "MCP_ALIAS_MAX", "is_valid_alias",
    "prefixed_tool_name", "split_prefixed_tool_name",
    "call_tool", "read_resource", "get_prompt", "McpError", "fingerprint",
]
