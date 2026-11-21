"""审计与回收站路由（P54 日志与回收站）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from infra.snowflake import new_id
from modules.identity.models import SysAuditLog
from ..deps import actor_of, require_principal
from modules.identity.service import PrincipalContext

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("/logs")
async def list_logs(
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
    category: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
):
    conds = [SysAuditLog.tenant_id == principal.tenant_id]
    if category:
        conds.append(SysAuditLog.category == category)
    total = (await session.execute(select(func.count()).select_from(SysAuditLog).where(*conds))).scalar_one()
    rows = (await session.execute(select(SysAuditLog).where(*conds).order_by(SysAuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return {
        "code": "OK", "total": total,
        "data": [{"id": r.id, "category": r.category, "actor_type": r.actor_type, "actor_name": r.actor_name,
                  "action": r.action, "target_type": r.target_type, "target_id": r.target_id,
                  "before": r.before, "after": r.after, "trace_id": r.trace_id, "time": r.gmt_create_time} for r in rows],
    }


@router.post("/logs", status_code=201)
async def write_log(body: dict, principal: PrincipalContext = Depends(require_principal), session: AsyncSession = Depends(provide_session)):
    """业务模块写审计（append-only；I8 加哈希链与 GRANT 禁 UPDATE/DELETE）。"""
    uid, uname = actor_of(principal)
    row = SysAuditLog(
        id=new_id(), tenant_id=principal.tenant_id,
        category=body.get("category", "BIZ"), actor_type=body.get("actor_type", 1),
        actor_id=uid, actor_name=uname, action=body.get("action", ""),
        target_type=body.get("target_type"), target_id=body.get("target_id"),
        before=body.get("before"), after=body.get("after"), detail=body.get("detail"),
        trace_id=body.get("trace_id"),
    )
    session.add(row)
    await session.commit()
    return {"code": "OK", "data": {"id": row.id}}
