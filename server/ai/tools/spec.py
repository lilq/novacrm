"""工具规格与错误（W3.4 拆分）：ToolSpec 数据类、错误码、执行常量。

从 `ai/tools/registry.py` 抽出；registry 通过导入复用，外部 `from ai.tools.registry import ...`
保持可用（registry 仍持有这些名字）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ai.policy.kernel import Effect

MAX_RESULT_CHARS = 50_000          # 工具结果 >50k 字符落盘（AI_DESIGN §9-5；上下文硬顶）
MAX_RESULT_SUMMARY_CHARS = 600
CONSECUTIVE_FAIL_LIMIT = 5          # 同工具连续 5 次失败 → 本次 run 拉黑（TOOLS §8.3）
IDEM_TTL_SECONDS = 24 * 3600        # 幂等持久 24h（GATE-1 G1-6 口径）
WRITE_EFFECTS = {Effect.AUTO_WRITE, Effect.CONFIRM_WRITE}
_HIDDEN = object()                  # field_policies=hidden 的删除哨兵


class ToolError(Exception):
    code = "TOOL.ERROR"

    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.message = msg


class ToolNotFound(ToolError):
    code = "TOOL.NOT_REGISTERED"


class ToolPermDenied(ToolError):
    code = "TOOL.PERM_DENIED"  # 不重试（TOOLS §8.3）；产受限说明

    def __init__(self, msg: str, *, reason_code: str | None = None,
                 hint: str | None = None) -> None:
        super().__init__(msg)
        self.reason_code = reason_code
        self.hint = hint


class ToolBlacklisted(ToolError):
    code = "TOOL.BLACKLISTED"


class ToolTimeout(ToolError):
    code = "TOOL.TIMEOUT"


class ToolBadArgs(ToolError):
    code = "TOOL.BAD_ARGS"


class ToolUpstream(ToolError):
    code = "TOOL.UPSTREAM_ERROR"


class ToolBusy(ToolError):
    """并发/幂等执行中（可重试，非故障）；crm_routes 映射 409。"""
    code = "TOOL.BUSY"


@dataclass
class ToolSpec:
    id: str
    description: str
    effect: Effect
    effect_source: str
    required_permission: str
    trust_class: str
    result_provenance: str
    timeout_ms: int
    queue_class: str
    max_result_bytes: int
    idempotency: dict
    protected_fields: list[str]
    args_schema: dict
    result_schema: dict
    audit: dict
    max_effect_cap: Effect | None = None  # 〔D24〕外部来源/平台硬上限：任何 overlay/skill 只能更低
    field_policies: dict | list = field(default_factory=dict)  # READ 结果字段治理（hidden/masked/aggregate_only）
    concurrency: dict | None = None  # lock_scope: object|tenant|none（空 = 不加锁）
    handler: Callable | None = None  # 组装层注入（api/tool_handlers.py）
    # HM3 守卫管线：配置驱动 PRE/POST checker（名字必须在 ai/tools/checkers.py 登记，
    # contracts fail-closed 校验；空 = 行为与 v1 完全一致）
    pre_checkers: list[str] = field(default_factory=list)
    post_checkers: list[str] = field(default_factory=list)
    # CC1 渐进披露/工具检索：一行摘要、是否延迟到按需检索、检索提示词
    one_line: str = ""
    deferred: bool = False
    search_hints: list[str] = field(default_factory=list)
    # CC5 工具执行调度：只读且可并行安全（写工具必须 False）
    concurrency_safe: bool = False
    # CC10 工具 UI 呈现契约：title/icon/arg_summary/result_preview/danger/card
    ui: dict = field(default_factory=dict)
    # 设计 §3 工具声明：数据分级必填（1–3）；kind 与 effect 一一对应；risk ∈ low/medium/high；
    # target=(对象类型, 入参对象 ID 字段名)；version_field=入参版本字段名；result_cap=结果字节上限。
    data_class: int | None = None
    kind: str = "read"
    risk: str = "low"
    target: tuple[str, str] | None = None
    version_field: str = ""
    result_cap: int = 8192
    parallel_safe: bool = False


__all__ = [
    "MAX_RESULT_CHARS", "MAX_RESULT_SUMMARY_CHARS", "CONSECUTIVE_FAIL_LIMIT", "IDEM_TTL_SECONDS",
    "WRITE_EFFECTS", "ToolError", "ToolNotFound", "ToolPermDenied", "ToolBlacklisted",
    "ToolTimeout", "ToolBadArgs", "ToolUpstream", "ToolBusy", "ToolSpec",
]
