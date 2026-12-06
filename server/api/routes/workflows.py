"""租户 AI Action 工作流（V3-P1-4）。

- CRUD：租户管理员维护 DSL（trigger.conditions + actions）
- 运行：POST /ai/workflows/{id}/run 传 payload，条件匹配后执行 notify / task.create Plan / suggestion
- 运行记录：每次执行落 ai_workflow_run + agent_runs（轨迹/成本可回查）
治理：工作流不是第二个策略执行点——建任务仍走 ai_plan（人确认/Effect 判定），
外部工具不在 DSL 暴露面内。
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from ai.ledger import AgentRun
from ai.plan_service import create_plan
from infra.audit_chain import audit_write
from infra.db import provide_session
from infra.otel import new_trace_id
from infra.snowflake import new_id
from modules.identity.service import PrincipalContext
from modules.notification.service import notify
from modules.workflow.models import AiWorkflow, AiWorkflowRun
from modules.workflow.service import WorkflowInvalid, match_conditions, render_template, validate_dsl

from ..deps import actor_of, require_principal

router = APIRouter(prefix="/ai/workflows", tags=["workflows"])


async def _require_admin(session: AsyncSession, principal: PrincipalContext) -> None:
    rows = (await session.execute(sql_text(
        "SELECT r.code FROM sys_role r JOIN sys_membership_role mr ON mr.role_id = r.id "
        "WHERE mr.membership_id = :m AND mr.deleted_at IS NULL"),
        {"m": principal.membership_id})).scalars().all()
    if "tenant_admin" not in rows and "*" not in rows:
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "工作流仅租户管理员可维护"})


def _wf_out(w: AiWorkflow) -> dict:
    return {"id": str(w.id), "name": w.name, "description": w.description, "dsl": w.dsl,
            "dsl_version": w.dsl_version, "enabled": bool(w.enabled), "time": w.gmt_create_time}


@router.get("")
async def list_workflows(session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    rows = (await session.execute(select(AiWorkflow).where(
        AiWorkflow.tenant_id == principal.tenant_id, AiWorkflow.deleted_at.is_(None)
    ).order_by(AiWorkflow.id.desc()).limit(100))).scalars().all()
    return {"code": "OK", "data": {"items": [_wf_out(w) for w in rows]}}


class WorkflowBody(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    description: str | None = Field(default=None, max_length=512)
    dsl: dict
    enabled: bool = True


@router.post("", status_code=201)
async def create_workflow(body: WorkflowBody, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    try:
        validate_dsl(body.dsl)
    except WorkflowInvalid as exc:
        raise HTTPException(status_code=422, detail={"code": "WORKFLOW.INVALID", "errors": [str(exc)]}) from exc
    uid, uname = actor_of(principal)
    row = AiWorkflow(id=new_id(), tenant_id=principal.tenant_id, name=body.name,
                     description=body.description, dsl=body.dsl, dsl_version=1,
                     enabled=body.enabled, creator_id=uid, creator_name=uname)
    session.add(row)
    await audit_write(session, principal.tenant_id, category="ai_workflow", action="workflow.create",
                      actor_type=1, actor_id=uid, actor_name=uname, target_type="ai_workflow",
                      target_id=str(row.id), after={"name": body.name})
    await session.commit()
    return {"code": "OK", "data": _wf_out(row)}


@router.put("/{workflow_id}")
async def update_workflow(workflow_id: int, body: WorkflowBody,
                          session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    row = (await session.execute(select(AiWorkflow).where(
        AiWorkflow.id == workflow_id, AiWorkflow.tenant_id == principal.tenant_id,
        AiWorkflow.deleted_at.is_(None)))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    try:
        validate_dsl(body.dsl)
    except WorkflowInvalid as exc:
        raise HTTPException(status_code=422, detail={"code": "WORKFLOW.INVALID", "errors": [str(exc)]}) from exc
    uid, uname = actor_of(principal)
    row.name, row.description, row.dsl = body.name, body.description, body.dsl
    row.enabled = body.enabled
    row.dsl_version += 1
    row.modifier_id, row.modifier_name = uid, uname
    row.gmt_modify_time = datetime.now(UTC)
    session.add(row)
    await audit_write(session, principal.tenant_id, category="ai_workflow", action="workflow.update",
                      actor_type=1, actor_id=uid, actor_name=uname, target_type="ai_workflow",
                      target_id=str(row.id), after={"version": row.dsl_version})
    await session.commit()
    return {"code": "OK", "data": _wf_out(row)}


@router.delete("/{workflow_id}")
async def delete_workflow(workflow_id: int, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    row = (await session.execute(select(AiWorkflow).where(
        AiWorkflow.id == workflow_id, AiWorkflow.tenant_id == principal.tenant_id,
        AiWorkflow.deleted_at.is_(None)))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    uid, uname = actor_of(principal)
    row.deleted_at = datetime.now(UTC)
    row.modifier_id, row.modifier_name = uid, uname
    session.add(row)
    await session.commit()
    return {"code": "OK", "data": {"id": str(workflow_id), "deleted": True}}


class RunBody(BaseModel):
    payload: dict = Field(default_factory=dict)


@router.post("/{workflow_id}/run")
async def run_workflow(workflow_id: int, body: RunBody,
                       session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """执行工作流：条件不满足 → skipped；动作逐条执行并记录结果（单条失败不吞掉整次运行）。"""
    await _require_admin(session, principal)
    wf = (await session.execute(select(AiWorkflow).where(
        AiWorkflow.id == workflow_id, AiWorkflow.tenant_id == principal.tenant_id,
        AiWorkflow.deleted_at.is_(None)))).scalar_one_or_none()
    if wf is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    if not wf.enabled:
        raise HTTPException(status_code=409, detail={"code": "WORKFLOW.DISABLED"})
    uid, uname = actor_of(principal)
    run = AiWorkflowRun(id=new_id(), tenant_id=principal.tenant_id, workflow_id=wf.id,
                        status="running", input=body.payload, creator_id=uid, creator_name=uname,
                        started_at=datetime.now(UTC))
    session.add(run)
    await session.flush()

    # DSL 字段路径统一以 payload.* / workflow.* 为根（与事件 payload 同构，模板可复用）
    ctx = {"payload": body.payload, "workflow": {"id": str(wf.id), "name": wf.name}}
    matched, cond_details = match_conditions(wf.dsl, ctx)
    if not matched:
        run.status, run.output = "skipped", {"matched": False, "conditions": cond_details}
        run.finished_at = datetime.now(UTC)
        await session.commit()
        return {"code": "OK", "data": {"run_id": str(run.id), "status": "skipped",
                                       "conditions": cond_details}}

    results: list[dict] = []
    for action in wf.dsl.get("actions") or []:
        t = str(action.get("type"))
        try:
            if t == "notify":
                target_uid = int(body.payload.get("user_id") or uid)
                await notify(session, tenant_id=principal.tenant_id, user_id=target_uid,
                             category="ai_workflow",
                             title=render_template(action.get("title") or "", ctx),
                             content=render_template(action.get("content") or "", ctx),
                             ref={"workflow_id": str(wf.id)})
                results.append({"type": t, "ok": True})
            elif t == "task.create":
                days = action.get("deadline_days")
                deadline = (datetime.now(UTC) + timedelta(days=int(days))).isoformat() if days is not None else None
                plan = await create_plan(
                    session, tenant_id=principal.tenant_id, agent_id="a9_ops", run_id=None,
                    on_behalf=principal.membership_id, op="task.create",
                    target_type="ai_workflow", target_id=str(wf.id),
                    diff={"args": {"title": render_template(action.get("title") or "", ctx),
                                   "deadline": deadline},
                          "tool_call": {"tool_id": "crm.task.create", "args": {
                              "title": render_template(action.get("title") or "", ctx),
                              "deadline": deadline}},
                          "title": render_template(action.get("title") or "", ctx),
                          "deadline": deadline, "workflow_id": str(wf.id),
                          "source": "workflow"},
                    reason=f"工作流：{wf.name}", proposed_by=uid, proposed_name=uname,
                    current_values=None, skill_version="workflow@v1", model=None)
                # plan.expires_at 是 datetime；run.output 落 jsonb 前必须转字符串（JSON 不可序列化 datetime）
                results.append({"type": t, "ok": True,
                                **{k: (v.isoformat() if isinstance(v, datetime) else v)
                                   for k, v in plan.items()}})
            elif t == "suggestion":
                did = new_id()
                await session.execute(sql_text(
                    "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, "
                    "confidence, skill_id, skill_version, agent_id, model, actor_type, creator_id, creator_name) "
                    "VALUES (:id, :t, 'ai_workflow', :oid, 'workflow.suggestion', CAST(:v AS jsonb), "
                    "CAST(:e AS jsonb), 0.7, 'workflow.suggestion', 'workflow@v1', 'a9_ops', NULL, 4, :c, :cn)"),
                    {"id": did, "t": principal.tenant_id, "oid": wf.id,
                     "v": json.dumps({
                         "conclusion": render_template(action.get("conclusion") or "", ctx),
                         "next_step": render_template(action.get("next_step") or "", ctx)},
                         ensure_ascii=False),
                     "e": json.dumps({"workflow_id": str(wf.id), "payload": body.payload},
                                     ensure_ascii=False, default=str),
                     "c": uid, "cn": uname})
                results.append({"type": t, "ok": True, "derived_id": str(did)})
        except Exception as exc:  # 单条动作失败：记录并继续（运行整体 failed）
            results.append({"type": t, "ok": False, "error": str(exc)[:200]})

    ok = all(r.get("ok") for r in results)
    run.status = "done" if ok else "failed"
    run.output = {"matched": True, "conditions": cond_details, "actions": results}
    run.error = None if ok else "部分动作失败"
    run.finished_at = datetime.now(UTC)
    # 轨迹记账：无 LLM 调用，cost=0；步骤 = 动作列表（失败样本可在 AI 质量页回查）
    run_agent = AgentRun(
        id=new_id(), tenant_id=principal.tenant_id, agent_id="a9_ops",
        skill=f"workflow.{wf.name}"[:128], skill_version="v1", trigger="event",
        queue_class="batch", status=1 if ok else 2, turns=len(results),
        tool_calls=[{"tool": f"workflow.{r['type']}", "ok": bool(r.get("ok")),
                     "n": 1, "error": r.get("error")} for r in results],
        trace_id=new_trace_id(), tokens_in=0, tokens_out=0, cost=0.0,
        model=None, latency_ms=0, degraded=not ok,
        error=None if ok else "部分动作失败", creator_id=uid, creator_name=uname)
    session.add(run_agent)
    run.run_id = run_agent.id
    session.add(run)
    await audit_write(session, principal.tenant_id, category="ai_workflow", action="workflow.run",
                      actor_type=1, actor_id=uid, actor_name=uname, target_type="ai_workflow",
                      target_id=str(wf.id), after={"run_id": str(run.id), "status": run.status})
    await session.commit()
    return {"code": "OK", "data": {"run_id": str(run.id), "status": run.status,
                                   "conditions": cond_details, "actions": results}}


@router.get("/{workflow_id}/runs")
async def workflow_runs(workflow_id: int, limit: int = 20,
                        session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    await _require_admin(session, principal)
    rows = (await session.execute(select(AiWorkflowRun).where(
        AiWorkflowRun.tenant_id == principal.tenant_id, AiWorkflowRun.workflow_id == workflow_id,
        AiWorkflowRun.deleted_at.is_(None)).order_by(AiWorkflowRun.id.desc()).limit(max(1, min(limit, 100)))
    )).scalars().all()
    return {"code": "OK", "data": {"items": [
        {"id": str(r.id), "status": r.status, "input": r.input, "output": r.output,
         "error": r.error, "run_id": str(r.run_id) if r.run_id else None,
         "time": r.gmt_create_time} for r in rows]}}
