"""审计与回收站路由（P54 日志与回收站）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from infra.snowflake import new_id
from modules.identity.models import SysAuditLog
from modules.security import service as sec
from ..deps import actor_of, require_export_slot, require_principal, require_step_up
from modules.identity.service import PrincipalContext

router = APIRouter(prefix="/audit", tags=["audit"])


def _require_audit_reader(principal: PrincipalContext) -> None:
    """审计日志/举证包仅租户管理员可读（AI_SECURITY §8.1 举证包属管理台敏感动作）。

    此前任何登录成员都能拉全租户审计（含 before/after 业务字段），属过度暴露；
    §3.2 将「导出审计」列为需 step-up 的敏感动作，读路径同样按最小权限收敛。
    """
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "message": "审计日志仅租户管理员可查看"})


@router.get("/logs")
async def list_logs(
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
    category: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
):
    _require_audit_reader(principal)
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
    在业务侧不成立）。audit INSERT 失败 = 整体 500 回滚（审计是写路径的一部分，不静默降级）。

    防伪造：actor 一律取当前主体（忽略 body 的 actor_type/actor_id）——此前任意成员可写
    `actor_type=3`（规则引擎）并把行为栽赃给系统，审计归因失去可信度（§8.1）。"""
    from infra.audit_chain import audit_write

    _require_audit_reader(principal)
    uid, uname = actor_of(principal)
    await audit_write(session, principal.tenant_id, category=body.get("category", "BIZ"),
                      action=str(body.get("action") or "audit.write")[:128],
                      actor_type=1, actor_id=uid, actor_name=uname,
                      target_type=body.get("target_type"), target_id=body.get("target_id"),
                      before=body.get("before"), after=body.get("after"))
    await session.commit()
    return {"code": "OK", "data": {"chained": True}}


@router.post("/evidence/{day}/confirm", status_code=201)
async def confirm_evidence_export(day: str,
                                  principal: PrincipalContext = Depends(require_principal)):
    """批量出域第二人确认：另一位租户管理员领取一次性令牌（10 分钟）。

    设计 §5.3 的「第二人确认」必须是可归因的真实第二人动作；直接用请求头传 user_id 可被
    导出人伪造，因此改为「第二人本人调用 + 服务端签发一次性 token」。
    """
    import re
    import secrets

    from infra.cache import get_valkey

    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID"})
    _require_audit_reader(principal)
    token = secrets.token_urlsafe(24)
    await get_valkey().set(f"egress_confirm:{principal.tenant_id}:{day}:{token}",
                           str(principal.user_id), ex=600)
    return {"code": "OK", "data": {"confirm_token": token, "expires_in": 600}}


@router.get("/evidence")
async def evidence_bundle(day: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
                          x_confirm_token: str | None = Header(default=None, alias="X-Confirm-Token"),
                          principal: PrincipalContext = Depends(require_principal),
                          _step_up: None = Depends(require_step_up),
                          _slot: None = Depends(require_export_slot),
                          session: AsyncSession = Depends(provide_session)):
    """一键举证包（B-G02 收口，2026-11-28 核查补缺口）：某租户某日链行 + 逐行验证 + 日锚点。

    此前 verify_day/load_anchor 只有函数与单测，无导出端点——篡改检测不可运维化。包内容
    即报文本身（JSON 自包含，可直接归档/外送复核）；行哈希链逐行重算，断链位置如实返回。"""
    from infra.audit_chain import load_anchor, verify_day
    from sqlalchemy import text as _t

    _require_audit_reader(principal)
    verify = await verify_day(session, principal.tenant_id, day)
    rows = (await session.execute(_t(
        "SELECT id, seq, prev_hash, row_hash, category, action, actor_name, target_type, "
        "target_id, gmt_create_time FROM sys_audit_log "
        "WHERE tenant_id = :t AND row_hash IS NOT NULL "
        "AND to_char(gmt_create_time, 'YYYY-MM-DD') = :d ORDER BY seq"),
        {"t": principal.tenant_id, "d": day})).mappings().all()
    uid, uname = actor_of(principal)
    egress = await sec.record_egress(
        session, principal.tenant_id, actor_id=uid, actor_name=uname,
        action="audit.evidence_export", object_type="audit_day", object_id=day,
        row_count=len(rows), data_class=2, destination="download",
        detail={"verify_ok": verify.get("ok")})
    # 批量出域第二人确认（§5.3）：超阈值时需要另一位租户管理员先调用 confirm 端点领取一次性令牌，
    # 直接传 user_id 头可被伪造，不能作为「第二人确认」的证据。
    if egress["requires_second_confirm"]:
        from infra.cache import get_valkey

        v = get_valkey()
        key = f"egress_confirm:{principal.tenant_id}:{day}:{x_confirm_token or ''}"
        confirmer = await v.get(key) if x_confirm_token else None
        if confirmer is None or str(confirmer) == str(uid):
            await session.rollback()
            raise HTTPException(status_code=409, detail={
                "code": "EGRESS.SECOND_CONFIRM_REQUIRED",
                "message": "导出量超过阈值，需另一位租户管理员先调用 POST /audit/evidence/{day}/confirm",
                "stats": egress})
        await v.delete(key)  # 一次性
    await session.commit()
    return {"code": "OK", "data": {
        "egress": egress,
        "day": day, "tenant_id": principal.tenant_id,
        "verify": verify,
        "chain_rows": [{"id": str(r["id"]), "seq": r["seq"], "prev_hash": r["prev_hash"],
                        "row_hash": r["row_hash"], "category": r["category"], "action": r["action"],
                        "actor_name": r["actor_name"], "target": f"{r['target_type']}:{r['target_id']}"
                        if r["target_type"] else None, "time": str(r["gmt_create_time"])} for r in rows],
        "anchor": load_anchor(day),
    }}
