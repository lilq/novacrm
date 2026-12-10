"""阶段 3.1/3.2 单测：治理上下文透传、三态开关、shadow 记账口径、对账过滤。

这些用例守的是**契约**而不是数字：切换 runner 框架时最容易悄悄丢的就是治理参数
（密级、截断、服务约束、技能版本、run 归因），而它们不体现在输出质量上。
"""
from __future__ import annotations

import pathlib
from types import SimpleNamespace

import pytest

from ai.runners.call_context import GatewayCallContext
from ai.runners.dispatch import backend_for, legacy_result_to_agent_result, resolve_backend
from ai.runtime import AcceptanceSpec, AgentId, AgentResult, RunContext, SkillRef, TaskCard

SERVER = pathlib.Path(__file__).resolve().parent.parent


def _ctx(**over) -> GatewayCallContext:
    base = dict(tenant_id=1, route_key="*.draft", agent_id="a5_bid", skill_version="v3",
                run_id=42, trace_id="t-1", call_data_class=3, state_truncated=True,
                require_serving="local", pool_wait_s=5.0, response_json=True,
                temperature=0.3, max_tokens=2500)
    base.update(over)
    return GatewayCallContext(**base)


def _run_ctx() -> RunContext:
    task = TaskCard(tenant_id=1, assignee=AgentId.A5, goal="g", skill=SkillRef(skill_id="bid.draft"),
                    acceptance=AcceptanceSpec(require_citations=True), trace_id="t-1")
    return RunContext(tenant_id=1, task=task, run_id=42)


def _llm_result(**over) -> SimpleNamespace:
    base = dict(content='{"content":"ok","citations":[{"field":"x","evidence":"y"}]}',
                endpoint_id="ep-1", model="m1", tokens_in=10, tokens_out=20,
                latency_ms=100, first_token_ms=90, cost=1.5, trace_id="t-1",
                degraded=False, degraded_reason=None, tool_calls=None, evidence_tier="production")
    base.update(over)
    return SimpleNamespace(**base)


# ── 三态开关 ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("flag,expected", [
    ("on", "on"), ("shadow", "shadow"), ("off", "off"),
    (True, "on"), (False, "off"), ("1", "on"), ("0", "off"),
])
def test_resolve_backend_from_flag(flag, expected):
    assert resolve_backend(flag, "off") == expected


def test_resolve_backend_flag_wins_over_env():
    # 平台默认开（env=on）时，租户级 flag=off 必须能回退——这是 is_flag_on「任一开即 on」的补丁
    assert resolve_backend("off", "on") == "off"
    assert resolve_backend(None, "on") == "on"
    assert resolve_backend(None, "bogus") == "off"


@pytest.mark.asyncio
async def test_backend_for_reads_flag_and_falls_back():
    async def reader(_tenant, key):
        assert key == "ff_runner_pydantic"
        return "shadow"

    assert await backend_for(1, flag_reader=reader) == "shadow"

    async def broken(_tenant, _key):
        raise RuntimeError("valkey down")

    # 开关读不到 → 回落环境默认（默认 off），不能把业务打挂
    assert await backend_for(1, flag_reader=broken) == "off"


# ── 治理上下文透传 ──────────────────────────────────────────────────────────

def test_chat_kwargs_carries_all_governance_fields():
    kw = _ctx().chat_kwargs()
    assert kw["call_data_class"] == 3
    assert kw["state_truncated"] is True
    assert kw["require_serving"] == "local"
    assert kw["skill_version"] == "v3"
    assert kw["run_id"] == 42
    assert kw["response_json"] is True
    assert kw["temperature"] == 0.3 and kw["max_tokens"] == 2500
    assert "kind" not in kw  # 未设置时不传，保持网关默认（business）


def test_chat_kwargs_includes_kind_for_shadow():
    assert _ctx(kind="shadow").chat_kwargs()["kind"] == "shadow"


def test_with_template_only_overrides_sampling():
    ctx = _ctx()
    derived = ctx.with_template(temperature=0.0, max_tokens=512)
    assert derived.temperature == 0.0 and derived.max_tokens == 512
    assert derived.call_data_class == ctx.call_data_class
    assert ctx.temperature == 0.3  # 原对象不被改写


@pytest.mark.asyncio
async def test_gateway_model_passes_same_kwargs(monkeypatch):
    """契约断言：两条路径落到网关的 kwargs 完全相同（比事后比记账数字更早暴露偏差）。"""
    import infra.llm_gateway as gw
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.models import ModelRequestParameters

    from ai.runners.pydantic_ai_model import GatewayModel

    captured: dict = {}

    async def fake(**kwargs):
        captured.update(kwargs)
        return _llm_result()

    monkeypatch.setattr(gw, "chat_completion", fake)
    ctx = _ctx()
    model = GatewayModel(ctx)
    await model.request([ModelRequest(parts=[UserPromptPart("hi")])], None, ModelRequestParameters())

    expect = ctx.chat_kwargs()
    for key, value in expect.items():
        assert captured[key] == value, f"{key} 未透传（网关收到 {captured.get(key)!r}）"
    assert captured["messages"]  # 走的是 messages 形态
    assert model.last_result is not None


@pytest.mark.asyncio
async def test_runner_fills_observability_and_degraded(monkeypatch):
    import infra.llm_gateway as gw
    from ai.runners.pydantic_ai_model import GatewayModel
    from ai.runners.pydantic_ai_runner import PydanticAIRunner

    async def fake(**kwargs):
        return _llm_result(degraded=True, tokens_in=7, tokens_out=9, latency_ms=123)

    monkeypatch.setattr(gw, "chat_completion", fake)
    model = GatewayModel(_ctx())
    runner = PydanticAIRunner("a5_bid", system_prompt="SYS", model=model, required_fields=["content"])
    res = await runner.run(SkillRef(skill_id="bid.draft"), _run_ctx())

    assert res.ok is True
    assert res.degraded is True                     # 不再写死 False
    assert res.endpoint_id == "ep-1" and res.model == "m1"
    assert res.tokens_in == 7 and res.tokens_out == 9
    assert res.latency_ms == 123 and res.evidence_tier == "production"
    # 降级必须打折置信度（0.6*1 + 0.4*1) * 0.7 = 0.7
    assert res.confidence == 0.7


# ── run_skill 三态 ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_run_skill_off_uses_legacy_only(monkeypatch):
    import infra.llm_gateway as gw
    from ai.runners import dispatch

    calls: list[dict] = []

    async def fake(**kwargs):
        calls.append(kwargs)
        return _llm_result()

    monkeypatch.setattr(gw, "chat_completion", fake)
    ctx = _ctx()
    res = await dispatch.run_skill(call=ctx, system="SYS", user_content="U", skill_id="bid.draft",
                                   run_ctx=_run_ctx(), backend="off")
    assert len(calls) == 1 and calls[0]["system"] == "SYS" and calls[0]["user_content"] == "U"
    assert res.endpoint_id == "ep-1" and res.citations


@pytest.mark.asyncio
async def test_run_skill_shadow_dual_runs_and_records(monkeypatch):
    import infra.llm_gateway as gw
    from ai.runners import dispatch

    seen: list[dict] = []

    async def fake(**kwargs):
        seen.append(kwargs)
        return _llm_result()

    monkeypatch.setattr(gw, "chat_completion", fake)
    pairs: list[tuple[AgentResult, AgentResult]] = []

    async def sink(primary, shadow):
        pairs.append((primary, shadow))

    res = await dispatch.run_skill(call=_ctx(), system="SYS", user_content="U", skill_id="bid.draft",
                                   run_ctx=_run_ctx(), backend="shadow", shadow_sink=sink)
    # 一次 legacy（system/user_content）+ 一次 shadow（messages 形态、kind=shadow）
    assert len(seen) == 2
    assert seen[0]["system"] == "SYS" and "messages" not in seen[0]
    assert seen[1]["kind"] == "shadow" and "messages" in seen[1]
    assert len(pairs) == 1
    assert res.content  # 对外返回的是 legacy 结果


def test_legacy_result_mapping():
    res = legacy_result_to_agent_result(_llm_result(), agent_id="a5_bid", trace_id="t-1")
    assert res.ok is True and res.endpoint_id == "ep-1" and res.cost == 1.5
    assert res.tokens_in == 10 and res.latency_ms == 100


# ── 记账口径（阶段 3.2）──────────────────────────────────────────────────────

def test_reconcile_only_counts_business_calls():
    """对账必须只聚合 kind='business'：shadow/eval/judge 走平台池，不得污染租户额度。"""
    src = (SERVER / "infra" / "quota.py").read_text(encoding="utf-8")
    assert "AND kind = 'business'" in src


def test_shadow_pair_table_has_no_token_columns():
    """对比表只存指针与差异——tokens/成本的事实源只能是 llm_calls（避免双份账本）。"""
    from ai.ledger import AiRunnerShadowPair

    cols = set(AiRunnerShadowPair.__table__.columns.keys())
    assert {"verdict", "field_diff", "legacy_call_id", "shadow_call_id"} <= cols
    assert not ({"tokens_in", "tokens_out", "cost_num"} & cols)
