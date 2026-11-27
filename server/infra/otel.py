"""OTel 埋点（B-G03，AI_DESIGN §10.1 三层观测之工程观测层；GenAI 快照钉扎要求见 §6.6）。

口径：
- **trace_id 三处同值**（TaskCard / agent_runs.trace_id / llm_calls.trace_id = OTel trace id）——
  网关每次调用在当前 span 内；agent run 创建时启动 span
- OTLP 导出 = Langfuse OTel 端点（v3 原生 OTLP HTTP /api/public/otel；环境开关 NOVA_OTEL_ENDPOINT
  未配置 = 不导出，记账层事实源不受影响——观测是叠加不是依赖）
- GenAI 快照钉扎：本实现对照 open-telemetry/semantic-conventions-genai @ 2026-06 迁移仓快照
  （规范 Development 级、未打 tag——字段改名预留解析容错）；规范无 gen_ai.usage.cost，成本回记账层

P1-01（2026-11-27 第二评审上调 P0）：**观测是叠加不是依赖**——opentelemetry-sdk 缺失时
本模块必须仍可导入（NoopSpan + uuid4 回退 trace_id），否则 Inbox/Copilot/问数/抽取/触发器
全部 500（核查实测）。SDK 存在但初始化/导出失败同样静默降级为 Noop，不阻断业务主链。
"""
from __future__ import annotations

import os
import uuid

from .log import get_logger

log = get_logger("otel")

# SDK 可选（P1-01）：ImportError/版本不兼容 → _OTEL_AVAILABLE=False，全部 API 走 Noop
try:
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

    _OTEL_AVAILABLE = True
except Exception:  # ImportError 或版本不兼容——观测降级，业务不受影响
    trace = None  # type: ignore[assignment]
    Resource = TracerProvider = BatchSpanProcessor = ConsoleSpanExporter = None  # type: ignore[assignment,multiple-statements]
    _OTEL_AVAILABLE = False

_provider = None  # TracerProvider | None（有 SDK 时）
_OTLP_READY = False


class _NoopSpan:
    """观测降级替身：接口对齐 OTel Span 的被用面（set_attribute/end/record_exception）。

    llm_gateway._llm_span 与 worker.trigger_tasks 在无 SDK 环境拿到本对象——
    埋点调用全部空转，业务路径零改动。"""

    def set_attribute(self, key: str, value) -> None:  # noqa: ANN001
        return None

    def set_attributes(self, attributes: dict) -> None:
        return None

    def record_exception(self, exception: BaseException, **kwargs) -> None:  # noqa: ANN001
        return None

    def end(self) -> None:
        return None

    @property
    def is_recording(self) -> bool:
        return False


def otel_status() -> dict:
    """/health/ready 能力探针（§7.5）：available=包可导入；exporting=OTLP 已挂。"""
    return {"available": _OTEL_AVAILABLE, "exporting": _OTLP_READY}


def _init():
    """TracerProvider 懒初始化；任何失败降级为 None（调用方走 Noop），不在首次调用抛错。"""
    global _provider, _OTLP_READY
    if not _OTEL_AVAILABLE:
        return None
    if _provider is not None:
        return _provider
    try:
        provider = TracerProvider(resource=Resource.create({"service.name": "novacrm"}))
        endpoint = os.environ.get("NOVA_OTEL_ENDPOINT", "")
        if endpoint:
            try:
                # OTLP HTTP 导出（Langfuse v3 原生端点 /api/public/otel；鉴权经 Basic 公钥:密钥）
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

                provider.add_span_processor(BatchSpanProcessor(
                    OTLPSpanExporter(endpoint=endpoint,
                                     headers={"Authorization": f"Basic {os.environ.get('NOVA_OTEL_BASIC', '')}"})))
                _OTLP_READY = True
            except Exception as exc:  # 导出器缺失/配置错 → 记账层继续（观测降级显式告警）
                log.awarning("OTLP exporter init failed——trace 仍在进程内与记账层", error=str(exc))
        else:
            # 无端点：仅进程内（测试/开发；Console 导出关闭避免噪声）
            provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
        trace.set_tracer_provider(provider)
        _provider = provider
        return provider
    except Exception as exc:  # SDK 初始化失败 → 静默降级 Noop（P1-01 缺口3：不在首次调用抛错）
        log.awarning("OTel provider init failed——降级 Noop 观测", error=str(exc))
        _provider = None
        return None


def tracer():
    provider = _init()
    return provider.get_tracer("novacrm.ai") if provider else None


def _random_span_id() -> int:
    """跨版本取随机 span_id：RandomIdGenerator 在不同 OTel 版本类名/路径有差
    （id_generator.RandomIdGenerator / 旧 RandomIdsGenerator），兜底 urandom 8 字节。"""
    try:
        from opentelemetry.sdk.trace.id_generator import RandomIdGenerator

        return RandomIdGenerator().generate_span_id()
    except ImportError:
        return int.from_bytes(os.urandom(8), "big")


def new_trace_id() -> str:
    """OTel 128-bit trace id 的 hex 形态（三处同值的权威来源）。

    无 SDK/初始化失败 → uuid4().hex（仍为 32 位 hex——agent_runs/llm_calls.trace_id
    记账不断链，P1-01 缺口1）。"""
    provider = _init()
    if provider is None:
        return uuid.uuid4().hex
    try:
        return trace.format_trace_id(provider.get_tracer("novacrm.ai").start_span("probe").get_span_context().trace_id)
    except Exception:
        return uuid.uuid4().hex


def start_run_span(name: str, trace_id_hex: str, attributes: dict | None = None):
    """以既有 trace_id 起_span（run 级；attributes = gen_ai.* 快照字段）。"""
    provider = _init()
    if provider is None:
        return _NoopSpan()
    tid = int(trace_id_hex, 16)
    span_ctx = trace.SpanContext(trace_id=tid, span_id=trace.NonRecordingSpan(
        trace.SpanContext(trace_id=tid, span_id=1)).get_span_context().span_id, is_remote=False)
    # 简化：新建 span 挂到该 trace（v1 不做远程父上下文注入——Langfuse 侧以 trace_id 聚合）
    return provider.get_tracer("novacrm.ai").start_as_current_span(
        name, context=trace.set_span_in_context(trace.NonRecordingSpan(span_ctx)),
        attributes=attributes or {})


def start_detached_span(name: str, trace_id_hex: str, attributes: dict | None = None):
    """起一个调用级 span，调用方手动 end()（B-G03：LLM 调用 / 触发任务的埋点载体）。

    与 start_run_span（with 语义）不同：调用路径有多个 return/raise 出口，装饰器或
    finally 段需要显式 end——未 end 的 span 不会被 BatchSpanProcessor 导出，等于没埋。
    span_id 随机生成（不与既有 span 冲突）；trace_id 与 llm_calls/agent_runs 同值。"""
    provider = _init()
    if provider is None:
        return _NoopSpan()
    span_id = _random_span_id()
    tid = int(trace_id_hex, 16)
    span_ctx = trace.SpanContext(trace_id=tid, span_id=span_id, is_remote=False)
    return provider.get_tracer("novacrm.ai").start_span(
        name, context=trace.set_span_in_context(trace.NonRecordingSpan(span_ctx)),
        attributes=attributes or {})
