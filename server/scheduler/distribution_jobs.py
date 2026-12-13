"""周 AI 用量外推作业（P2-5；scheduler 拆分文件——main.py 在文件大小棘轮基线内）。

调度 = 每周一 09:05（错峰 weekly_report_job 周一 08:00）；前置条件 = distrib_enabled 且
至少一个渠道已配置（否则 skipped，零出网零空转）。
内容 = llm_calls（kind=business）近 7 天真实聚合——折算 token 总量 / 调用次数 / TOP 路由；
月度绩效外推留扩展点（modules.distribution.publisher.weekly_digest_text 可参数化复用）。
每租户推送结果落哈希链审计（DISTRIB/distrib.weekly_digest）。
"""
from __future__ import annotations

from infra.log import get_logger

log = get_logger("scheduler.distribution")


async def weekly_digest_job() -> dict:
    """每周一 09:05：周 AI 用量摘要外推到已配置的外部渠道（租户维度逐个推送）。"""
    from datetime import datetime, timezone
    from sqlalchemy import select as _select
    from sqlalchemy import text as _t

    from infra.audit_chain import audit_write
    from infra.config import get_settings
    from infra.db import get_session_factory, tenant_session
    from modules.distribution.publisher import available_channels, push, weekly_digest_text
    from modules.identity.models import SysTenant

    s = get_settings()
    channels = available_channels()
    if not s.distrib_enabled or not channels:
        return {"skipped": True,
                "reason": "distrib_enabled=false" if not s.distrib_enabled else "no channels configured"}

    factory = get_session_factory()
    async with factory() as session:
        tenant_ids = (await session.execute(
            _select(SysTenant.id).where(SysTenant.status != 4))).scalars().all()

    now = datetime.now(timezone.utc)
    period = f"{now.strftime('%Y-%m-%d')}（近 7 天）"
    pushed, empty = 0, 0
    for tid in tenant_ids:
        async with tenant_session(tid, **{"app.system_job": "1"}) as session:
            agg = (await session.execute(_t(
                "SELECT count(*) AS calls, COALESCE(sum(cost_num), 0) AS cost FROM llm_calls "
                "WHERE kind = 'business' AND gmt_create_time >= now() - interval '7 days'"),
                {"t": tid})).mappings().first()
            routes = (await session.execute(_t(
                "SELECT route_key, COALESCE(sum(cost_num), 0) AS cost FROM llm_calls "
                "WHERE kind = 'business' AND gmt_create_time >= now() - interval '7 days' "
                "GROUP BY route_key ORDER BY cost DESC LIMIT 5"),
                {"t": tid})).all()
        calls, cost = int(agg["calls"] or 0), int(agg["cost"] or 0)
        if calls == 0:
            empty += 1  # 无用量租户不推送（防渠道噪音）
            continue
        body = weekly_digest_text({"period": period, "calls": calls, "cost": cost,
                                   "top_routes": [(r[0], int(r[1] or 0)) for r in routes]})
        results = await push("NovaCRM 周 AI 用量摘要", body)
        ok_channels = [r.channel for r in results if r.success]
        async with tenant_session(tid, **{"app.system_job": "1"}) as session:
            await audit_write(session, tid, category="DISTRIB", action="distrib.weekly_digest",
                              actor_type=4, actor_name="system", target_type="weekly_digest",
                              target_id=str(tid),
                              after={"calls": calls, "cost": cost,
                                     "channels_total": len(results),
                                     "channels_ok": ok_channels})
            await session.commit()
        if ok_channels:
            pushed += 1
        else:
            await log.awarning("weekly digest all channels failed", tenant=tid,
                               errors=[r.error for r in results])
    return {"ok": True, "tenants": len(tenant_ids), "pushed": pushed,
            "empty_skipped": empty, "channels": [c.channel_name for c in channels]}


def register(scheduler) -> None:  # noqa: ANN001 — APScheduler 实例（无公共类型别名）
    """注册周用量外推作业（scheduler.main 在 main() 内调用）。"""
    scheduler.add_job(  # P2-5：周 AI 用量摘要外推（distrib_enabled + 渠道配置齐备时生效）
        weekly_digest_job,
        "cron",
        day_of_week="mon", hour=9, minute=5,
        max_instances=1, coalesce=True,
    )
    from .report_jobs import register as _register_report  # AI_INSIGHT_GOVERNANCE：周报制品
    _register_report(scheduler)
