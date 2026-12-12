"""RunRecorder——run 事件的唯一写入入口（单一变异咽喉，ADR-056）。

三态 `ff_run_event_log`（复用 ADR-054 的 off/shadow/on 语义）：
- off：不写（零开销，现状行为）；
- shadow：双写但不驱动行为，写失败只告警（不冒泡到业务）；摘要表仍为唯一真相；
- on：事件为事实源，写失败 = 该步动作不提交（fail-closed）。

seq 由写入入口在事务内分配（`SELECT coalesce(max(seq),0)+1` + `UNIQUE(run_id,seq)` 兜底）；
内存 sink（列表）供单测与非 DB 场景。checker 链（M7）在写入前裁决：任一抛
`EventRejected` = 否决该事件（fail-closed）。
"""
from __future__ import annotations

import inspect
from datetime import UTC, datetime

from ai.runlog.events import EVENT_KINDS, Event
from ai.runlog.checks import EventRejected, run_checkers

RUNLOG_FLAG = "ff_run_event_log"

Backend = str  # off / shadow / on（复用 ai.runners.dispatch.resolve_backend 解析）


class RunRecorder:
    """每 run 一个实例（run_id/trace_id 绑定；禁止跨 run 复用——同 ADR-054 的 GatewayModel 约定）。"""

    def __init__(
        self,
        *,
        tenant_id: int,
        run_id: int,
        trace_id: str,
        parent_run_id: int | None = None,
        session=None,            # AsyncSession（DB 路径；与 sink 二选一）
        sink=None,               # async callable(Event)（内存路径；单测/纯内存形态）
        backend: str = "shadow",
        kill_switch_on: bool = False,   # 止血状态（M7 止血 checker 输入）
        data_class_max: int = 4,        # 密级上限（M7 密级 checker 输入；payload 越界即拒）
    ) -> None:
        if backend not in ("off", "shadow", "on"):
            raise ValueError(f"未知 runlog backend: {backend}")
        self.tenant_id = tenant_id
        self.run_id = run_id
        self.trace_id = trace_id
        self.parent_run_id = parent_run_id
        self._session = session
        self._sink = sink
        self.backend = backend
        self.kill_switch_on = kill_switch_on
        self.data_class_max = data_class_max
        self.write_failures = 0
        self.rejected = 0

    async def resolve_backend_for(self, tenant_id: int, flag_reader=None) -> str:
        """读 `ff_run_event_log`（租户优先；无读取器回落环境变量 NOVA_RUNLOG_BACKEND）。"""
        import os

        from ai.runners.dispatch import resolve_backend

        env_default = os.getenv("NOVA_RUNLOG_BACKEND", "off")
        if flag_reader is None:
            return resolve_backend(None, env_default)
        try:
            value = await flag_reader(tenant_id, RUNLOG_FLAG)
        except Exception:  # noqa: BLE001 —— 开关读不到不能把业务打挂：回落 off（shadow 语义本身是叠加）
            return resolve_backend(None, env_default)
        return resolve_backend(value, env_default)

    async def append(self, kind: str, payload: dict | None = None, **extra) -> Event | None:
        """唯一写入入口。off → None；shadow 写失败告警不冒泡；on 失败抛错（fail-closed）。"""
        if self.backend == "off":
            return None
        if kind not in EVENT_KINDS:
            raise ValueError(f"未知事件 kind: {kind}")
        payload = payload or {}
        # M7 裁决门：任一 checker 抛错 = 否决（fail-closed）。止血开启时提案/工具类事件必拒。
        try:
            run_checkers(self, kind, payload)
        except EventRejected as exc:
            self.rejected += 1
            if self.backend == "on":
                raise
            from infra.log import get_logger

            await get_logger("runlog").awarning(
                "run event rejected", run_id=self.run_id, kind=kind, reason=str(exc))
            return None

        seq = await self._next_seq()
        event = Event(seq=seq, run_id=self.run_id, tenant_id=self.tenant_id, kind=kind,
                      payload=payload, trace_id=self.trace_id,
                      parent_run_id=self.parent_run_id,
                      ts=extra.pop("ts", None) or datetime.now(UTC))
        try:
            if self._sink is not None:
                result = self._sink(event)
                if inspect.isawaitable(result):
                    await result
            elif self._session is not None:
                self._write_db(event, extra)
            else:
                raise RuntimeError("RunRecorder 需要 session 或 sink 之一")
        except EventRejected:
            raise
        except Exception as exc:
            self.write_failures += 1
            if self.backend == "on":
                raise  # fail-closed：事件为事实源时写失败 = 动作不提交
            from infra.log import get_logger

            await get_logger("runlog").awarning(
                "run event write failed (shadow)", run_id=self.run_id, kind=kind,
                error=str(exc))
            return None
        return event

    def _write_db(self, event: Event, extra: dict) -> None:
        """ORM 行写入（事务由调用方管理；调用方在收尾统一 flush/commit）。"""
        from ai.ledger import AiRunEvent
        from infra.snowflake import new_id

        self._session.add(AiRunEvent(
            id=new_id(),
            tenant_id=event.tenant_id,
            run_id=event.run_id,
            parent_run_id=event.parent_run_id,
            seq=event.seq,
            kind=event.kind,
            payload=event.payload,
            trace_id=event.trace_id,
            **extra,
        ))

    async def _next_seq(self) -> int:
        """seq 分配：内存 sink = 已持有事件数 + 1；DB = max(seq)+1（UNIQUE(run_id,seq) 兜底并发）。"""
        if self._session is None:
            count = getattr(self._sink, "count_for", None)
            if count is not None:
                return count(self.run_id) + 1
            return len(getattr(self._sink, "events", [])) + 1
        from sqlalchemy import text

        row = (await self._session.execute(
            text("SELECT coalesce(max(seq), 0) + 1 FROM ai_run_events WHERE run_id = :r"),
            {"r": self.run_id},
        )).scalar()
        return int(row or 1)


class InMemoryRunLog:
    """内存事件日志（单测 / 纯内存形态）：append 兼容 RunRecorder sink 约定。"""

    def __init__(self) -> None:
        self.events: list[Event] = []

    async def __call__(self, event: Event) -> None:
        self.events.append(event)

    def count_for(self, run_id: int) -> int:
        return sum(1 for e in self.events if e.run_id == run_id)

    def for_run(self, run_id: int) -> list[Event]:
        return [e for e in self.events if e.run_id == run_id]


__all__ = ["RunRecorder", "InMemoryRunLog", "RUNLOG_FLAG"]
