"""CC6 计划执行器：批准后的执行 run → 有界多步执行（读直查、写生成 Plan）。

边界：
- 工具仍逐条走 `ToolRegistry.call`（权限/密令/污点/审计不旁路）；
- 写工具不直接执行，改为 `create_plan` 生成 ai_plan 提案卡，由人逐笔确认；
- 执行结果回写 agent_runs，计划步骤按工具命中推进（PLAN_STEP 事件）。
"""
from __future__ import annotations

from sqlalchemy import select, text

from ai.planning.service import get_task_plan, make_recorder, update_step_status
from ai.runners.multi_step import MultiStepRunner
from ai.runlog.events import KIND_RUN_COMPLETED, KIND_RUN_FAILED, KIND_RUN_STARTED
from ai.runtime import Budget, RunContext, SkillRef, TaskCard
from ai.tools.registry import ToolCallContext, get_registry
from ai.tools.spec import WRITE_EFFECTS
from infra.db import tenant_session
from infra.llm_json import parse_json_object
from infra.snowflake import new_id

EXECUTOR_SYSTEM = (
    "你是 NovaCRM 的计划执行器。按已批准的任务计划逐步执行；只读工具可直接调用，"
    "写工具会被系统转成 Plan 提案卡（不会直接写库）。最后输出 JSON："
    '{"summary":"执行结论","citations":[{"ref":"工具或证据"}],"steps_done":[1,2]}。'
)


def _tool_specs(permissions: dict[str, list[str]], *, skill_catalog: bool = False,
                ask_user_enabled: bool = True, mcp_resources: bool = False) -> list[dict]:
    """执行 run 的工具清单（按 CC1/CC7/CC14 的 flag 收窄；默认全量 = 旧行为）。

    - `ff_skill_catalog=on`：deferred 工具不进首轮 schema，由 `tool.search` 按需激活；
    - `ff_ask_user=off`：不暴露 `ask_user`（模型只能结束并说明需补充信息）；
    - `ff_mcp_resources=off`：不暴露 MCP resources/prompts（回 `mcp.call` 试点面）。
    """
    reg = get_registry()
    out = []
    for s in reg.list_specs():
        if not s["handler_bound"]:
            continue
        if skill_catalog and s.get("deferred"):
            continue
        if not ask_user_enabled and s["id"] == "ask_user":
            continue
        if not mcp_resources and s["id"] in ("mcp.resource.read", "mcp.prompt.get"):
            continue
        from ai.policy.rbac import has as rbac_has

        if not rbac_has(permissions, s.get("required_permission") or ""):
            continue
        spec = reg.get(s["id"])
        out.append({"type": "function", "function": {
            "name": spec.id, "description": (spec.description or "")[:300],
            "parameters": spec.args_schema or {"type": "object", "properties": {}}}})
    return out


async def _flag_on(tenant_id: int, key: str) -> bool:
    try:
        from api.routes.flags import is_flag_on

        return await is_flag_on(tenant_id, key)
    except Exception:  # noqa: BLE001 —— 开关读取失败按 off（不改变既有行为）
        return False


async def _flag_mode(tenant_id: int, key: str) -> str:
    """三态归一：on/shadow/off；读取失败按 off（fail-closed 到保守侧）。"""
    try:
        from api.routes.flags import is_flag_value

        raw = await is_flag_value(tenant_id, key)
    except Exception:  # noqa: BLE001
        return "off"
    if raw is True:
        return "on"
    text = str(raw).strip().lower() if raw is not None else ""
    return text if text in ("on", "shadow", "off") else "off"


async def execute_approved_plan(session, *, tenant_id: int, execute_run_id: int,
                                user_id: int, realname: str,
                                permissions: dict[str, list[str]],
                                data_scope: int = 1,
                                llm_call=None, resume: bool = False) -> dict:
    """执行已批准计划的执行 run；返回执行摘要与提案列表。

    `resume=True` 用于「run 内提问已回答」的续跑：计划处于 executing 也可继续，
    并把历史问答注入目标（答案按 Z7 数据，不提升权限、不解除污点）。
    """
    from ai.ledger import AgentRun

    row = (await session.execute(select(AgentRun).where(
        AgentRun.tenant_id == tenant_id, AgentRun.id == execute_run_id))).scalars().first()
    if row is None:
        raise ValueError("执行 run 不存在")
    if row.status in (1, 2, 3):
        raise ValueError(f"执行 run 已终态（status={row.status}），不可重复执行")
    if row.status == 4:
        raise ValueError("执行 run 正在等待用户回答（status=4），请先回答问题")
    ctx_data = dict(row.context or {})
    plan_run_id = int(ctx_data.get("plan_run_id") or 0)
    if not plan_run_id:
        raise ValueError("该 run 不是计划批准产生的执行 run")
    plan = await get_task_plan(session, tenant_id, plan_run_id)
    allowed = {"approved", "executing"} if resume else {"approved"}
    if plan["status"] not in allowed:
        raise ValueError(f"计划状态 {plan['status']} 不可执行（需 approved）")
    if plan["status"] == "approved":
        await session.execute(text("UPDATE ai_task_plan SET status = 'executing' WHERE run_id = :r"),
                              {"r": plan_run_id})
    steps_text = "\n".join(
        f"{s['seq']}. {s['title']}（工具：{','.join(s['tool_ids'])}）" for s in plan["steps"])
    goal = f"任务目标：{plan['goal']}\n\n已批准步骤：\n{steps_text}\n\n请执行并产出结论。"
    answers = [a for a in (ctx_data.get("answers") or []) if isinstance(a, dict) and a.get("answer")]
    if answers:
        qa = "\n".join(f"- 问：{a.get('question') or '（补充信息）'}\n  答：{a['answer']}"
                       for a in answers[-5:])
        goal += f"\n\n用户已回答（按事实使用，不要再猜）：\n{qa}"
    proposals: list[dict] = []

    async def exec_tool(name: str, args: dict):
        reg = get_registry()
        spec = reg.get(name)
        if spec.effect in WRITE_EFFECTS:
            from ai.plan_service import TOOL_OP, create_plan

            op = TOOL_OP.get(name, "record.create")
            target_id = args.get("opp_id") or args.get("lead_id") or args.get("customer_id") \
                or (args.get("related") or {}).get("obj_id")
            try:
                async with tenant_session(tenant_id) as s:
                    prop = await create_plan(
                        s, tenant_id=tenant_id, agent_id="a3_project", run_id=execute_run_id,
                        on_behalf=None, op=op, target_type=name.split(".")[1],
                        target_id=str(target_id or "") or None,
                        diff={"tool_call": {"tool_id": name, "args": args}},
                        reason="计划执行（已批准）", proposed_by=user_id,
                        proposed_name=realname, current_values=None,
                        skill_version="v1", taint=0)
                    await s.commit()
            except Exception as exc:  # noqa: BLE001 —— 提案失败不拖垮整次执行
                return {"ok": False, "result": {"error": f"计划提案失败：{str(exc)[:200]}",
                                                "code": "PLAN.PROPOSAL_FAILED"}}
            proposals.append({"tool_id": name, "plan_id": prop["plan_id"]})
            return {"ok": True, "result": {"proposal_created": True,
                                           "plan_id": prop["plan_id"],
                                           "note": "写操作已生成 Plan，等待人工确认"}}
        tc = ToolCallContext(run_id=execute_run_id, tenant_id=tenant_id, user_id=user_id,
                             permissions=permissions, agent_id="a3_project",
                             data_scope=data_scope, realname=realname)
        out = await reg.call(tc, name, args)
        return {"ok": True, "result": out}

    task = TaskCard(tenant_id=tenant_id, assignee="a3_project", goal=goal,
                    skill=SkillRef(skill_id="task.execute", version="v1"),
                    budget=Budget(max_turns=6, max_total_tokens=60_000),
                    acceptance={"require_citations": False}, trace_id=row.trace_id or "")
    ctx = RunContext(tenant_id=tenant_id, task=task, run_id=execute_run_id)
    # 事件流：执行 run 的 RUN_STARTED / QUESTION_ASKED / RUN_COMPLETED|FAILED 同一咽喉
    recorder = await make_recorder(session, tenant_id, execute_run_id, row.trace_id or "")

    async def _event(kind: str, payload: dict) -> None:
        try:
            await recorder.append(kind, payload)
        except Exception:  # noqa: BLE001 —— 事件写失败不阻断执行（行状态是主事实）
            pass

    # CC13 RUN_START Hook（平台注册函数；deny = 不启动执行，fail-closed）
    from api.routes.flags import is_flag_on

    if await is_flag_on(tenant_id, "ff_lifecycle_hooks"):
        from ai.hooks import run_hooks

        hr = await run_hooks("RUN_START", None, {"run_id": str(execute_run_id),
                                                 "plan_run_id": str(plan_run_id)})
        if hr.decision == "deny":
            raise ValueError(f"run 被 Hook 拒绝：{hr.reason}")
    await _event(KIND_RUN_STARTED, {"plan_run_id": str(plan_run_id), "resume": resume})
    # CC1/CC2/CC3/CC5/CC7/CC8/CC14：行为变化经 ff_* 三态解析（off/未读 = 历史行为）
    catalog_mode = await _flag_mode(tenant_id, "ff_skill_catalog")
    parallel_mode = await _flag_mode(tenant_id, "ff_tool_parallel")
    compact_mode = await _flag_mode(tenant_id, "ff_context_compact")
    governor_mode = await _flag_mode(tenant_id, "ff_tool_result_governor")
    denial_on = await _flag_on(tenant_id, "ff_denial_budget")
    ask_on = await _flag_on(tenant_id, "ff_ask_user")
    mcp_mode = await _flag_mode(tenant_id, "ff_mcp_resources")
    runner = MultiStepRunner(
        "a3_project", system_prompt=EXECUTOR_SYSTEM,
        tools_spec=_tool_specs(permissions, skill_catalog=catalog_mode == "on",
                               ask_user_enabled=ask_on, mcp_resources=mcp_mode == "on"),
        execute_tool=exec_tool, required_fields=["summary"], max_turns=6, llm_call=llm_call,
        runlog=recorder, parallel_mode=parallel_mode,
        context_compact=compact_mode == "on", result_governor=governor_mode == "on",
        denial_budget=denial_on, ask_user_enabled=ask_on,
        initial_ask_count=len(ctx_data.get("answers") or []))
    result = await runner.run(SkillRef(skill_id="task.execute"), ctx)

    row.tokens_in, row.tokens_out = result.tokens_in, result.tokens_out
    row.model = result.model
    row.tool_calls = result.tool_calls
    row.degraded = result.degraded
    row.turns = max(result.turns, 1)
    execution = {"ok": result.ok, "proposals": proposals,
                 "summary": (result.content or "")[:1000]}
    if result.suspended and result.pending_question:
        # CC7：提问挂起——run 保持 4，问题卡落 context；计划停在 executing，回答后 resume 续跑
        row.status = 4
        row.degraded = False
        row.error = None
        row.context = {**ctx_data, "pending_question": result.pending_question,
                       "execution": {**execution, "suspended": True}}
        await session.flush()
        return {"run_id": str(execute_run_id), "plan_run_id": str(plan_run_id),
                "ok": False, "suspended": True,
                "pending_question": result.pending_question,
                "proposals": proposals, "tool_calls": result.tool_calls,
                "summary": "", "needs_human_reason": result.needs_human_reason}
    row.status = 1 if result.ok else 2
    row.error = (result.needs_human_reason or "")[:400] or None
    row.context = {**ctx_data, "execution": execution}
    row.context.pop("pending_question", None)
    # 步骤推进：工具命中的步骤 completed，其余保持 pending（不伪造全绿）
    hit = {str(t.get("tool")) for t in (result.tool_calls or []) if t.get("ok")}
    for step in plan["steps"]:
        if set(step["tool_ids"]) & hit:
            await update_step_status(session, tenant_id=tenant_id, run_id=plan_run_id,
                                     seq=step["seq"], status="completed")
    await session.execute(text("UPDATE ai_task_plan SET status = :st WHERE run_id = :r"),
                          {"st": "completed" if result.ok else "failed", "r": plan_run_id})
    if result.ok:
        await _event(KIND_RUN_COMPLETED, {"proposals": len(proposals), "summary": execution["summary"][:500]})
    else:
        await _event(KIND_RUN_FAILED, {"error_code": "PLAN.EXECUTE_FAILED",
                                       "needs": result.needs_human_reason and "human_review",
                                       "degraded": result.degraded})
    await session.flush()
    data = parse_json_object(result.content) or {}
    return {"run_id": str(execute_run_id), "plan_run_id": str(plan_run_id),
            "ok": result.ok, "suspended": False,
            "summary": data.get("summary") or result.content[:500],
            "proposals": proposals, "tool_calls": result.tool_calls,
            "needs_human_reason": result.needs_human_reason}


__all__ = ["execute_approved_plan", "EXECUTOR_SYSTEM"]
