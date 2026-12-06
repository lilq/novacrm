"""记忆键/成员策略（P1-3）：租户键开关与 TTL 收窄、成员偏好开关、键级熔断。

约束（MEMORY §5）：租户只能**收窄**——禁用键或缩短 TTL；不能新增键、不能延长 TTL、不能放宽
data_class/review/min_trust。键级熔断（MM11）一开即停止该键的读写与抽取产出。
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.memory_registry import key_spec, load_keys
from infra.snowflake import new_id

from .models import AiMemoryKeyConfig, AiMemoryKeyState, AiMemoryUserSetting

KEY_STATE_NORMAL = 0
KEY_STATE_TRIPPED = 1


class MemoryPolicyError(Exception):
    def __init__(self, msg: str, code: str = "MEMORY.POLICY") -> None:
        super().__init__(msg)
        self.code = code


def effective_spec(base: dict, cfg: AiMemoryKeyConfig | None) -> dict:
    spec = dict(base)
    spec["enabled"] = True if cfg is None else bool(cfg.enabled)
    if cfg is not None and cfg.ttl_days_override is not None:
        # 只降不升：租户覆盖值大于基准时按基准（防止租户把 L3 个人信息延长保留）
        spec["ttl_days"] = min(int(base.get("ttl_days") or 365), max(1, int(cfg.ttl_days_override)))
    return spec


async def effective_keys(session: AsyncSession, tenant_id: int) -> dict[str, dict]:
    base = load_keys()
    rows = (await session.execute(select(AiMemoryKeyConfig).where(
        AiMemoryKeyConfig.tenant_id == tenant_id))).scalars().all()
    cfg = {r.mem_key: r for r in rows}
    return {name: effective_spec(spec, cfg.get(name)) for name, spec in base.items()}


async def blocked_keys(session: AsyncSession, tenant_id: int) -> set[str]:
    rows = (await session.execute(select(AiMemoryKeyState.mem_key).where(
        AiMemoryKeyState.tenant_id == tenant_id, AiMemoryKeyState.status == KEY_STATE_TRIPPED))).scalars().all()
    return set(rows)


async def user_memory_enabled(session: AsyncSession, tenant_id: int, membership_id: int) -> bool:
    row = (await session.execute(select(AiMemoryUserSetting.enabled).where(
        AiMemoryUserSetting.tenant_id == tenant_id,
        AiMemoryUserSetting.membership_id == membership_id))).scalar_one_or_none()
    return True if row is None else bool(row)


async def get_user_setting(session: AsyncSession, tenant_id: int, membership_id: int) -> dict:
    row = (await session.execute(select(AiMemoryUserSetting).where(
        AiMemoryUserSetting.tenant_id == tenant_id,
        AiMemoryUserSetting.membership_id == membership_id))).scalar_one_or_none()
    return {"enabled": True if row is None else bool(row.enabled),
            "updated_at": row.gmt_modify_time if row else None}


async def set_user_setting(session: AsyncSession, tenant_id: int, membership_id: int, enabled: bool) -> dict:
    row = (await session.execute(select(AiMemoryUserSetting).where(
        AiMemoryUserSetting.tenant_id == tenant_id,
        AiMemoryUserSetting.membership_id == membership_id))).scalar_one_or_none()
    now = datetime.now(UTC)
    if row is None:
        row = AiMemoryUserSetting(id=new_id(), tenant_id=tenant_id, membership_id=membership_id,
                                  enabled=enabled, gmt_modify_time=now)
        session.add(row)
    else:
        row.enabled, row.gmt_modify_time = enabled, now
        session.add(row)
    await session.flush()
    return {"enabled": bool(row.enabled)}


async def set_key_config(session: AsyncSession, tenant_id: int, mem_key: str, *,
                         enabled: bool, ttl_days_override: int | None, updated_by: int | None) -> dict:
    base = key_spec(mem_key)  # 未注册键直接拒绝
    ttl = None
    if ttl_days_override is not None:
        ttl = int(ttl_days_override)
        if ttl < 1:
            raise MemoryPolicyError("TTL 必须 ≥1 天", "MEMORY.POLICY")
        if ttl > int(base.get("ttl_days") or 365):
            raise MemoryPolicyError("租户覆盖只能缩短 TTL，不能延长", "MEMORY.POLICY")
    row = (await session.execute(select(AiMemoryKeyConfig).where(
        AiMemoryKeyConfig.tenant_id == tenant_id,
        AiMemoryKeyConfig.mem_key == mem_key))).scalar_one_or_none()
    if row is None:
        row = AiMemoryKeyConfig(id=new_id(), tenant_id=tenant_id, mem_key=mem_key)
        session.add(row)
    row.enabled, row.ttl_days_override, row.updated_by = enabled, ttl, updated_by
    row.gmt_modify_time = datetime.now(UTC)
    await session.flush()
    return {"mem_key": mem_key, "enabled": bool(row.enabled), "ttl_days": effective_spec(base, row)["ttl_days"]}


async def set_key_state(session: AsyncSession, tenant_id: int, mem_key: str, *,
                        tripped: bool, reason: str | None, operator_id: int | None) -> dict:
    key_spec(mem_key)
    row = (await session.execute(select(AiMemoryKeyState).where(
        AiMemoryKeyState.tenant_id == tenant_id,
        AiMemoryKeyState.mem_key == mem_key))).scalar_one_or_none()
    now = datetime.now(UTC)
    if row is None:
        row = AiMemoryKeyState(id=new_id(), tenant_id=tenant_id, mem_key=mem_key)
        session.add(row)
    if tripped:
        row.status, row.reason, row.tripped_by, row.tripped_at = KEY_STATE_TRIPPED, (reason or "")[:500], operator_id, now
    else:
        row.status, row.restored_by, row.restored_at = KEY_STATE_NORMAL, operator_id, now
        row.reason = None
    row.gmt_modify_time = now
    await session.flush()
    return {"mem_key": mem_key, "tripped": bool(tripped), "reason": row.reason}


__all__ = ["MemoryPolicyError", "blocked_keys", "effective_keys", "effective_spec", "get_user_setting",
           "set_key_config", "set_key_state", "set_user_setting", "user_memory_enabled"]
