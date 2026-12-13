"""周报制品调度（AI_INSIGHT_GOVERNANCE_DESIGN §4.1）。

每周一 08:10（错峰既有 08:00 report.weekly 触发器）：逐租户入队 batch 任务。
任务内检查 ff_report_artifact；关闭时零成本跳过。
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy import text as _t

from infra.log import get_logger

log = get_logger("scheduler.report")


async def taxonomy_coverage_job() -> dict:
    """每周分类覆盖度：未分类条目 → 新标签建议，落 ai_derived（管理员确认后才改 taxonomy）。"""
    from infra.db import get_session_factory, tenant_session
    from infra.snowflake import new_id
    from modules.identity.models import SysTenant
    from modules.identity.service import is_flag_on
    from modules.semantic.taxonomy import coverage

    async with get_session_factory()() as session:
        tenant_ids = (await session.execute(
            select(SysTenant.id).where(SysTenant.status != 4))).scalars().all()
    written = 0
    for tid in tenant_ids:
        if not await is_flag_on(int(tid), "ff_taxonomy_v2"):
            continue
        async with tenant_session(int(tid), **{"app.system_job": "1"}) as session:
            titles = (await session.execute(_t(
                "SELECT title FROM collection_item WHERE tenant_id = :t AND deleted_at IS NULL "
                "ORDER BY id DESC LIMIT 200"), {"t": int(tid)})).scalars().all()
            if not titles:
                continue
            result = coverage([str(x or "") for x in titles], limit=10)
            if not result.get("suggested_terms"):
                continue
            payload = json.dumps(result, ensure_ascii=False, default=str)
            await session.execute(_t(
                "DELETE FROM ai_derived WHERE tenant_id = :t AND obj_type = 'tenant' AND obj_id = 0 "
                "AND kind = 'taxonomy.coverage'"), {"t": int(tid)})
            await session.execute(_t(
                "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, confidence, "
                "skill_id, skill_version, agent_id, run_id, model, source_trust, actor_type, creator_id, "
                "creator_name, gmt_create_time) VALUES (:id, :t, 'tenant', 0, 'taxonomy.coverage', "
                "CAST(:v AS jsonb), CAST(:e AS jsonb), 0.7, 'taxonomy.coverage', 'v1', 'a7_analyst', NULL, "
                "NULL, 'auto_derived', 4, 0, 'system', now())"),
                {"id": new_id(), "t": int(tid), "v": payload,
                 "e": json.dumps({"source": "collection_item", "version": result.get("version")},
                                 ensure_ascii=False)})
            await session.commit()
            written += 1
    await log.ainfo("taxonomy coverage written", tenants=written)
    return {"ok": True, "written": written}


async def weekly_report_artifact_job() -> dict:
    from infra.db import get_session_factory
    from modules.identity.models import SysTenant
    from worker.report_tasks import generate_weekly_report_for_tenant

    async with get_session_factory()() as session:
        tenant_ids = (await session.execute(
            select(SysTenant.id).where(SysTenant.status != 4))).scalars().all()
    enqueued = 0
    for tid in tenant_ids:
        await generate_weekly_report_for_tenant.kiq(int(tid), None)
        enqueued += 1
    await log.ainfo("weekly report artifacts enqueued", tenants=enqueued)
    return {"ok": True, "enqueued": enqueued}


def register(scheduler) -> None:  # noqa: ANN001 — APScheduler 实例
    scheduler.add_job(
        weekly_report_artifact_job,
        "cron",
        day_of_week="mon", hour=8, minute=10,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        taxonomy_coverage_job,
        "cron",
        day_of_week="mon", hour=8, minute=20,
        max_instances=1,
        coalesce=True,
    )


__all__ = ["register", "taxonomy_coverage_job", "weekly_report_artifact_job"]
