"""V3 P1/P2 纯函数单测：工作流 DSL、记忆/知识图谱抽取、语音意图、语义匹配、成本聚合、UI 协议。"""
from types import SimpleNamespace

import pytest

from ai import ui_protocol
from api.routes.ai_gov import _aggregate_cost
from modules.kb.graph import extract_edges as kb_extract_edges
from modules.kb.graph import extract_entities
from modules.memory.graph import extract_edges as mem_extract_edges
from modules.semantic.service import lineage, match_metrics
from modules.voice.agent import classify_intent, extract_task
from modules.workflow.service import (
    WorkflowInvalid,
    match_conditions,
    render_template,
    validate_dsl,
)

VALID_DSL = {
    "trigger": {"event": "crm.lead.created",
                "conditions": [{"field": "payload.status", "op": "eq", "value": 1}]},
    "actions": [{"type": "suggestion", "conclusion": "新线索", "next_step": "看一下"}],
}


def test_workflow_validate_and_match():
    assert validate_dsl(VALID_DSL) is VALID_DSL
    ok, details = match_conditions(VALID_DSL, {"payload": {"status": 1}})
    assert ok is True and details[0]["ok"] is True
    assert match_conditions(VALID_DSL, {"payload": {"status": 2}})[0] is False
    assert render_template("线索 {{payload.name}}", {"payload": {"name": "A"}}) == "线索 A"


def test_workflow_rejects_non_whitelisted_action_and_bad_field():
    with pytest.raises(WorkflowInvalid):
        validate_dsl({"trigger": {"event": "x"}, "actions": [{"type": "shell.exec"}]})
    with pytest.raises(WorkflowInvalid):
        validate_dsl({"trigger": {"event": "x", "conditions": [{"field": "a.b.c.d", "op": "eq"}]},
                      "actions": [{"type": "notify", "title": "t"}]})


def test_memory_graph_extract_edges():
    edges = mem_extract_edges("王总是杭州湾建设集团的负责人，我们与远大幕墙是竞争对手。",
                              anchor={"type": "customer", "id": "c1"})
    relations = {e["relation"] for e in edges}
    assert "decision_maker_of" in relations or "contact_of" in relations
    assert "competitor_of" in relations


def test_kb_graph_entities_and_edges():
    text = "招标文件要求《安全生产许可证》和「幕墙工程专业承包资质」，杭州湾建设集团有限公司参与。"
    ents = extract_entities(text)
    assert any("安全生产许可证" in e for e in ents)
    edges = kb_extract_edges(text)
    assert any(e["relation"] == "requires" for e in edges)
    assert any(e["relation"] == "co_occurs" for e in edges)


def test_voice_intent_and_task_extraction():
    assert classify_intent("帮我提醒我明天给王总回电话") == "create_task"
    assert classify_intent("查一下这个客户的情况") == "query"
    assert classify_intent("你好") == "chat"
    task = extract_task("提醒我明天给王总回电话")
    assert task["title"]
    assert task["deadline"]


def test_semantic_match_and_lineage():
    metrics = [
        {"id": "1", "name": "合同金额", "view": "v_crm_contract", "column": "amount",
         "description": "合同总额", "formula_sql": "SELECT sum(amount) FROM v_crm_contract",
         "synonyms": ["合同额", "签约金额"]},
        {"id": "2", "name": "回款金额", "view": "v_crm_receivable", "column": "amount",
         "description": "已回款", "formula_sql": "SELECT sum(amount) FROM v_crm_receivable",
         "synonyms": []},
    ]
    out = match_metrics("本月合同金额是多少", metrics)
    assert out and out[0]["name"] == "合同金额"
    lin = lineage(metrics[0], [{"name": "阶段"}], [{"name": "合同额"}])
    assert lin["views"] == ["v_crm_contract"]


def test_cost_aggregate_by_model_and_route():
    rows = [
        SimpleNamespace(cost_num=0.5, tokens_in=10, tokens_out=5, model="m1",
                        route_key="*.evaluate", gmt_create_time="2026-12-06T00:00:00Z"),
        SimpleNamespace(cost_num=1.5, tokens_in=20, tokens_out=10, model="m1",
                        route_key="doc.long", gmt_create_time="2026-12-06T01:00:00Z"),
    ]
    out = _aggregate_cost(rows, 7)
    assert out["total"] == {"calls": 2, "cost": 2.0, "tokens_in": 30, "tokens_out": 15}
    assert out["by_model"][0]["model"] == "m1" and out["by_model"][0]["calls"] == 2
    assert {x["route_key"] for x in out["by_route"]} == {"*.evaluate", "doc.long"}


def test_ui_protocol_whitelist_and_rejects_html():
    ok, errs = ui_protocol.validate_component(
        {"component": "suggestion", "props": {"title": "t", "conclusion": "c"}})
    assert ok and not errs
    ok, errs = ui_protocol.validate_component(
        {"component": "suggestion", "props": {"html": "<script>alert(1)</script>"}})
    assert ok is False and "禁止" in "".join(errs)
    ok, _ = ui_protocol.validate_component({"component": "iframe", "props": {}})
    assert ok is False
