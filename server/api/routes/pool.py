"""公海路由（P05 线索公海 / P09 客户公海；I2 基础版）。

规则口径（PRD §5.1；TECH §4.2）：
- 〔R3〕自动回收由 rules/ 确定性执行（rules_builtin.pool_recall），不经 LLM、不耗配额
- 冷却期：退池后原负责人 N 天内不可再领取（默认 7 天）
- 在手上限：单人在手 50 条（默认模板；I2 完整版接 crm_pool_setting 租户配置）
- 〔R13〕客户名下有进行中商机不回收（规则侧豁免）
- 功能开关 ff_pool_rules（附录 D）：默认关闭，未开启时接口返回 403 POOL.DISABLED
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.crm import service as crm
from ..deps import actor_of, require_principal
from .flags import is_flag_on
from modules.identity.service import PrincipalContext

router = APIRouter(prefix="/pool", tags=["pool"])


async def _pool_enabled(principal: PrincipalContext) -> None:
    if not await is_flag_on(principal.tenant_id, "ff_pool_rules"):
        raise HTTPException(status_code=403, detail={"code": "POOL.DISABLED",
                                                     "message": "公海功能未开启（ff_pool_rules），请管理员在开关页开启"})


def _obj_dto(obj, obj_type: int, rel, viewer_id: int) -> dict:
    """公海列表行：对象摘要 + 冷却状态（针对当前查看者）。"""
    base = {
        "id": obj.id,
        "pool_time": obj.pool_time,
        "claimed": False,  # 列表行恒为在池
        "can_claim": True,
        "cooldown_reason": None,
        # 客户模型无 pre_owner_user_id 列（TECH §4.2），getattr 兜底（2026-11-22 修复 500）
        "pre_owner_user_id": getattr(obj, "pre_owner_user_id", None),
    }
    if obj_type == 1:
        base.update({
            "project_name": obj.project_name,
            "contact_name": obj.contact_name,
            "contact_mobile_mask": obj.contact_mobile_mask,
            "intent_amount": obj.intent_amount,
            "source_type": obj.source_type,
            "status": obj.status,
        })
    else:
        base.update({
            "customer_name": obj.customer_name,
            "customer_code": obj.customer_code,
        })
    if rel is not None and rel.last_owner_user_id == viewer_id and rel.cooldown_until:
        from datetime import UTC, datetime

        if rel.cooldown_until > datetime.now(UTC):
            base["can_claim"] = False
            base["cooldown_reason"] = f"冷却期至 {rel.cooldown_until:%Y-%m-%d %H:%M}（原负责人不可领取）"
    return base


@router.get("")
async def pool_config(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """公海配置（含默认模板参数；I2 完整版接租户配置编辑）。"""
    await _pool_enabled(principal)
    out = []
    for obj_type in (1, 2):
        pool = await crm.ensure_default_pool(session, principal.tenant_id, obj_type)
        out.append({"id": pool.id, "name": pool.name, "obj_type": obj_type,
                    "rule": pool.rule or crm.POOL_RULE_DEFAULTS[obj_type]})
    await session.commit()
    return {"code": "OK", "data": out}


@router.get("/leads")
async def pool_leads(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal),
                     page: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=500)):
    """线索公海列表（P05）：在池线索 + 当前用户领取资格。"""
    await _pool_enabled(principal)
    rows, total, rel_map = await crm.list_pool(session, principal.tenant_id, 1, principal.user_id, page, page_size)
    return {"code": "OK", "total": total,
            "data": [_obj_dto(r, 1, rel_map.get(r.id), principal.user_id) for r in rows]}


@router.post("/leads/{lead_id}/claim")
async def claim_lead(lead_id: int, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """领取线索：冷却期/在手上限校验；领取后进入「我的线索」（待处理）。"""
    await _pool_enabled(principal)
    try:
        await crm.claim_from_pool(session, principal.tenant_id, 1, lead_id, actor_of(principal))
    except crm.NotFound as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    except crm.PoolError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    await session.commit()
    return {"code": "OK", "data": {"claimed": True, "lead_id": lead_id}}


@router.post("/leads/{lead_id}/return")
async def return_lead(lead_id: int, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """退回公海（负责人本人）：写冷却记录，原负责人 N 天内不可再领。"""
    await _pool_enabled(principal)
    try:
        await crm.return_to_pool(session, principal.tenant_id, 1, lead_id, actor_of(principal))
    except crm.NotFound as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    await session.commit()
    return {"code": "OK", "data": {"returned": True, "lead_id": lead_id}}


@router.get("/customers")
async def pool_customers(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal),
                         page: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=500)):
    """客户公海列表（P09）：〔R13〕进行中商机客户不会进入本列表（规则侧豁免）。"""
    await _pool_enabled(principal)
    rows, total, rel_map = await crm.list_pool(session, principal.tenant_id, 2, principal.user_id, page, page_size)
    return {"code": "OK", "total": total,
            "data": [_obj_dto(r, 2, rel_map.get(r.id), principal.user_id) for r in rows]}


@router.post("/customers/{customer_id}/claim")
async def claim_customer(customer_id: int, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """领取客户：成功后进入保护期（默认 30 天内不回收）。"""
    await _pool_enabled(principal)
    try:
        await crm.claim_from_pool(session, principal.tenant_id, 2, customer_id, actor_of(principal))
    except crm.NotFound as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    except crm.PoolError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    await session.commit()
    return {"code": "OK", "data": {"claimed": True, "customer_id": customer_id}}


@router.post("/customers/{customer_id}/return")
async def return_customer(customer_id: int, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    await _pool_enabled(principal)
    try:
        await crm.return_to_pool(session, principal.tenant_id, 2, customer_id, actor_of(principal))
    except crm.NotFound as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    await session.commit()
    return {"code": "OK", "data": {"returned": True, "customer_id": customer_id}}
