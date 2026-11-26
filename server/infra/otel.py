"""OTel 埋点（B-G03，AI_DESIGN §10.1 三层观测之工程观测层；GenAI 快照钉扎要求见 §6.6）。

口径：
- **trace_id 三处同值**（TaskCard / agent_runs.trace_id / llm_calls.trace_id = OTel trace id）——
  网关每次调用在当前 span 内；agent run 创建时启动 span
- OTLP 导出 = Langfuse OTel 端点（v3 原生 OTLP HTTP /api/public/otel；环境开关 NOVA_OTEL_ENDPOINT
  未配置 = 不导出，记账层事实源不受影响——观测是叠加不是依赖）
- GenAI 快照钉扎：本实现对照 open-telemetry/semantic-conventions-genai @ 2026-06 迁移仓快照
  （规范 Development 级、未打 tag——字段改名预留解析容错）；规范无 gen_ai.usage.cost，成本回记账层
"""
from __future__ import annotations

import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

from .log import get_logger

log = get_logger("otel")

_provider: TracerProvider | None = None
_OTLP_READY = False


def _init() -> TracerProvider:
    global _provider, _OTLP_READY
    if _provider is not None:
        return _provider
    _provider = TracerProvider(resource=Resource.create({"service.name": "novacrm"}))
    endpoint = os.environ.get("NOVA_OTEL_ENDPOINT", "")
    if endpoint:
        try:
            # OTLP HTTP 导出（Langfuse v3 原生端点 /api/public/otel；鉴权经 Basic 公钥:密钥）
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            _provider.add_span_processor(BatchSpanProcessor(
                OTLPSpanExporter(endpoint=endpoint,
                                 headers={"Authorization": f"Basic {os.environ.get('NOVA_OTEL_BASIC', '')}"})))
            _OTLP_READY = True
        except Exception as exc:  # 导出器缺失/配置错 → 记账层继续（观测降级显式告警）
            log.awarning("OTLP exporter init failed——trace 仍在进程内与记账层", error=str(exc))
    else:
        # 无端点：仅进程内（测试/开发；Console 导出关闭避免噪声）
        _provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
    trace.set_tracer_provider(_provider)
    return _provider


def tracer():
    return _init().get_tracer("novacrm.ai")


def _random_span_id() -> int:
    """跨版本取随机 span_id：RandomIdGenerator 在不同 OTel 版本类名/路径有差
    （id_generator.RandomIdGenerator / 旧 RandomIdsGenerator），兜底 urandom 8 字节。"""
    try:
        from opentelemetry.sdk.trace.id_generator import RandomIdGenerator

        return RandomIdGenerator().generate_span_id()
    except ImportError:
        return int.from_bytes(os.urandom(8), "big")


def new_trace_id() -> str:
    """OTel 128-bit trace id 的 hex 形态（三处同值的权威来源）。"""
    return trace.format_trace_id(_init().get_tracer("novacrm.ai").start_span("probe").get_span_context().trace_id)


def start_run_span(name: str, trace_id_hex: str, attributes: dict | None = None):
    """以既有 trace_id 起_span（run 级；attributes = gen_ai.* 快照字段）。"""
    tid = int(trace_id_hex, 16)
    span_ctx = trace.SpanContext(trace_id=tid, span_id=trace.NonRecordingSpan(
        trace.SpanContext(trace_id=tid, span_id=1)).get_span_context().span_id, is_remote=False)
    # 简化：新建 span 挂到该 trace（v1 不做远程父上下文注入——Langfuse 侧以 trace_id 聚合）
    return _init().get_tracer("novacrm.ai").start_as_current_span(
        name, context=trace.set_span_in_context(trace.NonRecordingSpan(span_ctx)),
        attributes=attributes or {})


def start_detached_span(name: str, trace_id_hex: str, attributes: dict | None = None):
    """起一个调用级 span，调用方手动 end()（B-G03：LLM 调用 / 触发任务的埋点载体）。

    与 start_run_span（with 语义）不同：调用路径有多个 return/raise 出口，装饰器或
    finally 段需要显式 end——未 end 的 span 不会被 BatchSpanProcessor 导出，等于没埋。
    span_id 随机生成（不与既有 span 冲突）；trace_id 与 llm_calls/agent_runs 同值。"""
    span_id = _random_span_id()
    tid = int(trace_id_hex, 16)
    span_ctx = trace.SpanContext(trace_id=tid, span_id=span_id, is_remote=False)
    return _init().get_tracer("novacrm.ai").start_span(
        name, context=trace.set_span_in_context(trace.NonRecordingSpan(span_ctx)),
        attributes=attributes or {})
