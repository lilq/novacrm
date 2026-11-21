"""Inbox（P66 骨架：待办/消息两 Tab，BUILD_ITERATIONS I0 页面清单）。

I0 待办 = 未完成任务 + 逾期任务；消息 Tab I2 接 notification 表（PRD §5.0.5 P0）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.crm.models import CrmTask
from ..deps import require_principal
from modules.identity.service import PrincipalContext

router = APIRouter(prefix="/inbox", tags=["inbox"])


@router.get("/todos")
async def todos(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    rows = (
        await session.execute(
            select(CrmTask).where(
                CrmTask.tenant_id == principal.tenant_id,
                CrmTask.owner_user_id == principal.user_id,
                CrmTask.status.in_([0, 2]),
                CrmTask.deleted_at.is_(None),
            ).order_by(CrmTask.deadline.is_(None), CrmTask.deadline).limit(50)
        )
    ).scalars().all()
    return {
        "code": "OK",
        "data": [{"id": t.id, "title": t.title, "deadline": t.deadline, "status": t.status, "overdue": t.status == 2} for t in rows],
    }


@router.get("/messages")
async def messages(principal: PrincipalContext = Depends(require_principal)):
    """I2 落 notification 表（站内信 + WS）；I0 骨架返回空集不报错。"""
    return {"code": "OK", "data": []}
