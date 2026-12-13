"""CC16 Agent 任务板：幂等入队、SKIP LOCKED 认领、租约续期、失败重投与事件折叠。

口径（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §5.1）：
- 任务板是 Agent 工作队列，不是业务任务；写入业务数据仍走 Plan；
- `task_key` 幂等：重复事件不产生重复任务；
- 认领用 `FOR UPDATE SKIP LOCKED` + 租约，失败最多 3 次（指数退避）；
- 任务板事件独立账本（不污染 ai_run_events 闭集）。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ai.team.models import AiAgentTask, AiAgentTaskEvent
from infra.snowflake import new_id

MAX_ATTEMPTS = 3
DEFAULT_LEASE_S = 120


def backoff_seconds(attempts: int) -> int:
    return min(3600, 2 ** max(0, attempts) * 30)


def can_claim(task: dict, deps_ok: bool, now: datetime | None = None) -> bool:
    """纯判定：queued + 依赖满足 + 未到重投时间 + 未超次数。"""
    if task.get("status") != "queued" or not deps_ok:
        return False
    if int(task.get("attempts") or 0) >= MAX_ATTEMPTS:
        return False
    nxt = task.get("next_attempt_at")
    if isinstance(nxt, datetime):
        return nxt <= (now or datetime.now(timezone.utc))
    return True


async def _event(session: AsyncSession, tenant_id: int, task_id: int, kind: str,
                 actor: str, payload: dict) -> None:
    seq = int((await session.execute(text(
        "SELECT coalesce(max(seq), 0) + 1 FROM ai_agent_task_event WHERE task_id = :i"),
        {"i": task_id})).scalar() or 1)
    session.add(AiAgentTaskEvent(
        id=new_id(), tenant_id=tenant_id, task_id=task_id, seq=seq, kind=kind,
        actor=actor or "system", payload=payload))


def _row_dict(row) -> dict:
    if row is None:
        return {}
    keys = row.keys() if hasattr(row, "keys") else []
    return {k: row[k] for k in keys}


def trigger_task_key(event: str, payload: dict | None, card: dict) -> str:
    """触发器入板的幂等键：同事件+同对象+同规则 → 同一任务（重复事件不重复入队）。"""
    basis = json.dumps({"e": event, "p": payload or {}, "r": card.get("rule_id")},
                       sort_keys=True, ensure_ascii=False, default=str)
    return f"trigger:{card.get('rule_id')}:" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


async def enqueue(session: AsyncSession, *, tenant_id: int, task_key: str, role: str,
                  skill_id: str, priority: int = 5, deps: list[str] | None = None,
                  payload: dict | None = None, sla_due: datetime | None = None,
                  parent_task_id: int | None = None, actor: str = "system") -> dict:
    existing = (await session.execute(select(AiAgentTask).where(
        AiAgentTask.tenant_id == tenant_id,
        AiAgentTask.task_key == task_key))).scalars().first()
    if existing is not None:
        return {"task_id": str(existing.id), "status": existing.status, "created": False}
    row = AiAgentTask(
        id=new_id(), tenant_id=tenant_id, task_key=task_key, role=role,
        skill_id=skill_id, priority=max(1, min(9, int(priority))), status="queued",
        deps=list(deps or []), payload=dict(payload or {}), sla_due=sla_due,
        parent_task_id=parent_task_id, creator_name=actor)
    session.add(row)
    await session.flush()
    await _event(session, tenant_id, row.id, "created", actor, {"task_key": task_key})
    return {"task_id": str(row.id), "status": "queued", "created": True}


async def claim(session: AsyncSession, *, tenant_id: int, agent_id: str,
                role: str | None = None, lease_s: int = DEFAULT_LEASE_S,
                kind: str | None = None) -> dict | None:
    """原子认领：SKIP LOCKED + 租约；无满足任务返回 None。`kind` 过滤 payload.kind（触发器消费者用）。"""
    sql = """
        UPDATE ai_agent_task t SET status = 'claimed', lease_owner = :owner,
               lease_until = now() + (CAST(:lease AS double precision) * interval '1 second'),
               attempts = t.attempts + 1, gmt_modify_time = now()
        WHERE t.id = (
            SELECT id FROM ai_agent_task
            WHERE tenant_id = :t AND status = 'queued'
              AND (next_attempt_at IS NULL OR next_attempt_at <= now())
              AND (CAST(:role AS varchar) IS NULL OR role = :role)
              AND (CAST(:kind AS varchar) IS NULL OR payload->>'kind' = :kind)
              AND NOT EXISTS (
                  SELECT 1 FROM jsonb_array_elements_text(CAST(deps AS jsonb)) d
                  WHERE NOT EXISTS (
                      SELECT 1 FROM ai_agent_task dep
                      WHERE dep.tenant_id = :t AND dep.task_key = d.value AND dep.status = 'done'))
            ORDER BY priority DESC, id ASC
            LIMIT 1 FOR UPDATE SKIP LOCKED)
        RETURNING t.id, t.task_key, t.role, t.skill_id, t.skill_version, t.attempts,
                  t.payload, t.lease_until
    """
    row = (await session.execute(text(sql), {
        "owner": agent_id[:64], "lease": max(10, min(3600, int(lease_s))),
        "t": tenant_id, "role": role, "kind": kind})).mappings().first()
    if row is None:
        return None
    await _event(session, tenant_id, int(row["id"]), "claimed", agent_id,
                 {"attempts": int(row["attempts"])})
    await session.flush()
    return _row_dict(row)


async def renew(session: AsyncSession, *, tenant_id: int, task_id: int, agent_id: str,
                lease_s: int = DEFAULT_LEASE_S) -> bool:
    res = await session.execute(text(
        "UPDATE ai_agent_task SET lease_until = now() + (CAST(:lease AS double precision) * interval '1 second') "
        "WHERE tenant_id = :t AND id = :i AND lease_owner = :a "
        "AND status IN ('claimed', 'running')"),
        {"lease": max(10, int(lease_s)), "t": tenant_id, "i": task_id, "a": agent_id[:64]})
    if not res.rowcount:
        return False
    await _event(session, tenant_id, task_id, "renewed", agent_id, {"lease_s": lease_s})
    return True


async def complete(session: AsyncSession, *, tenant_id: int, task_id: int, agent_id: str,
                   run_id: int | None = None, result: dict | None = None) -> bool:
    res = await session.execute(text(
        "UPDATE ai_agent_task SET status = 'done', lease_owner = NULL, lease_until = NULL, "
        "run_id = :r, error = NULL, gmt_modify_time = now() "
        "WHERE tenant_id = :t AND id = :i AND lease_owner = :a "
        "AND status IN ('claimed', 'running', 'waiting_human')"),
        {"r": run_id, "t": tenant_id, "i": task_id, "a": agent_id[:64]})
    if not res.rowcount:
        return False  # 旧租约持有者被 fencing（不覆盖新持有者）
    await _event(session, tenant_id, task_id, "settled", agent_id,
                 {"run_id": run_id, "result_digest": (result or {}).get("digest")})
    return True


async def fail(session: AsyncSession, *, tenant_id: int, task_id: int, agent_id: str,
               error: str) -> dict:
    row = (await session.execute(select(AiAgentTask).where(
        AiAgentTask.tenant_id == tenant_id, AiAgentTask.id == task_id))).scalars().first()
    if row is None or row.lease_owner != agent_id[:64]:
        return {"ok": False, "reason": "fencing"}
    if row.attempts >= MAX_ATTEMPTS:
        row.status = "failed"
        row.error = (error or "")[:500]
        row.lease_owner, row.lease_until = None, None
        kind = "failed"
    else:
        row.status = "queued"
        row.next_attempt_at = datetime.now(timezone.utc) + timedelta(
            seconds=backoff_seconds(row.attempts))
        row.lease_owner, row.lease_until = None, None
        row.error = (error or "")[:500]
        kind = "released"
    await _event(session, tenant_id, task_id, kind, agent_id,
                 {"error": (error or "")[:200], "attempts": row.attempts})
    await session.flush()
    return {"ok": True, "status": row.status, "attempts": row.attempts}


async def reap_expired(session: AsyncSession, tenant_id: int) -> int:
    rows = (await session.execute(text(
        "UPDATE ai_agent_task SET status = 'queued', lease_owner = NULL, lease_until = NULL, "
        "next_attempt_at = now(), gmt_modify_time = now() "
        "WHERE tenant_id = :t AND status IN ('claimed', 'running') AND lease_until < now() "
        "RETURNING id"), {"t": tenant_id})).mappings().all()
    for row in rows:
        await _event(session, tenant_id, int(row["id"]), "released", "reaper",
                     {"reason": "lease_expired"})
    return len(rows)


async def retry(session: AsyncSession, *, tenant_id: int, task_id: int,
                actor: str) -> dict:
    """人工重试（仅 failed）：清零尝试次数回到 queued，事件留痕（不绕过租约/幂等）。"""
    row = (await session.execute(select(AiAgentTask).where(
        AiAgentTask.tenant_id == tenant_id, AiAgentTask.id == task_id))).scalars().first()
    if row is None:
        return {"ok": False, "reason": "not_found"}
    if row.status != "failed":
        return {"ok": False, "reason": f"status={row.status}（仅 failed 可重试）"}
    previous = int(row.attempts or 0)
    row.status = "queued"
    row.attempts = 0
    row.next_attempt_at = None
    row.lease_owner, row.lease_until = None, None
    row.error = None
    await _event(session, tenant_id, task_id, "retried", actor,
                 {"previous_attempts": previous})
    await session.flush()
    return {"ok": True, "status": "queued", "task_id": str(task_id)}


def fold_task_events(events: list[dict]) -> dict:
    """任务板事件折叠（可对账投影）：created/claimed/renewed/released/settled/failed/retried。

    返回 {status, attempts, last_kind, event_count}；空序列 = unknown。
    """
    if not events:
        return {"status": "unknown", "attempts": 0, "last_kind": None, "event_count": 0}
    status, attempts, last_kind = "unknown", 0, None
    for event in events:
        kind = str(event.get("kind") or "")
        payload = event.get("payload") or {}
        last_kind = kind
        if kind == "created":
            status = "queued"
        elif kind == "claimed":
            status = "claimed"
            attempts = int(payload.get("attempts") or attempts)
        elif kind == "renewed":
            status = "claimed" if status != "running" else status
        elif kind == "released":
            status = "queued"
        elif kind == "settled":
            status, attempts = "done", 0
        elif kind == "failed":
            status = "failed"
        elif kind == "retried":
            status, attempts = "queued", 0
    return {"status": status, "attempts": attempts, "last_kind": last_kind,
            "event_count": len(events)}


async def list_events(session: AsyncSession, *, tenant_id: int, task_id: int) -> list[dict]:
    rows = (await session.execute(select(AiAgentTaskEvent).where(
        AiAgentTaskEvent.tenant_id == tenant_id, AiAgentTaskEvent.task_id == task_id,
        AiAgentTaskEvent.deleted_at.is_(None)).order_by(AiAgentTaskEvent.seq))).scalars().all()
    return [{"seq": r.seq, "kind": r.kind, "actor": r.actor,
             "payload": dict(r.payload or {})} for r in rows]


async def link_board_run(session: AsyncSession, *, tenant_id: int, card: dict | None,
                         run_id: int) -> str:
    """触发器经任务板派发时，把 worker 创建的 run 回填到任务行（run 关联不断链）。"""
    key = str((card or {}).get("board_task_key") or "")
    if not key:
        return ""
    await session.execute(text(
        "UPDATE ai_agent_task SET run_id = :r, gmt_modify_time = now() "
        "WHERE tenant_id = :t AND task_key = :k"),
        {"r": run_id, "t": tenant_id, "k": key})
    return key


async def list_tasks(session: AsyncSession, *, tenant_id: int, status: str | None = None,
                     role: str | None = None, limit: int = 50) -> list[dict]:
    conds = [AiAgentTask.tenant_id == tenant_id, AiAgentTask.deleted_at.is_(None)]
    if status:
        conds.append(AiAgentTask.status == status)
    if role:
        conds.append(AiAgentTask.role == role)
    rows = (await session.execute(select(AiAgentTask).where(*conds)
                                  .order_by(AiAgentTask.priority.desc(),
                                            AiAgentTask.id.asc())
                                  .limit(max(1, min(limit, 200))))).scalars().all()
    return [{"task_id": str(r.id), "task_key": r.task_key, "role": r.role,
             "skill_id": r.skill_id, "status": r.status, "priority": r.priority,
             "attempts": r.attempts, "lease_owner": r.lease_owner,
             "lease_until": r.lease_until.isoformat() if r.lease_until else None,
             "sla_due": r.sla_due.isoformat() if r.sla_due else None,
             "run_id": str(r.run_id) if r.run_id else None,
             "error": r.error} for r in rows]


__all__ = ["MAX_ATTEMPTS", "DEFAULT_LEASE_S", "backoff_seconds", "can_claim", "enqueue",
           "trigger_task_key", "claim", "renew", "complete", "fail", "reap_expired", "retry",
           "list_tasks", "fold_task_events", "list_events"]
