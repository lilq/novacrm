"""RSS 订阅源定时拉取作业（P1-2；scheduler 拆分文件——main.py 在文件大小棘轮基线内）。

调度 = 每日 08:30（错峰 intel_scan_job 08:00）；手动入口 = POST /ai/collection/fetch-rss。
逐活跃租户扫启用中的 rss_import 源 → rss.fetch_source_rss（三段短事务，事务外出网）→
有新条目时 dispatch collection.fetch.completed（复用既有 collection.fetch_done 规则链
→ worker 竞对画像）。单源失败只记日志/落 fetch_log.error，不中断其他源（多租户隔离）。
"""
from __future__ import annotations

from infra.log import get_logger

log = get_logger("scheduler.rss")


async def rss_fetch_job() -> dict:
    """每日 08:30：逐活跃租户拉取启用中的 RSS 订阅源。"""
    from sqlalchemy import select as _select
    from sqlalchemy import text as _t

    from api.trigger_bridge import dispatch_event
    from infra.db import get_session_factory, tenant_session
    from modules.collection.rss import fetch_source_rss
    from modules.identity.models import SysTenant

    factory = get_session_factory()
    async with factory() as session:
        tenant_ids = (await session.execute(
            _select(SysTenant.id).where(SysTenant.status != 4))).scalars().all()

    fetched, failed, dispatched = 0, 0, 0
    for tid in tenant_ids:
        try:
            async with tenant_session(tid, **{"app.system_job": "1"}) as session:
                sources = (await session.execute(_t(
                    "SELECT id, name FROM collection_source "
                    "WHERE tenant_id = :t AND kind = 'rss_import' AND status = 1 "
                    "AND deleted_at IS NULL ORDER BY id LIMIT 20"),
                    {"t": tid})).mappings().all()
        except Exception as exc:  # noqa: BLE001 — 单租户读源失败不中断其他租户
            await log.awarning("rss job list sources failed", tenant=tid, error=str(exc))
            continue
        for src in sources:
            try:
                out = await fetch_source_rss(tid, int(src["id"]), person=(0, "system"),
                                             trigger="rss_auto")
            except Exception as exc:  # noqa: BLE001 — 单源失败不中断其他源
                failed += 1
                await log.awarning("rss job fetch failed", tenant=tid,
                                   source=str(src["id"]), error=str(exc))
                continue
            fetched += 1
            if out["ok"] and out["items_new"]:
                cards = await dispatch_event("collection.fetch.completed", tid,
                                             {"source_id": int(src["id"]),
                                              "fetch_log_id": out["fetch_log_id"],
                                              "items_new": out["items_new"]})
                dispatched += len(cards or [])
    return {"ok": True, "tenants": len(tenant_ids), "sources_fetched": fetched,
            "sources_failed": failed, "dispatched": dispatched}


def register(scheduler) -> None:  # noqa: ANN001 — APScheduler 实例（无公共类型别名）
    """注册 RSS 拉取作业（scheduler.main 在 main() 内调用；cron 时刻错峰 intel_scan）。"""
    scheduler.add_job(  # P1-2：RSS 订阅源每日拉取（collection.rss_import 通道）
        rss_fetch_job,
        "cron",
        hour=8, minute=30,
        max_instances=1, coalesce=True,
    )
