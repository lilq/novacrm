"""进程内指标（I7 观测；Prometheus 文本格式 0.0.4，不引入第三方依赖）。

暴露面：API 容器的 /metrics（nginx 只对外转发 /api/、/ws 与静态站点，该路径不经公网）。

- 请求量 / 时延：按「规范化路径」与状态码打标——路径里 ≥3 位的数字段替换为 {id}，标签基数有界；
  时延只按 list / detail / write / other 四类打标（OPS §4.2〔O26〕：列表 <500ms、详情 <800ms 分别告警）
- 模型调用池排队等待与首字时延：〔O10〕「队列等待 P95 > 2s」「interactive 首字 P95 > 3s」的数据源
- 业务 / AI 指标**不在进程内累加**：抓取时调用 SECURITY DEFINER 汇总函数 fn_metrics_snapshot()
  （跨租户只出聚合数；应用角色不因此获得任何跨租户读权限）

口径说明：进程内计数在重启后归零——rate / 比例类告警在 Prometheus 侧用 rate()/increase() 计算，不受影响；
需要绝对值的指标（运行数、发件箱积压等）一律取自数据库快照。worker / scheduler 进程内的调用不经本端点，
其时延由 agent_runs / llm_calls 账本体现（快照口径）。"""

from __future__ import annotations

import re
import threading
import time

from infra.log import get_logger

log = get_logger("metrics")

_LOCK = threading.Lock()
_SERIES: list["_Counter | _Histogram"] = []


def _esc(v: object) -> str:
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class _Counter:
    def __init__(self, name: str, help_text: str, labels: tuple[str, ...]) -> None:
        self.name, self.help, self.labels = name, help_text, labels
        self.values: dict[tuple[str, ...], float] = {}
        _SERIES.append(self)

    def inc(self, *label_values: object, amount: float = 1) -> None:
        key = tuple(str(v) for v in label_values)
        with _LOCK:
            self.values[key] = self.values.get(key, 0.0) + amount

    def render(self) -> list[str]:
        out = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} counter"]
        if not self.values:  # 没有样本时也输出一行 0，保证 rate() 表达式两侧都有序列
            return out + [self.name + "{" + ", ".join(f'{l}=""' for l in self.labels) + "}" + " 0"]
        for key, v in sorted(self.values.items()):
            out.append(f"{self.name}{{{','.join(f'{l}=\"{_esc(k)}\"' for l, k in zip(self.labels, key))}}} {v:g}")
        return out


class _Histogram:
    def __init__(self, name: str, help_text: str, labels: tuple[str, ...], buckets: tuple[float, ...]) -> None:
        self.name, self.help, self.labels, self.buckets = name, help_text, labels, buckets
        self.data: dict[tuple[str, ...], list[int]] = {}
        self.sums: dict[tuple[str, ...], float] = {}
        _SERIES.append(self)

    def observe(self, value: float, *label_values: object) -> None:
        key = tuple(str(v) for v in label_values)
        with _LOCK:
            counts = self.data.setdefault(key, [0] * len(self.buckets))
            for i, b in enumerate(self.buckets):
                if value <= b:
                    counts[i] += 1
            self.sums[key] = self.sums.get(key, 0.0) + value

    def render(self) -> list[str]:
        out = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} histogram"]
        keys = sorted(self.data) or [tuple("" for _ in self.labels)]  # 无样本时输出全 0 的桶
        for key in keys:
            counts = self.data.get(key, [0] * len(self.buckets))
            tag = "".join(f'{l}="{_esc(k)}",' for l, k in zip(self.labels, key))  # 每个标签后带逗号，后接 le=
            total = sum(counts)
            for i, b in enumerate(self.buckets):
                out.append(f"{self.name}_bucket{{{tag}le=\"{b:g}\"}} {counts[i]}")
            out.append(f"{self.name}_bucket{{{tag}le=\"+Inf\"}} {total}")
            out.append(f"{self.name}_sum{{{tag.rstrip(",")}}} {self.sums.get(key, 0.0):g}")
            out.append(f"{self.name}_count{{{tag.rstrip(",")}}} {total}")
        return out


# ── 指标定义 ──────────────────────────────────────────────────────────────
HTTP_REQUESTS = _Counter("nova_http_requests_total", "HTTP 请求累计（按方法、规范化路径、状态码）", ("method", "route", "code"))
HTTP_DURATION = _Histogram(
    "nova_http_request_duration_seconds", "HTTP 请求时延（秒；按 list / detail / write / other 分类）", ("route_class",),
    buckets=(0.05, 0.1, 0.25, 0.5, 0.8, 1.0, 2.5, 5.0, 10.0))
POOL_WAIT = _Histogram(
    "nova_llm_pool_wait_seconds", "模型调用池排队等待（秒；interactive 档 P95 > 2s 告警的数据源）", ("pool", "outcome"),
    buckets=(0.1, 0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 10.0, 30.0))
FIRST_TOKEN = _Histogram(
    "nova_llm_first_token_seconds", "模型调用首字时延，含排队（秒；interactive 档 P95 > 3s 告警的数据源）", ("pool",),
    buckets=(0.5, 1.0, 2.0, 3.0, 5.0, 10.0, 30.0))
# 安全控制可观测（SECURITY §8.3/SG17：基线要有可重跑判据，而不是只有措辞）
SECURITY_EVENTS = _Counter("nova_security_events_total", "安全事件台账写入（按分级/来源）",
                           ("severity", "source"))
SECURITY_CONTROL_REJECTS = _Counter("nova_security_control_rejects_total",
                                    "安全控制拒绝次数（写限流/导出并发等）", ("control",))
# 降级可观测（W0.4）：业务/AI 降级统一计数（观测采集失败不得计入，避免污染）
DEGRADED = _Counter("nova_degraded_total", "业务/AI 降级次数（按原因、角色）", ("reason", "role"))
# 观测旁路健康度（PERF_DESIGN §11.2〔P12〕）：OTLP 导出结果计数——终态异步批量、失败只计数
# 不抛错；压测写放大下导出失败率突增记为「观测降级」而非业务失败（观测不干扰测量）
OTEL_EXPORT = _Counter("nova_otel_export_total", "OTLP 导出结果计数（ok/failed；观测旁路健康度）", ("result",))

_ID_SEGMENT = re.compile(r"/\d{3,}(?=/|$)")


def normalize_path(path: str) -> str:
    """路径里 ≥3 位的数字段替换为 {id}：雪花 ID 与业务编号不会撑爆标签基数。"""
    return _ID_SEGMENT.sub("/{id}", path.split("?", 1)[0])[:120]


def route_class(method: str, path: str) -> str:
    norm = normalize_path(path)
    if method in ("GET", "HEAD"):
        return "detail" if norm.endswith("/{id}") else "list"
    return "write" if method in ("POST", "PUT", "PATCH", "DELETE") else "other"


class MetricsMiddleware:
    """纯 ASGI 中间件：记录请求量与时延。跳过 /metrics 自身，避免抓取请求污染可用率口径。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope.get("path", "").rstrip("/") == "/metrics":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status_holder: list[str] = []

        async def send_wrapper(message) -> None:
            if message["type"] == "http.response.start" and not status_holder:
                status_holder.append(str(message["status"]))
                HTTP_REQUESTS.inc(scope.get("method", ""), normalize_path(scope.get("path", "")), status_holder[0])
                HTTP_DURATION.observe(time.perf_counter() - start, route_class(scope.get("method", ""), scope.get("path", "")))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            if not status_holder:  # 没走到响应头就断开（客户端中断 / 进程异常）：按 5xx 口径计入，可用率不虚高
                status_holder.append("500")
                HTTP_REQUESTS.inc(scope.get("method", ""), normalize_path(scope.get("path", "")), "500")


def render_process() -> str:
    """进程内指标（Prometheus 文本格式）。"""
    with _LOCK:
        lines: list[str] = []
        for s in _SERIES:
            lines.extend(s.render())
    return "\n".join(lines) + "\n"


# ── 数据库快照（跨租户聚合数，经 SECURITY DEFINER 函数） ──────────────────
def _gauge(name: str, value, **labels) -> str:
    tag = ",".join(f'{k}="{_esc(v)}"' for k, v in labels.items())
    return f"{name}{{{tag}}} {value:g}" if tag else f"{name} {value:g}"


def render_snapshot(snap: dict) -> list[str]:
    out: list[str] = []
    for a in snap.get("agents") or []:
        ag = a.get("agent_id") or ""
        out.append(_gauge("nova_agent_runs_24h", a["runs_24h"], agent=ag))
        out.append(_gauge("nova_agent_failed_24h", a["failed_24h"], agent=ag))
        out.append(_gauge("nova_agent_consecutive_failures", a["consecutive_failures"], agent=ag))
    for u in snap.get("undo") or []:
        ag = u.get("agent_id") or ""
        out.append(_gauge("nova_agent_auto_applied_7d", u["auto_7d"], agent=ag))
        out.append(_gauge("nova_agent_undone_7d", u["undone_7d"], agent=ag))
    tok = snap.get("tokens") or {}
    for day in ("today", "yesterday"):
        out.append(_gauge("nova_llm_tokens", tok.get(f"{day}_in", 0), day=day, direction="in"))
        out.append(_gauge("nova_llm_tokens", tok.get(f"{day}_out", 0), day=day, direction="out"))
    tr = snap.get("truncated") or {}
    out.append(_gauge("nova_llm_judged_calls_7d", tr.get("judged_7d", 0)))
    out.append(_gauge("nova_llm_truncated_calls_7d", tr.get("truncated_7d", 0)))
    ob = snap.get("outbox") or {}
    out.append(_gauge("nova_outbox_backlog", ob.get("backlog", 0)))
    out.append(_gauge("nova_outbox_oldest_undispatched_seconds", ob.get("oldest_age_s", 0)))
    for r in snap.get("rules") or []:
        if r.get("consecutive_failures", 0) > 0:
            out.append(_gauge("nova_rule_consecutive_failures", r["consecutive_failures"], rule=r.get("rule_code") or ""))
    mem = snap.get("memory") or {}
    out.append(_gauge("nova_memory_active", mem.get("active", 0), scope="object"))
    out.append(_gauge("nova_memory_proposed", mem.get("proposed", 0), scope="object"))
    gov = snap.get("governance") or {}
    out.append(_gauge("nova_files_quarantined", gov.get("files_quarantined", 0)))
    out.append(_gauge("nova_kill_switch_on", gov.get("kill_switch_on", 0)))
    return out


def render_db_pool() -> str:
    """连接池指标（容量修复）：池耗尽前就能在 Prometheus 看到 checkedout/size 逼近 1。"""
    try:
        from infra.db import pool_stats

        s = pool_stats()
    except Exception:
        return ""
    return "\n".join([
        _gauge("nova_db_pool_size", s["size"]),
        _gauge("nova_db_pool_checkedout", s["checkedout"]),
        _gauge("nova_db_pool_checkedin", s["checkedin"]),
        _gauge("nova_db_pool_overflow", s["overflow"]),
    ]) + "\n"


async def render_all() -> str:
    """进程内指标 + 数据库快照；快照失败不影响进程内指标输出，以 nova_metrics_db_up=0 暴露。"""
    parts = [render_process(), render_db_pool()]
    try:
        from sqlalchemy import text

        from infra.db import tenant_session

        async with tenant_session(None) as session:  # 平台级聚合：函数内部自行取数，不绑定租户
            snap = (await session.execute(text("SELECT fn_metrics_snapshot()"))).scalar()
        parts.append("\n".join(render_snapshot(snap or {})) + "\n")
        up = 1
    except Exception as exc:  # noqa: BLE001 — 观测不能拖垮被抓取方；失败如实暴露为 0
        log.warning(f"metrics db snapshot failed: {exc}")
        up = 0
    parts.append(f"nova_metrics_db_up {up}\n")
    return "".join(parts)
