"""C-R05 抽取单测：代码校验器（金额/校验位）+ 列映射建议 + 归一层。"""
from __future__ import annotations

from modules.extract.extract import (compute_confidence, evidence_grounded_ratio, map_columns,
                                     normalize_fields, verify_fields)


def test_invoice_checksum_and_number_and_rate():
    """发票校验位：价税合计=金额+税额（±0.01）、号码 8/20 位数字、税率法定档。"""
    fields = {"invoice_number": "033021900123", "amount": 1000000.0, "tax_amount": 130000.0,
              "tax_rate": 0.13, "total": 1130000.0}
    ok = {c["name"] for c in verify_fields("invoice", fields) if c["ok"]}
    assert {"invoice_number_digits", "tax_rate_enum", "total_equals_amount_plus_tax"} <= ok
    bad = {"invoice_number": "abc12", "amount": 100.0, "tax_amount": 5.0, "tax_rate": 0.07, "total": 106.0}
    fails = {c["name"]: c for c in verify_fields("invoice", bad) if not c["ok"]}
    assert "invoice_number_digits" in fails and "tax_rate_enum" in fails and "total_equals_amount_plus_tax" in fails


def test_contract_plan_sum_check():
    """回款期次合计 ≈ 合同额（±1%）；金额不可解析即核对失败。"""
    ok_f = {"money": "12,000,000元", "payment_plan": [
        {"name": "预付款", "ratio": 0.3, "amount": 3600000, "due": "2026-04-01"},
        {"name": "进度款", "ratio": 0.4, "amount": 4800000, "due": None},
        {"name": "结算款", "ratio": 0.25, "amount": 3000000, "due": None},
        {"name": "质保金", "ratio": 0.05, "amount": 600000, "due": None}]}
    assert all(c["ok"] for c in verify_fields("contract", ok_f))
    bad_f = {"money": 1000, "payment_plan": [{"name": "一期", "amount": 99999, "due": None}]}
    fails = {c["name"] for c in verify_fields("contract", bad_f) if not c["ok"]}
    assert "plan_sum_matches" in fails


def test_qualify_expiry_future_check():
    fields = {"name": "幕墙一级", "expired_at": "2099-01-01"}
    assert all(c["ok"] for c in verify_fields("qualify", fields))
    expired = {"name": "旧证", "expired_at": "2001-01-01"}
    fails = {c["name"] for c in verify_fields("qualify", expired) if not c["ok"]}
    assert "expired_at_future" in fails
    nodate = {"name": "x", "expired_at": "下个月"}
    fails2 = {c["name"] for c in verify_fields("qualify", nodate) if not c["ok"]}
    assert "expired_at_iso" in fails2


def test_map_columns_alias_and_unmatched():
    """列映射建议（确定性）：别名精确/包含命中；未匹配列原样返回。"""
    out = map_columns(["项目名称", "业主单位", "意向金额（万元）", "联系电话", "备注"])
    assert out["mapping"]["项目名称"] == "project_name"
    assert out["mapping"]["业主单位"] == "customer_name"
    assert out["mapping"]["意向金额（万元）"] == "intent_amount"
    assert out["mapping"]["联系电话"] == "contact_phone"
    assert out["unmatched"] == ["备注"]
    assert 0 < out["coverage"] < 1


def test_confidence_penalises_ungrounded_evidence():
    """〔R30〕证据未逐字命中的字段必须拉低置信度，不能只计数后仍按 1.0 进预填。"""
    fields = {
        "name": "幕墙一级", "name_evidence": "幕墙一级",
        "expired_at": "2099-01-01", "expired_at_evidence": None,  # 编造/未回指
    }
    assert evidence_grounded_ratio("qualify", fields) == 0.5
    checks = [{"name": "x", "ok": True}]
    conf, ratio = compute_confidence("qualify", fields, checks, fill=1.0)
    assert ratio == 0.5 and conf == 0.5
    fields["expired_at_evidence"] = "2099-01-01"
    conf2, ratio2 = compute_confidence("qualify", fields, checks, fill=1.0)
    assert ratio2 == 1.0 and conf2 == 1.0


def test_normalize_fields_drops_forged_evidence_and_parses_amounts():
    """归一层：金额剥离千分位/元；日期归一 ISO；evidence 不在原文 → 置 null 并计数（防编造）。"""
    text = "合同金额：¥12,000,000元，签订日期：2026年3月15日"
    parsed = {"money": {"value": "12,000,000元", "evidence": "¥12,000,000元"},
              "sign_date": {"value": "2026年3月15日", "evidence": "这句不在原文里"},
              "party_a": {"value": "城建置业", "evidence": "原文没这句"}}
    fields, _e, dropped = normalize_fields("contract", parsed, text)
    assert fields["money"] == 12000000.0
    assert fields["sign_date"] == "2026-03-15"
    assert fields["sign_date_evidence"] is None and dropped == 2  # 两处编造 evidence 均作废计数
    assert fields["party_a"] == "城建置业" and fields["party_a_evidence"] is None
