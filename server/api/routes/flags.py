"""Feature flag 路由：全局止血开关（G0-4）+ 开关查询。

G0-4 机检口径：全局键 `ff_kill_switch` 开启后，所有 AI 入口返回 KILL.RUNNING；
业务读写不受影响（rules/ 照常运行——PRD 原则 12 出口判据）。
I0 还没有 AI 入口，本路由提供开关读写与状态查询（I1 起 ai gateway 消费）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.cache import get_valkey
from infra.db import provide_session
from infra.snowflake import new_id
from modules.identity.models import SysFeatureFlag
from ..deps import require_principal
from modules.identity.service import PrincipalContext

router = APIRouter(prefix="/flags", tags=["flags"])

# 附录 D：I0 需要的 flag（ff_* 清单的 I0 子集；其余随迭代登记）
I0_FLAG_KEYS = [
    "ff_egress_deny",
    "ff_contract_ci",
    "ff_global_forbidden",
    "ff_kill_switch",
    "ff_org_roles",
    "ff_mobile_app",
    "ff_migration",
]


async def is_flag_on(tenant_id: int | None, flag_key: str) -> bool:
    """开关查询（Valkey 缓存 5s；平台级租户级两层，任一开启即 on）。"""
    v = get_valkey()
    cache_key = f"flag:{tenant_id}:{flag_key}"
    cached = await v.get(cache_key)
    if cached is not None:
        return cached == "1"
    from modules.identity.models import SysFeatureFlag as FF

    rows = await _query_flags(flag_key)
    on = any(bool(r.enabled) for r in rows)  # 平台级(NULL) + 租户级任一开启
    await v.set(cache_key, "1" if on else "0", ex=5)
    return on


async def _query_flags(flag_key: str):
    from sqlalchemy import or_

    session_gen = provide_session()
    session = await session_gen.__anext__()
    try:
        rows = (await session.execute(select(SysFeatureFlag).where(SysFeatureFlag.flag_key == flag_key))).scalars().all()
        return list(rows)
    finally:
        await session_gen.aclose()


@router.get("")
async def list_flags(principal: PrincipalContext = Depends(require_principal), session: AsyncSession = Depends(provide_session)):
    rows = (await session.execute(select(SysFeatureFlag).where(SysFeatureFlag.flag_key.in_(I0_FLAG_KEYS)))).scalars().all()
    by_key = {}
    for r in rows:
        if r.tenant_id is None or r.tenant_id == principal.tenant_id:
            by_key.setdefault(r.flag_key, []).append({"tenant_id": r.tenant_id, "enabled": r.enabled})
    return {"code": "OK", "data": {k: by_key.get(k, []) for k in I0_FLAG_KEYS}}


class FlagUpdate(BaseModel):
    flag_key: str
    enabled: bool


@router.post("/set")
async def set_flag(body: FlagUpdate, principal: PrincipalContext = Depends(require_principal), session: AsyncSession = Depends(provide_session)):
    """设置平台级开关（止血：秒级生效——写库后清缓存）。I8 升级为五态 ai_kill_switch_state。"""
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "reason": "仅租户管理员可操作开关"})
    row = (await session.execute(select(SysFeatureFlag).where(SysFeatureFlag.flag_key == body.flag_key, SysFeatureFlag.tenant_id.is_(None)))).scalar_one_or_none()
    if row is None:
        row = SysFeatureFlag(id=new_id(), tenant_id=None, flag_key=body.flag_key, enabled=body.enabled)
        session.add(row)
    else:
        row.enabled = body.enabled
    await session.commit()
    await get_valkey().delete(f"flag:None:{body.flag_key}")
    await get_valkey().delete(f"flag:{principal.tenant_id}:{body.flag_key}")
    return {"code": "OK", "data": {"flag_key": body.flag_key, "enabled": body.enabled}}
