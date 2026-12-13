"""CC13 生命周期 Hook 配置 API：查看注册表与租户启用状态、启用/禁用/参数化。

租户只能操作**已注册** Hook；Hook 代码在服务端代码库，接口不接受任何代码/路径。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai.hooks.registry import HOOK_EVENTS, load_hook_specs, registered_hooks
from ai.hooks.service import HookConfigInvalid, set_hook_config, tenant_hook_rows
from infra.db import provide_session
from modules.identity.service import PrincipalContext

from ..deps import require_principal

router = APIRouter(prefix="/ai/hooks", tags=["ai-hooks"])


class HookUpdateBody(BaseModel):
    enabled: bool
    params: dict | None = Field(default=None, description="平台定义的参数（≤10 键/2KB）")


@router.get("")
async def list_hooks(session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    specs = load_hook_specs()
    overrides = await tenant_hook_rows(session, principal.tenant_id)
    out = []
    for name, event in sorted(registered_hooks().items()):
        spec = specs.get(name)
        row = overrides.get(name) or {}
        out.append({
            "name": name, "event": event,
            "registered": spec is not None,
            "enabled": bool(row.get("enabled", spec.enabled if spec else False)),
            "tenant_override": name in overrides,
            "params": row.get("params") or (spec.params if spec else {}),
            "timeout_ms": spec.timeout_ms if spec else None,
        })
    return {"code": "OK", "data": {"hooks": out, "events": list(HOOK_EVENTS)}}


@router.post("/{name}")
async def update_hook(name: str, body: HookUpdateBody,
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    if principal.data_scope < 3 and "tenant_admin" not in (principal.roles or []):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "message": "仅租户管理员可配置 Hook"})
    try:
        out = await set_hook_config(
            session, tenant_id=principal.tenant_id, name=name, enabled=body.enabled,
            params=body.params, actor_id=principal.user_id, actor_name=principal.realname)
    except HookConfigInvalid as exc:
        raise HTTPException(status_code=422, detail={"code": "HOOK.INVALID",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": out}
