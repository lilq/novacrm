"""Policy Kernel 最小集（G0-3）：global_forbidden 硬闸与取最小语义。"""

import pytest

from ai.contracts import ContractError, EFFECTS, load_global_forbidden, load_endpoints, get_endpoint
from ai.policy.kernel import Effect, check_global_forbidden, declare_effect, validate_effect_enum


def test_global_forbidden_loaded_and_immutable():
    gf = load_global_forbidden()
    assert len(gf.ops) == 10, "G0-3 清单必须 10 项"
    assert gf.config_overridable is False


@pytest.mark.parametrize("op", [
    "quote.approve", "bid_doc.approve", "collision.arbitrate", "report.confirm",
    "object.delete", "permission.write", "plan.write", "approval.bypass", "export.decide", "org.manage",
])
def test_global_forbidden_effects_denied(op):
    """红线：清单内任一 op 声明 AUTO_WRITE/CONFIRM_WRITE → FORBIDDEN 且不可覆盖。"""
    for eff in (Effect.AUTO_WRITE, Effect.CONFIRM_WRITE):
        d = check_global_forbidden(op, eff)
        assert d.effect is Effect.FORBIDDEN


def test_global_forbidden_read_still_allowed():
    """清单只压写档位；READ 不受限（只读预审/A6 场景）。"""
    d = check_global_forbidden("quote.approve", Effect.READ)
    assert d.effect is Effect.READ


def test_min_effect_semantics():
    """多源取最小：任何来源 FORBIDDEN → 结果 FORBIDDEN；CONFIRM_WRITE 压 AUTO_WRITE 结果取严。"""
    d1 = declare_effect("crm.lead.update", Effect.CONFIRM_WRITE)
    assert d1.allowed and d1.effect is Effect.CONFIRM_WRITE  # 不在清单，维持声明档


def test_min_effect_capability_intersection():
    """交集语义（回归 F1）：cap 只能向下压，任何源不得把结果抬高。

    修复前 _min_effect(CONFIRM_WRITE, READ) 返回 CONFIRM_WRITE——skill/overlay 上限
    （只降不升，〔S32〕/〔D39〕）完全压不住写档，属权限升级缺口。"""
    from ai.policy.kernel import _min_effect

    assert _min_effect(Effect.CONFIRM_WRITE, Effect.READ) is Effect.READ
    assert _min_effect(Effect.READ, Effect.CONFIRM_WRITE) is Effect.READ
    assert _min_effect(Effect.CONFIRM_WRITE, Effect.AUTO_WRITE) is Effect.AUTO_WRITE
    # FORBIDDEN 是「禁止」不是一种权限级别：参与任何组合一律压为 FORBIDDEN
    assert _min_effect(Effect.CONFIRM_WRITE, Effect.FORBIDDEN) is Effect.FORBIDDEN
    assert _min_effect(Effect.FORBIDDEN, Effect.READ) is Effect.FORBIDDEN
    # global_forbidden 硬闸语义不回归：FORBIDDEN 仍压一切
    d2 = check_global_forbidden("quote.approve", Effect.CONFIRM_WRITE)
    assert d2.effect is Effect.FORBIDDEN


def test_validate_effect_enum_no_suggest():
    """权威四值枚举，禁私扩（第十七轮 F2：SUGGEST 已删）。"""
    for v in EFFECTS:
        assert validate_effect_enum(v) is not None
    with pytest.raises(ValueError):
        validate_effect_enum("SUGGEST")


def test_endpoint_registry_known_and_unknown():
    """G0-6：已登记可查、未登记拒绝；开发档端点在非 prod 环境可见。"""
    ep = get_endpoint("ep_qwen3_8b_local_dev")
    assert ep["ctx_window"] == 32768
    with pytest.raises(ContractError):
        get_endpoint("ep_not_registered")


def test_prod_config_has_no_dev_endpoint():
    """生产路由配置文件（model_endpoints.yaml）禁 kind=dev（〔O72〕；dev 档走 model_endpoints.dev.yaml）。"""
    import yaml

    from ai.contracts import CONFIG_DIR

    data = yaml.safe_load((CONFIG_DIR / "model_endpoints.yaml").read_text(encoding="utf-8")) or {}
    for ep in data.get("endpoints", []) or []:
        assert ep.get("kind") != "dev", f"{ep.get('endpoint_id')} kind=dev 禁入生产配置"
