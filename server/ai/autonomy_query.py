"""W2.4 DB 查询接线：按 (tenant, agent, skill) 聚合滚动计数 → RollingMetrics。

数据源（见 ai/ledger.py）：
- agent_runs：触发次数、活跃天数（删除位过滤 deleted_at）；
- ai_plan：采纳(accepted/modified/executed)、拒绝(rejected)、过期(expired)、执行(executed)、撤销(undo_payload 非空)；
- ai_observed_action：observe 影子窗口触发次数。

近似：auto_applied 以 ai_plan executed 近似，undone 以 undo_payload 非空近似（精确口径待审计链细化）。
生产滚动作业由 scheduler 调 `build_metrics` 注入 `recommend`；离线核对用 scripts/autonomy_review.py --db。
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ai.autonomy import RollingMetrics, rates_from_counts
from ai.autonomy_review import AutonomyTarget

_SQL = text("""
SELECT
  (SELECT count(*) FROM agent_runs WHERE tenant_id=:t AND agent_id=:a AND skill=:s
     AND deleted_at IS NULL AND gmt_create_time > now() - make_interval(days => :d)) AS triggers,
  (SELECT coalesce(extract(epoch from (max(gmt_create_time)-min(gmt_create_time)))/86400, 0)
     FROM agent_runs WHERE tenant_id=:t AND agent_id=:a AND skill=:s
     AND deleted_at IS NULL AND gmt_create_time > now() - make_interval(days => :d)) AS days,
  (SELECT count(*) FROM ai_plan WHERE tenant_id=:t AND agent_id=:a
     AND deleted_at IS NULL AND gmt_create_time > now() - make_interval(days => :d)
     AND status IN ('accepted','modified','executed')) AS accepted,
  (SELECT count(*) FROM ai_plan WHERE tenant_id=:t AND agent_id=:a
     AND deleted_at IS NULL AND gmt_create_time > now() - make_interval(days => :d)
     AND status='rejected') AS dismissed,
  (SELECT count(*) FROM ai_plan WHERE tenant_id=:t AND agent_id=:a
     AND deleted_at IS NULL AND gmt_create_time > now() - make_interval(days => :d)
     AND status='expired') AS expired,
  (SELECT count(*) FROM ai_plan WHERE tenant_id=:t AND agent_id=:a
     AND deleted_at IS NULL AND gmt_create_time > now() - make_interval(days => :d)
     AND status='executed') AS auto_applied,
  (SELECT count(*) FROM ai_plan WHERE tenant_id=:t AND agent_id=:a
     AND deleted_at IS NULL AND gmt_create_time > now() - make_interval(days => :d)
     AND undo_payload IS NOT NULL) AS undone,
  (SELECT count(*) FROM ai_observed_action WHERE tenant_id=:t AND agent_id=:a AND skill=:s
     AND gmt_create_time > now() - make_interval(days => :d)) AS observed
""")

_KEYS = ("triggers", "days", "accepted", "dismissed", "expired", "auto_applied", "undone", "observed")


async def query_counts(session: AsyncSession, *, tenant_id: int, agent_id: str, skill: str,
                       window_days: int = 7) -> dict:
    row = (await session.execute(_SQL, {"t": tenant_id, "a": agent_id, "s": skill,
                                        "d": window_days})).mappings().one()
    return {k: row[k] for k in _KEYS}


async def build_metrics(session: AsyncSession, targets: list[AutonomyTarget], *,
                        tenant_id: int, window_days: int = 7) -> dict[tuple[str, str], RollingMetrics]:
    out: dict[tuple[str, str], RollingMetrics] = {}
    for t in targets:
        c = await query_counts(session, tenant_id=tenant_id, agent_id=t.agent_id,
                               skill=t.skill_id, window_days=window_days)
        out[(t.agent_id, t.skill_id)] = rates_from_counts(
            triggers=int(c["triggers"]), days=float(c["days"]),
            accepted=int(c["accepted"]), dismissed=int(c["dismissed"]), expired=int(c["expired"]),
            auto_applied=int(c["auto_applied"]), undone=int(c["undone"]))
    return out


__all__ = ["query_counts", "build_metrics"]
