"""恢复语义唯一动词（ADR-057 / 方案 M4）：resume = replay + 喂值。

三条恢复路径（Plan 批准 / 失败重试 / 崩溃重臂）统一走 `resume_run`：
重放事件流 → 校验可恢复性 → 调用方重判（喂值时重新校验，世界可能已变）→
落 `RUN_RESUMED` 事实 → 提交执行。没有第二套恢复动词。

重判是**回调**（`recheck`）：机制层（本模块）不管策略——Plan 的止血/权限/字段级
stale 重判由 plan_service 的既有 `_recheck_preconditions` + `_check_field_stale`
承担，作为回调注入，语义与「喂值时重新校验」完全一致（prodagent scheduler.py:173）。
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ai.runlog.events import (
    KIND_RUN_COMPLETED, KIND_RUN_FAILED, KIND_RUN_INTERRUPTED, KIND_RUN_RESUMED, Event,
)
from ai.runlog.fold import (
    STATUS_COMPLETED, STATUS_FAILED, STATUS_RETRYING, STATUS_RUNNING, STATUS_SUSPENDED,
    RunView, fold_events,
)


class ResumeError(Exception):
    """不可恢复：终态 run / 校验不通过（重判拒绝）。信息进 RUN_RESUMED 拒绝留痕由调用方处理。"""


def is_resumable(view: RunView) -> bool:
    """可恢复 = 挂起（等人）或运行中（崩溃重臂）；终态（completed/failed 且无重试余量）不可。"""
    return view.status in (STATUS_SUSPENDED, STATUS_RUNNING)


async def load_events(session: AsyncSession, run_id: int, tenant_id: int) -> list[Event]:
    """按 seq 载入事件流（租户上下文由 RLS 会话保证；row → Event 纯转换）。"""
    rows = (await session.execute(text(
        "SELECT seq, run_id, tenant_id, kind, payload, trace_id, parent_run_id, gmt_create_time "
        "FROM ai_run_events WHERE run_id = :r AND tenant_id = :t ORDER BY seq"),
        {"r": run_id, "t": tenant_id})).mappings().all()
    return [Event(seq=int(r["seq"]), run_id=int(r["run_id"]), tenant_id=int(r["tenant_id"]),
                  kind=r["kind"], payload=dict(r["payload"] or {}), trace_id=r["trace_id"] or "",
                  parent_run_id=r["parent_run_id"], ts=r["gmt_create_time"]) for r in rows]


async def resume_run_from(events: list[Event], recorder, *, value: dict,
                          recheck: Callable[[RunView, dict], Awaitable[None]] | None = None) -> RunView:
    """resume_run 的事件注入口（DB 形态：调用方先 `await load_events(...)` 再传入）。"""
    view = fold_events(events)
    if not is_resumable(view):
        raise ResumeError(f"run {recorder.run_id} 状态 {view.status} 不可恢复（终态/未知）")
    refused_reason: str | None = None
    if recheck is not None:
        try:
            await recheck(view, value)
        except Exception as exc:  # 重判拒绝：落事实后向上传播（调用方映射错误码）
            await recorder.append(KIND_RUN_RESUMED, {
                "refused": True, "reason": str(exc)[:400], "value_digest": _digest(value)})
            raise ResumeError(str(exc)) from exc
    await recorder.append(KIND_RUN_RESUMED, {
        "refused": False, "resumed_by": value.get("resumed_by"), "retry": bool(value.get("retry")),
        "value_digest": _digest(value), "replayed_events": len(events),
    })
    view.resume_count += 1
    view.status = STATUS_RETRYING if value.get("retry") else STATUS_RUNNING
    return view


async def resume_run(
    session: AsyncSession | None,
    recorder,  # ai.runlog.recorder.RunRecorder
    *,
    value: dict,
    recheck: Callable[[RunView, dict], Awaitable[None]] | None = None,
) -> RunView:
    """恢复入口：replay → 重判（喂值）→ 落 RUN_RESUMED → 返回视图（执行提交由调用方做）。

    - 事件来源：内存 sink 优先（纯内存形态），否则 DB（RLS 会话）；
    - replay 与 live 共用 `fold_events`（单一折叠，ADR-056 决策 2）；
    - 重判抛错 = 拒绝恢复（调用方转 409 STALE/BLOCKED 等）；拒绝同样落
      `RUN_RESUMED(refused=True)` 事实（拒绝也是事实，可回放）；
    - 终态 run 拒绝恢复（`ResumeError`）。
    """
    sink = getattr(recorder, "_sink", None)
    if sink is not None and hasattr(sink, "for_run"):
        events = sink.for_run(recorder.run_id)
    elif session is not None:
        events = await load_events(session, recorder.run_id, recorder.tenant_id)
    else:
        raise ResumeError("无事件来源：recorder 未绑定内存 sink 且未提供 DB 会话")
    return await resume_run_from(events, recorder, value=value, recheck=recheck)


def _digest(value: dict) -> str:
    from ai.runlog.events import args_digest

    return args_digest(value)


__all__ = ["ResumeError", "is_resumable", "load_events", "resume_run", "resume_run_from",
           "KIND_RUN_COMPLETED", "KIND_RUN_FAILED", "KIND_RUN_INTERRUPTED"]
