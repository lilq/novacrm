"""ai_run_events 事件流 db 集成用例（ADR-056 / 方案 M3 验收；需活 PostgreSQL，marker=db）。

断言口径（方案 §6.8）：
  1. FORCE RLS + tenant_isolation 策略存在（迁移落库断言）
  2. 应用角色 append-only：UPDATE/DELETE 权限不存在（权限级 append-only）
  3. RunRecorder(session=) 落库 → load_events 回读 → fold_events 折叠 = live 行为一致
  4. seq 并发/乱序保护：UNIQUE(run_id, seq)
  5. 跨租户读 = 0（事件流与业务表同一 RLS 口径）

数据自管理：临时租户 + finally 清理（与 test_rls_units 同款——用例自身即应用角色的日常路径）。
"""
from __future__ import annotations

import time

import pytest
import sqlalchemy as sa
from sqlalchemy import text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from ai.runlog.fold import fold_events  # noqa: E402
from ai.runlog.recorder import InMemoryRunLog, RunRecorder  # noqa: E402
from ai.runlog.resume import load_events  # noqa: E402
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
    """清理：ai_run_events 是 append-only（应用角色无 DELETE——ADR-056），归档删除走
    owner 通道（与 scheduler 归档作业同一特权语义）；其余表经 RLS 通道。"""
    import os

    from sqlalchemy.ext.asyncio import create_async_engine

    app_url = os.environ["NOVA_DATABASE_URL"]
    owner_url = app_url.replace("novacrm_app:", "novacrm_owner:", 1)
    engine = create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM ai_run_events WHERE tenant_id = :t"), {"t": tid})
    finally:
        await engine.dispose()
    factory = get_session_factory()
    async with factory() as session:
        await session.execute(text("DELETE FROM agent_runs WHERE tenant_id = :t"), {"t": tid})
        await session.commit()


async def test_run_events_force_rls_and_policy(db_ready):
    """迁移落库断言：FORCE RLS + tenant_isolation 双向策略。"""
    async with db_ready.connect() as conn:
        forced = (await conn.execute(text(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname='public' AND c.relname='ai_run_events'"))).one()
        policy = (await conn.execute(text(
            "SELECT count(*) FROM pg_policies WHERE tablename='ai_run_events' "
            "AND policyname='tenant_isolation'"))).scalar_one()
    assert forced == (True, True), "ai_run_events 未 FORCE RLS（ADR-056 决策 1）"
    assert int(policy) == 1, "tenant_isolation 策略缺失"


async def test_run_events_append_only_grants(db_ready):
    """应用角色对 ai_run_events 无 UPDATE/DELETE（权限级 append-only，ADR-056 决策 1）。"""
    async with db_ready.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT privilege_type FROM information_schema.table_privileges "
            "WHERE table_name='ai_run_events' AND grantee='novacrm_app'"))).scalars().all()
    assert "INSERT" in rows and "SELECT" in rows, "应用角色缺 INSERT/SELECT——写入链路不通"
    assert "UPDATE" not in rows and "DELETE" not in rows, \
        f"append-only 失效：应用角色持有 {rows}（ADR-056：append-only 在权限层保证）"


async def test_recorder_writes_and_replay_folds(db_ready):
    """RunRecorder DB 落库 → load_events 回读 → fold_events 折叠（live 与 replay 同一折叠）。"""
    tid = await _mk_tenant(f"RLOG写{_ts_suffix()}")
    run_id = new_id()
    try:
        async with tenant_session(tid) as session:
            rec = RunRecorder(tenant_id=tid, run_id=run_id, trace_id="t-dbfix",
                              session=session, backend="shadow")
            await rec.append("RUN_STARTED", {"trigger": "unit"})
            await rec.append("INTENT_CLASSIFIED", {"classify_mode": "llm", "intent_count": 1})
            await rec.append("PROPOSAL_CREATED", {"tool_id": "task.create", "outcome": "proposed",
                                                  "args_digest": "a" * 16})
            await rec.append("RUN_COMPLETED", {"outcome": "proposed"})
            await session.commit()
        # 回读（新会话）+ 折叠
        async with tenant_session(tid) as session:
            events = await load_events(session, run_id, tid)
        assert [e.seq for e in events] == [1, 2, 3, 4]
        view = fold_events(events)
        assert view.status == "completed" and view.event_count == 4
        assert view.proposals and view.proposals[0]["tool_id"] == "task.create"
        assert view.trace_id == "t-dbfix"
    finally:
        await _rm_tenant(tid)


async def test_run_events_cross_tenant_isolation(db_ready):
    """租户 A 会话读不到租户 B 的事件（与业务表同一 RLS 口径）。"""
    ta, tb = await _mk_tenant(f"RLOGA{_ts_suffix()}"), await _mk_tenant(f"RLOGB{_ts_suffix()}")
    run_id = new_id()
    try:
        async with tenant_session(tb) as session:
            rec = RunRecorder(tenant_id=tb, run_id=run_id, trace_id="t-x", session=session,
                              backend="shadow")
            await rec.append("RUN_STARTED", {})
            await session.commit()
        async with tenant_session(ta) as session:
            rows = (await session.execute(text(
                "SELECT id FROM ai_run_events WHERE run_id = :r"), {"r": run_id})).fetchall()
        assert rows == [], "跨租户事件泄露：A 会话读到了 B 的 run 事件"
    finally:
        await _rm_tenant(ta)
        await _rm_tenant(tb)


async def test_run_events_seq_unique_guard(db_ready):
    """UNIQUE(run_id, seq)：并发/重复 seq 写入被数据库层拒绝（M3 序列完整性兜底）。"""
    tid = await _mk_tenant(f"RLOGU{_ts_suffix()}")
    run_id = new_id()
    try:
        async with tenant_session(tid) as session:
            rec = RunRecorder(tenant_id=tid, run_id=run_id, trace_id="t-u", session=session,
                              backend="shadow")
            await rec.append("RUN_STARTED", {})
            await session.commit()
        with pytest.raises(sa.exc.DBAPIError):
            async with tenant_session(tid) as session:
                from ai.ledger import AiRunEvent
                from infra.snowflake import new_id as nid

                session.add(AiRunEvent(id=nid(), tenant_id=tid, run_id=run_id, seq=1,
                                       kind="STATE_DELTA", payload={}, trace_id="t-u"))
                await session.commit()
    finally:
        await _rm_tenant(tid)


_ = InMemoryRunLog  # 内存形态已在 test_runlog_units 覆盖；此处显式保留引用说明双形态关系
