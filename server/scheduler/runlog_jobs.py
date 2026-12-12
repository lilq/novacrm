"""runlog 侧 scheduler 作业（ADR-056/057；方案 M3 影子对账 / M4 兜底 / M10 数据质量）。

跨租户口径（TECH 〔T3〕）：先枚举活跃租户，再逐租户 `tenant_session` 处理——
FORCE RLS 下未绑定租户的会话查不到任何行（fail-closed），平台级直扫会静默空转。
审计留痕按所在租户落 SysAuditLog（对账偏差 / 归档 / 清扫三类动作）。

- runlog_reconcile_job：影子对账（每日 05:10）——近 26h run 的 fold_events 折叠态
  与 agent_runs 摘要态对齐；偏差 > 0 计数 + 审计留痕（ADR-056 转正门槛：连续 7 天偏差 = 0）。
- runlog_archive_job：事件热保留 90 天（每日 04:30）——超期 run 的事件导出 jsonl 归档
  （v1 落本地归档目录 var/runlog_archive/，SeaweedFS 上传随存储批次接线），归档动作审计。
- plan_expire_job：Plan 批量过期兜底（每 30 分钟）——兑现 plan_service `_lazy_expire`
  「随 I7」的定时作业欠账；读时惰性判定保留为双保险。
- run_rearm_job：无终态事实的悬挂 run 清扫（每 5 分钟）——运行中超过 15 分钟且事件流
  无终态事件的 run 标 failed（fail-closed 对账兜底；真正的执行重试由 worker 幂等键承担）。
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, text

from infra.log import get_logger

log = get_logger("runlog_jobs")

RUNLOG_HOT_DAYS = 90
REARM_STALE_MINUTES = 15
RECONCILE_LOOKBACK_HOURS = 26


async def _active_tenant_ids() -> list[int]:
    from infra.db import get_session_factory
    from modules.identity.models import SysTenant

    async with get_session_factory()() as session:
        rows = (await session.execute(
            select(SysTenant.id).where(SysTenant.status != 4).order_by(SysTenant.id))).scalars().all()
    return [int(t) for t in rows]


def _agent_run_status(status: int) -> str:
    """agent_runs.status(0-5) → 折叠态口径（ADR-056 对账映射）。"""
    return {0: "running", 1: "completed", 2: "failed", 3: "failed", 4: "suspended",
            5: "failed"}.get(int(status), "unknown")


async def runlog_reconcile_job() -> dict:
    """影子对账：fold_events(事件) 折叠态 ↔ agent_runs 摘要态（逐租户；RLS 口径）。"""
    from ai.runlog.fold import detect_write_ambiguity, fold_events
    from ai.runlog.resume import load_events
    from infra.db import tenant_session
    from infra.snowflake import new_id

    from modules.identity.models import SysAuditLog

    checked = 0
    mismatches: list[dict] = []
    for tid in await _active_tenant_ids():
        async with tenant_session(tid) as session:
            rows = (await session.execute(text(
                "SELECT id, status FROM agent_runs "
                "WHERE gmt_create_time > now() - make_interval(hours => :h) "
                "ORDER BY id DESC LIMIT 500"),
                {"h": RECONCILE_LOOKBACK_HOURS})).mappings().all()
            tenant_mismatch: list[dict] = []
            for row in rows:
                events = await load_events(session, row["id"], tid)
                if not events:
                    continue  # flag=off 期间的 run 无事件流，不在对账范围
                checked += 1
                view = fold_events(events)
                expected = _agent_run_status(row["status"])
                # 挂起态摘要行可能仍是「运行中」（Plan 等人批准时 run 未结束）——非偏差
                if view.status != expected and not (expected == "running" and view.status == "suspended"):
                    tenant_mismatch.append({"run_id": row["id"], "folded": view.status,
                                            "summary": expected})
                # M9（ADR-057）：并发写歧义检测——同 (target, tool) 两个未拒绝提案 = 显式降级留痕
                ambiguous = detect_write_ambiguity(events)
                if ambiguous:
                    tenant_mismatch.append({"run_id": row["id"], "kind": "WRITE_AMBIGUITY",
                                            "pairs": ambiguous[:5]})
                    await session.execute(text(
                        "UPDATE agent_runs SET degraded = true, "
                        "degrade_reason = coalesce(degrade_reason, '') || ' [write_ambiguity]' "
                        "WHERE id = :r"), {"r": row["id"]})
            if tenant_mismatch:
                session.add(SysAuditLog(
                    id=new_id(), tenant_id=tid, category="AI", actor_type=4, actor_id=0,
                    actor_name="system", action="runlog.reconcile_mismatch",
                    target_type="ai_run_events",
                    after={"checked": len(rows), "mismatch_count": len(tenant_mismatch),
                           "samples": tenant_mismatch[:10]}))
                await session.commit()
                mismatches.extend(tenant_mismatch)
    result = {"checked": checked, "mismatch_count": len(mismatches)}
    if mismatches:
        log.awarning("runlog reconcile mismatch", **result)
    else:
        log.info("runlog reconcile ok", **result)
    return result


async def runlog_archive_job() -> dict:
    """事件热保留 90 天：超期 run 的事件导出 jsonl 归档 + 热表清理（逐租户）。"""
    from ai.runlog.resume import load_events
    from infra.db import tenant_session
    from infra.snowflake import new_id

    from modules.identity.models import SysAuditLog

    cutoff = datetime.now(UTC) - timedelta(days=RUNLOG_HOT_DAYS)
    out_dir = Path("var/runlog_archive")
    out_dir.mkdir(parents=True, exist_ok=True)
    archived_runs = 0
    archived_events = 0
    for tid in await _active_tenant_ids():
        async with tenant_session(tid) as session:
            stale_runs = (await session.execute(text(
                "SELECT r.id FROM agent_runs r "
                "WHERE r.gmt_create_time < :c AND EXISTS "
                "(SELECT 1 FROM ai_run_events e WHERE e.run_id = r.id) LIMIT 500"),
                {"c": cutoff})).mappings().all()
            tenant_events = 0
            for row in stale_runs:
                events = await load_events(session, row["id"], tid)
                if not events:
                    continue
                payload_lines = "\n".join(json.dumps({
                    "seq": e.seq, "run_id": e.run_id, "tenant_id": e.tenant_id,
                    "kind": e.kind, "payload": e.payload, "trace_id": e.trace_id,
                    "parent_run_id": e.parent_run_id,
                    "ts": e.ts.isoformat() if e.ts else None,
                }, ensure_ascii=False) for e in events)
                (out_dir / f"run_{row['id']}.jsonl").write_text(payload_lines, encoding="utf-8")
                await session.execute(text(
                    "DELETE FROM ai_run_events WHERE run_id = :r"), {"r": row["id"]})
                tenant_events += len(events)
            if stale_runs:
                session.add(SysAuditLog(
                    id=new_id(), tenant_id=tid, category="AI", actor_type=4, actor_id=0,
                    actor_name="system", action="runlog.archived",
                    target_type="ai_run_events",
                    after={"runs": len(stale_runs), "events": tenant_events, "dir": str(out_dir)}))
                await session.commit()
                archived_runs += len(stale_runs)
                archived_events += tenant_events
    if archived_runs:
        log.info("runlog archived", runs=archived_runs, events=archived_events)
    return {"archived_runs": archived_runs, "archived_events": archived_events}


async def plan_expire_job() -> int:
    """Plan 批量过期兜底（ADR-057 决策 4）：pending 且 expires_at 已过 → expired（逐租户）。"""
    from infra.db import tenant_session

    n = 0
    for tid in await _active_tenant_ids():
        async with tenant_session(tid) as session:
            row = (await session.execute(text(
                "UPDATE ai_plan SET status = 'expired', gmt_modify_time = now() "
                "WHERE status = 'pending' AND expires_at < now() RETURNING id"))).scalars().all()
            await session.commit()
            n += len(row)
    if n:
        log.info("plans lazily expired by scheduler", count=n)
    return n


async def run_rearm_job() -> int:
    """悬挂 run 清扫（ADR-057 决策 2 的对账兜底）：运行中超时且事件流无终态 → failed 留痕（逐租户）。"""
    from infra.db import tenant_session
    from infra.snowflake import new_id

    from modules.identity.models import SysAuditLog

    n = 0
    for tid in await _active_tenant_ids():
        async with tenant_session(tid) as session:
            rows = (await session.execute(text(
                "SELECT r.id, r.trace_id FROM agent_runs r "
                "WHERE r.status = 0 AND r.gmt_create_time < now() - make_interval(mins => :m) "
                "AND NOT EXISTS (SELECT 1 FROM ai_run_events e WHERE e.run_id = r.id "
                "  AND e.kind IN ('RUN_COMPLETED', 'RUN_FAILED')) LIMIT 200"),
                {"m": REARM_STALE_MINUTES})).mappings().all()
            for row in rows:
                await session.execute(text(
                    "INSERT INTO ai_run_events (id, tenant_id, run_id, seq, kind, payload, trace_id, actor_type) "
                    "VALUES (:id, :t, :r, "
                    "  (SELECT coalesce(max(seq),0)+1 FROM ai_run_events WHERE run_id = :r), "
                    "  'RUN_FAILED', CAST(:p AS json), :tr, 4)"),
                    {"id": new_id(), "t": tid, "r": row["id"], "tr": row.get("trace_id"),
                     "p": json.dumps({"error_code": "RUN.STALE_REARM",
                                      "reason": "运行中超时且无终态事实（rearm 扫描）"}, ensure_ascii=False)})
                await session.execute(text(
                    "UPDATE agent_runs SET status = 2, error = coalesce(error, '') || ' [rearm: stale]' "
                    "WHERE id = :r AND status = 0"), {"r": row["id"]})
                session.add(SysAuditLog(
                    id=new_id(), tenant_id=tid, category="AI", actor_type=4, actor_id=0,
                    actor_name="system", action="runlog.rearm_stale",
                    target_type="agent_runs", target_id=str(row["id"]),
                    after={"reason": "运行中超时且无终态事实"}))
                n += 1
            if rows:
                await session.commit()
    if n:
        log.awarning("stale runs reaped", count=n)
    return n


def register(scheduler) -> None:
    """注册 runlog 侧作业（ADR-056/057；scheduler/main.py 引用）。"""
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.interval import IntervalTrigger

    scheduler.add_job(  # ADR-056：影子对账（每日 05:10；转正门槛 = 连续 7 天偏差 0）
        runlog_reconcile_job,
        CronTrigger(hour=5, minute=10),
        max_instances=1, coalesce=True,
    )
    scheduler.add_job(  # ADR-056：事件热保留 90 天归档（每日 04:30）
        runlog_archive_job,
        CronTrigger(hour=4, minute=30),
        max_instances=1, coalesce=True,
    )
    scheduler.add_job(  # ADR-057：Plan 过期兜底（每 30 分钟；_lazy_expire 读时判定保留为双保险）
        plan_expire_job,
        IntervalTrigger(minutes=30),
        max_instances=1, coalesce=True,
    )
    scheduler.add_job(  # ADR-057：悬挂 run 清扫（每 5 分钟；fail-closed 对账兜底）
        run_rearm_job,
        IntervalTrigger(minutes=5),
        max_instances=1, coalesce=True,
    )
