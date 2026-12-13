"""LLM 非流式 HTTP 调用 + 重试 + 记账（从 llm_gateway._chat_call 迁出——文件大小棘轮）。

语义与原位实现逐行等价；网关内符号（记账/观测/模板参数/LlmResult）经模块动态解析
（`infra.llm_gateway` 属性查找）——tests monkeypatch gw._record_llm_call 等 patch 面不变。
重试契约（TOOLS §8.3）：429/读超时指数退避 ≤3 次；连接拒绝不重试（快速降级）。
HM5/HM6/HM9：每次 attempt / 装配指纹 / 非流式记账参数经 gw 观测链路落账。
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from typing import Any

import httpx

from . import llm_mock_perf
from . import llm_mock_perf  # noqa: F401
from .snowflake import new_id  # noqa: F401 —— 类型/异常经网关单一事实源
from .snowflake import new_id


def _gw():
    import importlib

    return importlib.import_module("infra.llm_gateway")


async def chat_call(*, tenant_id: int, ep: dict, endpoint_id: str, base: str, model: str,
                     system: str, user_content: str, temperature: float, max_tokens: int,
                     response_json: bool, agent_id: str, skill_version: str,
                     messages: list[dict] | None = None, tools: list[dict] | None = None,
                     tool_choice: str | dict | None = None,
                     run_id: int | None, state_truncated: bool | None = None,
                     route_key: str | None = None,
                     trace_id: str | None = None, kind: str = "business",
                     call_data_class: int | None = None,
                     degraded: bool = False, degraded_reason: str | None = None) -> "LlmResult":
    """实际 HTTP 调用 + 重试 + 记账（原 chat_completion 主体）。"""
    # PERF_DESIGN §7〔P8〕：mock-perf provider 分支（同口径记账，不发 HTTP；实现见 llm_mock_perf）
    if ep.get("provider") == "mock-perf":
        return await llm_mock_perf.chat_call(
            gateway=_gw(), tenant_id=tenant_id, endpoint_id=endpoint_id,
            model=model, messages=messages, system=system, user_content=user_content,
            max_tokens=max_tokens, run_id=run_id, route_key=route_key,
            trace_id=trace_id, kind=kind, state_truncated=state_truncated,
            degraded=degraded, degraded_reason=degraded_reason,
            call_data_class=call_data_class,
        )
    run_id = run_id or new_id()
    # B-G03：trace_id 三处同值（llm_calls / agent_runs / OTel-Langfuse）——由 _llm_span 装饰器
    # 生成并注入（span 与记账行同 trace）；直调兜底取当前 run span，最后才新生成（测试桩场景）
    from infra.otel import current_trace_id, new_trace_id

    trace_id = trace_id or current_trace_id() or new_trace_id()
    t0 = time.perf_counter()

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages if messages is not None else [
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if tools:
        payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
    if response_json:
        payload["response_format"] = {"type": "json_object"}
    # 思考开关/模板按端点声明（W2.5）：不再全局硬编码 enable_thinking；未声明则不注入。
    ct_kwargs = _gw()._chat_template_kwargs(ep)
    if ct_kwargs is not None:
        payload["chat_template_kwargs"] = ct_kwargs

    # trust_env=False：网关出站自管（本地端点直连；云端点经 egress-proxy 白名单）——
    # 不读进程环境代理变量（宿主机 HTTP_PROXY 劫持 172.30.* 直连；GATE-0 口径 = 出站显式配置）
    # 非流式调用（capture 场景一次性取结果；流式 UI 场景 I1 后续按 queue_class 分流）
    # 重试契约（TOOLS §8.3）：429/读超时指数退避 ≤3 次；连接拒绝不重试（端点不在线，退避无意义，快速降级）
    api_key = await _gw()._llm_api_key_async(ep, tenant_id)  # HM8：每次调用实时解析，不缓存
    async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
        attempt = 0
        while True:
            try:
                resp = await client.post(
                    f"{base}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
            except httpx.TimeoutException as exc:
                # 必须排在 HTTPError 之前：TimeoutException 是 TransportError → HTTPError 的子类，
                # 写在后面会被前一分支吞掉，超时重试成为死代码（I6 全量测试发现，契约「读超时退避 ≤3 次」从未生效）
                if attempt < 3:
                    wait = min(float(2 ** attempt), 15.0)
                    await _gw().log.awarning("llm timeout, backoff retry", endpoint=endpoint_id, attempt=attempt, wait_s=wait)
                    # HM5：失败 attempt 单独留痕（不进模型历史，只进 runlog 诊断区）
                    await _gw()._emit_attempt(_gw()._attempt_payload(
                        outcome="retryable_error", error_class="timeout", attempt_no=attempt,
                        endpoint_id=endpoint_id, route_key=route_key, trace_id=trace_id))
                    await asyncio.sleep(wait)
                    attempt += 1
                    continue
                await _gw()._emit_attempt(_gw()._attempt_payload(
                    outcome="fatal", error_class="timeout_exhausted", attempt_no=attempt,
                    endpoint_id=endpoint_id, route_key=route_key, trace_id=trace_id))
                _gw().log.error("llm endpoint unreachable after retries", endpoint=endpoint_id, error=str(exc))
                raise _gw().LlmUnavailable(f"LLM 端点超时（{endpoint_id}，退避 3 次后放弃）") from exc
            except (httpx.ConnectError, httpx.HTTPError) as exc:
                await _gw()._emit_attempt(_gw()._attempt_payload(
                    outcome="fatal", error_class=type(exc).__name__, attempt_no=attempt,
                    endpoint_id=endpoint_id, route_key=route_key, trace_id=trace_id))
                _gw().log.error("llm endpoint unreachable", endpoint=endpoint_id, error=str(exc))
                raise _gw().LlmUnavailable(f"LLM 端点不可达（{endpoint_id}）：{type(exc).__name__}") from exc
            if resp.status_code == 429 and attempt < 3:
                ra = resp.headers.get("retry-after")
                try:
                    base_wait = max(float(ra), 1.0) if ra else 1.0
                except ValueError:
                    base_wait = 1.0
                wait = min(base_wait * (2 ** attempt), 15.0)
                await _gw().log.awarning("llm rate limited (429), backoff retry", endpoint=endpoint_id, attempt=attempt, wait_s=wait)
                await _gw()._emit_attempt(_gw()._attempt_payload(
                    outcome="retryable_error", error_class="rate_limited", attempt_no=attempt,
                    endpoint_id=endpoint_id, route_key=route_key, trace_id=trace_id))
                await asyncio.sleep(wait)
                attempt += 1
                continue
            break
        if resp.status_code != 200:
            await _gw()._emit_attempt(_gw()._attempt_payload(
                outcome="fatal", error_class=f"http_{resp.status_code}", attempt_no=attempt,
                endpoint_id=endpoint_id, route_key=route_key, trace_id=trace_id))
            text = resp.text[:300]
            _gw().log.error("llm call failed", endpoint=endpoint_id, status=resp.status_code, body=text)
            raise _gw().LlmUnavailable(f"LLM 调用失败 HTTP {resp.status_code}: {text[:120]}")
        data = resp.json()
        choice = (data.get("choices") or [{}])[0] or {}
        message = choice.get("message", {}) or {}
        content = message.get("content") or ""
        tool_calls = message.get("tool_calls")
        usage = data.get("usage", {}) or {}

    latency_ms = int((time.perf_counter() - t0) * 1000)
    first_token_ms = latency_ms  # 非流式：首字≈总时延
    tokens_in = usage.get("prompt_tokens", 0)
    tokens_out = usage.get("completion_tokens", 0)
    await _gw()._emit_attempt(_gw()._attempt_payload(
        outcome="ok", attempt_no=attempt, endpoint_id=endpoint_id,
        route_key=route_key, trace_id=trace_id,
        tokens_in=int(tokens_in or 0), tokens_out=int(tokens_out or 0),
        duration_ms=latency_ms, degraded=degraded))

    # B-W04：折算 cost（tokens×系数，rate_version 快照）；byok 端点计额度不记费（cost=0，OPS §3.2）
    from infra.quota import accrue, load_quota_config, rate_for

    rate = rate_for(ep)
    cost = 0.0 if ep.get("byok") else round((tokens_in + tokens_out) * rate, 1)
    await _gw()._record_llm_call(
        tenant_id=tenant_id, run_id=run_id, endpoint_id=endpoint_id, model=model,
        kind=kind, cost_pool=("tenant" if kind == "business" else "platform"),
        tokens_in=tokens_in, tokens_out=tokens_out,
        latency_ms=latency_ms, first_token_ms=first_token_ms, state_truncated=state_truncated,
        route_key=route_key, cost_num=cost, rate_version=load_quota_config().get("rate_version"),
        trace_id=trace_id,
        call_data_class=2 if call_data_class is None else int(call_data_class),
        degraded=degraded, degraded_reason=degraded_reason,
        interrupted=False, delivered_chars=len(content),
    )
    if kind == "business":
        await accrue(tenant_id, cost, rate_version=load_quota_config().get("rate_version", "v1"))
        from infra.quota import accrue_agent

        await accrue_agent(tenant_id, agent_id, cost)
    return _gw().LlmResult(
        content=content, run_id=run_id, endpoint_id=endpoint_id, model=model,
        tokens_in=tokens_in, tokens_out=tokens_out, latency_ms=latency_ms,
        first_token_ms=first_token_ms, cost=cost, trace_id=trace_id,
        degraded=degraded, degraded_reason=degraded_reason,
        tool_calls=tool_calls,
        evidence_tier="smoke" if ep.get("kind") == "dev" else "production",
    )
