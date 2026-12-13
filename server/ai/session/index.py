"""CC9 会话索引投影：`ai_session_events` → `ai_session_index`（只读投影，可重建）。

- 写入：SessionEventRecorder.append 后 best-effort 投影（失败只告警，不影响事件事实源）；
- 读取：列表/搜索/标题只读本表，按 tenant_id + membership_id 过滤；
- 重建：refresh_session 从事件流重放同一投影，保证索引可丢弃、可重建。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ai.runlog.session_recorder import (
    KIND_ASSISTANT_MESSAGE, KIND_SESSION_END, KIND_SESSION_FORK, KIND_SESSION_START,
    KIND_SESSION_SUMMARY, KIND_USER_MESSAGE, SessionEvent,
)
from infra.snowflake import new_id

TITLE_MAX = 128
SUMMARY_MAX = 2000

_RELEVANT = {
    KIND_SESSION_START, KIND_USER_MESSAGE, KIND_ASSISTANT_MESSAGE,
    KIND_SESSION_SUMMARY, KIND_SESSION_END, KIND_SESSION_FORK,
}


def _content(ev: SessionEvent) -> str:
    return str((ev.payload or {}).get("content") or "").strip()


def _derive_title(ev: SessionEvent, existing: str) -> str:
    if existing:
        return existing
    if ev.kind == KIND_SESSION_START:
        return str((ev.payload or {}).get("title") or "新会话")[:TITLE_MAX]
    if ev.kind == KIND_SESSION_FORK:
        return str((ev.payload or {}).get("title") or "分支会话")[:TITLE_MAX]
    if ev.kind == KIND_USER_MESSAGE:
        text_value = _content(ev)
        return (text_value[:40] or "新会话")[:TITLE_MAX]
    return existing


def _derive_summary(ev: SessionEvent, existing: str) -> str:
    if ev.kind == KIND_SESSION_SUMMARY:
        return str((ev.payload or {}).get("summary") or existing)[:SUMMARY_MAX]
    if ev.kind == KIND_ASSISTANT_MESSAGE:
        return (_content(ev)[:200] or existing)[:SUMMARY_MAX]
    if ev.kind == KIND_USER_MESSAGE and not existing:
        return _content(ev)[:200]
    return existing


async def project_event(ev: SessionEvent, *, session: AsyncSession | None = None) -> bool:
    """把一条会话事件投影到索引；返回是否写入（非相关 kind/off 态返回 False）。"""
    if ev.kind not in _RELEVANT:
        return False

    async def _run(s: AsyncSession) -> bool:
        row = (await s.execute(text(
            "SELECT title, summary, last_message_at, last_seq FROM ai_session_index "
            "WHERE tenant_id = :t AND membership_id = :m AND session_id = :sid"
        ), {"t": ev.tenant_id, "m": ev.membership_id, "sid": ev.session_id})).mappings().first()
        title = _derive_title(ev, str(row["title"] or "") if row else "")
        summary = _derive_summary(ev, str(row["summary"] or "") if row else "")
        ts = ev.ts or datetime.now(timezone.utc)
        status = "ended" if ev.kind == KIND_SESSION_END else "active"
        last_seq = max(int(row["last_seq"] or 0) if row else 0, int(ev.seq))
        last_at = ts
        if row and row["last_message_at"] and row["last_message_at"] > ts:
            last_at = row["last_message_at"]
        await s.execute(text(
            """
            INSERT INTO ai_session_index
                (id, tenant_id, membership_id, session_id, title, summary, status,
                 last_message_at, last_seq, tsv, gmt_create_time, actor_type, creator_id,
                 creator_name)
            VALUES
                (:id, :t, :m, :sid, :title, :summary, :status,
                 :last_at, :last_seq, to_tsvector('simple', :text), now(), 2, NULL, 'session-index')
            ON CONFLICT (tenant_id, membership_id, session_id) DO UPDATE SET
                title = EXCLUDED.title,
                summary = EXCLUDED.summary,
                status = EXCLUDED.status,
                last_message_at = EXCLUDED.last_message_at,
                last_seq = EXCLUDED.last_seq,
                tsv = EXCLUDED.tsv,
                gmt_modify_time = now()
            """
        ), {
            "id": new_id(), "t": ev.tenant_id, "m": ev.membership_id, "sid": ev.session_id,
            "title": title, "summary": summary, "status": status, "last_at": last_at,
            "last_seq": last_seq, "text": f"{title} {summary}",
        })
        return True

    if session is not None:
        return await _run(session)
    from infra.db import tenant_session

    async with tenant_session(ev.tenant_id) as s:
        ok = await _run(s)
        await s.commit()
        return ok


async def refresh_session(session: AsyncSession, *, tenant_id: int, membership_id: int,
                          session_id: str) -> bool:
    """从事件流重放一个会话的索引（运维/回填用；可重复执行）。"""
    from ai.runlog.session_recorder import SessionEventRecorder

    rec = SessionEventRecorder(tenant_id=tenant_id, membership_id=membership_id,
                               session_id=session_id, session=session, backend="on")
    rows = await rec.load_events()
    if not rows:
        return False
    title = ""
    summary = ""
    status = "active"
    last_at: datetime | None = None
    last_seq = 0
    for ev in rows:
        title = _derive_title(ev, title)
        summary = _derive_summary(ev, summary)
        if ev.kind == KIND_SESSION_END:
            status = "ended"
        elif ev.kind == KIND_SESSION_START:
            status = "active"
        last_at = ev.ts or last_at
        last_seq = max(last_seq, ev.seq)
    await session.execute(text(
        """
        INSERT INTO ai_session_index
            (id, tenant_id, membership_id, session_id, title, summary, status,
             last_message_at, last_seq, tsv, gmt_create_time, actor_type, creator_id, creator_name)
        VALUES
            (:id, :t, :m, :sid, :title, :summary, :status,
             :last_at, :last_seq, to_tsvector('simple', :text), now(), 2, NULL, 'session-index')
        ON CONFLICT (tenant_id, membership_id, session_id) DO UPDATE SET
            title = EXCLUDED.title, summary = EXCLUDED.summary, status = EXCLUDED.status,
            last_message_at = EXCLUDED.last_message_at, last_seq = EXCLUDED.last_seq,
            tsv = EXCLUDED.tsv, gmt_modify_time = now()
        """
    ), {
        "id": new_id(), "t": tenant_id, "m": membership_id, "sid": session_id,
        "title": title, "summary": summary, "status": status,
        "last_at": last_at, "last_seq": last_seq, "text": f"{title} {summary}",
    })
    return True


__all__ = ["project_event", "refresh_session", "TITLE_MAX", "SUMMARY_MAX"]
