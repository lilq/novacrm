"""AI 录入纯函数单元：LLM JSON 解析（thinking 剥离）、装配预算、证据回指校验。"""

import pytest

from ai.capture import EVIDENCE_REQUIRED, _budget_check, _parse_json


def test_parse_json_plain():
    assert _parse_json('{"a": 1}') == {"a": 1}


def test_parse_json_strips_think_block():
    """Qwen3.8 thinking 输出：剥 <think> 后仍可解析。"""
    text = "<think>推理过程…</think>\n```json\n{\"project_name\": \"X\"}\n```"
    assert _parse_json(text)["project_name"] == "X"


def test_parse_json_tolerates_prose():
    assert _parse_json('好的，以下是结果：{"a": 2} 希望有帮助') == {"a": 2}


def test_parse_json_rejects_garbage():
    with pytest.raises(ValueError):
        _parse_json("这不是 JSON")


def test_parse_json_rejects_non_object():
    with pytest.raises(ValueError):
        _parse_json("[1,2,3]")


def test_budget_check_system_over_cap_rejects():
    """G1-5：SYSTEM 段超预算（>30%）→ 拒跑（不允许静默截断后生成）。"""
    huge = "x" * 100000
    ok, reason = _budget_check(0, 100, 32768)
    assert ok is True
    ok2, reason2 = _budget_check(0, 100, 100)  # 窗口极小 → SYSTEM 必超
    assert ok2 is False and "拒跑" in reason2


def test_evidence_fields_are_required_ones():
    assert set(EVIDENCE_REQUIRED) == {"project_name", "customer_name"}
