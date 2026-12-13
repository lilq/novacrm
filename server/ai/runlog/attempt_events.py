"""网关 attempt 观测桥（HM5/HM6/HM9，AI_HARNESS_MIGRATION_DESIGN §2）。

分层红线：infra 不允许 import ai，故观察者由 ai 层反向注入——持有 RunRecorder 的
入口（copilot / delegation / multi_step / stream_chat_reply）用 `attach_attempt_events()`
把本模块的观察者挂到 `infra.llm_gateway` 的 ContextVar 上；网关在「每次 attempt 结束 /
请求装配（HM6）/ 流式中断（HM9）」时回调，事件仍经 `RunRecorder.append` 单一写入
咽喉落 `ai_run_events`，不经旁路。

不变量：
- 观察者任何异常一律吞掉（shadow 语义）：诊断留痕失败不得阻断业务调用；
  （on 态 RunRecorder 自身的 fail-closed 语义只约束治理类事件，诊断类放行降级）。
- payload 只含装配指纹与小体量字段，正文与用户数据不落（密级约束同 Langfuse 采集）。
- ContextVar 按 asyncio 上下文隔离，并发 run 互不串线。
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Callable

from ai.runlog.events import (
    KIND_LLM_ATTEMPT, KIND_REQUEST_HEADER, KIND_STREAM_INTERRUPTED,
)
from infra import llm_gateway as gw

_EVENT_BY_TYPE = {
    "request_header": KIND_REQUEST_HEADER,
    "llm_attempt": KIND_LLM_ATTEMPT,
    "stream_interrupt": KIND_STREAM_INTERRUPTED,
}


def _make_observer(recorder) -> Callable[[dict], "object"]:
    async def _observe(payload: dict) -> None:
        kind = _EVENT_BY_TYPE.get(str(payload.get("event") or ""))
        if kind is None or recorder is None:
            return
        body = {k: v for k, v in (payload or {}).items() if k != "event"}
        await recorder.append(kind, body)

    return _observe


@contextmanager
def attach_attempt_events(recorder):
    """作用域内把网关 attempt/装配/中断观测接到 recorder；离开自动解除。

    recorder 为 None（off 态）时是空操作——调用方无需判 backend。
    """
    if recorder is None:
        yield None
        return
    token = gw.set_attempt_observer(_make_observer(recorder))
    try:
        yield recorder
    finally:
        gw.reset_attempt_observer(token)


def attach_token(recorder):
    """非 with 形态接线（try/finally 不便缩进的既有函数）：recorder None → None。

    泄漏语义受 ContextVar 约束：token 只影响当前 asyncio 任务上下文，请求结束即消亡；
    调用方仍应在正常路径 detach_token，保持卫生。
    """
    if recorder is None:
        return None
    return gw.set_attempt_observer(_make_observer(recorder))


def detach_token(token) -> None:
    if token is not None:
        gw.reset_attempt_observer(token)


__all__ = ["attach_attempt_events", "attach_token", "detach_token"]


class _ChatRunlogScope:
    """chat 流式 run 的诊断观测作用域（recorder + 会话上下文 + 观察者 token）。"""

    def __init__(self, recorder, log_cm, token) -> None:
        self.recorder = recorder
        self._log_cm = log_cm
        self.token = token

    async def close(self) -> None:
        """解除观察者并归还 DB 会话（先于 run 记账；失败不冒泡）。"""
        detach_token(self.token)
        if self._log_cm is not None:
            try:
                await self._log_cm.__aexit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass


async def attach_chat_runlog(*, tenant_id: int, run_id: int, trace_id: str,
                             flag_reader) -> _ChatRunlogScope | None:
    """HM5/HM6/HM9 chat 流式 run 的诊断事件流组装（从 ai/copilot.py 抽出——大小棘轮）。

    轻量 recorder 不写 RUN_STARTED 生命周期事件（不干扰 runlog_jobs 对账的生命周期语义）；
    off 态返回 None（调用方零成本跳过）。
    """
    from ai.runlog.recorder import RunRecorder

    backend = "off"
    try:
        backend = await RunRecorder(
            tenant_id=tenant_id, run_id=run_id, trace_id=trace_id,
        ).resolve_backend_for(tenant_id, flag_reader=flag_reader)
    except Exception:  # noqa: BLE001 —— flag 读取失败按 off（诊断事件是叠加不是依赖）
        backend = "off"
    if backend == "off":
        return None
    from infra.db import tenant_session

    log_cm = tenant_session(tenant_id)
    log_session = await log_cm.__aenter__()
    recorder = RunRecorder(tenant_id=tenant_id, run_id=run_id, trace_id=trace_id,
                           session=log_session, backend=backend)
    return _ChatRunlogScope(recorder, log_cm, gw.set_attempt_observer(_make_observer(recorder)))
