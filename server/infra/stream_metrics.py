"""流式答复事件的统一定量口径（单一事实源；PERF_DESIGN §4.3〔P6〕）。

问题背景：novacrm 运行时侧已有 `llm_calls.first_token_ms`（真值口径，见
`infra/llm_gateway.stream_chat_completion`），但压测侧此前没有同一口径的采集与判定——
若压测脚本自行定义「首字」，会出现「同名指标、两种粒度」（来源课程教训：片段按 token
产出与按字符产出两种服务端形态下，直接拿片段间隔当 TPOT 得到的是**字符事件间隔**）。

本模块把片段事件统一换算到 token 边界之后再计算时延指标，是 TTFT / TPOT / 流式
吞吐的**唯一口径定义处**；压测脚本（tools/perf/*）、E2E（tools/e2e/stream_e2e_test.py）
与运行时落点（llm_calls.first_token_ms 的语义注释）都指向这里。

口径规则（〔P6〕，迁移自《Agent 性能测试实战 30 讲》配套资产仓库
`app/harness/stream_metrics.py` 的口径思想，实现为本仓重写——CC BY-NC-SA 4.0 边界见
PERF_DESIGN §3）：

- 片段事件：`(content, 到达时刻 ms)` 序列（SSE/WS 的 delta 帧）；
- **有效片段判定**：只排除协议层空内容（`None` / 空串）。心跳与角色声明在传输层已按
  非文本帧处理；**空白字符属于答复文本内容**（如 "iPhone 15 Pro" 的空格），不做 strip
  判定，否则破坏答复原文与 token 边界；
- **token 边界**：`tokenize()`（本模块，确定性规则）——中文字符单字成 token、连续非空白
  非 CJK 串成一个 token、连续空白成一个 token。与 `mock-perf` provider（llm_gateway）
  的确定性产出同源，保证压测侧实测 TPOT 可复算；
- **token 到达时刻** = 该 token **末字符**所属片段事件的到达时刻（同一片段内的多个 token
  共享该片段到达时刻，相邻差为 0——单一口径如此定义，JS 侧 segments.js 同语义）；
- **TTFT** = 首个有效片段的到达时刻（客户端口径，含网络传输）；
- **TPOT** = 相邻 token 到达时刻差的均值，单位 ms/token，仅 token 数 > 1 时适用；
- **字符事件间隔单独保留**，只作流式节奏校准，**不得读作 TPOT**；
- **缺失与不适用一律记 `None`，不填 0**（样本缺失填零会把 P99 人为拉低——课程第 04 讲）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

# 间隔样本保留上限（逐笔产物体积控制）
MAX_INTERVAL_SAMPLES = 100

TOKEN_BOUNDARY_SOURCE = "infra/stream_metrics.py::tokenize"
TPOT_UNIT = "ms/token（按 infra/stream_metrics.py::tokenize 的确定性边界聚合）"
CHAR_INTERVAL_UNIT = "ms/片段事件（仅作流式节奏校准，不得读作 TPOT）"

# 确定性 token 边界：CJK 汉字/扩展 A/中文标点/全角标点单字成 token；
# 其余「连续非空白且非 CJK」为一个 token；连续空白为一个 token。
_TOKEN_RE = re.compile(
    r"[\u3400-\u4dbf\u4e00-\u9fff\u3000-\u303f\uff01-\uff65]"
    r"|[^\s\u3400-\u4dbf\u4e00-\u9fff\u3000-\u303f\uff01-\uff65]+"
    r"|\s+"
)


def tokenize(text: Any) -> list[str]:
    """确定性 token 边界（单一事实源）。

    输入 `None` / 非字符串返回空列表（协议层空内容不产 token）。
    规则与 `tools/perf/lib/segments.js::tokenize`（JS 侧压测镜像）逐条对齐，
    改动任何一侧必须同步另一侧（`scripts/check_perf_parity.py` 机检 tokenize 规则指纹）。
    """
    if text is None:
        return []
    return _TOKEN_RE.findall(str(text))


def is_effective_answer(content: Any) -> bool:
    """有效答复片段判定：只排除协议层空内容（`None` / 空串）。

    心跳在 SSE 中是注释行，由采集脚本按行前缀忽略；这里负责空内容块。
    空白字符是答复正文的一部分（英文单词、单号之间的空格），必须保留。
    """
    if content is None:
        return False
    return str(content) != ""


@dataclass
class StreamStats:
    """流式指标计算结果（缺失与不适用一律 `None`，不填 0）。"""

    ttft_ms: float | None = None
    tpot_ms: float | None = None
    token_count: int = 0
    first_token_at_ms: float | None = None
    last_token_at_ms: float | None = None
    empty_chunks: int = 0
    effective_chunks: int = 0
    char_interval_ms: list[float] = field(default_factory=list)
    token_boundary_source: str = TOKEN_BOUNDARY_SOURCE
    tpot_unit: str = TPOT_UNIT

    def as_dict(self) -> dict:
        return {
            "ttft_ms": self.ttft_ms,
            "tpot_ms": self.tpot_ms,
            "token_count": self.token_count,
            "first_token_at_ms": self.first_token_at_ms,
            "last_token_at_ms": self.last_token_at_ms,
            "empty_chunks": self.empty_chunks,
            "effective_chunks": self.effective_chunks,
            "char_interval_ms": self.char_interval_ms,
            "token_boundary_source": self.token_boundary_source,
            "tpot_unit": self.tpot_unit,
            "char_interval_unit": CHAR_INTERVAL_UNIT,
        }


def _intervals(times: Iterable[float | None]) -> list[float]:
    """相邻时刻差（ms），跳过缺失时刻。"""
    out: list[float] = []
    prev: float | None = None
    for t in times:
        if t is None:
            continue
        if prev is not None:
            out.append(round(t - prev, 3))
        prev = t
    return out


def compute_stream_metrics(events: Iterable[Any]) -> StreamStats:
    """把片段事件流换算到 token 边界并计算时延指标（口径见模块 docstring）。

    `events`：`(content, t_ms)` 二元组序列，也容忍裸 content（时刻缺失 → None）。
    """
    stats = StreamStats()
    token_times: list[float | None] = []
    char_times: list[float | None] = []

    for item in events:
        if isinstance(item, (tuple, list)):
            content = item[0] if item else None
            t_ms = item[1] if len(item) > 1 else None
        else:
            content, t_ms = item, None
        stamp: float | None
        try:
            stamp = None if t_ms is None else float(t_ms)
        except (TypeError, ValueError):
            stamp = None
        if not is_effective_answer(content):
            stats.empty_chunks += 1
            continue  # 空块/心跳不充当首 Token、不进任何样本（缺失不填零）
        stats.effective_chunks += 1
        if stats.ttft_ms is None:
            stats.ttft_ms = stamp  # 首个有效片段到达时刻；片段时刻缺失则 TTFT 亦缺失
        char_times.append(stamp)
        tokens = tokenize(content)
        if not tokens:
            # 理论上到不了这里（有效片段至少含一个 token）；防御：不产 token 的片段只进字符流
            continue
        stats.token_count += len(tokens)
        if stats.first_token_at_ms is None:
            stats.first_token_at_ms = stamp
        stats.last_token_at_ms = stamp
        token_times.extend([stamp] * len(tokens))

    stats.char_interval_ms = _intervals(char_times)[:MAX_INTERVAL_SAMPLES]
    token_intervals = _intervals(token_times)
    if len(token_intervals) > 0 and stats.token_count > 1:
        stats.tpot_ms = round(sum(token_intervals) / len(token_intervals), 3)
    return stats


def judge_from_stats(stats: StreamStats) -> dict:
    """把 StreamStats 折算成判定器可消费的扁平字段（与 k6 侧 segments.js 同名同义）。"""
    return {
        "ttft_ms": stats.ttft_ms,
        "tpot_ms": stats.tpot_ms,
        "token_count": stats.token_count,
        "empty_chunks": stats.empty_chunks,
    }
