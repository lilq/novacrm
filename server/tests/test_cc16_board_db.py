"""CC16 任务板 db 集成：幂等入队、认领、fencing 结算、失败重投、并发认领（marker=db）。"""
from __future__ import annotations

import asyncio
import time

import pytest
from sqlalchemy import text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from ai.team.board import (claim, complete, enqueue, fail, fold_task_events,  # noqa: E402
                           list_events, retry)
from infra.db import get_session_factory, tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.identity.models import SysFeatureFlag, SysTenant  # noqa: E402


def _suffix() -> str:
    return str(int(time.time() * 1000))[-9:]


async def _mk_tenant(name: str) -> int:
    factory = get_session_factory()
    async with factory() as session:
        t = SysTenant(id=new_id(), name=name, type=1, status=1)
        session.add(t)
        await session.commit()
        return int(t.id)


async def _rm(tid: int) -> None:
    import sqlalchemy.ext.asyncio as _sae

    from infra.config import get_settings

    owner_url = get_settings().database_url.replace("novacrm_app:", "novacrm_owner:", 1)
    engine = _sae.create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM ai_agent_task_event WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM ai_agent_task WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_feature_flag WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_tenant WHERE id = :t"), {"t": tid})
    finally:
        await engine.dispose()


async def test_enqueue_idempotent_claim_and_fencing(db_ready):
    tid = await _mk_tenant(f"board{_suffix()}")
    try:
        async with tenant_session(tid) as s:
            a = await enqueue(s, tenant_id=tid, task_key="lead.scan.1", role="a1_lead",
                              skill_id="lead.evaluate", priority=7)
            dup = await enqueue(s, tenant_id=tid, task_key="lead.scan.1", role="a1_lead",
                                skill_id="lead.evaluate")
            await s.commit()
        assert a["created"] is True and dup["created"] is False and dup["task_id"] == a["task_id"]

        async with tenant_session(tid) as s:
            got = await claim(s, tenant_id=tid, agent_id="a1_lead")
            await s.commit()
        assert got and got["task_key"] == "lead.scan.1"
        task_id = int(got["id"])

        async with tenant_session(tid) as s:
            stolen = await complete(s, tenant_id=tid, task_id=task_id, agent_id="a2_establish")
            ok = await complete(s, tenant_id=tid, task_id=task_id, agent_id="a1_lead")
            await s.commit()
        assert stolen is False and ok is True

        async with tenant_session(tid) as s:
            b = await enqueue(s, tenant_id=tid, task_key="lead.scan.2", role="a1_lead",
                              skill_id="lead.evaluate")
            await s.commit()
        async with tenant_session(tid) as s:
            got2 = await claim(s, tenant_id=tid, agent_id="a1_lead")
            await s.commit()
        assert got2 and int(got2["id"]) == int(b["task_id"])
        async with tenant_session(tid) as s:
            out = await fail(s, tenant_id=tid, task_id=int(got2["id"]), agent_id="a1_lead",
                             error="upstream")
            await s.commit()
        assert out["ok"] is True and out["status"] == "queued" and out["attempts"] == 1
    finally:
        await _rm(tid)


async def test_failed_task_manual_retry_and_event_fold(db_ready):
    """失败 3 次进 failed → 人工重试回 queued；事件折叠与摘要一致。"""
    tid = await _mk_tenant(f"retry{_suffix()}")
    try:
        async with tenant_session(tid) as s:
            await enqueue(s, tenant_id=tid, task_key="opp.scan.1", role="a3_project",
                          skill_id="opp.evaluate")
            await s.commit()
        for _ in range(3):
            async with tenant_session(tid) as s:
                got = await claim(s, tenant_id=tid, agent_id="a3_project")
                assert got
                await fail(s, tenant_id=tid, task_id=int(got["id"]),
                           agent_id="a3_project", error="upstream down")
                await s.commit()
            async with tenant_session(tid) as s:  # 跳过指数退避等待
                await s.execute(text("UPDATE ai_agent_task SET next_attempt_at = now() "
                                     "WHERE tenant_id = :t"), {"t": tid})
                await s.commit()
        async with tenant_session(tid) as s:
            blocked = await claim(s, tenant_id=tid, agent_id="a3_project")
        assert blocked is None  # 达上限：failed 不再被认领
        async with tenant_session(tid) as s:
            out = await retry(s, tenant_id=tid, task_id=int(got["id"]), actor="admin")
            await s.commit()
        assert out["ok"] is True and out["status"] == "queued"
        async with tenant_session(tid) as s:
            events = await list_events(s, tenant_id=tid, task_id=int(got["id"]))
            view = fold_task_events(events)
            again = await claim(s, tenant_id=tid, agent_id="a3_project")
            await s.commit()
        assert view["status"] == "claimed" or view["status"] == "queued"
        assert again and again["task_key"] == "opp.scan.1"
        # 非 failed 任务不可重试（确定性拒绝）
        async with tenant_session(tid) as s:
            bad = await retry(s, tenant_id=tid, task_id=int(got["id"]), actor="admin")
        assert bad["ok"] is False and "failed" in bad["reason"]
    finally:
        await _rm(tid)


async def test_concurrent_claim_only_one_worker_wins_each(db_ready):
    """10 个 worker 并发 claim：同一任务只被一个认领（SKIP LOCKED + 租约）。"""
    tid = await _mk_tenant(f"race{_suffix()}")
    try:
        async with tenant_session(tid) as s:
            for i in range(5):
                await enqueue(s, tenant_id=tid, task_key=f"race.{i}", role="a3_project",
                              skill_id="opp.evaluate")
            await s.commit()

        async def worker(i: int) -> int | None:
            async with tenant_session(tid) as s:
                got = await claim(s, tenant_id=tid, agent_id=f"w{i}")
                await s.commit()
                return int(got["id"]) if got else None

        results = await asyncio.gather(*[worker(i) for i in range(10)])
        claimed = [r for r in results if r]
        assert len(claimed) == 5 and len(set(claimed)) == 5  # 无重复认领
    finally:
        await _rm(tid)


async def test_trigger_dispatch_adopts_board_when_flag_on(db_ready, monkeypatch):
    """`ff_agent_task_board=on`：业务事件先入板（幂等），由 board_dispatch_job 认领后投递。"""
    import api.trigger_bridge as bridge
    from scheduler.board_jobs import board_dispatch_job

    tid = await _mk_tenant(f"adopt{_suffix()}")
    try:
        async with tenant_session(tid) as s:
            s.add(SysFeatureFlag(id=new_id(), tenant_id=tid,
                                 flag_key="ff_agent_task_board", enabled=True))
            await s.commit()
        card = {"rule_id": "lead.created", "daily_cap": 500, "queue_class": "standard",
                "agent_id": "a1_lead", "skill_id": "lead.evaluate"}

        async def fake_cap(*_a, **_k):
            return False

        async def fake_incr(*_a, **_k):
            return 1

        monkeypatch.setattr(bridge, "match", lambda _e, _p: [card])
        monkeypatch.setattr(bridge, "check_daily_cap", fake_cap)
        monkeypatch.setattr(bridge, "incr_daily", fake_incr)
        # 单测 Valkey 指向拒连端口（conftest）：开关读取用内存假实现，避免 redis 重试阻塞
        import modules.identity.service as identity_service

        async def fake_flag(t, key):
            return key == "ff_agent_task_board" and t == tid

        monkeypatch.setattr(identity_service, "is_flag_on", fake_flag)

        assert await bridge.dispatch_event("crm.lead.created", tid, {"obj_id": 42}) == ["lead.created"]
        assert await bridge.dispatch_event("crm.lead.created", tid, {"obj_id": 42}) == ["lead.created"]
        async with tenant_session(tid) as s:
            rows = (await s.execute(text(
                "SELECT task_key, role, status, payload FROM ai_agent_task WHERE tenant_id = :t"),
                {"t": tid})).mappings().all()
        assert len(rows) == 1 and rows[0]["status"] == "queued"  # 幂等：重复事件不重复入队
        assert rows[0]["role"] == "a1_lead" and rows[0]["payload"]["kind"] == "trigger"

        sent: list[dict] = []

        async def fake_dispatch(_tenant_id: int, c: dict) -> None:
            sent.append(c)

        monkeypatch.setattr(bridge, "dispatch_card", fake_dispatch)
        out = await board_dispatch_job()
        assert out["dispatched"] >= 1 and sent and sent[0]["rule_id"] == "lead.created"
        async with tenant_session(tid) as s:
            status = (await s.execute(text(
                "SELECT status FROM ai_agent_task WHERE tenant_id = :t"), {"t": tid})).scalar()
        assert status == "done"
    finally:
        await _rm(tid)
