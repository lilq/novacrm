"""会话派生（HM1）：`derive_messages(events) -> SessionView` 纯函数——本模块禁止 import
infra/modules（与 runlog/fold.py 同一纯度纪律：live 提交与 replay 派生走同一折叠，永不漂移）。

- 消息 = 非被遮蔽区间的 USER/ASSISTANT/SYSTEM_NOTE 事件 payload（派生面输入契约）；
- 压缩 = SESSION_SUMMARY 的 payload.shadowed 区间 replace 遮蔽旧事件，旧事件仍在表内；
- ASSISTANT_ATTEMPT / TOOL_* / SESSION_FORK / SESSION_END 不进派生历史（诊断/元数据面）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ai.runlog.session_recorder import (
    KIND_ASSISTANT_ATTEMPT, KIND_ASSISTANT_MESSAGE, KIND_SESSION_SUMMARY,
    KIND_SYSTEM_NOTE, KIND_USER_MESSAGE, SessionEvent,
)

# 进派生历史的消息类 kind（含 SYSTEM_NOTE：确定性提醒/注入背景是真实发生的上下文）
MESSAGE_KINDS = (KIND_USER_MESSAGE, KIND_SYSTEM_NOTE)  # ASSISTANT 单列（见 derive）
RECORD_USER_TRUNC = 4000
RECORD_ASSISTANT_TRUNC = 8000


@dataclass
class SessionView:
    """从会话事件派生出的对话全貌（与 working_memory record 同形状，可直接渲染）。"""

    session_id: str
    summary: str = ""
    messages: list[dict] = field(default_factory=list)
    updated_at: str | None = None
    event_count: int = 0
    shadowed_count: int = 0

    def record(self) -> dict:
        return {"summary": self.summary, "messages": self.messages,
                "updated_at": self.updated_at}


def derive_messages(events: list[SessionEvent]) -> SessionView:
    """事件序列 → SessionView。顺序折叠、无副作用；空序列 = 空会话。"""
    if not events:
        return SessionView(session_id="")
    first = events[0]
    view = SessionView(session_id=first.session_id, event_count=len(events))

    shadowed_ranges: list[tuple[int, int]] = []
    summaries: list[str] = []
    for ev in events:
        p = ev.payload or {}
        if ev.kind == KIND_SESSION_SUMMARY:
            rng = p.get("shadowed") or {}
            try:
                shadowed_ranges.append((int(rng.get("start_seq")), int(rng.get("end_seq"))))
            except (TypeError, ValueError):
                continue
            text = str(p.get("summary") or "")
            if text:
                summaries.append(text)
    view.summary = "\n".join(summaries)

    def _shadowed(seq: int) -> bool:
        return any(s <= seq <= e for s, e in shadowed_ranges if s is not None and e is not None)

    for ev in events:
        if ev.kind == KIND_ASSISTANT_ATTEMPT:
            continue  # 失败尝试不进模型历史（HM5 同构；留诊断面）
        if ev.kind not in (KIND_USER_MESSAGE, KIND_ASSISTANT_MESSAGE, KIND_SYSTEM_NOTE):
            continue
        if _shadowed(ev.seq):
            view.shadowed_count += 1
            continue
        p = dict(ev.payload or {})
        role = str(p.get("role") or ("assistant" if ev.kind == KIND_ASSISTANT_MESSAGE else "user"))
        content = str(p.get("content") or "")
        limit = RECORD_ASSISTANT_TRUNC if role == "assistant" else RECORD_USER_TRUNC
        view.messages.append({"role": role, "content": content[:limit],
                              "ts": str(p.get("ts") or "")})
        if p.get("ts"):
            view.updated_at = str(p["ts"])
    return view


def build_deterministic_summary(items: list[tuple[str, str]], *,
                                prior_texts: list[str] | None = None,
                                max_chars: int = 2000) -> str:
    """确定性摘要（不调 LLM；与 working_memory._compact 同口径：每行 160 字符截断）。

    items = [(role, content)]；prior_texts = 更早的既有摘要（合并后只保留尾部 max_chars）。
    """
    lines = []
    for role, content in items:
        prefix = "用户" if role == "user" else ("助手" if role == "assistant" else "系统")
        lines.append(f"{prefix}：{(content or '')[:160]}")
    parts = [t for t in (prior_texts or []) if t]
    parts.append("\n".join(lines))
    merged = "\n".join(parts)
    return merged[-max_chars:]


def append_pair(record: dict, user_text: str, assistant_text: str, *,
                keep_recent: int = 12, summary_max_chars: int = 2000) -> dict:
    """在派生 record 上追加一轮（on 态缓存回填用）：纯函数，返回新 record。"""
    from datetime import datetime, timezone

    msgs = list(record.get("messages") or [])
    ts = datetime.now(timezone.utc).isoformat()
    msgs.append({"role": "user", "content": (user_text or "")[:RECORD_USER_TRUNC], "ts": ts})
    msgs.append({"role": "assistant", "content": (assistant_text or "")[:RECORD_ASSISTANT_TRUNC],
                 "ts": ts})
    summary = str(record.get("summary") or "")
    if len(msgs) > keep_recent * 3 + 4:  # 与 compact_if_needed 的 40/12 同口径
        older, msgs = msgs[:-keep_recent], msgs[-keep_recent:]
        summary = build_deterministic_summary(
            [(m.get("role") or "user", m.get("content") or "") for m in older],
            prior_texts=[summary] if summary else None, max_chars=summary_max_chars)
    return {"summary": summary, "messages": msgs, "updated_at": ts}


__all__ = ["SessionView", "derive_messages", "build_deterministic_summary", "append_pair"]
