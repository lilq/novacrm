"""CC6 计划 run 编排：只读工具目录 → 模型产计划 → 落库待批准。

- 模型只看到 READ 工具的 L1 目录（一行摘要 + 必填参数），不注入写工具；
- 计划 JSON 经 `task_plan.parse_plan` 严格校验，不合格重试一次，仍不合格拒绝；
- 计划 run 以 AgentRun(status=4 挂起) 记账 + RUN_STARTED/RUN_INTERRUPTED/PLAN_* 事件；
- 批准/拒绝/步骤推进见 `ai.planning.service`。
"""
from __future__ import annotations

from ai.context.assembler import CacError, CacItem, assemble, write_manifest
from ai.planning.service import _append, create_task_plan
from ai.planning.task_plan import PLANNER_SYSTEM_PROMPT, PlanValidationError, TaskPlan, parse_plan
from ai.policy.rbac import has as rbac_has
from ai.routes_registry import ctx_window_for
from ai.tools.registry import get_registry
from ai.runlog.events import KIND_RUN_INTERRUPTED, KIND_RUN_STARTED
from infra.model_call import call_model
from infra.llm_json import parse_json_object
from infra.otel import new_trace_id
from infra.snowflake import new_id


class PlanGenerationError(Exception):
    """计划生成失败（无可用只读工具/模型输出不合格/计划校验失败）。"""


def _tool_catalog(permissions: dict[str, list[str]], *, max_tools: int = 30) -> list[dict]:
    reg = get_registry()
    out = []
    for spec in reg.list_specs():
        if not spec["handler_bound"] or spec["effect"] != "READ":
            continue
        if not rbac_has(permissions, spec.get("required_permission") or ""):
            continue
        required = list(((reg.get(spec["id"]).args_schema or {}).get("required") or [])[:4])
        out.append({"tool_id": spec["id"], "one_line": spec.get("one_line") or spec["description"][:80],
                    "required_args": required})
        if len(out) >= max_tools:
            break
    return out


def _render_catalog(catalog: list[dict]) -> str:
    return "\n".join(
        f"- {c['tool_id']}：{c['one_line']}（必填：{','.join(c['required_args']) or '无'}）"
        for c in catalog)


async def generate_plan(*, tenant_id: int, goal: str, context: dict | None,
                        catalog: list[dict], require_serving: str | None,
                        trace_id: str, system_prompt: str | None = None,
                        user_override: str | None = None) -> tuple[TaskPlan, object]:
    """调模型产计划；解析失败重试一次（附失败原因），仍失败抛 PlanGenerationError。"""
    user = user_override or (f"用户目标：\n{goal}\n\n页面上下文：{context or {}}\n\n"
                             f"可用只读工具：\n{_render_catalog(catalog)}")
    note: str | None = None
    last_error = ""
    result = None
    for _ in range(2):
        content = user + (f"\n\n上一轮计划不合格：{note}\n请修正后只输出 JSON 计划。" if note else "")
        result = await call_model(
            tenant_id=tenant_id, route_key="router.classify",
            system=system_prompt or PLANNER_SYSTEM_PROMPT, user_content=content,
            temperature=0.1, max_tokens=1600, response_json=True,
            agent_id="a3_project", run_id=None, require_serving=require_serving,
            state_truncated=False, trace_id=trace_id,
        )
        data = parse_json_object(result.content or "") or {}
        if isinstance(data.get("plan"), dict):
            data = data["plan"]
        try:
            return parse_plan(data), result
        except PlanValidationError as exc:
            last_error = str(exc)
            note = last_error[:300]
    raise PlanGenerationError(f"计划输出不合格：{last_error}")


def _assemble_planner(*, goal: str, context: dict | None, catalog: list[dict],
                      run_id: int, mode: str) -> tuple[str | None, str | None, dict | None]:
    """CC4：计划 prompt 走统一装配（off 回 legacy；shadow 只写 manifest）。"""
    if mode not in ("shadow", "on"):
        return None, None, None
    try:
        out = assemble([
            CacItem("Z1", "planner", PLANNER_SYSTEM_PROMPT),
            CacItem("Z4", "tool_catalog", _render_catalog(catalog)),
            CacItem("Z7", "user", f"目标：{goal}\n页面上下文：{context or {}}"),
        ], skill_id="task.plan", budget_tokens=int(ctx_window_for("router.classify") * 0.6),
            run_id=str(run_id))
    except CacError as exc:
        raise PlanGenerationError(f"上下文装配预算拒绝：{exc}") from exc
    if mode == "on":
        return out.system, "请按系统区内的目标与工具目录输出 JSON 计划。", out.manifest
    return None, None, out.manifest


async def create_plan_run(session, *, tenant_id: int, user_id: int, realname: str,
                          permissions: dict[str, list[str]], goal: str,
                          context: dict | None = None,
                          require_serving: str | None = None,
                          persist: bool = True, cac_mode: str = "off") -> dict:
    """创建计划 run：模型产出计划 → AgentRun(挂起) → ai_task_plan(pending_approval)。"""
    goal = (goal or "").strip()
    if len(goal) < 5:
        raise PlanGenerationError("目标过短（≥5 字符）")
    catalog = _tool_catalog(permissions)
    if not catalog:
        raise PlanGenerationError("当前没有可用的只读工具，无法进入计划模式")
    run_id = new_id()
    trace_id = new_trace_id()
    system_prompt, user_override, manifest = _assemble_planner(
        goal=goal, context=context, catalog=catalog, run_id=run_id, mode=cac_mode)
    plan, result = await generate_plan(
        tenant_id=tenant_id, goal=goal, context=context, catalog=catalog,
        require_serving=require_serving, trace_id=trace_id,
        system_prompt=system_prompt, user_override=user_override)
    out = {"run_id": str(run_id), "trace_id": trace_id, "status": "pending_approval",
           "plan": {"goal": plan.goal,
                    "steps": [{"seq": s.seq, "title": s.title, "tool_ids": s.tool_ids,
                               "expected_output": s.expected_output, "risk": s.risk,
                               "cost_estimate": s.cost_estimate} for s in plan.steps],
                    "acceptance": plan.acceptance, "rollback": plan.rollback,
                    "assumptions": plan.assumptions},
           "catalog_size": len(catalog), "persisted": persist,
           "cac": {"mode": cac_mode,
                   "prefix_sha": (manifest or {}).get("prefix_sha"),
                   "tokens": (manifest or {}).get("tokens")} if manifest else None}
    if not persist:
        return out
    from ai.ledger import AgentRun

    session.add(AgentRun(
        id=run_id, tenant_id=tenant_id, agent_id="a3_project", skill="task.plan",
        skill_version="v1", trace_id=trace_id, trigger="plan_mode", origin="user",
        queue_class="interactive", status=4, turns=1,
        tokens_in=getattr(result, "tokens_in", 0), tokens_out=getattr(result, "tokens_out", 0),
        cost=getattr(result, "cost", 0), model=getattr(result, "model", None),
        endpoint_id=getattr(result, "endpoint_id", None),
        latency_ms=getattr(result, "latency_ms", 0),
        first_token_ms=getattr(result, "first_token_ms", 0),
        context={"run_mode": "plan", "goal": goal},
        creator_id=user_id, creator_name=realname,
    ))
    await session.flush()
    await _append(session, tenant_id, run_id, trace_id, KIND_RUN_STARTED,
                  {"trigger": "plan_mode", "goal": goal[:200]})
    plan_info = await create_task_plan(session, tenant_id=tenant_id, run_id=run_id,
                                       trace_id=trace_id, plan=plan,
                                       actor_id=user_id, actor_name=realname)
    await _append(session, tenant_id, run_id, trace_id, KIND_RUN_INTERRUPTED,
                  {"reason": "awaiting_plan_approval", "plan_id": plan_info["plan_id"]})
    if manifest:
        await write_manifest(session, tenant_id=tenant_id, run_id=run_id, manifest=manifest)
    out.update({k: plan_info[k] for k in ("plan_id", "steps", "status")})
    return out


__all__ = ["PlanGenerationError", "generate_plan", "create_plan_run"]
