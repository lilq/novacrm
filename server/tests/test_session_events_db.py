"""HM1 会话事件流 db 集成用例（需活 PostgreSQL，marker=db）。

断言口径（AI_HARNESS_MIGRATION_DESIGN §3.1 验收）：
  1. FORCE RLS + tenant_isolation 策略；跨租户读 = 空
  2. 应用角色 append-only：UPDATE/DELETE 权限不存在
  3. SessionEventRecorder 落库 → load_events 回读 → derive_messages 派生 = 写入一致
  4. 压缩 = 遮蔽事件（旧事件仍在表内，永不物理删除）
  5. fork：前缀复制（seq 保持）+ SESSION_FORK 标记；原会话不变
"""
from __future__ import annotations

import os
import time

import pytest
from sqlalchemy import text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from ai.runlog.session_fold import derive_messages  # noqa: E402
from ai.runlog.session_recorder import (  # noqa: E402
    KIND_ASSISTANT_MESSAGE, KIND_SESSION_FORK, KIND_SESSION_SUMMARY, KIND_USER_MESSAGE,
    SessionEventRecorder,
)
from infra.db import get_session_factory, tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.identity.models import SysTenant  # noqa: E402


def _ts_suffix() -> str:
    return str(int(time.time() * 1000))[-9:]


async def _mk_tenant(name: str) -> int:
    factory = get_session_factory()
    async with factory() as session:
        t = SysTenant(id=new_id(), name=name, type=1, status=1)
        session.add(t)
        await session.commit()
        return int(t.id)


async def _rm_tenant(tid: int) -> None:
    import sqlalchemy.ext.asyncio as _sae

    app_url = os.environ["NOVA_DATABASE_URL"]
    owner_url = app_url.replace("novacrm_app:", "novacrm_owner:", 1)
    engine = _sae.create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM ai_session_events WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_tenant WHERE id = :t"), {"t": tid})
    finally:
        await engine.dispose()


async def test_session_events_force_rls(db_ready):
    factory = get_session_factory()
    async with factory() as session:
        row = (await session.execute(text(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'ai_session_events'"
        ))).one()
        assert row.relrowsecurity is True and row.relforcerowsecurity is True
        policies = (await session.execute(text(
            "SELECT policyname FROM pg_policies WHERE tablename = 'ai_session_events'"
        ))).scalars().all()
        assert "ai_session_events_tenant" in policies
        # 权限级 append-only：应用角色无 UPDATE/DELETE
        grants = (await session.execute(text(
            "SELECT privilege_type FROM information_schema.role_table_grants "
            "WHERE table_name = 'ai_session_events' AND grantee = 'novacrm_app'"
        ))).scalars().all()
        assert set(grants) <= {"SELECT", "INSERT"}
        assert "UPDATE" not in grants and "DELETE" not in grants


async def test_recorder_roundtrip_and_cross_tenant_isolation(db_ready):
    tid_a = await _mk_tenant(f"sessA{_ts_suffix()}")
    tid_b = await _mk_tenant(f"sessB{_ts_suffix()}")
    try:
        rec_a = SessionEventRecorder(tenant_id=tid_a, membership_id=1, session_id="s1",
                                     backend="on")
        await rec_a.append_message("USER_MESSAGE", "你好")
        await rec_a.append_message("ASSISTANT_MESSAGE", "你好，需要什么帮助？")
        await rec_a.append("SESSION_END", {"reason": "completed"})

        events = await rec_a.load_events()
        assert [e.kind for e in events] == ["USER_MESSAGE", "ASSISTANT_MESSAGE", "SESSION_END"]
        view = derive_messages(events)
        assert [m["content"] for m in view.messages] == ["你好", "你好，需要什么帮助？"]

        # 跨租户 fail-closed
        rec_b = SessionEventRecorder(tenant_id=tid_b, membership_id=1, session_id="s1",
                                     backend="on")
        assert await rec_b.load_events() == []
    finally:
        await _rm_tenant(tid_a)
        await _rm_tenant(tid_b)


async def test_compact_shadow_never_deletes(db_ready):
    tid = await _mk_tenant(f"sessC{_ts_suffix()}")
    try:
        rec = SessionEventRecorder(tenant_id=tid, membership_id=1, session_id="s1",
                                   backend="on")
        for i in range(45):
            await rec.append_message("USER_MESSAGE", f"消息 {i}")
            await rec.append_message("ASSISTANT_MESSAGE", f"答复 {i}")
        summary_ev = await rec.compact_if_needed()

        assert summary_ev is not None
        shadowed = summary_ev.payload["shadowed"]
        assert shadowed["start_seq"] == 1 and shadowed["end_seq"] < 45 * 2

        events = await rec.load_events()
        assert len(events) == 90 + 1  # 遮蔽不删除：全部事件仍在表内
        view = derive_messages(events)
        assert view.shadowed_count == shadowed["end_seq"] - shadowed["start_seq"] + 1
        assert len(view.messages) == 90 - view.shadowed_count
        assert view.summary  # 摘要进入派生面
    finally:
        await _rm_tenant(tid)


async def test_fork_prefix_copy_keeps_original(db_ready):
    tid = await _mk_tenant(f"sessD{_ts_suffix()}")
    try:
        rec = SessionEventRecorder(tenant_id=tid, membership_id=1, session_id="s-src",
                                   backend="on")
        for i in range(3):
            await rec.append_message("USER_MESSAGE", f"问 {i}")
            await rec.append_message("ASSISTANT_MESSAGE", f"答 {i}")

        # fork：复制 [1..4] 前缀（方案分支场景）
        src_events = await rec.load_events()
        child_sid = "s-child"
        child = SessionEventRecorder(tenant_id=tid, membership_id=1, session_id=child_sid,
                                     backend="on")
        prefix = [e for e in src_events if e.seq <= 4]
        for e in prefix:
            await child.append(e.kind, {**e.payload, "inherited": True}, seq=e.seq)
        await child.append(KIND_SESSION_FORK,
                           {"forked_from": "s-src", "at_seq": 4, "copied_events": len(prefix)})

        child_events = await child.load_events()
        assert len(child_events) == 5
        assert all(e.payload.get("inherited") for e in child_events[:4])
        assert child_events[4].kind == KIND_SESSION_FORK
        view = derive_messages(child_events)
        assert len(view.messages) == 4  # 前缀对话完整可见

        # 原会话不变
        assert len(await rec.load_events()) == 6
    finally:
        await _rm_tenant(tid)
