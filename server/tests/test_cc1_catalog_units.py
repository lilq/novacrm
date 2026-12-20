"""CC1 渐进披露 / 工具检索单测（无 DB、无网络）。"""
from __future__ import annotations

import asyncio

import pytest

from ai.contracts import ContractError, _validate_tool_entry, load_tool_registry
from ai.runtime import AgentId, Budget, RunContext, SkillRef, TaskCard
from ai.runners.multi_step import MultiStepRunner
from ai.skill_loader import load_catalog
from ai.tools.catalog import search_registry
from ai.tools.registry import ToolCallContext, get_registry


def test_catalog_has_all_skills_and_l1_budget():
    cat = load_catalog()
    ids = [x["skill_id"] for x in cat]
    assert len(ids) == len(set(ids)) >= 30
    # 估算不硬封顶（设计修复项）：按 CJK 1 / 其他 0.25 计算，允许目录项超过旧上限 60
    assert all(x["tokens_estimate"] >= 1 for x in cat)
    assert max(x["tokens_estimate"] for x in cat) > 60
    assert all("body" not in x for x in cat)


def test_l1_catalog_is_materially_smaller_than_full_tool_specs():
    """W1 出口「prompt token 中位数 -30%」的静态代理：L1 目录 vs 全量 schema 的字节对比。

    真实中位数需 E2E 计量（gate-full/perf）；这里锁住结构性前提——L1 必须显著小于全量，
    否则渐进披露只有形式没有收益。"""
    import json

    from ai.tools.catalog import tool_l1

    reg = get_registry()
    specs = [reg.get(x["id"]) for x in load_tool_registry()]
    full = sum(len(json.dumps({"id": s.id, "description": s.description,
                               "args_schema": s.args_schema}, ensure_ascii=False)) for s in specs)
    l1 = sum(len(json.dumps(tool_l1(s), ensure_ascii=False)) for s in specs)
    assert full > 0 and l1 <= full * 0.7


def test_registry_search_and_select():
    reg = get_registry()
    hits = search_registry(reg, "客户 查询", k=5)
    assert hits and all("args_schema" in h for h in hits)
    assert "crm.customer.read" in [h["tool_id"] for h in hits]

    exact = search_registry(reg, "select:crm.lead.read", k=3)
    assert [h["tool_id"] for h in exact] == ["crm.lead.read"]


def test_registry_search_respects_hard_whitelist_and_effect_cap():
    reg = get_registry()
    hits = search_registry(reg, "客户", k=10, allowed_ids={"crm.lead.read"})
    assert {h["tool_id"] for h in hits} <= {"crm.lead.read"}
    read_only = search_registry(reg, "客户", k=10, max_effect="READ")
    assert all(h["effect"] == "READ" for h in read_only)


def test_write_tool_cannot_declare_concurrency_safe():
    row = next(r for r in load_tool_registry() if r["effect"] == "CONFIRM_WRITE")
    bad = dict(row)
    bad["concurrency_safe"] = True
    with pytest.raises(ContractError):
        _validate_tool_entry(bad)


def test_tool_search_handler_filters_by_decision():
    from api.tool_handlers_meta import tool_search

    ctx = ToolCallContext(run_id=1, tenant_id=1, user_id=1, agent_id="")
    out = asyncio.run(tool_search(ctx, {"query": "select:skill.load", "k": 3}))
    assert [m["tool_id"] for m in out["matches"]] == ["skill.load"]


def test_multistep_activates_deferred_tool_after_search():
    class _Res:
        def __init__(self, content="", tool_calls=None):
            self.content = content
            self.tool_calls = tool_calls or []
            self.degraded = False
            self.model = "m"
            self.tokens_in = 1
            self.tokens_out = 1

    calls: list[list[str]] = []

    async def fake_llm(**kw):
        names = [((t or {}).get("function") or {}).get("name") for t in (kw.get("tools") or [])]
        calls.append(names)
        if len(calls) == 1:
            return _Res(tool_calls=[{
                "id": "c1", "type": "function",
                "function": {"name": "tool.search", "arguments": '{"query":"客户"}'},
            }])
        return _Res(content='{"ok": true, "citations": [{"ref": "x"}]}')

    async def exec_tool(name, args):
        if name == "tool.search":
            return {"ok": True, "result": {
                "matches": [{
                    "tool_id": "crm.customer.read",
                    "one_line": "读客户",
                    "args_schema": {"properties": {"keyword": {"type": "string"}}},
                }],
                "total_deferred": 1,
            }}
        return {"ok": True, "result": {}}

    ctx = RunContext(
        tenant_id=1, actor_user_id=9,
        task=TaskCard(tenant_id=1, assignee=AgentId.A3, goal="查客户",
                      skill=SkillRef(skill_id="project.capture"),
                      budget=Budget(max_turns=4, max_total_tokens=10000),
                      trace_id="t"),
    )
    runner = MultiStepRunner("a3_project", system_prompt="SYS",
                             tools_spec=[{"type": "function", "function": {"name": "tool.search"}}],
                             execute_tool=exec_tool, required_fields=["ok"],
                             llm_call=fake_llm)
    res = asyncio.run(runner.run(SkillRef(skill_id="project.capture"), ctx))
    assert res.ok is True
    assert "crm.customer.read" in calls[1]
