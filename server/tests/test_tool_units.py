"""I4 工具层单测：Tool Registry 契约项（超时/拉黑/幂等降级/大结果落盘/参数回执）+ rbac + M0 关键词兜底与验收。

全部确定性断言（红线/契约用例不依赖 LLM 与外部服务；valkey 不可达走已声明的降级路径）。
"""
from __future__ import annotations

import asyncio
import os

import pytest

from ai.copilot import _grounded, _keyword_classify, _verify_intents
from ai.policy.kernel import Effect
from ai.policy.rbac import has as rbac_has
from ai.tools.registry import (ToolBadArgs, ToolBlacklisted, ToolBusy, ToolCallContext,
                               ToolPermDenied, ToolTimeout, ToolUpstream,
                               ToolRegistry, get_registry)


class _NoValkey:
    """单测环境注入即时失败的 valkey stub：验证「缓存不可用→幂等降级继续」路径，不卡网络。"""

    async def get(self, k):
        raise ConnectionError("unit-test: valkey disabled")

    async def set(self, k, v, ex=None):
        raise ConnectionError("unit-test: valkey disabled")


@pytest.fixture(autouse=True)
def _stub_valkey(monkeypatch):
    import ai.tools.registry as reg_mod

    monkeypatch.setattr(reg_mod, "get_valkey", lambda: _NoValkey())


def _ctx(perms: dict | None = None, scope: int = 3, **kw) -> ToolCallContext:
    # run_id 每次唯一：DB 幂等账本按 run_id 隔离，复用 1 会让不同用例互相重放
    from infra.snowflake import new_id

    from ai.contracts import load_tool_registry

    all_tools = frozenset(e["id"] for e in load_tool_registry())
    base = dict(
        run_id=new_id(), tenant_id=1, user_id=1,
        permissions=perms if perms is not None else {"crm": ["read", "write"]},
        caller_tokens=["p:t:1"], data_scope=scope,
        # 判定内核必填面（tool-and-proposal.md §4）：档案/技能/密级均有确切输入
        profile_present=True, profile_status="active", profile_tools=all_tools,
        profile_max_effect=Effect.AUTO_WRITE,
        skill_present=True, skill_status="active", skill_tools=set(all_tools),
        skill_max_effect=Effect.AUTO_WRITE,
        data_class=2, endpoint_max_class=3,
    )
    base.update(kw)
    return ToolCallContext(**base)


# ---------------- 契约注册表 ----------------

def test_skill_tools_allow_blocks_unlisted_tool():
    """skill.tools_allow 非空 = 白名单：Plan/确认执行不得绕过技能声明调用其它工具。"""
    reg = ToolRegistry()

    async def fake(ctx, args):
        return {"ok": True}

    reg.register_handler("crm.task.create", fake)
    ctx = _ctx(scope=3)
    ctx.skill_tools_allow = {"crm.lead.create"}
    with pytest.raises(ToolPermDenied, match="TOOL_NOT_ALLOWED"):
        asyncio.run(reg.call(ctx, "crm.task.create", {}))


def test_registry_loaded_and_specs_full_fields():
    reg = get_registry()
    specs = {s["id"]: s for s in reg.list_specs()}
    assert set(specs) >= {"crm.task.create", "crm.activity.create", "crm.opportunity.update"}
    l1_ops = {"crm.task.create"}  # 首个 L1 试点（设计 §5.10 CW→L1，2026-11-27 拍板；G2 五条把关）
    # 派生层豁免（设计 v2.2 §6.13 / ADR-046）：ai.derived.write 只写 AI 自己的结论表（不触碰
    # 业务字段、可重算、不需撤销），红线约束的是「业务写自动化」——派生写不属于该面
    derived_exempt = {"ai.derived.write"}
    for s in specs.values():
        # 红线（ADR-005，I1「不开 AUTO_WRITE」）按试点面收窄表达：除已过 GATE-2 的 L1 试点 op 外，
        # 注册表任何工具都不得是 AUTO_WRITE（新开 L1 域必须走「试点评估 + auto_write.yaml 白名单 + 名册升级」程序）
        if s["id"] not in l1_ops | derived_exempt:
            assert s["effect"] in ("CONFIRM_WRITE", "READ"), s["id"]
        assert s["idempotency"].get("key") == "run_id+tool+args_hash"
        if s["effect"] == "CONFIRM_WRITE":
            assert s["timeout_ms"] == 30000            # 工具默认 30s
            # B-W02 起 CW 工具跨域（approval.write/bid.write/config.write…）——断言「域.写动作」词表形态
            domain, _, action = s["required_permission"].partition(".")
            assert domain and action in ("write",), s["id"]
        else:  # READ 工具：不得借只读之名拿到写档——上限（契约 C-01 字段）也必须是 READ
            assert s["effect_source"] == "code", s["id"]
    # I7 AI 问数：只读查询工具已登记（sql.ro_query，TOOLS §7 的权威命名）
    assert specs["sql.ro_query"]["effect"] == "READ"
    from ai.contracts import load_tool_registry

    contract = {e["id"]: e for e in load_tool_registry()}
    assert contract["sql.ro_query"]["max_effect_cap"] == "READ"
    from ai.contracts import EFFECT_ORDER

    for tid, entry in contract.items():  # 任何工具的声明档都不得超过其上限（风险序）
        cap = entry["max_effect_cap"]
        assert cap is None or EFFECT_ORDER[entry["effect"]] <= EFFECT_ORDER[cap], tid


# ---------------- rbac ----------------

def test_rbac_matrix():
    assert rbac_has({"*": ["*"]}, "crm.write")
    assert rbac_has({"crm": ["read", "write"]}, "crm.write")
    assert not rbac_has({"crm": ["read"]}, "crm.write")
    assert not rbac_has({"report": ["read"]}, "crm.write")
    assert rbac_has({}, "")  # 无权限要求的工具放行


def test_decide_denies_without_permission():
    reg = ToolRegistry()
    reg.load()
    spec = reg.get("crm.task.create")
    d = reg.decide(_ctx(perms={"report": ["read"]}), spec)
    assert not d.allowed and d.reason == "PERMISSION_DENIED"


def test_decide_skill_cap_blocks_more_autonomous_tool():
    """skill 上限按风险序收窄：READ < CONFIRM_WRITE < AUTO_WRITE < FORBIDDEN。

    关键回归（2026-12-05）：旧序把 AUTO_WRITE 排在 CONFIRM_WRITE 前，导致
    cap=CONFIRM_WRITE 的技能/Agent **放行 AUTO_WRITE**（自动写越权），
    而 cap=AUTO_WRITE 反而拒绝 CONFIRM_WRITE 工具（功能不可用）。"""
    reg = ToolRegistry()
    reg.load()
    spec_cw = reg.get("crm.activity.create")  # CONFIRM_WRITE
    spec_aw = reg.get("crm.task.create")      # AUTO_WRITE（L1 试点）

    def _ctx_with(cap: Effect) -> ToolCallContext:
        return _ctx(perms={"crm": ["write"]}, skill_max_effect=cap)

    # READ cap：任何写档都拒
    for s in (spec_cw, spec_aw):
        d = reg.decide(_ctx_with(Effect.READ), s)
        assert not d.allowed and d.reason == "SKILL_CAP"
    # CONFIRM_WRITE cap：允许 CW（人确认写），拒绝 AW（自动写）
    assert reg.decide(_ctx_with(Effect.CONFIRM_WRITE), spec_cw).allowed
    d_aw = reg.decide(_ctx_with(Effect.CONFIRM_WRITE), spec_aw)
    assert not d_aw.allowed and d_aw.reason == "SKILL_CAP", "CW cap 不得放行 AUTO_WRITE"
    # AUTO_WRITE cap：允许 CW 与 AW
    assert reg.decide(_ctx_with(Effect.AUTO_WRITE), spec_cw).allowed
    assert reg.decide(_ctx_with(Effect.AUTO_WRITE), spec_aw).allowed
    # 无 cap / 恰等声明档：放行
    assert reg.decide(_ctx(), spec_cw).allowed
    assert reg.decide(_ctx(), spec_aw).allowed


def test_agent_cap_cw_does_not_allow_auto_write():
    """Agent 能力源同样按风险序：a1_lead(CW) 不得执行 AUTO_WRITE；a3_project(AW) 可执行 CW/AW。"""
    reg = ToolRegistry()
    reg.load()
    spec_aw = reg.get("crm.task.create")
    ctx_cw = _ctx(perms={"crm": ["write"]}, profile_max_effect=Effect.CONFIRM_WRITE)
    d = reg.decide(ctx_cw, spec_aw)
    assert not d.allowed and d.reason == "AGENT_CAP"
    ctx_aw = _ctx(perms={"crm": ["write"]}, profile_max_effect=Effect.AUTO_WRITE)
    assert reg.decide(ctx_aw, spec_aw).allowed
    assert reg.decide(ctx_aw, reg.get("crm.activity.create")).allowed
    # 名册真实消费：a1_lead 未声明 crm.task.create → PROFILE_TOOL（§4.3 先于上限判定）
    roster_ctx = _ctx(perms={"crm": ["write"]}, profile_present=None,
                      profile_tools=None, profile_max_effect=None, agent_id="a1_lead")
    assert reg.decide(roster_ctx, spec_aw).reason == "PROFILE_TOOL"


async def _noop(ctx, args):
    return {"task_id": "1"}


def test_call_blocked_when_skill_cap_read():
    """端到端（call 层）：cap=READ 下执行写工具 → ToolPermDenied，不落 handler。"""
    reg = ToolRegistry()
    reg.load()
    reg.register_handler("crm.task.create", _noop)
    ctx = _ctx(perms={"crm": ["write"]}, skill_max_effect=Effect.READ)
    with pytest.raises(ToolPermDenied) as ei:
        asyncio.run(reg.call(ctx, "crm.task.create", {"title": "t"}))
    assert "SKILL_CAP" in str(ei.value)


# ---------------- 执行契约 ----------------

def _fresh_registry(handler) -> ToolRegistry:
    reg = ToolRegistry()
    reg.load()
    reg.register_handler("crm.task.create", handler)
    return reg


def test_bad_args_readable_receipt():
    reg = _fresh_registry(lambda ctx, args: {"task_id": "1"})
    with pytest.raises(ToolBadArgs) as ei:
        asyncio.run(reg.call(_ctx(), "crm.task.create", {"description": "缺 title"}))
    assert "title" in str(ei.value)
    with pytest.raises(ToolBadArgs):
        asyncio.run(reg.call(_ctx(), "crm.task.create", {"title": "x", "unknown_field": 1}))


def test_perm_denied_not_counted_not_retried():
    async def deny(ctx, args):
        raise ToolPermDenied("商机不在数据范围内")
    reg = _fresh_registry(deny)
    ctx = _ctx(scope=1)
    for _ in range(6):  # 连续 6 次（超过拉黑阈值）也不应进入失败计数——§4.3 权限拒绝是正确行为
        with pytest.raises(ToolPermDenied):
            asyncio.run(reg.call(ctx, "crm.task.create", {"title": "t"}))
    assert ctx.fail_counts.get("crm.task.create", 0) == 0
    assert "crm.task.create" not in ctx.blacklisted


def test_timeout_contract_30s_configurable():
    async def slow(ctx, args):
        await asyncio.sleep(1.0)
        return {"task_id": "1"}
    reg = _fresh_registry(slow)
    reg._tools["crm.task.create"].timeout_ms = 300
    with pytest.raises(ToolTimeout) as ei:
        asyncio.run(reg.call(_ctx(), "crm.task.create", {"title": "t"}))
    assert "300" in str(ei.value)


def test_consecutive_fail_blacklists_tool_for_run():
    async def boom(ctx, args):
        raise RuntimeError("上游炸了")
    reg = _fresh_registry(boom)
    ctx = _ctx()
    for i in range(5):
        with pytest.raises(ToolUpstream):
            asyncio.run(reg.call(ctx, "crm.task.create", {"title": f"t{i}"}))
    assert "crm.task.create" in ctx.blacklisted
    with pytest.raises(ToolBlacklisted):
        asyncio.run(reg.call(ctx, "crm.task.create", {"title": "again"}))


def test_args_normalize_and_type_fail_closed():
    """参数归一与 fail-closed：整数串→整数、'false'→False；缺失/非法类型不落到业务层。"""
    reg = ToolRegistry()
    reg.load()
    seen: dict = {}

    async def fake(ctx, args):
        seen.update(args)
        return {"flag_key": args["flag_key"], "enabled": args["enabled"]}

    reg.register_handler("config.write", fake)
    ctx = _ctx(perms={"config": ["write"]})
    out = asyncio.run(reg.call(ctx, "config.write", {"flag_key": "ff_rag", "enabled": "false"}))
    assert out["enabled"] is False and seen["enabled"] is False, "布尔串必须归一，否则 bool('false')=True"
    with pytest.raises(ToolBadArgs):
        asyncio.run(reg.call(ctx, "config.write", {"flag_key": "ff_rag"}))
    with pytest.raises(ToolBadArgs):
        asyncio.run(reg.call(ctx, "config.write", {"flag_key": "ff_rag", "enabled": "yes"}))
    # 整数声明收到数字串 → 归一后进入 handler
    reg2 = ToolRegistry()
    reg2.load()

    async def fake2(ctx, args):
        seen.update(args)
        return {"activity_id": "1"}

    reg2.register_handler("crm.activity.create", fake2)
    ctx_crm = _ctx()  # 默认权限含 crm.read/write
    asyncio.run(reg2.call(ctx_crm, "crm.activity.create", {
        "activity_type": "2", "activity_type_id": "123", "content": "跟进"}))
    assert seen["activity_type"] == 2 and seen["activity_type_id"] == 123


def test_overlay_deny_and_cap_applied_at_call():
    """D25：overlay 的 tools.deny 与 max_effect 在执行入口同样生效（不只提案判定）。"""
    reg = _fresh_registry(_noop)
    ctx = _ctx()
    ctx.overlay_deny_tools = {"crm.task.create"}
    with pytest.raises(ToolPermDenied, match="TENANT_TOOL"):
        asyncio.run(reg.call(ctx, "crm.task.create", {"title": "t"}))
    ctx2 = _ctx()
    ctx2.overlay_max = Effect.READ
    with pytest.raises(ToolPermDenied, match="TENANT_CAP"):
        asyncio.run(reg.call(ctx2, "crm.task.create", {"title": "t"}))


def test_taint_downgrade_never_auto_executes():
    """污点闸：taint≥3 把 AUTO_WRITE 压到 CONFIRM_WRITE 后，L1 自动执行必须回落到人确认。"""
    calls: list[dict] = []

    async def fake(ctx, args):
        calls.append(dict(args))
        return {"task_id": "1"}

    reg = _fresh_registry(fake)  # crm.task.create 声明档 AUTO_WRITE
    ctx = _ctx()
    ctx.taint = 3
    with pytest.raises(ToolPermDenied, match="不得自动执行"):
        asyncio.run(reg.call(ctx, "crm.task.create", {"title": "t"}, require_auto_write=True))
    assert calls == [], "压档后不得自动执行"
    # 人确认原语：显式按 CONFIRM_WRITE 请求 → 允许执行
    asyncio.run(reg.call(ctx, "crm.task.create", {"title": "t"},
                         requested_effect=Effect.CONFIRM_WRITE))
    assert calls == [{"title": "t"}]


def test_handler_tool_error_not_wrapped_as_upstream():
    """handler 抛 ToolBadArgs 必须保持 422 语义，不能被包装成 TOOL.UPSTREAM_ERROR（502）。"""
    async def bad(ctx, args):
        raise ToolBadArgs("参数不合法")

    reg = _fresh_registry(bad)
    with pytest.raises(ToolBadArgs):
        asyncio.run(reg.call(_ctx(), "crm.task.create", {"title": "t"}))


def test_read_field_policies_hidden_masked():
    """D4 字段治理：READ 结果按 field_policies 统一执行 hidden/masked（模型看不到原值）。"""
    reg = ToolRegistry()
    reg.load()

    async def fake(ctx, args):
        return {"items": [{"project_name": "秘密项目", "intent_amount": 123456, "status": 1}]}

    reg.register_handler("crm.lead.read", fake)
    reg._tools["crm.lead.read"].field_policies = {
        "project_name": "hidden", "intent_amount": "masked", "status": "visible"}
    out = asyncio.run(reg.call(_ctx(perms={"crm": ["read"]}), "crm.lead.read", {}))
    item = out["items"][0]
    assert "project_name" not in item
    assert item["intent_amount"] == 120000.0
    assert item["status"] == 1


def test_concurrency_lock_busy_fails_closed(monkeypatch):
    """concurrency.lock_scope 生效：锁被占用 → TOOL.BUSY（可重试），不执行 handler。"""
    import ai.tools.registry as reg_mod

    class _Locked:
        async def set(self, *a, **kw):
            return False

        async def eval(self, *a, **kw):
            return 0

        async def delete(self, *a, **kw):
            return 0

    calls: list = []

    async def fake(ctx, args):
        calls.append(args)
        return {"task_id": "1"}

    reg = _fresh_registry(fake)
    reg._tools["crm.task.create"].concurrency = {"lock_scope": "tenant", "wait_ms": 0}
    monkeypatch.setattr(reg_mod, "get_valkey", lambda: _Locked())
    with pytest.raises(ToolBusy, match="锁被占用"):
        asyncio.run(reg.call(_ctx(), "crm.task.create", {"title": "t"}))
    assert calls == []


def test_large_result_spills_to_disk_with_summary():
    async def huge(ctx, args):
        return {"blob": "字" * 60_000}
    reg = _fresh_registry(huge)
    out = asyncio.run(reg.call(_ctx(), "crm.task.create", {"title": "t"}))
    assert out["truncated"] is True
    assert len(out["summary"]) <= 600
    assert out["chars"] > 50_000
    assert out["file_ref"].startswith(os.path.join("var", "large_results"))
    assert os.path.exists(out["file_ref"])
    os.remove(out["file_ref"])  # 测试产物清理


# ---------------- M0 关键词兜底（分类器不可用时的双保险） ----------------

def test_keyword_classify_task_with_deadline():
    intents = _keyword_classify("给客户建个任务：下周三前提交技术方案，截止2026-11-25", None)
    assert len(intents) == 1 and intents[0]["tool_id"] == "crm.task.create"
    assert intents[0]["args"]["deadline"].startswith("2026-11-25")
    assert intents[0]["evidence"] in "给客户建个任务：下周三前提交技术方案，截止2026-11-25"


def test_keyword_classify_activity_needs_context():
    assert _keyword_classify("今天回访了客户聊了很久", None) == []  # 无对象上下文不瞎猜
    its = _keyword_classify("今天回访了客户聊了很久", {"activity_type": 2, "activity_type_id": 123})
    assert its and its[0]["tool_id"] == "crm.activity.create"


def test_keyword_classify_opp_update_needs_opp():
    its = _keyword_classify("把这个商机的开标时间要素补全", {"opp_id": 77})
    assert its and its[0]["tool_id"] == "crm.opportunity.update" and its[0]["args"]["opp_id"] == 77
    assert _keyword_classify("把这个商机的开标时间要素补全", None) == []


def test_verify_intents_citations_and_grounding():
    text = "中标金额 800 万元，给 E2E 客户建档"
    # citations 为空 → 不合格
    assert _verify_intents([{"tool_id": "crm.task.create", "args": {"title": "x"}, "evidence": ""}], text, {"crm.task.create"}, None)
    # evidence 不在原文 → 不合格
    assert _verify_intents([{"tool_id": "crm.task.create", "args": {"title": "x"}, "evidence": "这段不存在"}], text, {"crm.task.create"}, None)
    # 涉金额 grounding：args 里编造金额 → 不合格
    problems = _verify_intents(
        [{"tool_id": "crm.opportunity.update", "args": {"opp_id": 1, "estimate_amount": 999}, "evidence": "中标金额"}],
        text, {"crm.opportunity.update"}, {"opp_id": 1})
    assert any("estimate_amount" in p for p in problems)
    # 合规样例通过
    ok = _verify_intents(
        [{"tool_id": "crm.task.create", "args": {"title": "给 E2E 客户建档"}, "evidence": "给 E2E 客户建档"}],
        text, {"crm.task.create"}, None)
    assert ok == []


def test_grounded_paraphrase_vs_fabrication():
    """回归（PC 实测暴露）：title 提炼型字段的接地判定——词面重叠放行合理提炼，拦住编造实体。"""
    text = "帮会展中心幕墙项目建个任务：本周五前提交深化方案初稿，截止2026-11-27"
    # 合理提炼（词序重排/省略）：词面重叠 ≥0.6 → 接地
    assert _grounded("提交深化方案初稿", text, set())
    assert _grounded("会展中心幕墙项目提交深化方案初稿", text, set())
    # 编造实体（原文没有的项目名/数字）→ 不接地
    assert not _grounded("滨江产业园幕墙项目提交方案", text, set())
    assert not _grounded("截止2027-01-15提交方案", text, set())
    # 逐字/上下文仍最优先
    assert _grounded("会展中心幕墙项目", text, {"会展中心幕墙项目"})
    assert _grounded("任意值", text, {"任意值"})
