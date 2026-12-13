"""CC7 回答问题 API db 集成：挂起 run → 回答 → 恢复（marker=db）。"""
from __future__ import annotations

import time

import pytest
from sqlalchemy import select, text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from ai.ledger import AgentRun  # noqa: E402
from ai.questions import pending_context  # noqa: E402
from infra.db import get_session_factory, tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.identity.models import SysFeatureFlag, SysTenant  # noqa: E402
from modules.identity.service import PrincipalContext  # noqa: E402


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
            await conn.execute(text("DELETE FROM ai_task_plan_step WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM ai_task_plan WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM ai_tool_idempotency WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM ai_run_events WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM agent_runs WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_feature_flag WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_tenant WHERE id = :t"), {"t": tid})
    finally:
        await engine.dispose()


async def test_answer_resumes_suspended_run(db_ready):
    from api.routes.ai_runs import AnswerBody, answer_question

    tid = await _mk_tenant(f"ask{_suffix()}")
    run_id = new_id()
    question = {"question": "客户全称是？", "options": ["A 公司", "B 公司"],
                "allow_free_text": True, "timeout_s": 300}
    try:
        async with tenant_session(tid) as s:
            s.add(SysFeatureFlag(id=new_id(), tenant_id=tid, flag_key="ff_ask_user", enabled=True))
            s.add(AgentRun(id=run_id, tenant_id=tid, agent_id="a3_project", skill="task.execute",
                           status=4, trigger="chat", queue_class="interactive",
                           context=pending_context(question, call_id="q1", count=1)))
            await s.commit()
        principal = PrincipalContext(user_id=9, sid="s-test", tenant_id=tid, membership_id=11,
                                     permissions={"*": ["*"]}, data_scope=1,
                                     caller_tokens=[], realname="tester")
        async with tenant_session(tid) as s:
            out = await answer_question(run_id, AnswerBody(answer="", option_index=0), s, principal)
        assert out["data"]["resumed"] is True
        async with tenant_session(tid) as s:
            row = (await s.execute(select(AgentRun).where(AgentRun.id == run_id))).scalars().one()
        assert row.status == 0
        assert "pending_question" not in (row.context or {})
        assert (row.context or {}).get("answers", [])[0]["answer"] == "A 公司"
    finally:
        await _rm(tid)


def _plan() -> dict:
    from ai.planning.task_plan import parse_plan

    return parse_plan({
        "goal": "补全客户并立项",
        "steps": [{"title": "确认客户全称", "tool_ids": ["ask_user"],
                   "expected_output": "客户名", "risk": "low"}],
        "acceptance": "客户全称已确认",
        "rollback": "无写入",
        "assumptions": [],
    })


async def test_plan_run_suspends_then_answer_continues(db_ready, monkeypatch):
    """端到端：执行 run 提问挂起 → 答案 API 续跑 → 计划完成（答案注入目标）。"""
    import json

    from api import tool_handlers
    from api.routes.ai_runs import AnswerBody, answer_question
    from ai.ledger import AiTaskPlan
    from ai.planning.executor import execute_approved_plan
    from ai.planning.service import approve_task_plan, create_task_plan
    from tests.fakes.scripted_llm import ScriptedLlm

    tool_handlers.register_all()
    tid = await _mk_tenant(f"askp{_suffix()}")
    plan_run = new_id()
    scripted = ScriptedLlm([
        {"tool_calls": [{"id": "c1", "type": "function", "function": {
            "name": "ask_user",
            "arguments": json.dumps({"question": "客户全称是？",
                                     "options": ["A 公司", "B 公司"]})}}]},
        '{"summary":"按回答完成","citations":[{"ref":"ask"}],"steps_done":[1]}',
    ])
    try:
        async with tenant_session(tid) as s:
            s.add(SysFeatureFlag(id=new_id(), tenant_id=tid, flag_key="ff_ask_user", enabled=True))
            s.add(SysFeatureFlag(id=new_id(), tenant_id=tid, flag_key="ff_run_event_log", enabled=True))
            s.add(AgentRun(id=plan_run, tenant_id=tid, agent_id="a3_project", skill="task.plan",
                           skill_version="v1", trigger="plan_mode", queue_class="interactive",
                           status=4, turns=1, creator_id=9, creator_name="tester"))
            await s.commit()
        async with tenant_session(tid) as s:
            await create_task_plan(s, tenant_id=tid, run_id=plan_run, trace_id="t",
                                   plan=_plan(), actor_id=9, actor_name="tester")
            await s.commit()
        async with tenant_session(tid) as s:
            approved = await approve_task_plan(s, tenant_id=tid, run_id=plan_run,
                                               actor_id=9, actor_name="tester")
            await s.commit()
        exec_id = int(approved["execute_run_id"])

        async with tenant_session(tid) as s:
            out = await execute_approved_plan(
                s, tenant_id=tid, execute_run_id=exec_id, user_id=9,
                realname="tester", permissions={"*": ["*"]}, llm_call=scripted)
            await s.commit()
        assert out["suspended"] is True and out["pending_question"]["options"] == ["A 公司", "B 公司"]
        async with tenant_session(tid) as s:
            run = (await s.execute(select(AgentRun).where(AgentRun.id == exec_id))).scalars().one()
            plan = (await s.execute(select(AiTaskPlan).where(AiTaskPlan.run_id == plan_run))).scalars().one()
            events = (await s.execute(text(
                "SELECT kind FROM ai_run_events WHERE tenant_id = :t AND run_id = :r"),
                {"t": tid, "r": exec_id})).scalars().all()
        assert run.status == 4 and run.context["pending_question"]["call_id"] == "c1"
        assert plan.status == "executing"
        assert "QUESTION_ASKED" in events

        # 答案 API 续跑：默认网关被脚本替身接管（第 2 条脚本 → 最终结构化答案）
        import infra.llm_gateway as gw

        monkeypatch.setattr(gw, "chat_completion", scripted)
        principal = PrincipalContext(user_id=9, sid="s-test", tenant_id=tid, membership_id=11,
                                     permissions={"*": ["*"]}, data_scope=1,
                                     caller_tokens=[], realname="tester")
        async with tenant_session(tid) as s:
            answered = await answer_question(exec_id, AnswerBody(option_index=0), s, principal)
        assert answered["data"]["resumed"] is True
        assert answered["data"]["continued"] == {"ok": True, "suspended": False,
                                                 "summary": "按回答完成"}
        async with tenant_session(tid) as s:
            run = (await s.execute(select(AgentRun).where(AgentRun.id == exec_id))).scalars().one()
            plan = (await s.execute(select(AiTaskPlan).where(AiTaskPlan.run_id == plan_run))).scalars().one()
        assert run.status == 1 and "pending_question" not in (run.context or {})
        assert run.context["answers"][0]["question"] == "客户全称是？"
        assert plan.status == "completed"
        # 答案作为事实注入续跑目标（不是丢掉重跑）
        assert "A 公司" in scripted.messages_seen[-1][1]["content"]
    finally:
        await _rm(tid)


async def test_question_timeout_degrades_and_closes_plan(db_ready):
    """超时无回答：GET 触发收口 → run=failed+degraded、问题卡清除、计划 failed、事件 QUESTION_TIMEOUT。"""
    from datetime import UTC, datetime, timedelta

    from api.routes.ai_runs import pending_question as get_question
    from ai.ledger import AiTaskPlan
    from ai.planning.service import create_task_plan

    tid = await _mk_tenant(f"askt{_suffix()}")
    run_id, plan_run = new_id(), new_id()
    question = {"question": "开标时间是？", "options": [], "allow_free_text": True,
                "timeout_s": 30}
    ctx = pending_context(question, call_id="q9", count=1)
    ctx["pending_question"]["deadline"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    try:
        async with tenant_session(tid) as s:
            s.add(SysFeatureFlag(id=new_id(), tenant_id=tid, flag_key="ff_ask_user", enabled=True))
            s.add(AgentRun(id=plan_run, tenant_id=tid, agent_id="a3_project", skill="task.plan",
                           trigger="plan_mode", queue_class="interactive", status=4,
                           creator_id=9, creator_name="tester"))
            s.add(AgentRun(id=run_id, tenant_id=tid, agent_id="a3_project", skill="task.execute",
                           trigger="plan_exec", queue_class="interactive", status=4,
                           context={**ctx, "plan_run_id": str(plan_run)},
                           creator_id=9, creator_name="tester"))
            await s.commit()
        async with tenant_session(tid) as s:
            await create_task_plan(s, tenant_id=tid, run_id=plan_run, trace_id="t",
                                   plan=_plan(), actor_id=9, actor_name="tester")
            await s.execute(text("UPDATE ai_task_plan SET status = 'executing' WHERE run_id = :r"),
                            {"r": plan_run})
            await s.commit()
        principal = PrincipalContext(user_id=9, sid="s-test", tenant_id=tid, membership_id=11,
                                     permissions={"*": ["*"]}, data_scope=1,
                                     caller_tokens=[], realname="tester")
        async with tenant_session(tid) as s:
            out = await get_question(run_id, s, principal)
            await s.commit()
        assert out["data"]["answered"] is True and out["data"]["timed_out"] is True
        async with tenant_session(tid) as s:
            run = (await s.execute(select(AgentRun).where(AgentRun.id == run_id))).scalars().one()
            plan = (await s.execute(select(AiTaskPlan).where(AiTaskPlan.run_id == plan_run))).scalars().one()
            payloads = (await s.execute(text(
                "SELECT payload FROM ai_run_events WHERE tenant_id = :t AND run_id = :r "
                "AND kind = 'RUN_FAILED'"), {"t": tid, "r": run_id})).scalars().all()
        assert run.status == 2 and run.degraded is True
        assert "pending_question" not in (run.context or {})
        assert run.context["question_timeout"]["timeout_s"] == 30
        assert plan.status == "failed"
        assert any("QUESTION_TIMEOUT" in str(p) for p in payloads)
    finally:
        await _rm(tid)
