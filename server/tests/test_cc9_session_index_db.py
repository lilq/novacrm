"""CC9 会话索引 db 集成：RLS、投影、搜索、重建（marker=db）。"""
from __future__ import annotations

import time

import pytest
from sqlalchemy import text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from ai.runlog.session_recorder import (  # noqa: E402
    KIND_ASSISTANT_MESSAGE, KIND_USER_MESSAGE, SessionEventRecorder,
)
from ai.session.index import refresh_session  # noqa: E402
from infra.db import get_session_factory, tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.identity.models import SysTenant  # noqa: E402


def _suffix() -> str:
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

    from infra.config import get_settings

    owner_url = get_settings().database_url.replace("novacrm_app:", "novacrm_owner:", 1)
    engine = _sae.create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM ai_session_index WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM ai_session_events WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_tenant WHERE id = :t"), {"t": tid})
    finally:
        await engine.dispose()


async def test_index_force_rls_and_projection(db_ready):
    tid_a = await _mk_tenant(f"idxA{_suffix()}")
    tid_b = await _mk_tenant(f"idxB{_suffix()}")
    sid = f"s1-{_suffix()}"
    try:
        row = (await _tenant_query(tid_a,
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname='ai_session_index'"
        )).one()
        assert row.relrowsecurity is True and row.relforcerowsecurity is True

        rec = SessionEventRecorder(tenant_id=tid_a, membership_id=11, session_id=sid, backend="on")
        await rec.append_message(KIND_USER_MESSAGE, "华东区线索有哪些变化？")
        await rec.append_message(KIND_ASSISTANT_MESSAGE, "本周新增 3 条，其中 1 条为 A 类。")

        got = (await _tenant_query(tid_a,
            "SELECT title, summary, last_seq FROM ai_session_index "
            "WHERE tenant_id=:t AND membership_id=11 AND session_id=:s",
            {"t": tid_a, "s": sid}
        )).mappings().first()
        assert got and got["title"].startswith("华东区")
        assert got["last_seq"] == 2

        # 跨租户不可见（RLS）
        other = (await _tenant_query(tid_b,
            "SELECT count(*) AS c FROM ai_session_index WHERE session_id=:s",
            {"s": sid})).mappings().one()
        assert other["c"] == 0
    finally:
        await _rm_tenant(tid_a)
        await _rm_tenant(tid_b)


async def test_refresh_session_rebuilds_index(db_ready):
    tid = await _mk_tenant(f"idxR{_suffix()}")
    sid = f"s2-{_suffix()}"
    try:
        rec = SessionEventRecorder(tenant_id=tid, membership_id=12, session_id=sid, backend="on")
        await rec.append_message(KIND_USER_MESSAGE, "投标分册怎么准备？")
        await rec.append_message(KIND_ASSISTANT_MESSAGE, "先解析招标要求，再列分册计划。")
        async with tenant_session(tid) as s:
            await s.execute(text(
                "UPDATE ai_session_index SET title='', summary='', last_seq=0 "
                "WHERE tenant_id=:t AND membership_id=12 AND session_id=:s"), {"t": tid, "s": sid})
            ok = await refresh_session(s, tenant_id=tid, membership_id=12, session_id=sid)
            await s.commit()
        assert ok is True
        got = (await _tenant_query(tid,
            "SELECT title, summary, last_seq FROM ai_session_index "
            "WHERE tenant_id=:t AND membership_id=12 AND session_id=:s",
            {"t": tid, "s": sid}
        )).mappings().first()
        assert got["title"].startswith("投标分册")
        assert got["last_seq"] == 2
    finally:
        await _rm_tenant(tid)


async def _tenant_query(tid: int, sql: str, params: dict | None = None):
    async with tenant_session(tid) as s:
        return await s.execute(text(sql), params or {})
