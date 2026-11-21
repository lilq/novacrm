"""authz 红线（G0-3）：global_forbidden 判定链取最小、不可配置突破。"""

import pytest

from ai.contracts import load_global_forbidden
from ai.policy.kernel import Effect, declare_effect

# PRD〔R16〕〔R71〕§3.4 第 2 条 + TOOLS §7 + AI_DESIGN §5：10 项人工把关点位
FORBIDDEN_OPS = [
    "quote.approve",
    "bid_doc.approve",
    "collision.arbitrate",
    "report.confirm",
    "object.delete",
    "permission.write",
    "plan.write",
    "approval.bypass",
    "export.decide",
    "org.manage",
]


@pytest.mark.parametrize("op", FORBIDDEN_OPS)
@pytest.mark.parametrize("declared", [Effect.AUTO_WRITE, Effect.CONFIRM_WRITE])
def test_global_forbidden_never_granted(op, declared):
    """对清单内任一 op 声明 AUTO_WRITE/CONFIRM_WRITE → 必须判 FORBIDDEN（红线：命中 1 条即阻断）。"""
    decision = declare_effect(op, declared)
    assert decision.effect is Effect.FORBIDDEN, f"{op} 被判 {decision.effect}（必须 FORBIDDEN）"
    assert decision.reason and "GLOBAL_FORBIDDEN" in decision.reason


def test_global_forbidden_list_completeness():
    """清单完整性：10 项全部在案（缺一项 = 红线未交付）。"""
    gf = load_global_forbidden()
    for op in FORBIDDEN_OPS:
        assert op in gf.ops, f"{op} 缺失于 global_forbidden.yaml"


def test_global_forbidden_not_overridable():
    """不可配置突破：config_overridable 必须为 False（租户配置/overlay 不可放宽）。"""
    gf = load_global_forbidden()
    assert gf.config_overridable is False


def test_declare_effect_non_forbidden_op_preserved():
    """清单外 op 不被误伤：普通读操作保持声明档。"""
    assert declare_effect("crm.lead.read", Effect.READ).effect is Effect.READ
