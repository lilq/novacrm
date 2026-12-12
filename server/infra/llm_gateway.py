"""LLM 统一出口（TECH §1.3 infra/llm_gateway；AI_DESIGN §8）。

口径：
- 业务代码**只经本网关**调模型，禁止直连 OpenAI SDK / llama.cpp（GATE-1 G1-6：AI 写 100% 过 Gateway）
- 模型端点以 ai/config/model_endpoints.yaml 登记（G0-6）：未登记 endpoint_id 即拒
- 计账事实源：每次调用写 llm_calls（TECH §6：计费/配额事实源；Langfuse 不作账）
- 开发档（kind=dev）结果 evidence_tier=smoke，不进 G2/G3 放行依据（ADR-011/E58）
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass
from typing import Any

import httpx

from ai.contracts import ContractError
from infra import llm_mock_perf
from infra.log import get_logger
from infra.snowflake import new_id


def _capture_trace_content(call_data_class) -> bool:
    """内容采集闸（AI_DESIGN §10.3）：默认开启，L3+ 不采集正文，环境开关可整体关闭。

    trace 明文只进自托管 ClickHouse，且入站前经 otel.redact_text 掩码手机号/证件号/银行卡。
    """
    if os.environ.get("NOVA_OTEL_CAPTURE_CONTENT", "1") != "1":
        return False
    try:
        return int(call_data_class if call_data_class is not None else 2) <= 2
    except (TypeError, ValueError):
        return True


def _llm_span(fn):
    """B-G03 span 埋点（问题清单 B-P0-4）：每次 LLM 调用一个 gen_ai span 导出 OTLP→Langfuse。

    装饰器形态避免给调用主体整体缩进：trace_id 在装饰器生成后以参数注入内层（三处同值），
    请求侧属性取 kwargs、响应侧属性取 LlmResult；任何 return/raise 路径都 end（未 end 的
    span 不会被导出，等于没埋）。规范无 gen_ai.usage.cost——成本回记账层（otel.py 头注）。

    2026-12 修复：
    - trace_id 优先取当前 run span（run_span 上下文），否则新生成——多个 LLM 调用可归入同一 trace
    - 补 tenant_id / session.id / data_class，Langfuse 才可按租户切片与按 run 聚合
    - 补 gen_ai.operation.name / langfuse.observation.type=generation，Langfuse 渲染为 generation
    - 内容采集受 call_data_class 与 NOVA_OTEL_CAPTURE_CONTENT 双闸控制，统一脱敏截断
    - 异常统一 set_status(ERROR)，否则 Langfuse 会显示成功
    """

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        from infra.otel import (current_trace_id, mark_span_error, new_trace_id,
                                redact_text, start_detached_span)

        tid = kwargs.pop("trace_id", None) or current_trace_id() or new_trace_id()
        run_id = str(kwargs.get("run_id") or "")
        attrs = {
            "gen_ai.system": "novacrm",
            "gen_ai.operation.name": "chat",
            "gen_ai.request.model": str(kwargs.get("model") or ""),
            "gen_ai.request.max_tokens": int(kwargs.get("max_tokens") or 0),
            "gen_ai.request.temperature": float(kwargs.get("temperature") or 0.0),
            "endpoint_id": str(kwargs.get("endpoint_id") or ""),
            "route_key": str(kwargs.get("route_key") or ""),
            "agent_id": str(kwargs.get("agent_id") or ""),
            "novacrm.skill_version": str(kwargs.get("skill_version") or ""),
            "novacrm.run_id": run_id,
            "novacrm.tenant_id": str(kwargs.get("tenant_id") or ""),
            "novacrm.data_class": str(kwargs.get("call_data_class") or ""),
            "novacrm.env": os.environ.get("NOVA_ENV", "dev"),
            "langfuse.observation.type": "generation",
            "langfuse.session.id": run_id,
        }
        capture = _capture_trace_content(kwargs.get("call_data_class"))
        span = start_detached_span("gen_ai.chat", tid, attrs, kind="client")
        if capture:
            span.set_attribute("langfuse.observation.input", json.dumps({
                "system": redact_text(kwargs.get("system")),
                "user": redact_text(kwargs.get("user_content")),
            }, ensure_ascii=False))
        try:
            result = await fn(*args, trace_id=tid, **kwargs)
        except Exception as exc:
            mark_span_error(span, exc)
            span.end()
            raise
        span.set_attribute("gen_ai.response.model", str(result.model or ""))
        span.set_attribute("gen_ai.usage.input_tokens", int(result.tokens_in))
        span.set_attribute("gen_ai.usage.output_tokens", int(result.tokens_out))
        span.set_attribute("gen_ai.response.latency_ms", int(result.latency_ms))
        span.set_attribute("novacrm.cost", float(result.cost or 0.0))
        span.set_attribute("novacrm.degraded", bool(result.degraded))
        if capture:
            span.set_attribute("langfuse.observation.output", redact_text(result.content))
        span.end()
        return result

    return wrapper


def _llm_span_stream(fn):
    """流式版的 span 埋点：async generator 逐 delta 透传；first_token_ms 从帧内抓取。

    记账（tokens/cost → llm_calls）在生成器内部完成，span 只补首字与请求侧元数据
    （Langfuse 看 trace 链路，成本事实源仍在记账层——§6.6 口径）。"""

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        from infra.otel import (current_trace_id, mark_span_error, new_trace_id,
                                redact_text, start_detached_span)

        tid = kwargs.pop("trace_id", None) or current_trace_id() or new_trace_id()
        run_id = str(kwargs.get("run_id") or "")
        attrs = {
            "gen_ai.system": "novacrm",
            "gen_ai.operation.name": "chat",
            "gen_ai.request.model": str(kwargs.get("model") or ""),
            "endpoint_id": str(kwargs.get("endpoint_id") or ""),
            "route_key": str(kwargs.get("route_key") or ""),
            "agent_id": str(kwargs.get("agent_id") or ""),
            "novacrm.skill_version": str(kwargs.get("skill_version") or ""),
            "novacrm.run_id": run_id,
            "novacrm.tenant_id": str(kwargs.get("tenant_id") or ""),
            "novacrm.data_class": str(kwargs.get("call_data_class") or ""),
            "novacrm.env": os.environ.get("NOVA_ENV", "dev"),
            "langfuse.observation.type": "generation",
            "langfuse.session.id": run_id,
        }
        capture = _capture_trace_content(kwargs.get("call_data_class"))
        span = start_detached_span("gen_ai.chat_stream", tid, attrs, kind="client")
        if capture:
            span.set_attribute("langfuse.observation.input", json.dumps({
                "system": redact_text(kwargs.get("system")),
                "user": redact_text(kwargs.get("user_content")),
            }, ensure_ascii=False))
        first_token_ms = None
        final_content: str | None = None
        try:
            async for item in fn(*args, trace_id=tid, **kwargs):
                if isinstance(item, dict):
                    if item.get("first_token_ms") is not None:
                        first_token_ms = item["first_token_ms"]
                    if item.get("final") and item.get("content") is not None:
                        final_content = str(item["content"])
                yield item
        except Exception as exc:
            mark_span_error(span, exc)
            raise
        finally:
            if first_token_ms is not None:
                span.set_attribute("gen_ai.response.first_token_ms", int(first_token_ms))
            if capture and final_content is not None:
                span.set_attribute("langfuse.observation.output", redact_text(final_content))
            span.end()

    return wrapper

log = get_logger("llm_gateway")

# ── mock-perf 确定性 provider（PERF_DESIGN §7〔P8〕）：实现移至 infra/llm_mock_perf.py ──
# 独立模块理由：本文件受文件大小棘轮约束（scripts/file_size_baseline.json）。语义要点：
# 仅 NOVA_PERF_MODE=1 时候选被整体替换（生产禁用是结构性的——不入端点登记表）；
# token 口径与 infra/stream_metrics.tokenize 同源；kind=dev → evidence_tier=smoke；cost=0 不计费。


def _default_kind(explicit: str | None = None) -> str:

    """调用类别默认值：评测进程（NOVA_EVAL_MODE=1）一律记 eval。

    AI_EVAL §9.2：judge/实验/nightly 的模型调用进平台成本池，不吃租户配额。
    runner 以进程级开关声明评测态，模块内部（抽取/起草/检索）的调用也自动归集，
    避免「只有直接调网关的脚本记 eval、经模块的调用仍记 business」的口径裂缝。
    """
    if explicit:
        return explicit
    return "eval" if os.environ.get("NOVA_EVAL_MODE") == "1" else "business"


class LlmUnavailable(RuntimeError):
    """LLM 端点不可达/超时/上游非 200（路由层转 503 LLM.UNAVAILABLE，TECH §7 错误码命名空间）。"""


# 〔MM45〕状态装配截断：近 N 日「抽取/判定」类调用中 state 被静默裁剪的占比阈值（PRD 5.7.4〔R102〕/ MEMORY〔MM45〕）。
# 超阈值 → 关闭该租户自动写入并退回「规则 + 建议卡」，记忆只进 proposed。守卫与记忆激活门共用同一口径。
MM45_WINDOW_DAYS = 7
MM45_RATIO = 0.10


async def truncated_state_ratio(session, tenant_id: int) -> tuple[float, int]:
    """〔MM45〕近 MM45_WINDOW_DAYS 日「抽取/判定」类模型调用中，状态被静默截断的占比。

    数据源是 llm_calls（网关是唯一咽喉；标书抽取等路径不产生 agent_runs 行，按 run 表统计会漏掉真实截断）。
    state_truncated 为 NULL 的调用（生成类起草等不裁决事实的调用）不参与计数。
    返回 (占比, 参与计数的调用数)；无样本时占比为 0。调用方会话须已绑定租户（RLS）。"""
    from sqlalchemy import text

    row = (await session.execute(text(
        "SELECT count(*) FILTER (WHERE state_truncated), count(*) FILTER (WHERE state_truncated IS NOT NULL) "
        "FROM llm_calls WHERE tenant_id = :t AND gmt_create_time > now() - make_interval(days => :d)"),
        {"t": tenant_id, "d": MM45_WINDOW_DAYS})).one()
    total = int(row[1] or 0)
    return (int(row[0] or 0) / total if total else 0.0), total


@dataclass
class LlmResult:
    content: str
    run_id: int
    endpoint_id: str
    model: str
    tokens_in: int
    tokens_out: int
    latency_ms: int
    first_token_ms: int | None = None
    degraded: bool = False
    degraded_reason: str | None = None
    cost: float | None = None  # B-W04：本次调用折算 token（tokens×档位系数；byok=0）
    trace_id: str | None = None  # B-G03：OTel trace id hex（llm_calls/agent_runs 同值贯穿）
    tool_calls: list[dict] | None = None  # W2.0：原生工具调用（一级：非流式解析）
    evidence_tier: str = "smoke"  # kind=dev 端点固定 smoke（ADR-011）


def _llm_base_url(ep: dict) -> str:
    """端点 base_url：kind=dev（本地 llama-server）经 NOVA_LLM_LOCAL_URL；云端点经环境变量 key。"""
    import os

    if ep.get("kind") == "dev":
        return os.environ.get("NOVA_LLM_LOCAL_URL", "http://172.30.0.1:8088/v1")
    return ep.get("base_url") or os.environ.get("NOVA_LLM_CLOUD_URL", "")


def _llm_api_key(ep: dict) -> str:
    """端点密钥：按端点声明的 `api_key_env` 读取（多云端点各自独立密钥），
    未声明时回退到云端/本地档的默认环境变量——密钥永远不入配置文件。"""
    import os

    if ep.get("kind") == "dev":
        return os.environ.get("NOVA_LLM_LOCAL_KEY", "dev-local-key")
    return os.environ.get(ep.get("api_key_env") or "NOVA_LLM_CLOUD_KEY", "")


def _chat_template_kwargs(ep: dict) -> dict | None:
    """按端点声明构造 `chat_template_kwargs`（W2.5）：不再全局硬编码 enable_thinking。

    - `ep.chat_template` 给出映射（高级覆盖）→ 直接使用；
    - `ep.enable_thinking` 显式设置 → `{"enable_thinking": bool}`；
    - 都未声明 → None（不注⼊，交端点默认，避免对非 Qwen 权重强加 Qwen 专有字段）。
    兼容：dev Qwen 端点在 yaml 显式写 `enable_thinking: false`，保持抽取关闭思考的原行为。
    """
    ct = ep.get("chat_template")
    if isinstance(ct, dict) and ct:
        return ct
    et = ep.get("enable_thinking")
    if et is not None:
        return {"enable_thinking": bool(et)}
    return None


class LocalPoolFull(RuntimeError):
    """local_only 租户本地池打满（〔D44〕：只排队/拒新任务，禁止溢出云端）。"""


# 〔D44〕local_only 租户判定解析器：由组装层注入（api/router.py、worker/main.py 调 set_flag_resolver）。
# 不在 infra 里 import modules/业务表——infra 只做 db/cache/storage/llm（BUILD §4 分层）。
# 未注入（单测/离线脚本）时无租户策略，仅显式 require_serving 生效。
_flag_resolver: Any = None


def set_flag_resolver(resolver: Any) -> None:
    """注入开关查询函数 `async (tenant_id, flag_key) -> bool`（组装层启动时调用一次）。"""
    global _flag_resolver
    _flag_resolver = resolver


async def _kill_switch_active(tenant_id: int) -> bool:
    """网关步骤 0（AI_DESIGN §3.4）：平台级 + 租户级 kill switch 判定。

    入口层已各自检查并返回 503；网关再兜一层，覆盖后台管道（标书管道/语音/记忆等）
    与未来新增调用点——「所有 AI 入口」不能依赖每个调用方都记得检查。
    判定失败（开关存储不可达）按未开启处理：止血开关与业务可用性同库，库不可达时模型本身也不可用。
    """
    if _flag_resolver is None:
        return False
    try:
        if await _flag_resolver(None, "ff_kill_switch"):
            return True
        return bool(tenant_id is not None and await _flag_resolver(tenant_id, "ff_kill_switch"))
    except Exception:
        return False


async def _required_serving(tenant_id: int, explicit: str | None) -> str | None:
    """租户 serving 约束：租户级 ff_local_only **压过一切**；显式参数只对非仅本地租户生效（只会更严）。

    断言必须在网关自身兜底，而不是指望每个调用方都记得传 require_serving：I6 批次 1–3 的
    招标抽取（modules/bid/extract）与语音纪要（crm/voice_notes）就都没传——仅本地租户的
    文本会被直接外发。判定失败（Valkey 不可达）按 fail-closed 抛错：拿不准是否仅本地，就都不发。

    此前实现见显式参数即返回、不再查租户开关——仅本地租户 × 调用方误传 require_serving=cloud ×
    云端点，断言即被放宽（〔D44〕合规级错误；I6 全量测试用例实证）。仅本地是租户的对客承诺，
    任何调用方参数都不能把它放宽。"""
    if _flag_resolver is not None and await _flag_resolver(tenant_id, "ff_local_only"):
        return "local"
    return explicit


# ── 端点熔断与 fallback 支撑（AI_DESIGN §8.2：连续 3 次失败切 fallback；全挂挂起）────
_CIRCUIT_FAIL_THRESHOLD = 3
_CIRCUIT_COOLDOWN_S = 60.0
_endpoint_health: dict[str, dict[str, float]] = {}


def _circuit_open(endpoint_id: str) -> bool:
    """该端点的连续失败已达阈值且仍在冷却期 → 跳过（进程内口径；多副本 I8 由 Valkey 接管）。"""
    h = _endpoint_health.get(endpoint_id)
    return bool(h and h["fails"] >= _CIRCUIT_FAIL_THRESHOLD and time.monotonic() < h["until"])


def _mark_endpoint_failure(endpoint_id: str, error: str) -> None:
    h = _endpoint_health.setdefault(endpoint_id, {"fails": 0.0, "until": 0.0})
    h["fails"] += 1
    if h["fails"] >= _CIRCUIT_FAIL_THRESHOLD:
        h["until"] = time.monotonic() + _CIRCUIT_COOLDOWN_S
        log.warning("llm endpoint circuit opened", endpoint=endpoint_id,
                    failures=int(h["fails"]), cooldown_s=_CIRCUIT_COOLDOWN_S, error=error[:200])


def _mark_endpoint_success(endpoint_id: str) -> None:
    _endpoint_health.pop(endpoint_id, None)


def _reset_endpoint_health() -> None:
    """清空进程内熔断状态（单测复位；生产多副本时由 I8 的 Valkey 共享计数接管）。"""
    _endpoint_health.clear()


async def _preflight_budget(*, tenant_id: int, ep: dict, agent_id: str, kind: str,
                            max_tokens: int) -> None:
    """调用前配额预检（检查点②，B-W04）：按候选端点各自系数预估。
    平台类调用（kind != business）归平台成本池，不进租户/Agent 配额（OPS §3.3）。"""
    if kind != "business":
        return
    from infra.quota import check_agent_budget, check_budget, rate_for

    incoming = int(max_tokens * rate_for(ep))
    await check_budget(tenant_id, incoming_tokens=incoming)
    await check_agent_budget(tenant_id, agent_id, incoming_tokens=incoming)


async def _invoke(*, tenant_id: int, ep: dict, endpoint_id: str, base: str, model: str,
                  system: str, user_content: str, temperature: float, max_tokens: int,
                  messages: list[dict] | None = None, tools: list[dict] | None = None,
                  tool_choice: str | dict | None = None,
                  response_json: bool, agent_id: str, skill_version: str,
                  run_id: int | None, state_truncated: bool | None,
                  route_key: str | None, trace_id: str | None, kind: str,
                  call_data_class: int, required: str | None, pool_wait_s: float,
                  degraded: bool, degraded_reason: str | None) -> LlmResult:
    """单端点调用 + 本地池闸 + 首字指标（fallback 循环按候选复用）。"""
    from infra import metrics as _metrics

    kwargs = dict(
        tenant_id=tenant_id, ep=ep, endpoint_id=endpoint_id, base=base, model=model,
        system=system, user_content=user_content, temperature=temperature,
        max_tokens=max_tokens, response_json=response_json, agent_id=agent_id,
        messages=messages, tools=tools, tool_choice=tool_choice,
        skill_version=skill_version, run_id=run_id, state_truncated=state_truncated,
        route_key=route_key, trace_id=trace_id, kind=kind, call_data_class=call_data_class,
        degraded=degraded, degraded_reason=degraded_reason,
    )
    pool = "interactive" if pool_wait_s <= 0 else "queued"
    if required is not None:
        limit = int(ep.get("max_concurrency") or 4)
        slot = _pool_slot(endpoint_id, limit, wait_s=pool_wait_s)
        async with slot:
            result = await _chat_call(**kwargs)
        _metrics.FIRST_TOKEN.observe((result.first_token_ms or 0) / 1000 + slot.waited, pool)  # 首字含排队
        return result
    result = await _chat_call(**kwargs)
    _metrics.FIRST_TOKEN.observe((result.first_token_ms or 0) / 1000, pool)
    return result


async def chat_completion(
    *,
    tenant_id: int,
    system: str = "",
    user_content: str = "",
    messages: list[dict] | None = None,
    tools: list[dict] | None = None,
    tool_choice: str | dict | None = None,
    route_key: str | None = None,
    endpoint_id: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 2048,
    response_json: bool = False,
    agent_id: str = "a3_project",
    skill_version: str = "v1",
    run_id: int | None = None,
    require_serving: str | None = None,
    pool_wait_s: float = 0.0,
    state_truncated: bool | None = None,
    call_data_class: int | None = None,
    trace_id: str | None = None,
    kind: str | None = None,
) -> LlmResult:
    """统一 chat 出口：路由/端点解析 → 校验 → 调用 → llm_calls 记账。

    route_key（A-04 起生产调用唯一入口）：经 `ai/config/model_routes.yaml` 解析端点——
    requires ⊆ capabilities、dev 不进 prod、local_only 强制 serving，全部在解析期 fail-closed；
    endpoint_id（显式端点）仅供评测/运维脚本，业务路由禁用（设计 v2.2 P0-5 的落点）。
    二者必须二选一。

    run_id 由调用方传入（一次 run 的记账归因口径）；不传则网关自生成（独立调用场景）。

    state_truncated（〔MM45〕）：抽取/判定类调用须如实申报「喂给模型的状态是否被静默裁过」——
    True=裁过、False=完整、不传=该调用不裁决事实（生成类起草）。截断必须可观测而不是实现细节：
    占比超阈值时由 scheduler 关闭该租户自动写入、记忆退回 proposed。

    **GATE-2 G2-4 / 〔D44〕local_only 溢出断言**：租户为仅本地（ff_local_only，或调用方显式
    `require_serving`）时，选中端点 serving 不符即 ContractError fail-closed——即使调用方
    误传云端 endpoint_id 也**不可能外发**；本地池打满（并发计数 ≥ max_concurrency，BYOK 端点
    同口径不豁免——〔D44〕BYOK 不得覆盖 local_only）抛 LocalPoolFull。

    pool_wait_s：池满时的最长排队秒数。interactive 入口传 0（立即 LocalPoolFull → 429 排队/拒新，
    保 3s 首字）；standard/batch（招标抽取/语音纪要等 worker 任务）传 >0 → 「排队中」等空位，
    等不到才抛——两档都绝不溢出云端。

    call_data_class（B-W04 记账收口，2026-11-28）：本次调用喂入数据的密级（1–4，SECURITY §5.3），
    逐调用落 llm_calls.call_data_class——密级维度的成本/审计切片。不传 = 未申报，按保守默认 2
    （业务普通字段）落账；喂入 L3/L4 面的调用方（记忆/文档抽取等）必须如实申报，网关同时把它
    作为密级闸输入（kernel DATA_CLASS 判定，tools/registry 同口径）。
    """
    kind = _default_kind(kind)
    if (route_key is None) == (endpoint_id is None):
        raise ContractError("chat_completion: route_key 与 endpoint_id 必须二选一（生产调用只走路由键，A-04）")

    required = await _required_serving(tenant_id, require_serving)
    dc = 2 if call_data_class is None else int(call_data_class)
    if await _kill_switch_active(tenant_id):
        raise LlmUnavailable("KILL.RUNNING：AI 全局止血生效中（网关步骤 0 拒绝）")

    if route_key is not None:
        if not llm_mock_perf.enabled():
            from ai.routes_registry import resolve_candidates

            candidates = resolve_candidates(route_key, serving=required, call_data_class=dc)
        else:
            # PERF_DESIGN §7〔P8〕：mock-perf 模式跳过路由解析（生产端点表为空时 resolve
            # 会先 fail——mock 候选在下方统一替换；路由键仍要求登记语义由 perf 侧保证）
            candidates = []
    else:
        ep = None
        for e in _load_endpoints():
            if e["endpoint_id"] == endpoint_id:
                ep = e
                break
        if ep is None:
            raise ContractError(f"未登记的 endpoint_id: {endpoint_id}（G0-6）")
        if ep.get("status") and ep["status"] != "active":
            raise ContractError(f"端点 {endpoint_id} status={ep.get('status')} 不可引用")
        if required is not None and ep.get("serving") != required:
            # 断言执行点：仅本地租户 × 非本地端点 = 合规级错误（AI_DESIGN〔AI83〕），直接拒绝
            raise ContractError(
                f"local_only 溢出断言：租户 require_serving={required}，"
                f"端点 {endpoint_id} serving={ep.get('serving')}——禁止外发（〔D44〕/G2-4）")
        dcm = ep.get("data_class_max")
        if dcm is not None and dc > int(dcm):
            raise ContractError(
                f"密级闸：call_data_class=L{dc} > 端点 {endpoint_id} data_class_max=L{dcm}"
                f"（AI_DESIGN §8.4.1 fail-closed）")
        candidates = [ep]

    # PERF_DESIGN §7〔P8〕：mock-perf 模式整体替换候选（仅 NOVA_PERF_MODE=1；结构性生产禁用）
    if llm_mock_perf.enabled():
        candidates = [llm_mock_perf.endpoint()]

    failures: list[str] = []
    for ep in candidates:
        eid = ep["endpoint_id"]
        if _circuit_open(eid):
            failures.append(f"{eid}:circuit_open")
            continue
        base = _llm_base_url(ep)
        if not base:
            failures.append(f"{eid}:base_url_missing")
            continue
        model = ep.get("model")
        if not model:
            raise ContractError(f"端点 {eid} 缺 model 权重引用（禁裸名，TECH 原则 12）")
        await _preflight_budget(tenant_id=tenant_id, ep=ep, agent_id=agent_id,
                                kind=kind, max_tokens=max_tokens)
        degraded = bool(failures)
        degraded_reason = ("fallback:" + ",".join(failures)) if failures else None
        try:
            result = await _invoke(
                tenant_id=tenant_id, ep=ep, endpoint_id=eid, base=base, model=model,
                system=system, user_content=user_content, temperature=temperature,
                max_tokens=max_tokens, response_json=response_json, agent_id=agent_id,
                messages=messages, tools=tools, tool_choice=tool_choice,
                skill_version=skill_version, run_id=run_id, state_truncated=state_truncated,
                route_key=route_key, trace_id=trace_id, kind=kind, call_data_class=dc,
                required=required, pool_wait_s=pool_wait_s,
                degraded=degraded, degraded_reason=degraded_reason,
            )
        except LlmUnavailable as exc:
            _mark_endpoint_failure(eid, str(exc))
            failures.append(f"{eid}:{type(exc).__name__}")
            continue
        _mark_endpoint_success(eid)
        return result
    raise LlmUnavailable(
        f"所有候选端点不可用（{route_key or endpoint_id}）：{failures}（fail-closed，不伪造成功）")


_pool_sem: dict[str, int] = {}
_pool_lock = None


def _pool_lock_get():
    global _pool_lock
    if _pool_lock is None:
        import asyncio
        _pool_lock = asyncio.Lock()
    return _pool_lock


def pool_inflight(endpoint_id: str) -> int:
    """本地端点当前在途并发（「排队中，预计 N 分钟」提示与压测 interrupted_rate 的基数）。"""
    return int(_pool_sem.get(endpoint_id, 0))


def _pool_slot(endpoint_id: str, limit: int, wait_s: float = 0.0):
    """进程内并发信号量（v1 单进程口径；多副本时 Valkey 计数 I8 接管）。

    wait_s=0：池满立即抛 LocalPoolFull（interactive 按档拒新）；wait_s>0：每 ≤2s 重试到空位或超时
    （standard/batch「排队中」）——两条路径都不会把请求转到别的端点。
    """
    import asyncio
    import time

    class _Slot:
        waited = 0.0  # 实际排队秒数（调用方把它加到首字时延上）

        async def __aenter__(self):
            from infra import metrics as _metrics

            pool = "interactive" if wait_s <= 0 else "queued"
            t_wait = time.monotonic()
            Slot = type(self)
            deadline = time.monotonic() + wait_s if wait_s > 0 else None
            while True:
                async with _pool_lock_get():
                    cur = _pool_sem.get(endpoint_id, 0)
                    if cur < limit:
                        _pool_sem[endpoint_id] = cur + 1
                        _pool_sem[f"{endpoint_id}:max"] = max(_pool_sem.get(f"{endpoint_id}:max", 0), cur + 1)
                        Slot.waited = time.monotonic() - t_wait
                        _metrics.POOL_WAIT.observe(Slot.waited, pool, "acquired")
                        return
                if deadline is None or time.monotonic() >= deadline:
                    Slot.waited = time.monotonic() - t_wait
                    _metrics.POOL_WAIT.observe(Slot.waited, pool, "rejected")
                    raise LocalPoolFull(
                        f"本地池已满（{endpoint_id} 并发 {cur}/{limit}）——仅本地租户只排队/拒新任务，"
                        f"禁止溢出云端（〔D44〕/G2-4）")
                # 只睡到截止时刻：否则最后一次重试会落在 deadline 之后，实际等待超过调用方给的上限
                await asyncio.sleep(max(0.05, min(2.0, deadline - time.monotonic())))

        async def __aexit__(self, *exc):
            async with _pool_lock_get():
                _pool_sem[endpoint_id] = max(0, _pool_sem.get(endpoint_id, 1) - 1)

    return _Slot()


@_llm_span
async def _chat_call(*, tenant_id: int, ep: dict, endpoint_id: str, base: str, model: str,
                     system: str, user_content: str, temperature: float, max_tokens: int,
                     response_json: bool, agent_id: str, skill_version: str,
                     messages: list[dict] | None = None, tools: list[dict] | None = None,
                     tool_choice: str | dict | None = None,
                     run_id: int | None, state_truncated: bool | None = None,
                     route_key: str | None = None,
                     trace_id: str | None = None, kind: str = "business",
                     call_data_class: int | None = None,
                     degraded: bool = False, degraded_reason: str | None = None) -> LlmResult:
    """实际 HTTP 调用 + 重试 + 记账（原 chat_completion 主体）。"""
    # PERF_DESIGN §7〔P8〕：mock-perf provider 分支（同口径记账，不发 HTTP；实现见 llm_mock_perf）
    if ep.get("provider") == "mock-perf":
        return await llm_mock_perf.chat_call(
            gateway=sys.modules[__name__], tenant_id=tenant_id, endpoint_id=endpoint_id,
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
    ct_kwargs = _chat_template_kwargs(ep)
    if ct_kwargs is not None:
        payload["chat_template_kwargs"] = ct_kwargs

    # trust_env=False：网关出站自管（本地端点直连；云端点经 egress-proxy 白名单）——
    # 不读进程环境代理变量（宿主机 HTTP_PROXY 劫持 172.30.* 直连；GATE-0 口径 = 出站显式配置）
    # 非流式调用（capture 场景一次性取结果；流式 UI 场景 I1 后续按 queue_class 分流）
    # 重试契约（TOOLS §8.3）：429/读超时指数退避 ≤3 次；连接拒绝不重试（端点不在线，退避无意义，快速降级）
    async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
        attempt = 0
        while True:
            try:
                resp = await client.post(
                    f"{base}/chat/completions",
                    headers={"Authorization": f"Bearer {_llm_api_key(ep)}", "Content-Type": "application/json"},
                    json=payload,
                )
            except httpx.TimeoutException as exc:
                # 必须排在 HTTPError 之前：TimeoutException 是 TransportError → HTTPError 的子类，
                # 写在后面会被前一分支吞掉，超时重试成为死代码（I6 全量测试发现，契约「读超时退避 ≤3 次」从未生效）
                if attempt < 3:
                    wait = min(float(2 ** attempt), 15.0)
                    await log.awarning("llm timeout, backoff retry", endpoint=endpoint_id, attempt=attempt, wait_s=wait)
                    await asyncio.sleep(wait)
                    attempt += 1
                    continue
                log.error("llm endpoint unreachable after retries", endpoint=endpoint_id, error=str(exc))
                raise LlmUnavailable(f"LLM 端点超时（{endpoint_id}，退避 3 次后放弃）") from exc
            except (httpx.ConnectError, httpx.HTTPError) as exc:
                log.error("llm endpoint unreachable", endpoint=endpoint_id, error=str(exc))
                raise LlmUnavailable(f"LLM 端点不可达（{endpoint_id}）：{type(exc).__name__}") from exc
            if resp.status_code == 429 and attempt < 3:
                ra = resp.headers.get("retry-after")
                try:
                    base_wait = max(float(ra), 1.0) if ra else 1.0
                except ValueError:
                    base_wait = 1.0
                wait = min(base_wait * (2 ** attempt), 15.0)
                await log.awarning("llm rate limited (429), backoff retry", endpoint=endpoint_id, attempt=attempt, wait_s=wait)
                await asyncio.sleep(wait)
                attempt += 1
                continue
            break
        if resp.status_code != 200:
            text = resp.text[:300]
            log.error("llm call failed", endpoint=endpoint_id, status=resp.status_code, body=text)
            raise LlmUnavailable(f"LLM 调用失败 HTTP {resp.status_code}: {text[:120]}")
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

    # B-W04：折算 cost（tokens×系数，rate_version 快照）；byok 端点计额度不记费（cost=0，OPS §3.2）
    from infra.quota import accrue, load_quota_config, rate_for

    rate = rate_for(ep)
    cost = 0.0 if ep.get("byok") else round((tokens_in + tokens_out) * rate, 1)
    await _record_llm_call(
        tenant_id=tenant_id, run_id=run_id, endpoint_id=endpoint_id, model=model,
        kind=kind, cost_pool=("tenant" if kind == "business" else "platform"),
        tokens_in=tokens_in, tokens_out=tokens_out,
        latency_ms=latency_ms, first_token_ms=first_token_ms, state_truncated=state_truncated,
        route_key=route_key, cost_num=cost, rate_version=load_quota_config().get("rate_version"),
        trace_id=trace_id,
        call_data_class=2 if call_data_class is None else int(call_data_class),
        degraded=degraded, degraded_reason=degraded_reason,
    )
    if kind == "business":
        await accrue(tenant_id, cost, rate_version=load_quota_config().get("rate_version", "v1"))
        from infra.quota import accrue_agent

        await accrue_agent(tenant_id, agent_id, cost)
    return LlmResult(
        content=content, run_id=run_id, endpoint_id=endpoint_id, model=model,
        tokens_in=tokens_in, tokens_out=tokens_out, latency_ms=latency_ms,
        first_token_ms=first_token_ms, cost=cost, trace_id=trace_id,
        degraded=degraded, degraded_reason=degraded_reason,
        tool_calls=tool_calls,
        evidence_tier="smoke" if ep.get("kind") == "dev" else "production",
    )


@_llm_span_stream
async def stream_chat_completion(
    *,
    tenant_id: int,
    system: str = "",
    user_content: str = "",
    messages: list[dict] | None = None,
    tools: list[dict] | None = None,
    tool_choice: str | dict | None = None,
    route_key: str,
    temperature: float = 0.2,
    max_tokens: int = 2048,
    agent_id: str = "a3_project",
    skill_version: str = "v1",
    run_id: int | None = None,
    require_serving: str | None = None,
    pool_wait_s: float = 0.0,
    trace_id: str | None = None,
    call_data_class: int | None = None,
):
    """流式 chat 出口（A-05）：async generator 逐 delta yield。

    口径（§6.10 / 实施路线 A-05）：
    - **治理判定先于首字**：路由解析、serving 断言、密级闸、本地池闸全部在首个 delta 之前完成——
      流式不是绕过治理的通道。
    - **首字前允许 fallback**：候选按 model_routes.yaml 顺序尝试，首个 delta 之前失败可切下一候选；
      **已输出 delta 后不再换端点**（AI_DESIGN §8.4.3：拼接两个模型的文风/事实不可接受）。
    - `first_token_ms` **真值**：首帧到达时刻单独计时（非流式路径只能以总时延近似，
      PRD〔R55〕首字 P95 ≤3s 只有流式才可测）。
    - 事件语义向 AG-UI 对齐（§2-21）：调用方把 delta 映射为 TEXT_MESSAGE_CONTENT 帧；
      本函数只产出纯文本增量，传输归调用方（REST/SSE/WS）。
    - 记账：与 chat_completion 同一行 llm_calls（含 first_token_ms 真值与 tokens 口径）；
      fallback 生效时末帧带 `degraded=true` 与 `degraded_reason`。
    """
    from ai.routes_registry import resolve_candidates
    from infra import metrics as _metrics
    from infra.otel import new_trace_id
    from infra.quota import accrue, accrue_agent, load_quota_config, rate_for

    required = await _required_serving(tenant_id, require_serving)
    dc = 2 if call_data_class is None else int(call_data_class)
    if await _kill_switch_active(tenant_id):
        raise LlmUnavailable("KILL.RUNNING：AI 全局止血生效中（网关步骤 0 拒绝）")
    candidates = [] if llm_mock_perf.enabled() else resolve_candidates(route_key, serving=required, call_data_class=dc)
    # PERF_DESIGN §7〔P8〕：mock-perf 模式整体替换候选（流式同口径；仅 NOVA_PERF_MODE=1）
    if llm_mock_perf.enabled():
        candidates = [llm_mock_perf.endpoint()]
    rid = run_id or new_id()
    # B-G03：流式同样三处同值（此前流式 llm_calls 行缺 trace_id——三处同值在流式路径断裂）
    trace_id = trace_id or new_trace_id()
    failures: list[str] = []

    for ep in candidates:
        endpoint_id = ep["endpoint_id"]
        if _circuit_open(endpoint_id):
            failures.append(f"{endpoint_id}:circuit_open")
            continue
        base = _llm_base_url(ep)
        if not base:
            failures.append(f"{endpoint_id}:base_url_missing")
            continue
        model = ep.get("model")
        if not model:
            raise ContractError(f"端点 {endpoint_id} 缺 model 权重引用（禁裸名，TECH 原则 12）")
        await _preflight_budget(tenant_id=tenant_id, ep=ep, agent_id=agent_id,
                                kind="business", max_tokens=max_tokens)

        t0 = time.perf_counter()
        first_token_ms: int | None = None
        chunks: list[str] = []
        tool_acc: dict[int, dict] = {}
        tokens_in = 0
        tokens_out = 0
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages if messages is not None else [
                {"role": "system", "content": system},
                {"role": "user", "content": user_content},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},  # OpenAI 兼容：末帧带 usage
        }
        if tools:
            payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        ct_kwargs = _chat_template_kwargs(ep)
        if ct_kwargs is not None:
            payload["chat_template_kwargs"] = ct_kwargs
        pool = "interactive" if pool_wait_s <= 0 else "queued"
        limit = int(ep.get("max_concurrency") or 4)
        slot = _pool_slot(endpoint_id, limit, wait_s=pool_wait_s)
        # PERF_DESIGN §7〔P8〕：mock-perf 流式分支（确定性 token 产出 + 可编程 TTFT/TPOT；
        # 故障注入在首 delta 之前 → 走 fallback/fail-closed 路径，与真端点语义一致）
        if ep.get("provider") == "mock-perf":
            async with slot:
                async for frame in llm_mock_perf.stream_frames(
                    gateway=sys.modules[__name__], tenant_id=tenant_id, endpoint_id=endpoint_id,
                    model=model, messages=messages, system=system, user_content=user_content,
                    max_tokens=max_tokens, run_id=rid, route_key=route_key,
                    trace_id=trace_id, call_data_class=dc, pool=pool,
                ):
                    if not frame.get("final") and first_token_ms is None:
                        first_token_ms = frame.get("first_token_ms")
                    chunks.append(frame["delta"]) if not frame.get("final") else None
                    yield frame
            return
        try:
            async with slot:
                # trust_env=False：网关出站自管（本地端点直连；云端点经 egress-proxy 白名单）——
                # 不读进程环境代理变量（宿主机 HTTP_PROXY 劫持 172.30.* 直连；GATE-0 口径 = 出站显式配置）
                async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
                    async with client.stream(
                        "POST", f"{base}/chat/completions",
                        headers={"Authorization": f"Bearer {_llm_api_key(ep)}", "Content-Type": "application/json"},
                        json=payload,
                    ) as resp:
                        if resp.status_code != 200:
                            body = (await resp.aread())[:300]
                            log.error("llm stream failed", endpoint=endpoint_id, status=resp.status_code, body=body)
                            raise LlmUnavailable(f"LLM 调用失败 HTTP {resp.status_code}")
                        async for line in resp.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            data = line[5:].strip()
                            if data == "[DONE]":
                                break
                            try:
                                obj = json.loads(data)
                            except ValueError:
                                continue
                            if usage := obj.get("usage"):
                                tokens_in = int(usage.get("prompt_tokens", 0))
                                tokens_out = int(usage.get("completion_tokens", 0))
                            choice_delta = (obj.get("choices") or [{}])[0].get("delta", {}) or {}
                            for tc in (choice_delta.get("tool_calls") or []):
                                tidx = int(tc.get("index", 0) or 0)
                                acc = tool_acc.setdefault(tidx, {"id": "", "name": "", "arguments": ""})
                                if tc.get("id"):
                                    acc["id"] = str(tc["id"])
                                tfn = tc.get("function") or {}
                                if tfn.get("name"):
                                    acc["name"] = str(tfn["name"])
                                if tfn.get("arguments"):
                                    acc["arguments"] += str(tfn["arguments"])
                            delta = choice_delta.get("content")
                            if delta:
                                if first_token_ms is None:
                                    first_token_ms = int((time.perf_counter() - t0) * 1000) - int(slot.waited * 1000)
                                chunks.append(delta)
                                yield {"run_id": rid, "delta": delta,
                                       "endpoint_id": endpoint_id, "model": model,
                                       "first_token_ms": first_token_ms, "trace_id": trace_id}
        except (LlmUnavailable, httpx.HTTPError) as exc:
            _mark_endpoint_failure(endpoint_id, str(exc))
            if chunks:
                # 已吐出增量：同一 turn 不允许换端点（AI_DESIGN §8.4.3），由调用方标 partial 并重跑
                raise LlmUnavailable(
                    f"流式响应中断（{endpoint_id}）：已输出 {len(chunks)} 个增量，"
                    f"同一 turn 不允许换端点（AI_DESIGN §8.4.3）") from exc
            failures.append(f"{endpoint_id}:{type(exc).__name__}")
            continue

        _mark_endpoint_success(endpoint_id)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        if first_token_ms is None:
            first_token_ms = latency_ms  # 无任何 delta（空流）：上界口径同非流式
        _metrics.FIRST_TOKEN.observe(first_token_ms / 1000 + slot.waited, pool)  # 观测口径含排队（同非流式）
        rate = rate_for(ep)
        cost = 0.0 if ep.get("byok") else round((tokens_in + tokens_out) * rate, 1)
        degraded = bool(failures)
        degraded_reason = ("fallback:" + ",".join(failures)) if failures else None
        call_kind = _default_kind()
        await _record_llm_call(
            tenant_id=tenant_id, run_id=rid, endpoint_id=endpoint_id, model=model,
            kind=call_kind, cost_pool=("tenant" if call_kind == "business" else "platform"),
            tokens_in=tokens_in, tokens_out=tokens_out,
            latency_ms=latency_ms, first_token_ms=first_token_ms, state_truncated=False,
            route_key=route_key, cost_num=cost, rate_version=load_quota_config().get("rate_version"),
            trace_id=trace_id, call_data_class=dc,
            degraded=degraded, degraded_reason=degraded_reason,
        )
        if call_kind == "business":
            await accrue(tenant_id, cost, rate_version=load_quota_config().get("rate_version", "v1"))
            await accrue_agent(tenant_id, agent_id, cost)
        # 末帧汇总（调用方 run 记账用；非 delta 事件）
        tool_calls = [
            {"id": acc["id"], "type": "function",
             "function": {"name": acc["name"], "arguments": acc["arguments"]}}
            for _idx, acc in sorted(tool_acc.items())
        ] or None
        yield {"run_id": rid, "final": True, "content": "".join(chunks),
               "tokens_in": tokens_in, "tokens_out": tokens_out, "cost": cost,
               "latency_ms": latency_ms, "first_token_ms": first_token_ms,
               "endpoint_id": endpoint_id, "model": model, "trace_id": trace_id,
               "tool_calls": tool_calls,
               "degraded": degraded, "degraded_reason": degraded_reason}
        return

    raise LlmUnavailable(
        f"所有候选端点不可用（{route_key}）：{failures}（fail-closed，不伪造成功）")


def _load_endpoints() -> list[dict]:
    """model_endpoints.yaml 读取（ai.contracts 缓存版对齐）。"""
    from ai.contracts import load_endpoints

    return load_endpoints()


async def _record_llm_call(**kw) -> None:
    """llm_calls 记账（TECH §6 计费事实源；失败不阻断主流程但告警日志）。"""
    from ai.ledger import LlmCall
    from infra.db import tenant_session

    try:
        # I7 RLS：记账会话显式绑定租户（tenant_id 是 kwargs 之一——WITH CHECK 才会放行）
        async with tenant_session(kw.get("tenant_id")) as session:
            session.add(LlmCall(
                id=new_id(), **{k: v for k, v in kw.items() if k in LlmCall.__table__.columns.keys()}
            ))
            await session.commit()
    except Exception as exc:
        await log.aerror("llm_calls 记账失败", error=str(exc))
