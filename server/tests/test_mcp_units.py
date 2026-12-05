"""B-G01 MCP 客户端底座单测：两段式授权闸（未授权=0）/ 禁 stdio / 指纹钉扎。"""
from __future__ import annotations

import pytest

from infra.mcp_client import McpError, fingerprint  # noqa: F401

pytestmark = [pytest.mark.db, pytest.mark.asyncio]


async def _seed(session, server_id: int, *, transport="streamable_http", status="approved",
                grant=True, fp="aa" * 32, allowed_tools: list[str] | None = None):
    from infra.snowflake import new_id
    from sqlalchemy import text

    tools = allowed_tools if allowed_tools is not None else ["x"]
    await session.execute(text(
        "INSERT INTO ai_mcp_server (id, name, endpoint_url, transport, fingerprint_sha256, "
        "scope, allowed_tools, status, reviewer_id) "
        "VALUES (:i, :n, :u, :tr, :fp, '{tools}', :allowed, :st, 1) "
        "ON CONFLICT (id) DO UPDATE SET transport=:tr, status=:st, fingerprint_sha256=:fp, "
        "allowed_tools=:allowed"),
        {"i": server_id, "n": f"srv{server_id}", "u": "http://mcp.internal/sse", "tr": transport,
         "fp": fp, "st": status, "allowed": tools})
    if grant:
        await session.execute(text(
            "INSERT INTO ai_mcp_tenant_grant (id, tenant_id, server_id, granted_by) "
            "VALUES (:i, :t, :s, 1) ON CONFLICT (tenant_id, server_id) DO UPDATE SET revoked_at = NULL"),
            {"i": new_id(), "t": 970000, "s": server_id})
    await session.commit()


async def test_unauthorized_calls_are_zero(db_ready):
    """未授权调用 = 0（GATE 验收）：无预审行 / 无租户授权行 / server quarantined 三形态全拒。"""
    from infra.db import tenant_session
    from infra.mcp_client import call_tool

    sid = new_id = 810001
    async with tenant_session(970000) as s:
        # 形态1：server 未登记（无预审行）
        with pytest.raises(McpError):
            await call_tool(s, tenant_id=970000, server_id=820002, tool_name="x", arguments={})
        # 形态2：已预审但租户未授权
        from infra.snowflake import new_id as _nid

        await _seed(s, 820003, grant=False)
        with pytest.raises(McpError):
            await call_tool(s, tenant_id=970000, server_id=820003, tool_name="x", arguments={})
        # 形态3：已授权但 quarantined
        await _seed(s, 820004, status="quarantined")
        with pytest.raises(McpError):
            await call_tool(s, tenant_id=970000, server_id=820004, tool_name="x", arguments={})


async def test_tool_allowlist_fail_closed(db_ready):
    """工具级 allowlist：空 = 全拒；未登记工具 = 拒；且都在联网前拦截。"""
    from infra.db import tenant_session
    from infra.mcp_client import call_tool

    async with tenant_session(970000) as s:
        await _seed(s, 820006, allowed_tools=[])
        with pytest.raises(McpError, match="allowed_tools"):
            await call_tool(s, tenant_id=970000, server_id=820006, tool_name="company_info", arguments={})
        await _seed(s, 820007, allowed_tools=["company_info"])
        with pytest.raises(McpError, match="allowlist"):
            await call_tool(s, tenant_id=970000, server_id=820007, tool_name="bid_notice_list", arguments={})


async def test_stdio_transport_rejected(db_ready):
    """〔D33〕禁 stdio：transport=stdio 的 server 调用即拒。"""
    from infra.db import tenant_session
    from infra.mcp_client import call_tool

    async with tenant_session(970000) as s:
        await _seed(s, 820005, transport="stdio")
        with pytest.raises(McpError):
            await call_tool(s, tenant_id=970000, server_id=820005, tool_name="x", arguments={})


def test_fingerprint_is_stable_and_sensitive():
    """指纹：同 tools 面稳定；任一 name/description/inputSchema/outputSchema 变化 → 指纹变化（漂移可检）。"""
    base = [{"name": "a", "description": "d", "inputSchema": {"type": "object"}}]
    f1 = fingerprint(base)
    assert fingerprint([dict(b) for b in base]) == f1
    assert fingerprint([{"name": "a2", "description": "d", "inputSchema": {"type": "object"}}]) != f1
    assert fingerprint([{"name": "a", "description": "d2", "inputSchema": {"type": "object"}}]) != f1
    assert fingerprint([{"name": "a", "description": "d", "inputSchema": {"type": "string"}}]) != f1
    # 2026-11-28 核查修复：outputSchema 纳入指纹（工具输出结构漂移可检测，对齐 AI_TOOLS_MCP_DESIGN）
    assert fingerprint([{"name": "a", "description": "d", "inputSchema": {"type": "object"},
                         "outputSchema": {"type": "object"}}]) != f1
