"""Inbox（P66：待办/消息两 Tab）。

待办 = 未完成任务 + 逾期任务（I0）；消息 = notification 表（I2 通知中心基础版，
PRD §5.0.5 P0 站内信；WS 实时推送经 infra.events，断线由 Stream 24h 补发兜底）。
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.crm.models import CrmTask
from modules.notification.models import Notification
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
async def messages(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """站内信列表（最近 50 条）+ 未读数（Tab 徽标）。"""
    conds = [Notification.tenant_id == principal.tenant_id, Notification.user_id == principal.user_id, Notification.deleted_at.is_(None)]
    rows = (
        await session.execute(select(Notification).where(*conds).order_by(Notification.id.desc()).limit(50))
    ).scalars().all()
    unread = (
        await session.execute(select(func.count()).select_from(Notification).where(*conds, Notification.read_at.is_(None)))
    ).scalar_one()
    return {
        "code": "OK",
        "data": [
            {"id": n.id, "category": n.category, "title": n.title, "content": n.content,
             "ref": n.ref, "read": n.read_at is not None, "time": n.gmt_create_time}
            for n in rows
        ],
        "unread": unread,
    }


@router.post("/messages/{notification_id}/read")
async def mark_read(notification_id: int, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """标记已读（收件人本人；越权与不存在不可区分 404）。"""
    n = (
        await session.execute(
            select(Notification).where(
                Notification.id == notification_id, Notification.tenant_id == principal.tenant_id,
                Notification.user_id == principal.user_id, Notification.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if n is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    if n.read_at is None:
        n.read_at = datetime.now(UTC)
        n.modifier_id, n.modifier_name = principal.user_id, principal.realname or f"成员{principal.user_id}"
        await session.commit()
    return {"code": "OK", "data": {"id": n.id, "read": True}}


@router.post("/messages/read-all")
async def mark_all_read(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    from sqlalchemy import update

    await session.execute(
        update(Notification)
        .where(
            Notification.tenant_id == principal.tenant_id, Notification.user_id == principal.user_id,
            Notification.read_at.is_(None), Notification.deleted_at.is_(None),
        )
        .values(read_at=datetime.now(UTC), modifier_id=principal.user_id, modifier_name=principal.realname or f"成员{principal.user_id}")
    )
    await session.commit()
    return {"code": "OK", "data": {"read_all": True}}
