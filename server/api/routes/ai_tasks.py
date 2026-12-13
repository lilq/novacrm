"""CC16 Agent 任务板 API：入队/认领/续期/结算/回收（管理员与内部编排使用）。

任务板不写业务数据；认领后的执行仍由 Agent runner 走工具治理链，写操作仍生成 Plan。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai.team.board import (claim, complete, enqueue, fail, fold_task_events, list_events,
                           list_tasks, reap_expired, renew, retry)
from infra.db import provide_session
from modules.identity.service import PrincipalContext

from ..deps import require_principal

router = APIRouter(prefix="/ai/tasks", tags=["ai-task-board"])


class EnqueueBody(BaseModel):
    task_key: str = Field(min_length=3, max_length=128)
    role: str = Field(min_length=1, max_length=64)
    skill_id: str = Field(min_length=1, max_length=128)
    priority: int = Field(default=5, ge=1, le=9)
    deps: list[str] = Field(default_factory=list, max_length=20)
    payload: dict = Field(default_factory=dict)


class ClaimBody(BaseModel):
    agent_id: str = Field(min_length=1, max_length=64)
    role: str | None = Field(default=None, max_length=64)
    lease_s: int = Field(default=120, ge=10, le=3600)


class SettleBody(BaseModel):
    agent_id: str = Field(min_length=1, max_length=64)


class FailBody(SettleBody):
    error: str = Field(default="", max_length=500)


def _require_admin(principal: PrincipalContext) -> None:
    if principal.data_scope < 3 and "tenant_admin" not in (principal.roles or []):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "message": "仅租户管理员可操作 Agent 任务板"})


async def _enabled(tenant_id: int) -> bool:
    from modules.identity.service import is_flag_on

    return await is_flag_on(tenant_id, "ff_agent_task_board")


@router.get("")
async def tasks(status: str | None = Query(default=None, max_length=32),
                role: str | None = Query(default=None, max_length=64),
                limit: int = Query(default=50, ge=1, le=200),
                session: AsyncSession = Depends(provide_session),
                principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    if not await _enabled(principal.tenant_id):
        return {"code": "OK", "data": {"enabled": False, "tasks": []}}
    return {"code": "OK", "data": {"enabled": True, "tasks": await list_tasks(
        session, tenant_id=principal.tenant_id, status=status, role=role, limit=limit)}}


@router.post("", status_code=201)
async def create_task(body: EnqueueBody, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    if not await _enabled(principal.tenant_id):
        raise HTTPException(status_code=403, detail={"code": "TASKBOARD.DISABLED"})
    out = await enqueue(session, tenant_id=principal.tenant_id, task_key=body.task_key,
                        role=body.role, skill_id=body.skill_id, priority=body.priority,
                        deps=body.deps, payload=body.payload,
                        actor=principal.realname or str(principal.user_id))
    await session.commit()
    return {"code": "OK", "data": out}


@router.post("/claim")
async def claim_task(body: ClaimBody, session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    if not await _enabled(principal.tenant_id):
        raise HTTPException(status_code=403, detail={"code": "TASKBOARD.DISABLED"})
    out = await claim(session, tenant_id=principal.tenant_id, agent_id=body.agent_id,
                      role=body.role, lease_s=body.lease_s)
    await session.commit()
    return {"code": "OK", "data": {"task": out}}


@router.post("/{task_id}/renew")
async def renew_task(task_id: int, body: SettleBody,
                     session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    ok = await renew(session, tenant_id=principal.tenant_id, task_id=task_id,
                     agent_id=body.agent_id)
    await session.commit()
    return {"code": "OK", "data": {"renewed": ok}}


@router.post("/{task_id}/complete")
async def complete_task(task_id: int, body: SettleBody,
                        session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    ok = await complete(session, tenant_id=principal.tenant_id, task_id=task_id,
                        agent_id=body.agent_id)
    await session.commit()
    return {"code": "OK", "data": {"completed": ok}}


@router.post("/{task_id}/fail")
async def fail_task(task_id: int, body: FailBody,
                    session: AsyncSession = Depends(provide_session),
                    principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    out = await fail(session, tenant_id=principal.tenant_id, task_id=task_id,
                     agent_id=body.agent_id, error=body.error)
    await session.commit()
    return {"code": "OK", "data": out}


@router.post("/{task_id}/retry")
async def retry_task(task_id: int, session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """人工重试失败任务（清零尝试次数回 queued；租约/幂等不被绕过）。"""
    _require_admin(principal)
    if not await _enabled(principal.tenant_id):
        raise HTTPException(status_code=403, detail={"code": "TASKBOARD.DISABLED"})
    out = await retry(session, tenant_id=principal.tenant_id, task_id=task_id,
                      actor=principal.realname or str(principal.user_id))
    if not out["ok"]:
        raise HTTPException(status_code=409, detail={"code": "TASK.NOT_RETRYABLE",
                                                     "message": out.get("reason", "")})
    await session.commit()
    return {"code": "OK", "data": out}


@router.get("/{task_id}/events")
async def task_events(task_id: int, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """任务板事件流与折叠视图（对账：摘要行 vs 事件折叠）。"""
    _require_admin(principal)
    events = await list_events(session, tenant_id=principal.tenant_id, task_id=task_id)
    return {"code": "OK", "data": {"events": events, "view": fold_task_events(events)}}


@router.post("/reap")
async def reap(session: AsyncSession = Depends(provide_session),
               principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    count = await reap_expired(session, principal.tenant_id)
    await session.commit()
    return {"code": "OK", "data": {"reaped": count}}
