"""HM12 PTC/workflow 路由（draft → approve → run 三段；ff_workflow_ptc 默认 off）。

执行面：run 的每个 call 子调用经 ToolRegistry.call（四源交集 + 幂等 + 哈希链审计）——
脚本本身不是执行通道，只是编排建议；审批与运行全程审计留痕。
"""
from __future__ import annotations

import json
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ai.tools.registry import ToolCallContext, get_registry
from ai.workflow.dsl import validate_script
from ai.workflow.executor import run_workflow
from infra.cache import get_valkey
from infra.db import provide_session
from infra.log import get_logger
from infra.snowflake import new_id
from modules.identity.service import PrincipalContext, is_flag_on

from ..deps import actor_of, require_principal

router = APIRouter(prefix="/ai/workflow", tags=["workflow-ptc"])
log = get_logger("workflow-ptc")

DRAFT_TTL_S = 24 * 3600


class WorkflowDraftBody(BaseModel):
    script: dict = Field(description="JSON 步骤 DSL（白名单 op：set/call/foreach/if/return）")
    title: str | None = Field(default=None, max_length=128)


def _draft_key(tenant_id: int, draft_id: str) -> str:
    return f"wf:draft:{int(tenant_id)}:{draft_id}"


def _approved_key(tenant_id: int, draft_id: str) -> str:
    return f"wf:approved:{int(tenant_id)}:{draft_id}"


@router.post("/drafts", status_code=201)
async def create_draft(body: WorkflowDraftBody,
                       principal: PrincipalContext = Depends(require_principal)):
    """提交编排脚本草稿：静态校验（fail-closed）→ 存 Valkey 待人工审核。"""
    problems = validate_script(body.script)
    if problems:
        raise HTTPException(status_code=422, detail={"code": "WORKFLOW.SCRIPT_INVALID",
                                                     "errors": problems[:10]})
    draft_id = uuid4().hex[:24]
    try:
        await get_valkey().set(_draft_key(principal.tenant_id, draft_id),
                               json.dumps({"script": body.script, "title": body.title,
                                           "creator": str(principal.user_id)},
                                          ensure_ascii=False), ex=DRAFT_TTL_S)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail={"code": "WORKFLOW.STORE_DOWN",
                                                     "message": str(exc)[:120]}) from exc
    return {"code": "OK", "data": {"draft_id": draft_id,
                                   "note": "待人工审核 approve 后方可运行"}}


@router.post("/{draft_id}/approve", status_code=200)
async def approve_draft(draft_id: str,
                        session=Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """人工审核通过（租户管理员——与 flags 设置页同款权限口径；maker = 管理员，非模型）。"""
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "reason": "仅租户管理员可审核编排脚本"})
    try:
        raw = await get_valkey().get(_draft_key(principal.tenant_id, draft_id))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail={"code": "WORKFLOW.STORE_DOWN",
                                                     "message": str(exc)[:120]}) from exc
    if not raw:
        raise HTTPException(status_code=404, detail={"code": "WORKFLOW.DRAFT_NOT_FOUND"})
    uid, uname = actor_of(principal)
    from modules.identity.models import SysAuditLog

    session.add(SysAuditLog(id=new_id(), tenant_id=principal.tenant_id, category="AI",
                            actor_type=1, actor_id=uid, actor_name=uname,
                            action="workflow.approve", target_type="ai_workflow_draft",
                            target_id=draft_id, before={}, after={"approved": True}))
    await session.commit()
    await get_valkey().set(_approved_key(principal.tenant_id, draft_id), "1", ex=DRAFT_TTL_S)
    return {"code": "OK", "data": {"draft_id": draft_id, "approved": True}}


@router.post("/{draft_id}/run", status_code=200)
async def run_draft(draft_id: str, session=Depends(provide_session),
                    principal: PrincipalContext = Depends(require_principal)):
    """运行已审核脚本：ff_workflow_ptc（默认 off）门控；子调用全走 ToolRegistry 治理链。"""
    if not await is_flag_on(principal.tenant_id, "ff_workflow_ptc"):
        raise HTTPException(status_code=403, detail={
            "code": "WORKFLOW.DISABLED",
            "message": "PTC 编排未开启（ff_workflow_ptc 默认关；请管理员评估后开启）"})
    try:
        raw = await get_valkey().get(_draft_key(principal.tenant_id, draft_id))
        approved = await get_valkey().get(_approved_key(principal.tenant_id, draft_id))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail={"code": "WORKFLOW.STORE_DOWN",
                                                     "message": str(exc)[:120]}) from exc
    if not raw:
        raise HTTPException(status_code=404, detail={"code": "WORKFLOW.DRAFT_NOT_FOUND"})
    if not approved:
        raise HTTPException(status_code=422, detail={"code": "WORKFLOW.NOT_APPROVED",
                                                     "message": "草稿未经人工审核（approve）——fail-closed"})
    script = json.loads(raw).get("script") or {}
    uid, uname = actor_of(principal)
    ctx = ToolCallContext(run_id=new_id(), tenant_id=principal.tenant_id,
                          user_id=principal.user_id, permissions=principal.permissions,
                          caller_tokens=list(principal.caller_tokens),
                          data_scope=principal.data_scope, realname=uname)

    async def _exec(tool_id: str, args: dict) -> dict:
        out = await get_registry().call(ctx, tool_id, args)
        return {"ok": True, "result": out}

    try:
        result = await run_workflow(script, execute_tool=_exec, wall_s=120.0)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail={"code": "WORKFLOW.RUN_FAILED",
                                                     "message": str(exc)[:200]}) from exc
    uid, uname = actor_of(principal)
    from modules.identity.models import SysAuditLog

    session.add(SysAuditLog(id=new_id(), tenant_id=principal.tenant_id, category="AI",
                            actor_type=2, actor_id=uid, actor_name=uname,
                            action="workflow.run", target_type="ai_workflow_draft",
                            target_id=draft_id,
                            before={}, after={"ok": result.get("ok"),
                                              "steps": result.get("steps_executed")}))
    await session.commit()
    return {"code": "OK", "data": result}
