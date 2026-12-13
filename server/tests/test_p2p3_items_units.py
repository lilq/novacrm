"""P2/P3 项单测：HM11 三通道投递 / HM12 PTC 受限 DSL / HM13 MCP 前缀消歧。"""
from __future__ import annotations

import asyncio

import pytest

import infra.session_channels as sc
from ai.workflow import run_workflow, validate_script

pytestmark = [pytest.mark.asyncio]


# ── HM11 三通道 ──────────────────────────────────────────────────────────────

class _ListStub:
    """list 操作替身（rpush/lpop/expire）。"""

    def __init__(self) -> None:
        self.lists: dict[str, list] = {}

    async def rpush(self, key, val):
        self.lists.setdefault(key, []).append(val)
        return len(self.lists[key])

    async def lpop(self, key):
        lst = self.lists.get(key) or []
        return lst.pop(0) if lst else None

    async def expire(self, key, ttl):
        pass


@pytest.fixture()
def chan_stub(monkeypatch):
    stub = _ListStub()
    monkeypatch.setattr(sc, "get_valkey", lambda: stub)
    return stub


async def test_channels_push_drain_fifo(chan_stub):
    assert await sc.push(1, "s1", "steer", "预算上限 50 万") is True
    assert await sc.push(1, "s1", "steer", "客户来自展会")
    assert await sc.push(1, "s1", "inject", "新线索到达")
    assert await sc.push(1, "s1", "steer", "") is False  # 空文本不投递
    steer = await sc.drain(1, "s1", "steer")
    assert steer == ["预算上限 50 万", "客户来自展会"]  # FIFO
    assert await sc.drain(1, "s1", "steer") == []  # drain 取走即空
    assert await sc.drain(1, "s1", "inject") == ["新线索到达"]


async def test_channels_overflow_drops_oldest(chan_stub):
    for i in range(sc.MAX_PENDING + 3):
        await sc.push(1, "s2", "steer", f"m{i}")
    got = await sc.drain(1, "s2", "steer")
    assert len(got) == sc.MAX_PENDING
    assert got[0] == f"m{3}"  # 最旧 3 条被挤出


async def test_channels_degrade_on_cache_failure(monkeypatch):
    def _boom():
        raise RuntimeError("cache down")

    monkeypatch.setattr(sc, "get_valkey", _boom)
    assert await sc.push(1, "s", "steer", "x") is False
    assert await sc.drain(1, "s", "steer") == []  # 降级为空通道，业务不受阻


# ── HM12 PTC 受限 DSL ────────────────────────────────────────────────────────

def test_validate_script_rejects_unknown_op_and_depth():
    assert validate_script({"steps": [{"op": "exec", "code": "import os"}]})  # 白名单外动词
    deep = {"steps": []}
    cur = deep
    for _ in range(5):
        cur["steps"] = [{"op": "foreach", "items": "$xs", "as": "x", "steps": []}]
        cur = cur["steps"][0]
    assert any("深度" in p for p in validate_script(deep))
    assert validate_script({"steps": [{"op": "return", "value": 1}]}) == []


async def test_executor_set_call_foreach_if_return():
    calls: list[tuple[str, dict]] = []

    async def exec_tool(tool, args):
        calls.append((tool, args))
        return {"ok": True, "result": {"items": [{"id": 1, "amount": 100},
                                                 {"id": 2, "amount": 500}]}}

    script = {"steps": [
        {"op": "set", "name": "k", "value": 200},
        {"op": "call", "tool": "crm.lead.read", "args": {"lead_id": "1"}, "as": "r1"},
        {"op": "foreach", "items": "$r1.result.items", "as": "item",
         "steps": [{"op": "if", "cond": {"left": "$item.amount", "op": ">", "right": "$k"},
                    "then": [{"op": "set", "name": "big", "value": "$item.id"}]}]},
        {"op": "return", "value": {"big": "$big", "n": "$r1.result.items"}},
    ]}
    out = await run_workflow(script, execute_tool=exec_tool, max_steps=20)
    assert out["ok"] is True and out["value"]["big"] == 2
    assert out["value"]["n"] == [{"id": 1, "amount": 100}, {"id": 2, "amount": 500}]
    assert calls == [("crm.lead.read", {"lead_id": "1"})]


async def test_executor_budget_and_unknown_op_fail_closed():
    async def exec_tool(tool, args):
        return {"ok": True, "result": {"items": [1, 2, 3]}}

    loop_script = {"steps": [
        {"op": "foreach", "items": "$r.result.items", "as": "x",
         "steps": [{"op": "foreach", "items": "$r.result.items", "as": "y",
                    "steps": [{"op": "foreach", "items": "$r.result.items", "as": "z",
                               "steps": [{"op": "set", "name": "w", "value": 1}]}]}]},
        {"op": "set", "name": "r", "value": {"result": {"items": [1, 2, 3]}}},
    ]}  # 顺序故意错位（r 未定义即用）——foreach items 解析失败即 fail-closed
    out = await run_workflow(loop_script, execute_tool=exec_tool, max_steps=50)
    assert out["ok"] is False and "不是数组" in (out.get("reason") or "")

    bad = {"steps": [{"op": "exec", "code": "1+1"}]}
    out2 = await run_workflow(bad, execute_tool=exec_tool)
    assert out2["ok"] is False and "非法 op" in (out2.get("reason") or "")


async def test_executor_step_budget_exceeded():
    async def exec_tool(tool, args):
        return {"ok": True, "result": {}}

    script = {"steps": [{"op": "set", "name": f"v{i}", "value": i} for i in range(10)]}
    out = await run_workflow(script, execute_tool=exec_tool, max_steps=5)
    assert out["ok"] is False and "上限" in (out.get("reason") or "")


# ── HM13 MCP 前缀消歧 ────────────────────────────────────────────────────────

def test_mcp_prefix_roundtrip():
    from infra.mcp_client import McpError, prefixed_tool_name, split_prefixed_tool_name

    name = prefixed_tool_name("erpsync", "query_orders")
    assert name == "mcp_erpsync_query_orders"
    assert split_prefixed_tool_name(name) == ("erpsync", "query_orders")
    assert split_prefixed_tool_name("crm.lead.read") is None  # 非前缀形态不猜
    with pytest.raises(McpError):
        prefixed_tool_name("erp-sync", "x")  # alias 禁连字符
    with pytest.raises(McpError):
        prefixed_tool_name("", "x")


def test_mcp_alias_charset_unambiguous():
    from infra.mcp_client import is_valid_alias

    assert is_valid_alias("erpsync") and not is_valid_alias("erp_sync")  # 无下划线 → 首个 _ 即分隔
    assert not is_valid_alias("ErpSync") and not is_valid_alias("a" * 25)
