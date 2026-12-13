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

import atexit
import os
import re
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar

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
_shutdown_registered = False
# 当前 run 级 span：网关据此把 LLM/工具 span 挂到同一 trace 的父子树上，
# 不必要求每个调用点都显式传 trace_id（异步任务内 ContextVar 自动随协程传播）。
_current_span: ContextVar = ContextVar("novacrm_current_span", default=None)

# ── trace 规范必备 tag（AI_EVAL §6.2）：所有 run span 统一补齐，避免各调用点各写一套 ──
RUN_TAG_KEYS = ("tenant_id", "agent_id", "skill_id", "skill_version", "run_id",
                "trigger", "effect", "taint", "data_class_max", "model_route",
                "degraded", "queue_tier", "env", "eval_run_id")


def run_span_attributes(*, tenant_id: int | None = None, agent_id: str | None = None,
                        skill_id: str | None = None, skill_version: str | None = None,
                        run_id: int | str | None = None, trigger: str | None = None,
                        effect: str | None = None, taint: int | None = None,
                        data_class_max: int | None = None, model_route: str | None = None,
                        degraded: bool | None = None, queue_tier: str | None = None,
                        env: str | None = None, eval_run_id: int | None = None,
                        security_hit: bool = False, **extra) -> dict:
    """构造 run span 的规范 tag（None 不落属性；`skill_id@version` 合成一列）。"""
    values = {
        "tenant_id": tenant_id, "agent_id": agent_id, "skill_id": skill_id,
        "skill_version": skill_version, "run_id": run_id, "trigger": trigger,
        "effect": effect, "taint": taint, "data_class_max": data_class_max,
        "model_route": model_route, "degraded": degraded, "queue_tier": queue_tier,
        "env": env, "eval_run_id": eval_run_id,
    }
    attrs = {f"novacrm.{k}": v for k, v in values.items() if v is not None}
    if skill_id and skill_version:
        attrs["novacrm.skill"] = f"{skill_id}@{skill_version}"
    if security_hit:
        attrs["novacrm.security_hit"] = True
        attrs["novacrm.sample_always"] = True
    for key, value in extra.items():
        if value is not None:
            attrs[f"novacrm.{key}"] = value
    return attrs


def should_sample_span(attributes: dict | None, trace_id_hex: str | None = None) -> bool:
    """采样策略（AI_EVAL §9.1）：失败/拒绝/CONFIRM_WRITE/安全命中全采；成功低风险按比例。

    `NOVA_OTEL_SAMPLE_RATIO`（旧口径）显式设置时优先，保持既有部署行为可回退。
    """
    if os.environ.get("NOVA_OTEL_SAMPLE_RATIO") is not None:
        try:
            if float(os.environ["NOVA_OTEL_SAMPLE_RATIO"]) >= 1:
                return True
        except ValueError:
            pass
    attrs = attributes or {}
    if (attrs.get("novacrm.sample_always") or attrs.get("novacrm.security_hit")
            or str(attrs.get("novacrm.outcome") or "") in ("fail", "denied")
            or str(attrs.get("novacrm.effect") or "") in ("CONFIRM_WRITE", "AUTO_WRITE")):
        return True
    try:
        ratio = float(os.environ.get("NOVA_OTEL_SUCCESS_SAMPLE_RATIO", "0.1"))
    except ValueError:
        ratio = 0.1
    if ratio >= 1:
        return True
    if ratio <= 0:
        return False
    # trace id 低 64 位做确定性抽样（同一 trace 结论稳定，可复现）
    key = int(str(trace_id_hex or uuid.uuid4().hex)[-16:], 16)
    return (key % 10000) < int(ratio * 10000)


if _OTEL_AVAILABLE:
    from opentelemetry.sdk.trace.sampling import Decision, Sampler, SamplingResult

    class NovaSampler(Sampler):
        """按 span 属性决定采样：安全/失败全采，成功低风险按比例。"""

        def should_sample(self, parent_context, trace_id, name, kind=None,
                          attributes=None, links=None, trace_state=None):  # noqa: ANN001
            hex_id = trace.format_trace_id(trace_id) if trace_id else None
            if should_sample_span(attributes, hex_id):
                return SamplingResult(Decision.RECORD_AND_SAMPLE, attributes)
            return SamplingResult(Decision.DROP)

        def get_description(self) -> str:
            return "NovaSampler(fail/safety=always, success=ratio)"


# ── 入站脱敏（AI_DESIGN §10.3：trace 明文只进自托管 ClickHouse，手机号/证件号/银行卡先掩码）──
_MOBILE_RE = re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)")
_IDCARD_RE = re.compile(r"(?<!\d)(\d{6})\d{8}(\d{3}[\dXx])(?!\d)")
_BANK_RE = re.compile(r"(?<!\d)(\d{4})\d{8,11}(\d{4})(?!\d)")
_EMAIL_RE = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")


def redact_text(text: object, limit: int = 8000) -> str:
    """trace 属性脱敏 + 截断；任何异常都不影响埋点（观测失败不能反向阻断业务）。"""
    if text is None:
        return ""
    try:
        s = str(text)
        s = _IDCARD_RE.sub(r"\1********\2", s)
        s = _BANK_RE.sub(r"\1********\2", s)
        s = _MOBILE_RE.sub(r"\1****\2", s)
        s = _EMAIL_RE.sub(r"\1***\2", s)
        return s if len(s) <= limit else s[:limit] + "…"
    except Exception:
        return ""


class _NoopSpan:
    """观测降级替身：接口对齐 OTel Span 的被用面（set_attribute/end/record_exception）。

    llm_gateway._llm_span 与 worker.trigger_tasks 在无 SDK 环境拿到本对象——
    埋点调用全部空转，业务路径零改动。同时保留 trace_id_hex，供记账层继续生成同值 id。"""

    def __init__(self, trace_id_hex: str | None = None) -> None:
        self.trace_id_hex = trace_id_hex

    def set_attribute(self, key: str, value) -> None:  # noqa: ANN001
        return None

    def set_attributes(self, attributes: dict) -> None:
        return None

    def record_exception(self, exception: BaseException, **kwargs) -> None:  # noqa: ANN001
        return None

    def set_status(self, status) -> None:  # noqa: ANN001
        return None

    def add_event(self, name: str, attributes: dict | None = None) -> None:
        return None

    def update_name(self, name: str) -> None:
        return None

    def get_span_context(self):
        return None

    def end(self) -> None:
        return None

    @property
    def is_recording(self) -> bool:
        return False

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False


def otel_status() -> dict:
    """/health/ready 能力探针（§7.5）：available=包可导入；exporting=OTLP 已挂。

    主动触发懒初始化：否则首次 LLM 调用前探针恒为 exporting=false，运维会误判导出未配置。"""
    _init()
    return {"available": _OTEL_AVAILABLE, "exporting": _OTLP_READY}


class _HealthExporter:
    """OTLP 导出器健康度代理（PERF_DESIGN §11.2〔P12〕观测旁路三约束之「导出健康度」）。

    - 成功/失败只经 infra.metrics.OTEL_EXPORT 计数（/metrics 暴露，Grafana panel 读取）；
    - 失败吞掉异常返回 FAILURE——**观测失败永不反向阻断业务**（P1-01 同源原则）；
    - 其余方法透传内层 exporter（BatchSpanProcessor 只需要 export/shutdown/force_flush）。
    """

    def __init__(self, inner) -> None:  # noqa: ANN001
        self._inner = inner

    def export(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN201
        # SpanExportResult 在 _OTEL_AVAILABLE 时已随顶层导入可用；导出器只在该分支创建
        from opentelemetry.sdk.trace.export import SpanExportResult
        from .metrics import OTEL_EXPORT

        try:
            result = self._inner.export(*args, **kwargs)
            OTEL_EXPORT.inc("ok")
            return result
        except Exception as exc:  # noqa: BLE001 —— 有意吞异常：观测降级不阻断业务（PERF_DESIGN §11.2〔P12〕），失败经 OTEL_EXPORT 计数 + debug 日志
            OTEL_EXPORT.inc("failed")
            log.debug("otlp export failed——只计数不阻断（观测降级）", error=str(exc)[:160])
            return SpanExportResult.FAILURE

    def shutdown(self):  # noqa: ANN201
        return getattr(self._inner, "shutdown", lambda: None)()

    def force_flush(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN201
        fn = getattr(self._inner, "force_flush", None)
        return fn(*args, **kwargs) if fn else True


def shutdown_otel() -> None:
    """进程退出前 flush：BatchSpanProcessor 未 flush 时最后一批 span 会丢。"""
    global _provider
    provider = _provider
    _provider = None
    if provider is not None:
        try:
            provider.force_flush(timeout_millis=5000)
        except Exception:  # noqa: S110
            pass
        try:
            provider.shutdown()
        except Exception:  # noqa: S110
            pass


def _init():
    """TracerProvider 懒初始化；任何失败降级为 None（调用方走 Noop），不在首次调用抛错。"""
    global _provider, _OTLP_READY, _shutdown_registered
    if not _OTEL_AVAILABLE:
        return None
    if _provider is not None:
        return _provider
    try:
        resource = Resource.create({
            "service.name": "novacrm",
            "service.version": os.environ.get("NOVA_VERSION", "0.1.0-i0"),
            "deployment.environment": os.environ.get("NOVA_ENV", "dev"),
        })
        # 采样（AI_EVAL §9.1）：失败/拒绝/确认写/安全命中全采；成功低风险按
        # NOVA_OTEL_SUCCESS_SAMPLE_RATIO（默认 0.1）。旧 NOVA_OTEL_SAMPLE_RATIO 显式
        # 设置 >=1 时仍全量（部署回退开关）。
        sampler = NovaSampler() if _OTEL_AVAILABLE else None
        provider = TracerProvider(resource=resource, sampler=sampler) if sampler else TracerProvider(resource=resource)
        endpoint = os.environ.get("NOVA_OTEL_ENDPOINT", "").rstrip("/")
        if endpoint and not endpoint.endswith("/v1/traces"):
            # OTLPSpanExporter(endpoint=...) 是完整 URL 语义（不自动拼 ingest 路径）：
            # 兼容 base 路径配置口径（http://langfuse-web:3000/api/public/otel），
            # 实际 POST 目标须为 <base>/v1/traces——2026-12-04 端到端验收实证 404 后补拼。
            endpoint += "/v1/traces"
        if endpoint:
            try:
                # OTLP HTTP 导出（Langfuse v3 原生端点 /api/public/otel；鉴权经 Basic 公钥:密钥）
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

                # 显式禁用 requests 的环境代理：api 容器设置了 HTTP(S)_PROXY，若 Langfuse 容器名
                # 不在 NO_PROXY，导出会被送进 egress-proxy（拒绝私网段）并静默失败。
                session = None
                try:
                    import requests

                    session = requests.Session()
                    session.trust_env = False
                except Exception:
                    session = None
                headers = {"Authorization": f"Basic {os.environ.get('NOVA_OTEL_BASIC', '')}"}
                try:
                    exporter = (OTLPSpanExporter(endpoint=endpoint, headers=headers, session=session)
                                if session is not None else OTLPSpanExporter(endpoint=endpoint, headers=headers))
                except TypeError:
                    # 旧版 exporter 无 session 参数：退回默认（此时依赖 NO_PROXY 兜底）
                    exporter = OTLPSpanExporter(endpoint=endpoint, headers=headers)
                provider.add_span_processor(BatchSpanProcessor(_HealthExporter(exporter)))
                _OTLP_READY = True
            except Exception as exc:  # 导出器缺失/配置错 → 记账层继续（观测降级显式告警）
                log.warning("OTLP exporter init failed——trace 仍在进程内与记账层", error=str(exc))
        elif os.environ.get("NOVA_OTEL_CONSOLE") == "1":
            # 仅显式开启时才 Console 导出；默认关闭，避免每次批量刷新刷屏。
            provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
        trace.set_tracer_provider(provider)
        _provider = provider
        if not _shutdown_registered:
            atexit.register(shutdown_otel)
            _shutdown_registered = True
        return provider
    except Exception as exc:  # SDK 初始化失败 → 静默降级 Noop（P1-01 缺口3：不在首次调用抛错）
        log.warning("OTel provider init failed——降级 Noop 观测", error=str(exc))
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
    except Exception:
        return int.from_bytes(os.urandom(8), "big")


def new_trace_id() -> str:
    """OTel 128-bit trace id 的 hex 形态（三处同值的权威来源）。

    无 SDK/初始化失败 → uuid4().hex（仍为 32 位 hex——agent_runs/llm_calls.trace_id
    记账不断链，P1-01 缺口1）。此前用「start_span('probe') 后丢弃」的取巧写法，会产生
    永不 end 的 span 对象；这里直接走 RandomIdGenerator，无副作用。"""
    if not _OTEL_AVAILABLE:
        return uuid.uuid4().hex
    try:
        from opentelemetry.sdk.trace.id_generator import RandomIdGenerator

        return trace.format_trace_id(RandomIdGenerator().generate_trace_id())
    except Exception:
        return uuid.uuid4().hex


def span_trace_id(span) -> str | None:  # noqa: ANN001
    """取 span 所属 trace id；NoopSpan 返回初始化时保留的 hex。"""
    if span is None:
        return None
    stored = getattr(span, "trace_id_hex", None)
    if stored:
        return stored
    try:
        ctx = span.get_span_context()
        if ctx is not None and getattr(ctx, "trace_id", 0):
            return trace.format_trace_id(ctx.trace_id)
    except Exception:  # noqa: S110
        pass
    return None


def current_span():
    return _current_span.get()


def current_trace_id() -> str | None:
    """当前协程上下文里的 trace id（网关不显式传参时的兜底来源）。"""
    return span_trace_id(_current_span.get())


def mark_span_error(span, exc: BaseException) -> None:  # noqa: ANN001
    """统一错误标记：Langfuse 以 status=ERROR 判定失败，缺这一步会被显示为成功。"""
    span.set_attribute("error.type", type(exc).__name__)
    span.set_attribute("error.message", str(exc)[:200])
    try:
        from opentelemetry.trace import Status, StatusCode

        span.set_status(Status(StatusCode.ERROR, str(exc)[:200]))
    except Exception:  # noqa: S110
        pass


def start_detached_span(name: str, trace_id_hex: str, attributes: dict | None = None,
                        kind: str = "internal"):
    """起一个调用级 span，调用方手动 end()（B-G03：LLM 调用 / 触发任务的埋点载体）。

    - `kind="client"`：LLM/HTTP 出站调用（OTel SpanKind.CLIENT），其余 INTERNAL
    - 若当前协程已有 run 级 span 且 trace 相同，则作为父上下文——Langfuse 才能看到
      「run → LLM 调用」的父子树，而不是同一 trace 下多个并列根节点
    - span_id 随机生成（不与既有 span 冲突）；trace_id 与 llm_calls/agent_runs 同值"""
    provider = _init()
    if provider is None:
        return _NoopSpan(trace_id_hex)
    try:
        tid = int(trace_id_hex, 16)
    except (TypeError, ValueError):
        trace_id_hex = new_trace_id()
        tid = int(trace_id_hex, 16)
    parent = _current_span.get()
    if parent is not None and not isinstance(parent, _NoopSpan) and span_trace_id(parent) == trace_id_hex:
        ctx = trace.set_span_in_context(parent)
    else:
        # trace_flags 必须显式置 SAMPLED：SpanContext 构造默认 flags=0（未采样），
        # ParentBased 采样器据此把本 span 判死——detached span 全部静默不导出
        # （2026-12-04 端到端验收实证：BSP force_flush 成功但 Langfuse 无 trace）。
        from opentelemetry.trace import TraceFlags

        span_ctx = trace.SpanContext(trace_id=tid, span_id=_random_span_id(), is_remote=False,
                                     trace_flags=TraceFlags(TraceFlags.SAMPLED))
        ctx = trace.set_span_in_context(trace.NonRecordingSpan(span_ctx))
    span_kind = trace.SpanKind.CLIENT if kind == "client" else trace.SpanKind.INTERNAL
    return provider.get_tracer("novacrm.ai").start_span(
        name, context=ctx, kind=span_kind, attributes=attributes or {})


@asynccontextmanager
async def run_span(name: str, attributes: dict | None = None):
    """run 级 span 上下文：生成 trace_id、设为当前 span，退出时 end。

    用法（worker/组装层）：
        async with run_span("trigger.task", {...}) as span:
            ...
    期间经 infra.llm_gateway 发起的调用会自动继承同一 trace 并挂为子 span。"""
    span = start_detached_span(name, new_trace_id(), attributes)
    token = _current_span.set(span)
    try:
        yield span
    finally:
        _current_span.reset(token)
        span.end()
