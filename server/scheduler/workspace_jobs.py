"""CC20 工作区 TTL 清理作业：未发布草稿超过 14 天清理（只清工作区，不碰已发布工件）。

- 索引键 `workspace:index:{tenant}/{run}` 由 Valkey SCAN 发现（15 天自然过期是兜底）；
- 逐条按指针 `created_at` 判定超期，删除对象并重建索引；
- 每租户清理动作落 `sys_audit_log`（action=workspace.ttl_cleanup）；
- `ff_draft_workspace=off` 的租户跳过（保留数据）。
"""
from __future__ import annotations

from infra.log import get_logger

log = get_logger("scheduler.workspace")


async def workspace_ttl_job() -> dict:
    from infra.cache import get_valkey
    from infra.db import tenant_session
    from infra.snowflake import new_id
    from infra.workspace import cleanup_run
    from modules.identity.models import SysAuditLog
    from modules.identity.service import is_flag_on

    deleted, runs = 0, 0
    try:
        keys = [str(k) async for k in get_valkey().scan_iter(match="workspace:index:*", count=200)]
    except Exception as exc:  # noqa: BLE001 —— 缓存不可用：本轮跳过（下轮重试）
        await log.awarning("workspace ttl scan failed", error=str(exc))
        return {"deleted": 0, "runs": 0}
    for key in keys:
        parts = key.split(":")
        if len(parts) != 4:
            continue
        try:
            tid, rid = int(parts[2]), int(parts[3])
        except ValueError:
            continue
        if not await is_flag_on(tid, "ff_draft_workspace"):
            continue
        n = await cleanup_run(tid, rid)
        if not n:
            continue
        deleted += n
        runs += 1
        try:
            async with tenant_session(tid) as session:
                session.add(SysAuditLog(
                    id=new_id(), tenant_id=tid, category="AI", actor_type=4, actor_id=0,
                    actor_name="system", action="workspace.ttl_cleanup",
                    target_type="workspace", target_id=f"{tid}/{rid}",
                    after={"deleted": n, "ttl_days": 14}))
                await session.commit()
        except Exception as exc:  # noqa: BLE001
            await log.awarning("workspace ttl audit failed", tenant=tid, error=str(exc))
    if deleted:
        log.info("workspace drafts cleaned", deleted=deleted, runs=runs)
    return {"deleted": deleted, "runs": runs}


def register(scheduler) -> None:
    from apscheduler.triggers.cron import CronTrigger

    scheduler.add_job(  # 每日 05:20 清理超期草稿
        workspace_ttl_job, CronTrigger(hour=5, minute=20), max_instances=1, coalesce=True,
    )


__all__ = ["workspace_ttl_job", "register"]
