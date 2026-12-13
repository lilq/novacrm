"""CC18 后台记忆固化作业：时间 + 会话数双门控（`ff_memory_autoconsolidate`）。

口径（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §5.3）：
- 门控：距上次固化 ≥24h 且窗口内新增会话数 ≥5（`consolidation_due` 纯函数）；
- 固化只重建 `ai_memory_digest` 摘要，不改写 `agent_memory`、不提升信任（MEMORY §11）；
- 逐租户 `tenant_session`（FORCE RLS）；失败不阻断主流程（作业级 try 不外抛）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select, text

from infra.log import get_logger

log = get_logger("scheduler.memory_consolidate")


async def _active_tenant_ids() -> list[int]:
    from infra.db import get_session_factory
    from modules.identity.models import SysTenant

    async with get_session_factory()() as session:
        rows = (await session.execute(
            select(SysTenant.id).where(SysTenant.status != 4).order_by(SysTenant.id))).scalars().all()
    return [int(t) for t in rows]


async def memory_consolidate_job() -> dict:
    """每 6 小时检查一次；满足门控才重建摘要（无新增会话时不产生任何写）。"""
    from ai.context.memory_extract import consolidation_due
    from infra.db import tenant_session
    from modules.identity.service import is_flag_on
    from modules.memory.digest import refresh_tenant_digests

    refreshed, skipped = 0, 0
    for tid in await _active_tenant_ids():
        try:
            if not await is_flag_on(tid, "ff_memory_autoconsolidate"):
                continue
            async with tenant_session(tid) as session:
                last = (await session.execute(text(
                    "SELECT max(gmt_modify_time) FROM ai_memory_digest WHERE tenant_id = :t"),
                    {"t": tid})).scalar()
                sessions = int((await session.execute(text(
                    "SELECT count(DISTINCT session_id) FROM ai_session_events "
                    "WHERE tenant_id = :t AND gmt_create_time > "
                    "coalesce(:last, now() - interval '30 days')"),
                    {"t": tid, "last": last})).scalar() or 0)
                last_dt: datetime | None = last
                if not consolidation_due(last_dt, sessions):
                    skipped += 1
                    continue
                refreshed += await refresh_tenant_digests(session, tid)
                await session.commit()
        except Exception as exc:  # noqa: BLE001 —— 固化失败不影响其他租户与主流程
            await log.awarning("memory consolidate failed", tenant=tid, error=str(exc))
    if refreshed:
        log.info("memory consolidated", anchors=refreshed, skipped=skipped)
    return {"refreshed": refreshed, "skipped": skipped}


def register(scheduler) -> None:
    from apscheduler.triggers.interval import IntervalTrigger

    scheduler.add_job(  # CC18：后台固化（每 6 小时检查；门控 24h + 5 会话）
        memory_consolidate_job,
        IntervalTrigger(hours=6),
        max_instances=1, coalesce=True,
    )


__all__ = ["memory_consolidate_job", "register"]
