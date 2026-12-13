"""CC13 Hook 租户配置服务：读取启用覆盖 + 幂等写入（只允许已注册 Hook）。"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.hooks.models import AiHookConfig
from ai.hooks.registry import HookConfigError, registered_hooks
from infra.snowflake import new_id

MAX_PARAMS_BYTES = 2000


class HookConfigInvalid(ValueError):
    pass


def _validate(name: str, params: dict | None) -> dict:
    if name not in registered_hooks():
        raise HookConfigInvalid(f"Hook 未注册：{name}（租户不能注册新 Hook 代码）")
    params = dict(params or {})
    if len(json.dumps(params, ensure_ascii=False).encode("utf-8")) > MAX_PARAMS_BYTES:
        raise HookConfigInvalid(f"params 超过 {MAX_PARAMS_BYTES} 字节")
    if len(params) > 10:
        raise HookConfigInvalid("params 最多 10 个键")
    return params


async def load_tenant_hooks(session: AsyncSession, tenant_id: int) -> dict[str, bool]:
    rows = (await session.execute(select(AiHookConfig).where(
        AiHookConfig.tenant_id == tenant_id,
        AiHookConfig.deleted_at.is_(None)))).scalars().all()
    return {r.hook_name: bool(r.enabled) for r in rows}


async def tenant_hook_rows(session: AsyncSession, tenant_id: int) -> dict[str, dict]:
    rows = (await session.execute(select(AiHookConfig).where(
        AiHookConfig.tenant_id == tenant_id,
        AiHookConfig.deleted_at.is_(None)))).scalars().all()
    return {r.hook_name: {"enabled": bool(r.enabled), "params": dict(r.params or {})} for r in rows}


async def set_hook_config(session: AsyncSession, *, tenant_id: int, name: str,
                          enabled: bool, params: dict | None, actor_id: int,
                          actor_name: str) -> dict:
    params = _validate(name, params)
    row = (await session.execute(select(AiHookConfig).where(
        AiHookConfig.tenant_id == tenant_id,
        AiHookConfig.hook_name == name))).scalars().first()
    if row is None:
        row = AiHookConfig(id=new_id(), tenant_id=tenant_id, hook_name=name,
                           enabled=bool(enabled), params=params,
                           creator_id=actor_id, creator_name=actor_name)
        session.add(row)
    else:
        row.enabled = bool(enabled)
        row.params = params
        row.modifier_id, row.modifier_name = actor_id, actor_name
    await session.flush()
    return {"hook_name": name, "enabled": bool(row.enabled), "params": dict(row.params or {})}


__all__ = ["HookConfigInvalid", "load_tenant_hooks", "tenant_hook_rows", "set_hook_config",
           "HookConfigError"]
