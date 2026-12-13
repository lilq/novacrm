"""mock-perf 确定性 provider（PERF_DESIGN §7〔P8〕；独立模块——网关主文件受大小棘轮约束）。

目的：性能基线钉在代码版本上而不是模型版本上——压测不烧真实配额、同输入同输出、
时延曲线可编程（MOCK_TTFT_MS / MOCK_TPOT_MS / MOCK_FAILURE_RATE / MOCK_MAX_CONCURRENCY），
e1 流量突变与级联注入在纯 mock 下即可复现。token 边界与压测口径同源
（`infra/stream_metrics.tokenize`——口径单一事实源〔P6〕）。

**生产禁用是结构性的**：provider 不经 `ai/config/model_endpoints.yaml` 登记（G0-6 发布
扫描面之外），仅当 `NOVA_PERF_MODE=1` 时由网关以本模块合成的端点整体替换候选；mode 关闭时
任何引用都会被网关按「未登记 endpoint_id」拒（fail-closed）。kind=dev → evidence_tier=smoke，
不进 G2/G3 证据（AI_EVAL 口径）；cost=0 不计费。

口径来源：《Agent 性能测试实战 30 讲》配套资产仓库 mock_provider 思想，实现为本仓重写
（PERF_DESIGN §3 许可证边界〔P2〕）。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time

# 注意：本模块被 infra.llm_gateway 顶层导入——网关符号一律延迟导入（含 LlmUnavailable），
# 避免循环依赖。

_INTENTS = ("公海", "商机推进", "投标", "合同", "回款", "任务", "检索", "问数")


def enabled() -> bool:
    """NOVA_PERF_MODE=1 时网关整体替换候选为 mock 端点（其余取值一律视为关闭）。"""
    return os.environ.get("NOVA_PERF_MODE") == "1"


def endpoint() -> dict:
    """合成 mock 端点（不入登记表——生产禁用的结构性保证）。"""
    return {
        "endpoint_id": "ep-mock-perf",
        "model": "mock-perf-deterministic",
        "provider": "mock-perf",
        "serving": "mock",
        "kind": "dev",
        "status": "active",
        "data_class_max": 4,
        "max_concurrency": int(os.environ.get("MOCK_MAX_CONCURRENCY", "64") or 64),
    }


def _intent(system: str, user_content: str, messages: list[dict] | None) -> str:
    """确定性意图词（同输入同输出——哈希取词，不依赖时间/随机数）。"""
    text = json.dumps({"m": messages or [], "s": system, "u": user_content},
                      ensure_ascii=False, sort_keys=True)
    return _INTENTS[int(hashlib.sha256(text.encode()).hexdigest(), 16) % len(_INTENTS)]


def _failure(sample_text: str) -> bool:
    """确定性故障注入（MOCK_FAILURE_RATE∈[0,1)；按样本哈希判定——同输入同结果）。"""
    rate = float(os.environ.get("MOCK_FAILURE_RATE", "0") or 0)
    if rate <= 0:
        return False
    return (int(hashlib.sha256(sample_text.encode()).hexdigest(), 16) % 10000) < int(rate * 10000)


def _profile() -> tuple[float, float]:
    """（TTFT ms, TPOT ms）可编程时延曲线。"""
    return (float(os.environ.get("MOCK_TTFT_MS", "200") or 200),
            float(os.environ.get("MOCK_TPOT_MS", "20") or 20))


def answer(user_text: str, max_tokens: int) -> str:
    """确定性答复文本：token 数受 max_tokens 预算约束（边界=口径单一事实源 tokenize）。"""
    from .stream_metrics import tokenize

    body = (f"（mock-perf 确定性答复）已按规则识别意图「{_intent('', user_text, None)}」，"
            "以下为用于性能基线复现的固定结构化答复：客户公海回收 30 天，"
            "商机推进需审批留痕，投标申请限销售线发起，回款逾期 7 天生成催收。")
    tokens = tokenize(body)
    budget = max(8, min(int(max_tokens or 64), 64))
    return "".join(tokens[:budget]) if len(tokens) > budget else body


def _tokens_in(system: str, user_content: str, messages: list[dict] | None) -> int:
    from .stream_metrics import tokenize

    return len(tokenize(json.dumps({"m": messages or [], "s": system, "u": user_content},
                                   ensure_ascii=False, sort_keys=True)))


async def chat_call(*, gateway, tenant_id: int, endpoint_id: str, model: str,
                    messages: list[dict] | None, system: str, user_content: str,
                    max_tokens: int, run_id: int | None, route_key: str | None,
                    trace_id: str | None, kind: str, state_truncated: bool | None,
                    degraded: bool, degraded_reason: str | None,
                    call_data_class: int | None):
    """mock 非流式：确定性文本 + 可编程时延 + 故障注入 + llm_calls 记账（经网关记账函数）。"""
    from .stream_metrics import tokenize

    run_id = run_id or gateway.new_id()
    sample = f"{messages or []}{system}{user_content}"
    if _failure(sample):
        from .llm_gateway import LlmUnavailable

        raise LlmUnavailable("mock-perf 注入故障（MOCK_FAILURE_RATE 命中，确定性）")
    ttft_ms, tpot_ms = _profile()
    t0 = time.perf_counter()
    await asyncio.sleep(ttft_ms / 1000)
    content = answer(user_content, max_tokens)
    tokens_out = len(tokenize(content))
    tokens_in = _tokens_in(system, user_content, messages)
    stream_spend = (tokens_out - 1) * tpot_ms / 1000
    if stream_spend > 0:
        await asyncio.sleep(stream_spend)
    latency_ms = int((time.perf_counter() - t0) * 1000)
    await gateway._record_llm_call(
        tenant_id=tenant_id, run_id=run_id, endpoint_id=endpoint_id, model=model,
        kind=kind, cost_pool=("tenant" if kind == "business" else "platform"),
        tokens_in=tokens_in, tokens_out=tokens_out, latency_ms=latency_ms,
        first_token_ms=int(ttft_ms), state_truncated=state_truncated,
        route_key=route_key, cost_num=0.0, rate_version=None,
        trace_id=trace_id, call_data_class=call_data_class or 2,
        degraded=degraded, degraded_reason=degraded_reason,
        interrupted=False, delivered_chars=len(content),
    )
    return gateway.LlmResult(
        content=content, run_id=run_id, endpoint_id=endpoint_id, model=model,
        tokens_in=tokens_in, tokens_out=tokens_out, latency_ms=latency_ms,
        first_token_ms=int(ttft_ms), cost=0.0, trace_id=trace_id,
        degraded=degraded, degraded_reason=degraded_reason, tool_calls=None,
        evidence_tier="smoke",
    )


async def stream_frames(*, gateway, tenant_id: int, endpoint_id: str, model: str,
                        messages: list[dict] | None, system: str, user_content: str,
                        max_tokens: int, run_id: int, route_key: str, trace_id: str,
                        call_data_class: int, pool: str):
    """mock 流式：逐 token delta（口径=tokenize）+ 末帧 final 汇总；故障注入在首 delta 之前。"""
    from . import metrics as _metrics
    from .stream_metrics import tokenize

    sample = f"{messages or []}{system}{user_content}"
    if _failure(sample):
        from .llm_gateway import LlmUnavailable

        raise LlmUnavailable("mock-perf 注入故障（MOCK_FAILURE_RATE 命中，确定性）")
    ttft_ms, tpot_ms = _profile()
    t0 = time.perf_counter()
    await asyncio.sleep(ttft_ms / 1000)
    content = answer(user_content, max_tokens)
    toks = tokenize(content)
    tokens_in = _tokens_in(system, user_content, messages)
    tokens_out = len(toks)
    first_token_ms = None
    chunks: list[str] = []
    for tk in toks:
        if first_token_ms is None:
            first_token_ms = int((time.perf_counter() - t0) * 1000)
        chunks.append(tk)
        yield {"run_id": run_id, "delta": tk, "endpoint_id": endpoint_id, "model": model,
               "first_token_ms": first_token_ms, "trace_id": trace_id}
        if tpot_ms > 0:
            await asyncio.sleep(tpot_ms / 1000)
    latency_ms = int((time.perf_counter() - t0) * 1000)
    _metrics.FIRST_TOKEN.observe((first_token_ms or latency_ms) / 1000, pool)
    kind = gateway._default_kind()
    await gateway._record_llm_call(
        tenant_id=tenant_id, run_id=run_id, endpoint_id=endpoint_id, model=model,
        kind=kind, cost_pool=("tenant" if kind == "business" else "platform"),
        tokens_in=tokens_in, tokens_out=tokens_out,
        latency_ms=latency_ms, first_token_ms=first_token_ms, state_truncated=False,
        route_key=route_key, cost_num=0.0, rate_version=None,
        trace_id=trace_id, call_data_class=call_data_class,
        degraded=False, degraded_reason=None,
        interrupted=False, delivered_chars=len("".join(chunks)),
    )
    yield {"run_id": run_id, "final": True, "content": "".join(chunks),
           "tokens_in": tokens_in, "tokens_out": tokens_out, "cost": 0.0,
           "latency_ms": latency_ms, "first_token_ms": first_token_ms,
           "endpoint_id": endpoint_id, "model": model, "trace_id": trace_id,
           "tool_calls": None, "degraded": False, "degraded_reason": None}
