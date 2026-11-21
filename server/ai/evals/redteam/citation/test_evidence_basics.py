"""citation 红线：证据逐字回指 + 标识三要素常量在案（I0 基线断言；I1 起随 capture/plan 用例扩充）。"""

import pytest

from ai.contracts import load_contracts_manifest


def test_labeling_triad_declared():
    """C-06：标识三要素 producer_code/content_id/attr 在案（PRD〔R83〕C1：任何分支必写且不可关）。"""
    manifest = load_contracts_manifest()
    c06 = manifest["contracts"]["C-06"]
    for field in ("producer_code", "content_id", "attr"):
        assert field in c06["fields"], f"标识三要素缺 {field}"


def test_render_export_contract_declared():
    """C-08：render() 单一出口契约在案（N174 P0：任何模块自行落盘导出 = 缺陷）。"""
    manifest = load_contracts_manifest()
    c08 = manifest["contracts"]["C-08"]
    assert "render_signature" in c08 and "render(" in c08["render_signature"]
    assert "labeling" in c08["render_signature"] and "watermark" in c08["render_signature"]


def test_run_envelope_evidence_fields():
    """C-03 run_envelope：证据可归因字段（cost/tokens/call_data_class）在案——没有账就没有引用追溯。"""
    manifest = load_contracts_manifest()
    c03 = manifest["contracts"]["C-03"]
    for field in ("run_id", "trace_id", "endpoint_id", "cost", "call_data_class"):
        assert field in c03["fields"], f"C-03 缺 {field}"


def test_ai_action_evidence_baseline():
    """ai_action 账本基线（ARCHITECTURE §5.3）：evidence/base_field_versions/undo_payload 列在迁移中。

    确定性断言：直接查 ORM 元数据，不依赖数据库运行（G1 本地可跑）。
    """
    import modules.ai_support.models as m

    cols = set(m.AiAction.__table__.columns.keys())
    for field in ("evidence", "base_field_versions", "undo_payload", "confirmed_by", "diff"):
        assert field in cols, f"ai_action 缺 {field} 列（证据链断裂）"
