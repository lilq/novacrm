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
    """业务模块写审计（append-only；I8 加哈希链与 GRANT 禁 UPDATE/DELETE）。

    2026-11-28 核查收口：改走 audit_chain.audit_write 统一入链——此前业务散点 add 不带
    prev_hash/row_hash/seq，链覆盖面只有 ai_plan 一个类目（B-G02「篡改可检测」的 DoD
    在业务侧不成立）。audit INSERT 失败 = 整体 500 回滚（审计是写路径的一部分，不静默降级）。"""
    from infra.audit_chain import audit_write

    uid, uname = actor_of(principal)
    await audit_write(session, principal.tenant_id, category=body.get("category", "BIZ"),
                      actor_type=int(body.get("actor_type", 1)), actor_id=uid, actor_name=uname,
                      target_type=body.get("target_type"), target_id=body.get("target_id"),
                      before=body.get("before"), after=body.get("after"))
    await session.commit()
    return {"code": "OK", "data": {"chained": True}}


@router.get("/evidence")
async def evidence_bundle(day: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
                          principal: PrincipalContext = Depends(require_principal),
                          session: AsyncSession = Depends(provide_session)):
    """一键举证包（B-G02 收口，2026-11-28 核查补缺口）：某租户某日链行 + 逐行验证 + 日锚点。

    此前 verify_day/load_anchor 只有函数与单测，无导出端点——篡改检测不可运维化。包内容
    即报文本身（JSON 自包含，可直接归档/外送复核）；行哈希链逐行重算，断链位置如实返回。"""
    from infra.audit_chain import load_anchor, verify_day
    from sqlalchemy import text as _t

    verify = await verify_day(session, principal.tenant_id, day)
    rows = (await session.execute(_t(
        "SELECT id, seq, prev_hash, row_hash, category, action, actor_name, target_type, "
        "target_id, gmt_create_time FROM sys_audit_log "
        "WHERE tenant_id = :t AND row_hash IS NOT NULL "
        "AND to_char(gmt_create_time, 'YYYY-MM-DD') = :d ORDER BY seq"),
        {"t": principal.tenant_id, "d": day})).mappings().all()
    return {"code": "OK", "data": {
        "day": day, "tenant_id": principal.tenant_id,
        "verify": verify,
        "chain_rows": [{"id": str(r["id"]), "seq": r["seq"], "prev_hash": r["prev_hash"],
                        "row_hash": r["row_hash"], "category": r["category"], "action": r["action"],
                        "actor_name": r["actor_name"], "target": f"{r['target_type']}:{r['target_id']}"
                        if r["target_type"] else None, "time": str(r["gmt_create_time"])} for r in rows],
        "anchor": load_anchor(day),
    }}
