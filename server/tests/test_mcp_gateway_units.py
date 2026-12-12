"""P2-4 对外 MCP 网关单测：凭证契约 / 治理常量 / 挂载开关接线 / 表口径（RLS 统计诚实性）。"""
from __future__ import annotations

import pytest

from api.mcp_gateway import (
    ALLOWED_SCOPES,
    DATA_CLASS_MAX,
    ClientContext,
    hash_token,
    new_client_credential,
)
from modules.mcp.models import McpCallLog, SysOauthClient

pytestmark = [pytest.mark.asyncio]


def test_new_client_credential_shape():
    """token 契约：nvm_ 前缀 + 高熵 hex；client_id nova_ 前缀；两次签发不重样。"""
    cid1, tok1 = new_client_credential()
    cid2, tok2 = new_client_credential()
    assert cid1.startswith("nova_") and cid2.startswith("nova_") and cid1 != cid2
    assert tok1.startswith("nvm_") and len(tok1) > 40 and tok1 != tok2


def test_hash_token_stable_and_sensitive():
    assert hash_token("nvm_abc") == hash_token("nvm_abc")
    assert hash_token("nvm_abc") != hash_token("nvm_abd")
    assert len(hash_token("x")) == 64  # sha256 hex


def test_governance_constants():
    """TOOLS §12 对齐断言：scope 闭集只读、密级上限 L2（不返回 L3/L4）。"""
    assert ALLOWED_SCOPES == ("kb.read",)
    assert DATA_CLASS_MAX == 2


def test_client_context_holds_scoped_tokens():
    ctx = ClientContext(tenant_id=1, client_id="nova_x", user_id=9,
                        scopes=["kb.read"], caller_tokens=["p:t:1", "p:u:9"])
    assert ctx.scopes == ["kb.read"] and ctx.tenant_id == 1 and ctx.caller_tokens == ["p:t:1", "p:u:9"]


def test_oauth_client_table_has_no_tenant_id():
    """RLS 统计口径诚实性：sys_oauth_client 无 tenant_id 列（平台台账不进 RLS——
    鉴权发生在租户上下文建立之前；若误加 tenant_id 列则生产启动断言会要求 FORCE RLS）。"""
    assert "tenant_id" not in SysOauthClient.__table__.columns


def test_call_log_table_has_tenant_id_and_rls_columns():
    """mcp_call_log 是租户留痕表：tenant_id 列存在（迁移侧 FORCE RLS）。"""
    cols = McpCallLog.__table__.columns
    assert "tenant_id" in cols and "args_digest" in cols and "refused" in cols


def test_tools_registered_and_readonly():
    """网关工具面契约：恰好三个只读工具（kb_search/kb_get/kb_stats），无写工具。"""
    from pathlib import Path

    src = Path("api/mcp_gateway.py").read_text(encoding="utf-8")
    for tool in ("kb_search", "kb_get", "kb_stats"):
        assert f"async def {tool}(" in src, f"缺只读工具 {tool}"
    assert src.count("@mcp.tool()") == 3


def test_gateway_mount_wired_by_flag():
    """挂载接线断言：main.py 按 mcp_server_enabled 开关挂载；config 有开关字段。"""
    from pathlib import Path

    main_src = Path("api/main.py").read_text(encoding="utf-8")
    assert "mcp_server_enabled" in main_src and "mount_mcp_gateway" in main_src
    cfg_src = Path("infra/config.py").read_text(encoding="utf-8")
    assert "mcp_server_enabled: bool = False" in cfg_src


def test_admin_routes_registered():
    """管理面接线：签发/吊销路由已挂入 /api/v1（client 管理仅租户管理员）。"""
    from pathlib import Path

    src = Path("api/router.py").read_text(encoding="utf-8")
    assert "mcp_server_admin" in src
    routes = Path("api/routes/mcp_server_admin.py").read_text(encoding="utf-8")
    for frag in ('"/clients"', "/clients/revoke", "AUTHZ.ROLE_REQUIRED"):
        assert frag in routes
