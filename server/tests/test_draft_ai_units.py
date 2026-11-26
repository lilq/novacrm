"""C-R08 单测：账龄分级（代码算术）/ 记忆注入降级 / 模板降级显式。"""
from __future__ import annotations

from modules.crm.draft_ai import aging_stage, fallback_template


def test_aging_stage_tiers_deterministic():
    """账龄四档分级（〔R3〕算术归规则——话术口径由代码定）。"""
    assert "严重" in aging_stage(95) and "正式" in aging_stage(120)
    assert "郑重" in aging_stage(65)
    assert "友好" in aging_stage(35)
    assert "临期" in aging_stage(5) and "临期" in aging_stage(0)


def test_fallback_template_degraded_explicit_and_amount_copied():
    """模板降级：degraded=True 显式（ADR-033 不静默）；金额照录事实包。"""
    out = fallback_template("payment_remind", {"amount": 500000, "overdue_days": 95, "contract_name": "幕墙合同"})
    assert out["degraded"] is True and "500000" in out["body"] and "幕墙合同" in out["subject"]
    out2 = fallback_template("followup", {})
    assert out2["degraded"] is True and out2["body"]
