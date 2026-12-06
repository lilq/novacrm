"""记忆质量指标（P2-3）：每日落 ai_memory_metric_daily，供治理台与周报读取。

指标口径（MEMORY §13 的线上化）：
- correction_rate = 近 7 日人工修正（确认/失效/删除）÷ 近 7 日新增生效
- citation_rate   = 近 7 日被引用（use_count/last_used_at）÷ 当前生效
- stale_rate      = 已过期 ÷（生效 + 已过期）
- proposed_ratio  = 待审 ÷（生效 + 待审）——垃圾率的可得代理，人工抽检垃圾率仍按 §13 月度执行
- invalidation_rate = 近 7 日人工失效 + 安全回滚 ÷ 近 7 日新增生效——业务冲突/投毒处置的可得代理
"""
from __future__ import annotations

import json
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id


async def compute_and_store(session: AsyncSession, tenant_id: int) -> dict:
    row = (await session.execute(text("""
        SELECT
          count(*) FILTER (WHERE status = 1) AS active,
          count(*) FILTER (WHERE status = 0) AS proposed,
          count(*) FILTER (WHERE status = 5) AS expired,
          count(*) FILTER (WHERE status = 3) AS invalidated,
          count(*) FILTER (WHERE status = 1 AND last_used_at >= now() - interval '7 days') AS cited_7d,
          count(*) FILTER (WHERE status = 1 AND recorded_at >= now() - interval '7 days') AS new_active_7d
        FROM agent_memory WHERE tenant_id = :t"""), {"t": tenant_id})).mappings().one()
    corrected = int((await session.execute(text(
        "SELECT count(*) FROM sys_audit_log WHERE tenant_id = :t AND category = 'AI' "
        "AND action IN ('memory.confirm','memory.invalidate','memory.forget') "
        "AND gmt_create_time >= now() - interval '7 days'"), {"t": tenant_id})).scalar_one() or 0)
    invalidated_7d, rollback_7d = (await session.execute(text(
        "SELECT "
        "count(*) FILTER (WHERE action = 'memory.invalidate'), "
        "COALESCE(sum((\"after\"->>'invalidated')::int) FILTER (WHERE action = 'memory.rollback'), 0) "
        "FROM sys_audit_log WHERE tenant_id = :t AND category = 'AI' "
        "AND action IN ('memory.invalidate','memory.rollback') "
        "AND gmt_create_time >= now() - interval '7 days'"), {"t": tenant_id})).one()
    active, proposed = int(row["active"]), int(row["proposed"])
    expired, invalidated = int(row["expired"]), int(row["invalidated"])
    new_active, cited = int(row["new_active_7d"]), int(row["cited_7d"])
    metrics = {
        "active": active, "proposed": proposed, "expired": expired, "invalidated": invalidated,
        "new_active_7d": new_active, "cited_7d": cited, "corrected_7d": corrected,
        "correction_rate": round(corrected / max(new_active, 1), 4),
        "citation_rate": round(cited / max(active, 1), 4),
        "stale_rate": round(expired / max(active + expired, 1), 4),
        "proposed_ratio": round(proposed / max(active + proposed, 1), 4),
        "junk_proxy": round(proposed / max(active + proposed, 1), 4),
        "invalidated_7d": int(invalidated_7d),
        "rollback_7d": int(rollback_7d),
        "invalidation_rate": round((int(invalidated_7d) + int(rollback_7d)) / max(new_active, 1), 4),
    }
    await session.execute(text("""
        INSERT INTO ai_memory_metric_daily (id, tenant_id, metric_date, metrics, gmt_create_time)
        VALUES (:id, :t, :d, CAST(:m AS jsonb), now())
        ON CONFLICT (tenant_id, metric_date)
        DO UPDATE SET metrics = EXCLUDED.metrics"""),
        {"id": new_id(), "t": tenant_id, "d": date.today(),
         "m": json.dumps(metrics, ensure_ascii=False)})
    await session.flush()
    return metrics


async def recent_metrics(session: AsyncSession, tenant_id: int, days: int = 7) -> list[dict]:
    rows = (await session.execute(text(
        "SELECT metric_date, metrics FROM ai_memory_metric_daily WHERE tenant_id = :t "
        "ORDER BY metric_date DESC LIMIT :n"), {"t": tenant_id, "n": max(1, min(days, 90))})).mappings().all()
    return [{"date": str(r["metric_date"]), **(r["metrics"] or {})} for r in rows]


__all__ = ["compute_and_store", "recent_metrics"]
