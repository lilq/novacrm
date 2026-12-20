"""Policy Kernel 最小集（G0-3）：global_forbidden 硬闸与取最小语义。"""

import pytest

from ai.contracts import ContractError, EFFECTS, load_global_forbidden, get_endpoint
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
    # 风险序：CONFIRM_WRITE（人确认写）比 AUTO_WRITE（自动写）更保守，交集取 CW
    assert _min_effect(Effect.CONFIRM_WRITE, Effect.AUTO_WRITE) is Effect.CONFIRM_WRITE
    assert _min_effect(Effect.AUTO_WRITE, Effect.CONFIRM_WRITE) is Effect.CONFIRM_WRITE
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


# ── B-W01 四源交集 + 两闸（GATE-1 完整版验收）─────────────────────────

def test_b01_four_sources_each_enforce_independently():
    """四源独立生效（单源断言）：关断其余三源后，任一源单独可拒同一越权请求。"""
    from ai.policy.kernel import declare_effect

    # 请求档 = CONFIRM_WRITE（写提案）；cap 源 = READ（只读 skill / 关闭态 overlay）
    assert declare_effect("crm.x", Effect.CONFIRM_WRITE, rbac_ok=False,
                          skill_max=None, overlay_max=None).reason == "PERM_DENIED:rbac"
    assert declare_effect("crm.x", Effect.CONFIRM_WRITE, rbac_ok=True,
                          skill_max=Effect.READ, overlay_max=None).reason == "SKILL_CAP"
    assert declare_effect("crm.x", Effect.CONFIRM_WRITE, rbac_ok=True,
                          skill_max=None, overlay_max=Effect.READ).reason == "OVERLAY_CAP"
    # 全源放行 → 原档通过（恒等元语义，不压档）
    assert declare_effect("crm.x", Effect.CONFIRM_WRITE, rbac_ok=True,
                          skill_max=Effect.CONFIRM_WRITE,
                          overlay_max=Effect.CONFIRM_WRITE).effect is Effect.CONFIRM_WRITE


def test_effect_order_cap_is_risk_monotonic():
    """cap 单调性回归（2026-12-05）：CONFIRM_WRITE cap 必须拒绝 AUTO_WRITE（自动写越权），
    而 AUTO_WRITE cap 允许 CONFIRM_WRITE（人确认写风险更低）。"""
    from ai.policy.kernel import declare_effect

    blocked = declare_effect("crm.x", Effect.AUTO_WRITE, rbac_ok=True,
                             skill_max=Effect.CONFIRM_WRITE)
    assert blocked.effect is Effect.FORBIDDEN and blocked.reason == "SKILL_CAP"
    allowed = declare_effect("crm.x", Effect.CONFIRM_WRITE, rbac_ok=True,
                             skill_max=Effect.AUTO_WRITE)
    assert allowed.effect is Effect.CONFIRM_WRITE
    # overlay / agent 同语义
    assert declare_effect("crm.x", Effect.AUTO_WRITE, overlay_max=Effect.CONFIRM_WRITE).effect is Effect.FORBIDDEN
    assert declare_effect("crm.x", Effect.AUTO_WRITE, agent_max=Effect.CONFIRM_WRITE).effect is Effect.FORBIDDEN


def test_b01_sources_none_means_not_engaged():
    """cap=None = 该源未启用（不参与压档）——兼容旧调用点（I0 语义不回归）。"""
    assert declare_effect("crm.x", Effect.CONFIRM_WRITE).effect is Effect.CONFIRM_WRITE
    assert declare_effect("crm.x", Effect.CONFIRM_WRITE, skill_max=None,
                          overlay_max=None).effect is Effect.CONFIRM_WRITE


def test_b01_taint_gate_blocks_auto_write():
    """污点闸：taint≥3 的内容永不自动生效——AUTO_WRITE 压为 CONFIRM_WRITE（〔D24〕口径）。"""
    d = declare_effect("record.create", Effect.AUTO_WRITE, taint=3)
    assert d.effect is Effect.CONFIRM_WRITE and d.reason == "TAINT_CAP:taint>=3→CONFIRM_WRITE"
    # taint=2 不触发；FORBIDDEN 保持 FORBIDDEN（污点不放大也不缩小红线）
    assert declare_effect("record.create", Effect.AUTO_WRITE, taint=2).effect is Effect.AUTO_WRITE
    assert declare_effect("bid_doc.approve", Effect.CONFIRM_WRITE, taint=9).effect is Effect.FORBIDDEN


def test_b01_data_class_gate():
    """密级闸：调用携带数据密级超载体上限 → FORBIDDEN（L4 永禁入；data_class_max=3 时拒 L4）。"""
    d = declare_effect("kb.search", Effect.READ, call_data_class=4, data_class_max=3)
    assert d.effect is Effect.FORBIDDEN and d.reason and "DATA_CLASS" in d.reason
    assert declare_effect("kb.search", Effect.READ, call_data_class=3, data_class_max=3).effect is Effect.READ


def test_b01_rbac_exact_match_no_prefix_bypass():
    """RBAC 精确匹配（B-W01 修正）：『crm:["wri"]』不再通过 crm.write 的检查。"""
    from ai.policy.rbac import has

    perms = {"crm": ["wri"]}
    assert has(perms, "crm.write") is False, "前缀放宽缺陷回归"
    assert has(perms, "crm.read") is False
    # 正常词表不受影响：精确 action、'*' 通配（action 与 domain 两级）
    assert has({"crm": ["write"]}, "crm.write") is True
    assert has({"crm": ["*"]}, "crm.task.create") is True
    assert has({"*": ["*"]}, "anything.at.all") is True
    assert has({"report": ["read"]}, "crm.write") is False


def test_b01_registry_decide_four_sources():
    """registry.decide 四源签名：overlay_max/taint 参数进判定（既有三源行为不回归）。"""
    from ai.policy.kernel import Effect
    from ai.tools.registry import ToolCallContext, get_registry

    reg = get_registry()
    ctx = ToolCallContext(run_id=1, tenant_id=1, user_id=1,
                          permissions={"crm": ["read", "write"]}, caller_tokens=[],
                          profile_present=True, profile_status="active",
                          profile_tools=frozenset({"crm.task.create"}),
                          profile_max_effect=Effect.AUTO_WRITE,
                          skill_present=True, skill_tools={"crm.task.create"},
                          skill_max_effect=Effect.AUTO_WRITE,
                          data_class=2, endpoint_max_class=3)
    spec = reg.get("crm.task.create")  # 首个 L1 试点（§5.10 CW→L1，2026-11-27）：声明档 AUTO_WRITE
    assert reg.decide(ctx, spec).effect is Effect.AUTO_WRITE
    # overlay 收紧到 READ → TENANT_CAP 拒
    assert reg.decide(ctx, spec, overlay_max=Effect.READ).reason == "TENANT_CAP"
    # 污点 3 → AUTO_WRITE 压 CONFIRM_WRITE；本工具恒 CW 不受影响，但 READ 工具带污点不升级
    read_spec = reg.get("sql.ro_query")
    ctx_r = ToolCallContext(run_id=1, tenant_id=1, user_id=1,
                            permissions={"crm": ["read", "write"]}, caller_tokens=[],
                            profile_present=True, profile_status="active",
                            profile_tools=frozenset({"sql.ro_query"}),
                            profile_max_effect=Effect.READ,
                            skill_present=True, skill_tools={"sql.ro_query"},
                            skill_max_effect=Effect.READ,
                            data_class=2, endpoint_max_class=3)
    assert reg.decide(ctx_r, read_spec, taint=3).effect is Effect.READ


# ── §4.2 完整判定内核（evaluate_request）────────────────────────────────

def _req(**kw):
    from ai.policy.kernel import Effect, ToolPolicyRequest

    base = dict(
        tool_name="crm.task.create", tool_effect=Effect.CONFIRM_WRITE,
        requested_effect=Effect.CONFIRM_WRITE,
        rbac_ok=True,
        profile_present=True, profile_status="active",
        profile_tools=frozenset({"crm.task.create"}),
        profile_max_effect=Effect.AUTO_WRITE,
        skill_present=True, skill_status="active",
        skill_tools=frozenset({"crm.task.create"}),
        skill_max_effect=Effect.CONFIRM_WRITE,
        overlay_max_effect=None,
        tool_data_class=2, call_data_class=2, endpoint_max_class=3,
        taint=0,
    )
    base.update(kw)
    return ToolPolicyRequest(**base)


def test_evaluate_request_request_effect_lower_bound():
    """请求效力有下限：声明 propose/CW 的工具不能被当 READ 判定（§4.2 步骤 2）。"""
    from ai.policy.kernel import Effect, evaluate_request

    d = evaluate_request(_req(tool_effect=Effect.CONFIRM_WRITE, requested_effect=Effect.READ))
    assert d.effect is Effect.CONFIRM_WRITE and d.allowed
    d_aw = evaluate_request(_req(tool_effect=Effect.AUTO_WRITE, requested_effect=Effect.READ,
                                 skill_max_effect=Effect.READ))
    assert d_aw.effect is Effect.FORBIDDEN and d_aw.reason == "SKILL_CAP"


def test_evaluate_request_profile_source_fail_closed():
    from ai.policy.kernel import Effect, evaluate_request

    assert evaluate_request(_req(profile_present=False)).reason == "NO_PROFILE"
    assert evaluate_request(_req(profile_present=False, profile_status="load_failed")).reason \
        == "PROFILE_LOAD_FAILED"
    assert evaluate_request(_req(profile_status="inactive")).reason == "PROFILE_INACTIVE"
    assert evaluate_request(_req(profile_tools=frozenset())).reason == "EMPTY_ALLOWLIST"
    assert evaluate_request(_req(profile_tools=frozenset({"other.tool"}))).reason == "PROFILE_TOOL"
    assert evaluate_request(_req(profile_max_effect=Effect.READ)).reason == "AGENT_CAP"
    assert evaluate_request(_req(profile_max_effect=Effect.CONFIRM_WRITE)).allowed


def test_evaluate_request_skill_source_fail_closed():
    from ai.policy.kernel import PROACTIVE_ORIGINS, Effect, evaluate_request

    assert evaluate_request(_req(skill_present=False)).reason == "NO_SKILL"
    assert evaluate_request(_req(skill_status="load_failed")).reason == "SKILL_LOAD_FAILED"
    assert evaluate_request(_req(skill_status="inactive")).reason == "SKILL_INACTIVE"
    assert evaluate_request(_req(skill_tools=frozenset())).reason == "EMPTY_SKILL_TOOLS"
    assert evaluate_request(_req(skill_tools=frozenset({"other.tool"}))).reason == "SKILL_TOOL"
    assert evaluate_request(_req(skill_max_effect=Effect.READ)).reason == "SKILL_CAP"
    # 元工具不受技能白名单约束
    meta = evaluate_request(_req(tool_name="skill.load", tool_effect=Effect.READ,
                                 requested_effect=Effect.READ, skill_present=False,
                                 profile_tools=frozenset({"skill.load"})))
    assert meta.allowed and meta.effect is Effect.READ
    # 主动运行来源只能只读
    for origin in sorted(PROACTIVE_ORIGINS):
        d = evaluate_request(_req(origin=origin))
        assert d.effect is Effect.FORBIDDEN and d.reason == "PROACTIVE_WRITE"
        d_read = evaluate_request(_req(origin=origin, tool_effect=Effect.READ,
                                       requested_effect=Effect.READ,
                                       skill_max_effect=Effect.READ,
                                       profile_max_effect=Effect.READ))
        assert d_read.allowed


def test_evaluate_request_four_sources_all_evaluated_no_short_circuit():
    """四源全部求值：任一源拒绝仍产出四源各自的 decisions（§4.2/§4.5）。"""
    from ai.policy.kernel import Effect, evaluate_request

    d = evaluate_request(_req(rbac_ok=False, profile_status="inactive",
                              skill_tools=frozenset({"other.tool"})))
    assert d.effect is Effect.FORBIDDEN and d.reason == "PERMISSION_DENIED"
    by_source = {x["source"]: x for x in d.decisions}
    assert set(by_source) == {"global_forbidden", "rbac", "agent", "skill"}
    assert by_source["rbac"]["ok"] is False
    assert by_source["agent"]["ok"] is False and by_source["agent"]["reason"] == "PROFILE_INACTIVE"
    assert by_source["skill"]["ok"] is False and by_source["skill"]["reason"] == "SKILL_TOOL"
    assert by_source["global_forbidden"]["ok"] is True


def test_evaluate_request_switches_class_overlay_taint():
    from ai.policy.kernel import Effect, evaluate_request

    assert evaluate_request(_req(assistant_off=True)).reason == "KILL_SWITCH_OFF"
    assert evaluate_request(_req(write_off=True)).reason == "KILL_SWITCH_WRITE_OFF"
    ok_read = evaluate_request(_req(assistant_off=False, write_off=True, tool_effect=Effect.READ,
                                    requested_effect=Effect.READ,
                                    profile_max_effect=Effect.READ,
                                    skill_max_effect=Effect.READ))
    assert ok_read.allowed
    assert evaluate_request(_req(overlay_disabled=True)).reason == "PROFILE_DISABLED"
    assert evaluate_request(_req(overlay_max_effect=Effect.READ)).reason == "TENANT_CAP"
    assert evaluate_request(_req(overlay_denied_tools=frozenset({"crm.task.create"}))).reason == "TENANT_TOOL"
    assert evaluate_request(_req(tool_data_class=None)).reason == "NO_DATA_CLASS"
    assert evaluate_request(_req(endpoint_max_class=None)).reason == "NO_DATA_CLASS"
    assert evaluate_request(_req(tool_data_class=3, endpoint_max_class=2)).reason == "DATA_CLASS"
    aw = _req(tool_effect=Effect.AUTO_WRITE, requested_effect=Effect.AUTO_WRITE,
              profile_max_effect=Effect.AUTO_WRITE, skill_max_effect=Effect.AUTO_WRITE,
              overlay_max_effect=None)
    d_taint = evaluate_request(ToolPolicyRequest_from(aw, taint=3))
    assert d_taint.effect is Effect.CONFIRM_WRITE and d_taint.reason == "TAINT_CAP:taint>=3→CONFIRM_WRITE"


def ToolPolicyRequest_from(req, **kw):
    from dataclasses import replace

    return replace(req, **kw)
