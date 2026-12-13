"""周报制品生成任务（AI_INSIGHT_GOVERNANCE_DESIGN §4.1）。

调度：scheduler/report_jobs 每周一 08:10 逐租户入队；任务内检查 ff_report_artifact。
边界：本文件是组装层，允许 import api.report_assembly（与 worker/api 的既有装配方式一致）。
"""
from __future__ import annotations

from infra.db import tenant_session
from infra.log import get_logger
from modules.identity.service import is_flag_on
from worker.broker import batch_broker

log = get_logger("worker.report")


@batch_broker.task
async def generate_weekly_report_for_tenant(tenant_id: int, period: str | None = None) -> dict:
    if not await is_flag_on(tenant_id, "ff_report_artifact"):
        return {"ok": True, "skipped": True, "reason": "ff_report_artifact_off", "tenant_id": tenant_id}
    from api.report_assembly import generate_weekly_report

    async with tenant_session(int(tenant_id), **{"app.system_job": "1"}) as session:
        try:
            out = await generate_weekly_report(session, int(tenant_id), (0, "system"), period=period)
            await session.commit()
            return {"ok": True, "tenant_id": tenant_id, **out}
        except Exception as exc:  # noqa: BLE001 —— 任务失败必须返回结构化结果，便于 scheduler 观测
            await session.rollback()
            await log.awarning("weekly report artifact failed", tenant_id=tenant_id,
                               error=str(exc)[:300])
            return {"ok": False, "tenant_id": tenant_id, "error": str(exc)[:300]}


__all__ = ["generate_weekly_report_for_tenant"]
