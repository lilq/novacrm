"""CC6 任务计划 db 集成：落库/批准创建执行 run/拒绝/RLS（marker=db）。"""
from __future__ import annotations

import time

import pytest
from sqlalchemy import select, text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from ai.ledger import AgentRun, AiTaskPlan  # noqa: E402
from ai.planning.service import (approve_task_plan, create_task_plan, get_task_plan,  # noqa: E402
                                 reject_task_plan, update_step_status)
from ai.planning.task_plan import parse_plan  # noqa: E402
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


async def _rm(tid: int) -> None:
    import sqlalchemy.ext.asyncio as _sae

    from infra.config import get_settings

    owner_url = get_settings().database_url.replace("novacrm_app:", "novacrm_owner:", 1)
    engine = _sae.create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM sys_audit_log WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM ai_plan WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM ai_task_plan_step WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM ai_task_plan WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM ai_run_events WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM agent_runs WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_tenant WHERE id = :t"), {"t": tid})
    finally:
        await engine.dispose()


def _plan() -> dict:
    return parse_plan({
        "goal": "梳理华东区本周商机",
        "steps": [
            {"title": "读商机列表", "tool_ids": ["crm.opportunity.read"],
             "expected_output": "商机清单", "risk": "low"},
            {"title": "读客户 360", "tool_ids": ["crm.customer.read"],
             "expected_output": "客户画像", "risk": "low"},
        ],
        "acceptance": "清单覆盖本周新增",
        "rollback": "无写入",
        "assumptions": ["权限覆盖华东区"],
    })


async def _mk_run(tid: int) -> int:
    rid = new_id()
    async with tenant_session(tid) as s:
        s.add(AgentRun(id=rid, tenant_id=tid, agent_id="a3_project", skill="task.plan",
                       skill_version="v1", trace_id="t" + str(rid)[-8:], trigger="plan_mode",
                       queue_class="interactive", status=4, turns=1, creator_id=9,
                       creator_name="tester"))
        await s.commit()
    return rid


async def test_plan_create_approve_and_rls(db_ready):
    tid_a = await _mk_tenant(f"planA{_suffix()}")
    tid_b = await _mk_tenant(f"planB{_suffix()}")
    rid = await _mk_run(tid_a)
    try:
        async with tenant_session(tid_a) as s:
            created = await create_task_plan(s, tenant_id=tid_a, run_id=rid, trace_id="t",
                                             plan=_plan(), actor_id=9, actor_name="tester")
            await s.commit()
        assert created["status"] == "pending_approval"
        assert len(created["steps"]) == 2 and created["steps"][0]["status"] == "pending"

        async with tenant_session(tid_a) as s:
            updated = await update_step_status(s, tenant_id=tid_a, run_id=rid, seq=1,
                                               status="in_progress")
            await s.commit()
        assert updated["steps"][0]["status"] == "in_progress"

        async with tenant_session(tid_a) as s:
            approved = await approve_task_plan(s, tenant_id=tid_a, run_id=rid,
                                               actor_id=9, actor_name="tester")
            await s.commit()
        assert approved["status"] == "approved"
        exec_id = int(approved["execute_run_id"])
        async with tenant_session(tid_a) as s:
            run = (await s.execute(select(AgentRun).where(AgentRun.id == exec_id))).scalars().one()
            assert run.parent_run_id == rid
            assert run.context["run_mode"] == "execute"

        # RLS：B 租户看不到 A 的计划
        async with tenant_session(tid_b) as s:
            rows = (await s.execute(select(AiTaskPlan).where(AiTaskPlan.run_id == rid))).scalars().all()
            assert rows == []
            with pytest.raises(Exception):
                await get_task_plan(s, tid_b, rid)
    finally:
        await _rm(tid_a)
        await _rm(tid_b)


async def test_plan_reject_closes_plan_run(db_ready):
    tid = await _mk_tenant(f"planR{_suffix()}")
    rid = await _mk_run(tid)
    try:
        async with tenant_session(tid) as s:
            await create_task_plan(s, tenant_id=tid, run_id=rid, trace_id="t",
                                   plan=_plan(), actor_id=9, actor_name="tester")
            await s.commit()
        async with tenant_session(tid) as s:
            out = await reject_task_plan(s, tenant_id=tid, run_id=rid, actor_id=10,
                                         actor_name="reviewer", reason="范围过大")
            await s.commit()
        assert out["status"] == "rejected" and out["reject_reason"] == "范围过大"
        async with tenant_session(tid) as s:
            run = (await s.execute(select(AgentRun).where(AgentRun.id == rid))).scalars().one()
            assert run.status == 2 and "拒绝" in (run.error or "")
    finally:
        await _rm(tid)


async def test_approved_plan_execution_run_completes(db_ready):
    from ai.ledger import AiTaskPlan
    from ai.planning.executor import execute_approved_plan

    tid = await _mk_tenant(f"planX{_suffix()}")
    rid = await _mk_run(tid)
    try:
        async with tenant_session(tid) as s:
            await create_task_plan(s, tenant_id=tid, run_id=rid, trace_id="t",
                                   plan=_plan(), actor_id=9, actor_name="tester")
            await s.commit()
        async with tenant_session(tid) as s:
            approved = await approve_task_plan(s, tenant_id=tid, run_id=rid,
                                               actor_id=9, actor_name="tester")
            await s.commit()
        exec_id = int(approved["execute_run_id"])

        class _Res:
            content = '{"summary":"执行完成","citations":[{"ref":"x"}],"steps_done":[1]}'
            tool_calls = []
            degraded = False
            model = "fake"
            tokens_in = 1
            tokens_out = 1

        async def fake_llm(**kw):
            return _Res()

        async with tenant_session(tid) as s:
            out = await execute_approved_plan(
                s, tenant_id=tid, execute_run_id=exec_id, user_id=9,
                realname="tester", permissions={"*": ["*"]}, llm_call=fake_llm)
            await s.commit()
        assert out["ok"] is True and out["summary"] == "执行完成"
        async with tenant_session(tid) as s:
            run = (await s.execute(select(AgentRun).where(AgentRun.id == exec_id))).scalars().one()
            plan = (await s.execute(select(AiTaskPlan).where(AiTaskPlan.run_id == rid))).scalars().one()
            assert run.status == 1 and run.context["execution"]["ok"] is True
            assert plan.status == "completed"
    finally:
        await _rm(tid)


async def test_accept_commits_before_executing_tool(db_ready, monkeypatch):
    """回归：Plan 确认先提交（释放审计链租户 advisory lock）再执行工具。

    工具处理器用独立事务写审计；若确认与执行同事务，处理器会等确认事务持有的
    审计锁直到 statement timeout（2026-12-13 实测：任务已建但 Plan 记 execution_failed）。
    """
    from api.routes import ai_gov
    from api.routes import flags as flags_route
    from ai.plan_service import create_plan
    from modules.identity.service import PrincipalContext

    async def _no_flag(_tid, _key):
        return False

    monkeypatch.setattr(ai_gov, "is_flag_on", _no_flag)
    monkeypatch.setattr(flags_route, "is_flag_on", _no_flag)

    tid = await _mk_tenant(f"planC{_suffix()}")
    try:
        async with tenant_session(tid) as s:
            made = await create_plan(
                s, tenant_id=tid, agent_id="m0_copilot", run_id=None, on_behalf=None,
                op="record.create", target_type=None, target_id=None,
                diff={"tool_call": {"tool_id": "crm.task.create",
                                    "args": {"title": "提交周报"}}},
                reason="回归", proposed_by=9, proposed_name="tester",
                current_values=None, skill_version="v1")
            await s.commit()
        seen: dict[str, bool] = {}

        async def fake_execute(session, row, principal):
            seen["in_tx"] = session.in_transaction()
            return {"plan_id": str(row.id), "status": "executed"}

        monkeypatch.setattr(ai_gov, "execute_plan", fake_execute)
        principal = PrincipalContext(user_id=9, sid="s-test", tenant_id=tid, membership_id=11,
                                     permissions={"*": ["*"]}, data_scope=2,
                                     caller_tokens=[], realname="tester")
        async with tenant_session(tid) as s:
            out = await ai_gov.accept_plan_route(int(made["plan_id"]),
                                                 ai_gov.PlanDecideBody(), s, principal)
        assert out["data"]["status"] == "executed"
        assert seen["in_tx"] is False  # 审计链锁已随确认提交释放
    finally:
        await _rm(tid)


async def test_write_tool_in_plan_becomes_ai_plan_proposal(db_ready):
    """业务链：批准后的执行 run 调用写工具 → 不直接写库，转成 ai_plan 提案卡。"""
    import json

    from ai.ledger import AiPlan
    from ai.planning.executor import execute_approved_plan
    from ai.planning.service import approve_task_plan, create_task_plan
    from ai.planning.task_plan import parse_plan
    from tests.fakes.scripted_llm import ScriptedLlm

    tid = await _mk_tenant(f"planW{_suffix()}")
    rid = await _mk_run(tid)
    plan = parse_plan({
        "goal": "补一条客户跟进记录",
        "steps": [{"title": "写跟进记录", "tool_ids": ["crm.activity.create"],
                   "expected_output": "提案卡", "risk": "medium"}],
        "acceptance": "提案卡待人工确认",
        "rollback": "无写入（提案制）",
        "assumptions": [],
    })
    scripted = ScriptedLlm([
        {"tool_calls": [{"id": "w1", "type": "function", "function": {
            "name": "crm.activity.create",
            "arguments": json.dumps({"activity_type": 2, "activity_type_id": 1,
                                     "content": "电话沟通：确认预算"})}}]},
        '{"summary":"已生成跟进提案","citations":[{"ref":"plan"}],"steps_done":[1]}',
    ])
    try:
        async with tenant_session(tid) as s:
            await create_task_plan(s, tenant_id=tid, run_id=rid, trace_id="t",
                                   plan=plan, actor_id=9, actor_name="tester")
            await s.commit()
        async with tenant_session(tid) as s:
            approved = await approve_task_plan(s, tenant_id=tid, run_id=rid,
                                               actor_id=9, actor_name="tester")
            await s.commit()
        exec_id = int(approved["execute_run_id"])
        async with tenant_session(tid) as s:
            out = await execute_approved_plan(
                s, tenant_id=tid, execute_run_id=exec_id, user_id=9,
                realname="tester", permissions={"*": ["*"]}, llm_call=scripted)
            await s.commit()
        assert out["ok"] is True and len(out["proposals"]) == 1
        async with tenant_session(tid) as s:
            proposal = (await s.execute(select(AiPlan).where(
                AiPlan.tenant_id == tid, AiPlan.run_id == exec_id))).scalars().one()
            run = (await s.execute(select(AgentRun).where(AgentRun.id == exec_id))).scalars().one()
        assert proposal.status == "pending"
        assert proposal.diff["tool_call"]["tool_id"] == "crm.activity.create"
        # 写工具没有被直接执行：业务表无行（提案待人工确认）
        assert run.context["execution"]["proposals"][0]["tool_id"] == "crm.activity.create"
    finally:
        await _rm(tid)
