"""CC10 工具 UI 呈现契约单测：白名单组件、双端同构 props、拒绝可读性。"""
from __future__ import annotations

import json

import pytest

from ai.ui_protocol import build_component, build_tool_component


def test_tool_card_from_spec_ui_and_result():
    spec = build_tool_component(
        "crm.customer.read", "result",
        args={"customer_id": "c1", "keyword": "华东"},
        result={"items": [{"name": "A 公司", "owner": "张三"},
                          {"name": "B 公司", "owner": "李四"}], "total": 2},
        ui={"title": "查询客户", "icon": "building-2",
            "arg_summary": ["customer_id", "keyword"], "result_preview": "table"},
        one_line="读客户", effect="READ")
    assert spec["component"] == "tool"
    props = spec["props"]
    assert props["title"] == "查询客户"
    assert props["phase"] == "result"
    assert props["danger"] is False
    assert props["args"] == [{"key": "customer_id", "value": "c1"},
                             {"key": "keyword", "value": "华东"}]
    assert props["preview"]["kind"] == "table"
    assert props["preview"]["rows"][0][0] == "A 公司"


def test_unknown_tool_has_fallback_title_and_no_crash():
    spec = build_tool_component("new.tool.from.package", "call", args={"x": 1})
    props = spec["props"]
    assert props["title"] == "new.tool.from.package"
    assert props["icon"] == "tool"
    assert props["preview"]["kind"] == "text"


def test_denied_phase_requires_readable_hint():
    spec = build_tool_component(
        "crm.lead.read", "result",
        result={"denied": True, "code": "POLICY.TAINT", "hint": "需人工复核后再写"},
        ui={"title": "查询线索", "result_preview": "text"})
    props = spec["props"]
    assert props["phase"] == "denied"
    assert props["error_code"] == "POLICY.TAINT"
    assert "人工复核" in props["hint"]
    with pytest.raises(ValueError):
        build_component("tool", {
            "tool_id": "x", "title": "x", "phase": "denied", "phase_note": "",
            "args": [], "preview": {"kind": "none"}})


def test_props_are_trimmed_under_limit():
    huge = [{"col%d" % i: "值" * 200 for i in range(12)} for _ in range(50)]
    spec = build_tool_component(
        "crm.contact.read", "result", result={"items": huge},
        ui={"title": "查询联系人", "result_preview": "table"})
    raw = json.dumps(spec["props"], ensure_ascii=False)
    assert len(raw.encode("utf-8")) <= 4000
    assert spec["props"]["preview"]["kind"] in ("table", "none")


def test_html_keys_are_rejected():
    with pytest.raises(ValueError):
        build_component("tool", {
            "tool_id": "x", "title": "x", "phase": "call",
            "args": [], "preview": {"kind": "none"}, "html": "<script>x</script>"})
