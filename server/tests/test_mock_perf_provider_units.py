"""mock-perf 确定性 provider 单测（PERF_DESIGN §7〔P8〕；离线，不依赖 DB/Valkey）。

覆盖：mode 开关的结构化禁用（生产不可引用）、候选替换、确定性输出（同输入同输出）、
可编程时延、故障注入 fail-closed、流式 delta 序列与首字真值。
DB/Valkey 依赖以 monkeypatch 隔离（记账失败不阻断主链是既有口径，这里直接替身）。
"""

import json

import pytest

from infra import llm_gateway as gw


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """隔离网关的外部依赖（kill switch/配额预检/记账），聚焦 provider 语义。"""
    async def _no_switch(tenant_id):  # noqa: ANN001
        return False

    async def _no_required(tenant_id, explicit):  # noqa: ANN001
        return None

    async def _no_record(**kw):  # noqa: ANN001
        return None

    monkeypatch.setattr(gw, "_kill_switch_active", _no_switch)
    monkeypatch.setattr(gw, "_required_serving", _no_required)
    monkeypatch.setattr(gw, "_record_llm_call", _no_record)


ROUTE = "chat.assistant"
KW = dict(tenant_id=0, kind="eval", route_key=ROUTE, user_content="客户公海的回收规则是什么",
          max_tokens=64, agent_id="a3_project")


@pytest.mark.asyncio
async def test_mode_off_reference_rejected(monkeypatch):
    """mode 关闭：mock 端点未登记，显式引用被拒（结构性生产禁用）。"""
    monkeypatch.delenv("NOVA_PERF_MODE", raising=False)
    with pytest.raises(gw.ContractError):
        await gw.chat_completion(endpoint_id="ep-mock-perf", **KW)


@pytest.mark.asyncio
async def test_mode_on_deterministic_and_capped(monkeypatch):
    """mode 开启：候选替换为 mock，同输入两次调用内容逐字节一致。"""
    monkeypatch.setenv("NOVA_PERF_MODE", "1")
    monkeypatch.setenv("MOCK_TTFT_MS", "1")
    monkeypatch.setenv("MOCK_TPOT_MS", "0")
    r1 = await gw.chat_completion(**KW)
    r2 = await gw.chat_completion(**KW)
    assert r1.endpoint_id == "ep-mock-perf"
    assert r1.content == r2.content  # 确定性
    assert r1.first_token_ms is not None and r1.first_token_ms >= 1
    assert r1.tokens_out >= 8  # _mock_answer 预算下限
    assert r1.evidence_tier == "smoke"  # kind=dev 端点 → 不进 G2/G3 证据（EVAL 口径）
    assert r1.cost == 0.0  # mock 不计费


@pytest.mark.asyncio
async def test_failure_injection_fail_closed(monkeypatch):
    """MOCK_FAILURE_RATE=1 → 全部注入故障，网关 fail-closed 不伪造成功。"""
    monkeypatch.setenv("NOVA_PERF_MODE", "1")
    monkeypatch.setenv("MOCK_FAILURE_RATE", "1")
    with pytest.raises(gw.LlmUnavailable):
        await gw.chat_completion(**KW)


@pytest.mark.asyncio
async def test_stream_deltas_with_first_token_truth(monkeypatch):
    """流式：逐 token delta（口径=infra/stream_metrics.tokenize）+ 末帧 final 汇总。"""
    monkeypatch.setenv("NOVA_PERF_MODE", "1")
    monkeypatch.setenv("MOCK_TTFT_MS", "1")
    monkeypatch.setenv("MOCK_TPOT_MS", "0")
    deltas, final = [], None
    async for frame in gw.stream_chat_completion(**{k: v for k, v in KW.items() if k not in ("max_tokens", "kind")}):
        if frame.get("final"):
            final = frame
        else:
            deltas.append(frame)
    assert deltas, "mock 流式必须产出 delta"
    assert final is not None
    assert final["content"] == "".join(d["delta"] for d in deltas)
    assert deltas[0]["first_token_ms"] is not None
    assert final["tokens_out"] == len(final["content"].split(" ")) or final["tokens_out"] >= 8
    # token 边界与口径同源：delta 拼接后按 tokenize 计数 == tokens_out
    from infra.stream_metrics import tokenize

    assert final["tokens_out"] == len(tokenize(final["content"]))


@pytest.mark.asyncio
async def test_stream_failure_before_first_delta(monkeypatch):
    """流式故障注入在首 delta 之前 → fail-closed（不允许「半截答复换端点」）。"""
    monkeypatch.setenv("NOVA_PERF_MODE", "1")
    monkeypatch.setenv("MOCK_FAILURE_RATE", "1")
    with pytest.raises(gw.LlmUnavailable):
        async for _ in gw.stream_chat_completion(**{k: v for k, v in KW.items() if k not in ("max_tokens", "kind")}):
            pass


def test_mock_answer_token_budget():
    """max_tokens 预算约束确定性答复的 token 上限。"""
    from infra import llm_mock_perf
    from infra.stream_metrics import tokenize

    body = llm_mock_perf.answer("测试", 12)
    assert len(tokenize(body)) <= 12
