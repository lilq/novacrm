"""会话事件流（HM1，AI_HARNESS_MIGRATION_DESIGN §3.1）：copilot 会话交互史 append-only。

设计（dsh packages/core/session 同构，落 NovaCRM 既有 runlog 哲学）：
- **唯一事实源**：会话消息一律 append 进 `ai_session_events`；LLM 历史 = 纯函数派生
  （`session_fold.derive_messages`），从不单独存储——replay = 同一事件重新派生。
- **压缩 = 遮蔽不删除**：超阈值时写 `SESSION_SUMMARY`（payload.shadowed = 被遮蔽 seq 区间），
  派生时以 replace 语义遮蔽旧区间；旧事件永久保留（审计可回放）。
- **fork = 前缀继承**：子会话复制 `[0..at_seq]` 前缀（payload.inherited=true）+ 合成
  SESSION_FORK 标记；派生状态从前缀重放重建，不复制快照。
- **单一写入咽喉**：SessionEventRecorder.append 是唯一写入入口（check_contracts 断言无旁路）；
  三态 `ff_session_event_log`：off=legacy Valkey（现状）；shadow=双写只对账；on=事件表权威。
- 会话正文属业务数据允许入库（截断 user 4000 / assistant 8000 字符），行级 data_class 标记。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ai.runners.dispatch import resolve_backend  # 三态归一（off/shadow/on）复用
from ai.runlog.events import assert_json_native, args_digest

SESSIONLOG_FLAG = "ff_session_event_log"

# 会话事件 kind 闭集 v1（10 种；扩容须更新 check_contracts 会话闭集基线）
KIND_SESSION_START = "SESSION_START"
KIND_USER_MESSAGE = "USER_MESSAGE"
KIND_ASSISTANT_MESSAGE = "ASSISTANT_MESSAGE"
KIND_ASSISTANT_ATTEMPT = "ASSISTANT_ATTEMPT"  # 失败/重试的生成尝试（不进派生历史，HM5 同构）
KIND_TOOL_CALL = "TOOL_CALL"
KIND_TOOL_RESULT = "TOOL_RESULT"
KIND_SYSTEM_NOTE = "SYSTEM_NOTE"  # 注入背景（HM11 inject）与确定性提醒（HM4）
KIND_SESSION_SUMMARY = "SESSION_SUMMARY"  # 压缩事件：payload.shadowed = 被遮蔽 seq 区间
KIND_SESSION_END = "SESSION_END"
KIND_SESSION_FORK = "SESSION_FORK"

SESSION_EVENT_KINDS: frozenset[str] = frozenset({
    KIND_SESSION_START, KIND_USER_MESSAGE, KIND_ASSISTANT_MESSAGE, KIND_ASSISTANT_ATTEMPT,
    KIND_TOOL_CALL, KIND_TOOL_RESULT, KIND_SYSTEM_NOTE, KIND_SESSION_SUMMARY,
    KIND_SESSION_END, KIND_SESSION_FORK,
})

# 正文截断口径（与 working_memory 既有上限一致——事件表是事实源，超长正文截断存库）
USER_TRUNC_CHARS = 4000
ASSISTANT_TRUNC_CHARS = 8000


def truncate_for_session(role: str, content: str) -> str:
    limit = ASSISTANT_TRUNC_CHARS if role == "assistant" else USER_TRUNC_CHARS
    return (content or "")[:limit]


@dataclass
class SessionEvent:
    """一次会话事实（冻结形状：live 提交与 replay 派生共用）。"""

    seq: int
    tenant_id: int
    membership_id: int
    session_id: str
    kind: str
    payload: dict = field(default_factory=dict)
    data_class: int = 2
    trace_id: str | None = None
    ts: datetime | None = None

    def __post_init__(self) -> None:
        if self.kind not in SESSION_EVENT_KINDS:
            raise ValueError(f"未知会话事件 kind: {self.kind}（闭集见 session_recorder.py）")
        assert_json_native(self.payload)


class SessionEventRecorder:
    """会话事件写入咽喉（每会话一个实例；禁止跨会话复用）。

    三态语义与 RunRecorder 一致：off→append 返回 None；shadow→写失败告警不冒泡；
    on→写失败抛错（fail-closed——on 态下事件表是唯一事实源，写不进必须让调用失败）。
    session 未传入时每次写入自开 tenant_session（RLS 绑定租户，与 llm_gateway 记账同款）。
    """

    def __init__(self, *, tenant_id: int, membership_id: int, session_id: str,
                 session=None, backend: str = "shadow", data_class: int = 2,
                 trace_id: str | None = None) -> None:
        if backend not in ("off", "shadow", "on"):
            raise ValueError(f"backend 只允许 off/shadow/on，收到 {backend!r}")
        self.tenant_id = tenant_id
        self.membership_id = membership_id
        self.session_id = session_id
        self._session = session
        self.backend = backend
        self.data_class = data_class
        self.trace_id = trace_id
        self.write_failures = 0

    @classmethod
    async def resolve_backend_for(cls, tenant_id: int, flag_reader=None) -> str:
        """三态解析：flag（is_flag_value 原始值）优先，读不到回落环境变量，最终 off。"""
        env_default = os.getenv("NOVA_SESSIONLOG_BACKEND", "off")
        value = None
        if flag_reader is not None:
            try:
                value = await flag_reader(tenant_id, SESSIONLOG_FLAG)
            except Exception:  # noqa: BLE001
                value = None
        return resolve_backend(value, env_default)

    async def append(self, kind: str, payload: dict | None = None,
                     *, data_class: int | None = None,
                     trace_id: str | None = None,
                     seq: int | None = None) -> SessionEvent | None:
        """唯一写入入口：off→None；shadow/on 分配 seq 后落库（写失败语义见类注释）。

        seq 仅 fork 前缀复制场景显式传入（继承源会话原 seq，保持派生寻址一致）。
        """
        if self.backend == "off":
            return None
        ev = SessionEvent(seq=0, tenant_id=self.tenant_id, membership_id=self.membership_id,
                          session_id=self.session_id, kind=kind, payload=dict(payload or {}),
                          data_class=self.data_class if data_class is None else int(data_class),
                          trace_id=trace_id or self.trace_id,
                          ts=datetime.now(timezone.utc))
        ev.seq = int(seq) if seq is not None else await self._next_seq()
        try:
            await self._write_db(ev)
            # CC9：索引是投影，失败只告警——事件表仍是唯一事实源
            try:
                from ai.session.index import project_event

                await project_event(ev, session=self._session)
            except Exception as exc:  # noqa: BLE001
                from infra.log import get_logger

                await get_logger("sessionlog").awarning(
                    "session index projection failed", kind=kind, error=str(exc))
            return ev
        except Exception as exc:
            self.write_failures += 1
            if self.backend == "on":
                raise
            from infra.log import get_logger

            await get_logger("sessionlog").awarning(
                "session event write failed (shadow)", kind=kind, error=str(exc))
            return None

    async def append_message(self, kind: str, content: str, *, role: str | None = None,
                             run_id: str | None = None, interrupted: bool = False,
                             data_class: int | None = None) -> SessionEvent | None:
        """消息类事件便捷入口：截断 + 统一 payload 形状（派生面的输入契约）。"""
        if self.backend == "off":
            return None
        role = role or ("assistant" if kind == KIND_ASSISTANT_MESSAGE else
                        ("user" if kind == KIND_USER_MESSAGE else "system"))
        body = {
            "role": role,
            "content": truncate_for_session(role, content or ""),
            "ts": datetime.now(timezone.utc).isoformat(),
            "run_id": run_id,
        }
        if interrupted:
            body["interrupted"] = True
        return await self.append(kind, body, data_class=data_class)

    async def compact_if_needed(self, *, max_messages: int = 40, keep_recent: int = 12,
                                summary_max_chars: int = 2000) -> SessionEvent | None:
        """压缩事件化（遮蔽不删除）：消息数超阈值 → 对旧区间写 SESSION_SUMMARY。

        摘要文本为确定性摘要（HM10 起 LLM 摘要为可选增强，producer 区分）；
        崩溃安全：摘要是单事件原子提交——不存在"半个摘要"，无需孤儿锁。
        """
        if self.backend == "off":
            return None
        from ai.runlog.session_fold import build_deterministic_summary

        events = await self.load_events()
        msgs = [e for e in events if e.kind in (KIND_USER_MESSAGE, KIND_ASSISTANT_MESSAGE,
                                                KIND_SYSTEM_NOTE)]
        if len(msgs) <= max_messages:
            return None
        older = msgs[:-keep_recent]
        start_seq = older[0].seq
        end_seq = older[-1].seq
        # 既有摘要事件不在重算范围（其 shadowed 区间已被本次覆盖前段包含时跳过）
        prior = [e for e in events if e.kind == KIND_SESSION_SUMMARY
                 and (e.payload or {}).get("shadowed", {}).get("end_seq", -1) < start_seq]
        prior_texts = [str((e.payload or {}).get("summary") or "") for e in prior]
        summary = build_deterministic_summary(
            [( (e.payload or {}).get("role") or "user", str((e.payload or {}).get("content") or ""))
             for e in older],
            prior_texts=prior_texts, max_chars=summary_max_chars)
        return await self.append(KIND_SESSION_SUMMARY, {
            "summary": summary,
            "shadowed": {"start_seq": start_seq, "end_seq": end_seq},
            "producer": "deterministic",
            "source_hash": args_digest([ (e.payload or {}).get("content") for e in older ]),
        })

    async def load_events(self) -> list[SessionEvent]:
        """按 seq 升序回读本会话全部事件（派生/fork/审计的统一读入口）。"""
        from sqlalchemy import select

        from ai.ledger import AiSessionEvent

        async def _run(s):
            rows = (await s.execute(
                select(AiSessionEvent)
                .where(AiSessionEvent.tenant_id == self.tenant_id,
                       AiSessionEvent.membership_id == self.membership_id,
                       AiSessionEvent.session_id == self.session_id)
                .order_by(AiSessionEvent.seq.asc()))).scalars().all()
            return [SessionEvent(seq=int(r.seq), tenant_id=int(r.tenant_id),
                                 membership_id=int(r.membership_id),
                                 session_id=str(r.session_id), kind=str(r.kind),
                                 payload=dict(r.payload or {}),
                                 data_class=int(r.data_class),
                                 trace_id=r.trace_id, ts=r.gmt_create_time) for r in rows]

        if self._session is not None:
            return await _run(self._session)
        from infra.db import tenant_session

        async with tenant_session(self.tenant_id) as s:
            return await _run(s)

    async def _next_seq(self) -> int:
        from sqlalchemy import select, func

        from ai.ledger import AiSessionEvent

        async def _run(s) -> int:
            cur = (await s.execute(
                select(func.max(AiSessionEvent.seq))
                .where(AiSessionEvent.tenant_id == self.tenant_id,
                       AiSessionEvent.membership_id == self.membership_id,
                       AiSessionEvent.session_id == self.session_id))).scalar()
            return int(cur or 0) + 1

        if self._session is not None:
            return await _run(self._session)
        from infra.db import tenant_session

        async with tenant_session(self.tenant_id) as s:
            return await _run(s)

    async def _write_db(self, ev: SessionEvent) -> None:
        from infra.snowflake import new_id
        from ai.ledger import AiSessionEvent

        row = AiSessionEvent(
            id=new_id(), tenant_id=ev.tenant_id, membership_id=ev.membership_id,
            session_id=ev.session_id, seq=ev.seq, kind=ev.kind, payload=ev.payload,
            data_class=ev.data_class, trace_id=ev.trace_id,
        )
        if self._session is not None:
            self._session.add(row)  # 事务由调用方统一提交
            return
        from infra.db import tenant_session

        async with tenant_session(ev.tenant_id) as s:
            s.add(row)
            await s.commit()


__all__ = [
    "SESSIONLOG_FLAG", "SESSION_EVENT_KINDS", "SessionEvent", "SessionEventRecorder",
    "KIND_SESSION_START", "KIND_USER_MESSAGE", "KIND_ASSISTANT_MESSAGE",
    "KIND_ASSISTANT_ATTEMPT", "KIND_TOOL_CALL", "KIND_TOOL_RESULT", "KIND_SYSTEM_NOTE",
    "KIND_SESSION_SUMMARY", "KIND_SESSION_END", "KIND_SESSION_FORK",
    "truncate_for_session",
]
