"""CC14 MCP 深化单测：resource/prompt 工具、两段闸、per-agent 授权（无网络）。"""
from __future__ import annotations

import asyncio

import pytest

from ai.tools.registry import ToolCallContext, get_registry
from ai.tools.spec import ToolBadArgs, ToolPermDenied
from infra.mcp_client import McpError, _granted_server, read_resource


class _Result:
    def __init__(self, row):
        self._row = row

    def mappings(self):
        return self

    def first(self):
        return self._row


class _FakeSession:
    def __init__(self, rows):
        self._rows = list(rows)

    async def execute(self, *args, **kwargs):
        return _Result(self._rows.pop(0))


def test_mcp_tools_registered_and_handlers_bound():
    reg = get_registry()
    for tool_id in ("mcp.resource.read", "mcp.prompt.get"):
        spec = reg.get(tool_id)
        assert spec.effect.value == "READ" and spec.trust_class == "external"


def test_agent_grant_missing_is_denied():
    srv = {"id": 1, "name": "demo", "endpoint_url": "http://x", "transport": "streamable_http",
           "fingerprint_sha256": "x", "scope": ["tools"], "allowed_tools": ["t"],
           "status": "approved", "quarantine_reason": None}
    session = _FakeSession([srv, None])
    with pytest.raises(McpError) as ei:
        asyncio.run(_granted_server(session, 1, 1, agent_id="a3_project", need_scope="tools"))
    assert "per-agent" in str(ei.value)


def test_scope_missing_is_denied_before_network():
    srv = {"id": 1, "name": "demo", "endpoint_url": "http://x", "transport": "streamable_http",
           "fingerprint_sha256": "x", "scope": ["tools"], "allowed_tools": [],
           "status": "approved", "quarantine_reason": None}
    with pytest.raises(McpError) as ei:
        asyncio.run(read_resource(_FakeSession([srv]), tenant_id=1, server_id=1, uri="x://y"))
    assert "resources" in str(ei.value)


def test_resource_handler_maps_denial(monkeypatch):
    from api import tool_handlers_meta
    import modules.identity.service as svc

    async def flag_on(_t, _key):
        return True

    monkeypatch.setattr(svc, "is_flag_on", flag_on)

    async def boom(*a, **k):
        raise McpError("未授权")

    monkeypatch.setattr("infra.mcp_client.read_resource", boom)
    ctx = ToolCallContext(run_id=1, tenant_id=1, user_id=1, permissions={"*": ["*"]})
    with pytest.raises(ToolPermDenied) as ei:
        asyncio.run(tool_handlers_meta.mcp_resource_read(ctx, {"server_id": 1, "uri": "x://y"}))
    assert ei.value.reason_code == "MCP.DENIED"


def test_mcp_resources_flag_off_denies_before_network(monkeypatch):
    from api import tool_handlers_meta
    import modules.identity.service as svc

    async def flag_off(_t, _key):
        return False

    monkeypatch.setattr(svc, "is_flag_on", flag_off)
    ctx = ToolCallContext(run_id=1, tenant_id=1, user_id=1, permissions={"*": ["*"]})
    with pytest.raises(ToolPermDenied) as ei:
        asyncio.run(tool_handlers_meta.mcp_resource_read(ctx, {"server_id": 1, "uri": "x://y"}))
    assert ei.value.reason_code == "MCP.DISABLED"


def test_prompt_handler_rejects_bad_args(monkeypatch):
    from api import tool_handlers_meta
    import modules.identity.service as svc

    async def flag_on(_t, _key):
        return True

    monkeypatch.setattr(svc, "is_flag_on", flag_on)
    ctx = ToolCallContext(run_id=1, tenant_id=1, user_id=1)
    with pytest.raises(ToolBadArgs):
        asyncio.run(tool_handlers_meta.mcp_prompt_get(ctx, {"server_id": "x", "name": "p"}))
