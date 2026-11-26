"""任务路由（P19 任务列表）。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.crm import service as crm
from modules.crm.models import CrmTask
from ..deps import actor_of, require_principal
from modules.identity.service import PrincipalContext

router = APIRouter(prefix="/tasks", tags=["tasks"])


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None
    owner_user_id: int | None = None
    deadline: datetime | None = None
    related: dict | None = None


def _dto(t: CrmTask) -> dict:
    return {
        "id": t.id, "title": t.title, "description": t.description, "owner_user_id": t.owner_user_id,
        "deadline": t.deadline, "status": t.status, "complete_note": t.complete_note,
        "related": t.related, "gmt_create_time": t.gmt_create_time,
    }


@router.get("")
async def list_tasks(
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
    status: str | None = None,  # 空串=全部（前端「全部」页签传 status=）
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
):
    status_int: int | None = None
    if status not in (None, ""):
        try:
            status_int = int(status)
        except ValueError:
            raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["status 非法"]})
    conds = [CrmTask.tenant_id == principal.tenant_id, CrmTask.deleted_at.is_(None)]
    if principal.data_scope == 1:
        conds.append(CrmTask.owner_user_id == principal.user_id)
    if status_int is not None:
        conds.append(CrmTask.status == status_int)
    total = (await session.execute(select(func.count()).select_from(CrmTask).where(*conds))).scalar_one()
    rows = (await session.execute(select(CrmTask).where(*conds).order_by(CrmTask.id.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return {"code": "OK", "data": [_dto(t) for t in rows], "total": total}


@router.post("", status_code=201)
async def create_task(body: TaskCreate, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    task = await crm.create_task(session, principal.tenant_id, actor_of(principal), body.model_dump())
    await session.commit()
    return {"code": "OK", "data": _dto(task)}


@router.post("/{task_id}/complete")
async def complete_task(task_id: int, body: dict | None = None, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    task = await crm.complete_task(session, principal.tenant_id, task_id, actor_of(principal), (body or {}).get("note", ""),
                                   restrict_owner_user_id=principal.user_id if principal.data_scope == 1 else None)
    # 触发 #6 任务完成（C-R09 接线）：复盘卡片（a3_project / insight.interpret）
    from ..trigger_bridge import dispatch_event

    await dispatch_event("crm.task.completed", principal.tenant_id,
                         {"task_id": str(task_id), "title": getattr(task, "title", None)})
    await session.commit()
    return {"code": "OK", "data": _dto(task)}
