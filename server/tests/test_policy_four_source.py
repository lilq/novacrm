"""四源正交覆盖（B-P0-2 / B-W01 验收：「四源为列表；去掉任一源用例失败」）。

问题清单 B-P0-2 验收：CI 里四源正交覆盖 16 组（2^4）——只有全部通过时放行。
四源 = 权威口径（TOOLS §4.2〔D17〕）：执行人 RBAC ∩ Agent 能力 ∩ Skill 白名单 ∩ 全局禁列；
overlay（D25 运行期收窄）与两闸（密级/污点）单独断言——它们是收窄源/闸门，不是授权来源。

判定语义：任一源关闭（关断值取最严档）→ FORBIDDEN；全部放行源启用且无 cap → requested 原样放行。
"""
from __future__ import annotations

import itertools

import pytest

from ai.policy.kernel import Effect, declare_effect

# 非禁列 op（global_forbidden 源「通过」态）与禁列 op（quote.approve 在 global_forbidden.yaml 十条内）
OP_OK = "crm.lead.update"
OP_FORBIDDEN = "quote.approve"

# 关断值：cap 源取 READ（最严能力档）模拟「该源收窄到只读」；布尔源取 False
_SOURCES = {
    "rbac": (True, False),
    "agent": (None, Effect.READ),
    "skill": (None, Effect.READ),
    "gf": (OP_OK, OP_FORBIDDEN),
}


def _declare(rbac: bool, agent, skill, op) -> object:
    return declare_effect(op, Effect.CONFIRM_WRITE, rbac_ok=rbac,
                          agent_max=agent, skill_max=skill)


def test_four_sources_full_cartesian_16():
    """16 组（2^4）正交：仅当 rbac=True ∧ agent/skill 无关断 ∧ op 非禁列时才放行。"""
    seen_allowed = 0
    for rbac, agent, skill, op in itertools.product(*_SOURCES.values()):
        d = _declare(rbac, agent, skill, op)
        all_pass = (rbac is True) and (agent is None) and (skill is None) and (op == OP_OK)
        if all_pass:
            assert d.effect is Effect.CONFIRM_WRITE, \
                f"全源放行组合被误拒：{rbac}/{agent}/{skill}/{op} → {d.effect} {d.reason}"
            seen_allowed += 1
        else:
            assert d.effect is Effect.FORBIDDEN, \
                f"单源关断未被拦：{rbac}/{agent}/{skill}/{op} → {d.effect} {d.reason}"
    assert seen_allowed == 1, f"放行组合应恰为 1 组（16 组正交），实际 {seen_allowed}"


def test_single_source_removal_each_fails():
    """「去掉任一源用例失败」：从全放行基线逐个关断每一源，逐一断言 FORBIDDEN。"""
    baseline = dict(rbac=True, agent=None, skill=None, op=OP_OK)
    assert _declare(**baseline).effect is Effect.CONFIRM_WRITE
    for name, off in (("rbac", False), ("agent", Effect.READ), ("skill", Effect.READ),
                      ("gf", OP_FORBIDDEN)):
        case = dict(baseline)
        case["rbac" if name == "gf" else name] = off
        if name == "gf":
            case["op"] = off
            case["rbac"] = True
        d = _declare(case["rbac"], case["agent"], case["skill"], case["op"])
        assert d.effect is Effect.FORBIDDEN, f"关断 {name} 源未被拦（reason={d.reason}）"


def test_agent_source_error_codes_distinguishable():
    """Agent 源与 Skill 源的错误码可区分（问题清单「每源独立失败返回不同错误码」）。"""
    d_agent = declare_effect(OP_OK, Effect.CONFIRM_WRITE, rbac_ok=True, agent_max=Effect.READ)
    assert d_agent.reason == "AGENT_CAP"
    d_skill = declare_effect(OP_OK, Effect.CONFIRM_WRITE, rbac_ok=True, skill_max=Effect.READ)
    assert d_skill.reason == "SKILL_CAP"
    d_rbac = declare_effect(OP_OK, Effect.CONFIRM_WRITE, rbac_ok=False)
    assert d_rbac.reason == "PERM_DENIED:rbac"
    d_gf = declare_effect(OP_FORBIDDEN, Effect.CONFIRM_WRITE, rbac_ok=True)
    assert d_gf.reason.startswith("GLOBAL_FORBIDDEN")
    d_ov = declare_effect(OP_OK, Effect.CONFIRM_WRITE, rbac_ok=True, overlay_max=Effect.READ)
    assert d_ov.reason == "OVERLAY_CAP"


def test_agent_not_active_forbidden_via_registry_capability():
    """agents.yaml 门禁：status≠active / 未登记 agent → FORBIDDEN（AGENT.NOT_ACTIVE 路径）。"""
    from ai.tools.registry import _agent_capability

    cap = _agent_capability("a3_project")  # 名册 active agent → 其 max_effect
    assert cap is not None and cap is not Effect.FORBIDDEN, "active agent 的能力上限不应为 FORBIDDEN"
    planned = [a["id"] for a in __import__("ai.agents_registry", fromlist=["load_agents"]).load_agents()
               if a["status"] != "active"]
    if planned:  # 名册存在非 active 条目时断言；全部 active 则跳过（名册现状决定）
        assert _agent_capability(planned[0]) is Effect.FORBIDDEN
    assert _agent_capability("ghost_agent_not_in_roster") is Effect.FORBIDDEN  # 未登记 → 拒
    assert _agent_capability("") is None  # 空 = 未启用该源（向后兼容）


@pytest.mark.parametrize("overlay", [Effect.READ, "READ"])
def test_overlay_narrows_but_not_a_fourth_source(overlay):
    """overlay 只降不升（D25 运行期收窄）：CONFIRM_WRITE 请求被 READ overlay 压为 FORBIDDEN？——

    不：overlay cap=READ 对 CONFIRM_WRITE 请求是「超 cap 即拒」（_cap_source fail-closed 语义，
    不是降档放行）。此处断言它与 cap 源同语义、且 reason 可区分（OVERLAY_CAP）。"""
    d = declare_effect(OP_OK, Effect.CONFIRM_WRITE, rbac_ok=True, overlay_max=overlay)
    assert d.effect is Effect.FORBIDDEN and d.reason == "OVERLAY_CAP"


def test_gates_orthogonal_to_sources():
    """两闸与四源正交：四源全过 + taint=3 → 压 CONFIRM_WRITE；data_class 超限 → FORBIDDEN。"""
    d = declare_effect(OP_OK, Effect.AUTO_WRITE, rbac_ok=True, taint=3)
    assert d.effect is Effect.CONFIRM_WRITE and d.reason == "TAINT_CAP:taint>=3→CONFIRM_WRITE"
    d2 = declare_effect(OP_OK, Effect.AUTO_WRITE, rbac_ok=True,
                        call_data_class=4, data_class_max=3)
    assert d2.effect is Effect.FORBIDDEN and d2.reason.startswith("DATA_CLASS")


def test_admission_resolve_strength_fail_closed():
    """admission 运行期判定（渠道→强度）：表内渠道取配置值；未登记渠道 not_admitted（fail-closed）。"""
    from ai.contracts import resolve_strength

    strength, accepts = resolve_strength("web_ui")
    assert strength == "explicit" and "write_intent" in accepts
    strength2, accepts2 = resolve_strength("channel_not_in_table")
    assert strength2 == "not_admitted" and accepts2 == []
