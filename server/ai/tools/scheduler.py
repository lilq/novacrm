"""CC5 工具执行调度：只读并发、写入独占、有序回填、兄弟中止。

设计口径（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §2.5）：
- 只有「READ + concurrency_safe」的连续调用才进入并行组；遇到写工具/非安全工具切为独占段；
- 每个工具仍由调用方注入的 `execute` 逐条走 `ToolRegistry.call`（判定/幂等/审计/超时/锁不旁路）；
- 结果按**原始调用顺序**返回（不按完成顺序），保证可重放；
- 组内某个调用抛 `ToolUpstream`/`ToolTimeout` 时，仅中止同组尚未开始的兄弟（sibling abort）；
  `ToolPermDenied`/`ToolBadArgs` 是治理/参数结果，不触发兄弟中止；
- 默认并发度 4（`NOVA_MAX_PARALLEL_TOOLS` 可覆盖，租户 overlay 只能收窄）。

本模块不做权限判定、不做事件写入、不做结果治理——它是纯调度器，可单测、可重放。
"""
from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from ai.tools.spec import ToolPermDenied, ToolTimeout, ToolUpstream

ToolExecutor = Callable[[str, dict], Awaitable[object]]
SafePredicate = Callable[[str], bool]

MAX_PARALLEL_TOOLS_DEFAULT = 4
# 并行组内出现这些异常 = 上游不可用，剩余未开始的兄弟不再执行（避免继续打挂上游）
ABORT_ERRORS = (ToolUpstream, ToolTimeout)


def max_parallel_tools() -> int:
    """并行度（环境可覆盖；下限 1，上限 8——防止单租户把事件循环打满）。"""
    try:
        return max(1, min(8, int(os.environ.get("NOVA_MAX_PARALLEL_TOOLS", "") or MAX_PARALLEL_TOOLS_DEFAULT)))
    except ValueError:
        return MAX_PARALLEL_TOOLS_DEFAULT


def resolve_parallel_mode(value: object, env_default: str | None = None) -> str:
    """三态归一：off/shadow/on；布尔值兼容（True=on / False=off）。

    shadow = 只计算分组并回报 `planned_groups`，执行仍串行（观测不改变行为）。
    """
    raw = value if value is not None else os.environ.get("NOVA_TOOL_PARALLEL", env_default or "off")
    text = str(raw).strip().lower()
    if text in ("on", "1", "true", "yes"):
        return "on"
    if text in ("shadow", "observe"):
        return "shadow"
    return "off"


@dataclass
class ScheduledCall:
    """一次待执行的工具调用（call_id 用于回填配对；seq 用于稳定排序）。"""

    call_id: str
    name: str
    args: dict
    dup_count: int = 0
    meta: dict = field(default_factory=dict)


@dataclass
class CallOutcome:
    """执行结果（raw 保留 executor 原始返回值，语义与串行版逐行一致）。"""

    raw: object = None
    error: str = ""
    code: str = ""
    hint: str = ""
    denied: bool = False
    aborted: bool = False
    exception: BaseException | None = None


@dataclass(frozen=True)
class Batch:
    """一个调度段：parallel 段内并发，serial 段独占。indexes 指向 calls 下标。"""

    mode: str
    indexes: tuple[int, ...]


def build_batches(calls: list[ScheduledCall], is_safe: SafePredicate) -> list[Batch]:
    """把连续安全调用合并为并行段；其余调用各自成独占段（保持原顺序）。"""
    batches: list[Batch] = []
    current: list[int] = []
    for idx, call in enumerate(calls):
        if is_safe(call.name):
            current.append(idx)
            continue
        if current:
            batches.append(Batch("parallel", tuple(current)))
            current = []
        batches.append(Batch("serial", (idx,)))
    if current:
        batches.append(Batch("parallel", tuple(current)))
    return batches


def _outcome_from_exception(exc: BaseException) -> CallOutcome:
    if isinstance(exc, ToolPermDenied):
        return CallOutcome(error=str(exc)[:200], code=exc.reason_code or exc.code,
                           hint=exc.hint or "", denied=True, exception=exc)
    return CallOutcome(error=str(exc)[:200], code=getattr(exc, "code", "TOOL.ERROR"),
                       exception=exc)


async def _run_one(execute: ToolExecutor, call: ScheduledCall) -> CallOutcome:
    try:
        return CallOutcome(raw=await execute(call.name, call.args))
    except Exception as exc:  # noqa: BLE001 —— 工具失败转结果，由调用方决定是否中止/记账
        return _outcome_from_exception(exc)


def _aborts_group(outcome: CallOutcome) -> bool:
    return outcome.exception is not None and isinstance(outcome.exception, ABORT_ERRORS)


async def execute_batch(calls: list[ScheduledCall], *, execute: ToolExecutor,
                        is_safe: SafePredicate, parallel: bool = True,
                        max_parallel: int | None = None) -> tuple[list[CallOutcome], list[Batch]]:
    """执行一批调用，返回 (与 calls 同序的结果, 实际使用的分组计划)。

    parallel=False 时按分组计划逐条串行（shadow/off 语义），分组结果仍返回供观测。
    """
    if not calls:
        return [], []
    batches = build_batches(calls, is_safe)
    limit = max(1, int(max_parallel or max_parallel_tools()))
    outcomes: list[CallOutcome | None] = [None] * len(calls)
    for batch in batches:
        if batch.mode == "serial" or not parallel or len(batch.indexes) == 1:
            for idx in batch.indexes:
                outcomes[idx] = await _run_one(execute, calls[idx])
            continue
        await _run_parallel(batch, calls, outcomes, execute, limit)
    return [o if o is not None else CallOutcome(error="missing", code="RUN.NO_RESULT")
            for o in outcomes], batches


async def _run_parallel(batch: Batch, calls: list[ScheduledCall],
                        outcomes: list[CallOutcome | None], execute: ToolExecutor,
                        limit: int) -> None:
    sem = asyncio.Semaphore(limit)
    abort = asyncio.Event()

    async def _worker(idx: int) -> None:
        async with sem:
            if abort.is_set():
                outcomes[idx] = CallOutcome(error="sibling_aborted", code="RUN.SIBLING_ABORTED",
                                            aborted=True)
                return
            out = await _run_one(execute, calls[idx])
            outcomes[idx] = out
            if _aborts_group(out):
                abort.set()

    await asyncio.gather(*(_worker(i) for i in batch.indexes))


__all__ = ["ScheduledCall", "CallOutcome", "Batch", "build_batches", "execute_batch",
           "resolve_parallel_mode", "max_parallel_tools", "MAX_PARALLEL_TOOLS_DEFAULT"]
