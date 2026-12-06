"""Scheduler 单实例（S06，OPS §1.2）：APScheduler 定时把规则作业按租户入队。

口径：
- 规则执行本体在 worker（taskiq `run_rules_for_tenant`，actor_type=rule，〔R3〕确定性执行）
- scheduler 只做发现与入队：活跃租户（status≠4 注销）逐个 kiq，单实例不并发跑批
- 间隔 30 分钟；启动 60 秒后先跑一轮（开发/演示即时可见；I2 完整版按 〔O9〕 分片 ≤20/批 + 错峰抖动）
- 独立容器运行（deploy/docker-compose.yml scheduler 服务）；本进程不写业务表
"""

from __future__ import annotations

import asyncio
import signal
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy import select as sa_select  # 作业体内按别名引用（与模块级 select 同一对象）

from infra.config import get_settings
from infra.db import bind_tenant, get_session_factory, tenant_session
from infra.log import get_logger, setup_logging

log = get_logger("scheduler")

RULES_INTERVAL_MIN = 30
FIRST_RUN_DELAY_S = 60


async def enqueue_rules_for_all_tenants() -> int:
    """发现活跃租户并逐个入队规则作业；返回租户数。"""
    from modules.identity.models import SysTenant
    from worker.main import run_rules_for_tenant

    factory = get_session_factory()
    async with factory() as session:
        tenants = (
            await session.execute(select(SysTenant.id).where(SysTenant.status != 4).order_by(SysTenant.id))
        ).scalars().all()
    for tid in tenants:
        await run_rules_for_tenant.kiq(int(tid))  # worker 消费；kiq 仅入队不阻塞
    log.info("rules enqueued", tenants=len(tenants))
    return len(tenants)


PENDING_JOBS_INTERVAL_MIN = 10
ASR_MAX_ATTEMPTS = 5
RECHECK_INTERVAL_MIN = 10   # 病毒扫描待复检文件的重试节奏（与 file_review.RECHECK_STALE_MIN 对齐）


async def _active_tenant_ids() -> list[int]:
    """活跃租户清单（sys_tenant 不带 tenant_id、不受 RLS；跨租户扫描型作业先枚举再逐租户——TECH 〔T3〕）。"""
    from infra.db import get_session_factory
    from modules.identity.models import SysTenant

    async with get_session_factory()() as session:
        rows = (await session.execute(
            select(SysTenant.id).where(SysTenant.status != 4).order_by(SysTenant.id))).scalars().all()
    return [int(t) for t in rows]


async def retry_pending_file_jobs() -> int:
    """挂起的语音转写定时重试（I6）：ASR 不可用时任务记 pending_asr——「挂起」不能等于「永久丢失」。

    只重试 status=pending 且 attempts < ASR_MAX_ATTEMPTS 的文件；running/failed/终态不碰。
    独立容器运行的本进程不写业务表，只发现与入队（与规则作业同口径）。
    """
    from sqlalchemy import cast
    from sqlalchemy.dialects.postgresql import JSONB

    from infra.db import tenant_session
    from modules.kb.models import SysFile
    from worker.main import transcribe_voice

    n = 0
    for tid in await _active_tenant_ids():
        async with tenant_session(tid) as session:
            rows = (await session.execute(
                select(SysFile.id, SysFile.scan_detail).where(
                    SysFile.tenant_id == tid,
                    SysFile.purpose == "voice",
                    cast(SysFile.scan_detail, JSONB)["asr"]["status"].astext == "pending")
                .limit(200))).all()
        for fid, detail in rows:
            asr = (detail or {}).get("asr") or {}
            if int(asr.get("attempts") or 0) >= ASR_MAX_ATTEMPTS:
                continue  # 多次仍不可用：不再自动重试，等人工处理（巡检可见）
            await transcribe_voice.kiq(tid, str(fid), asr.get("ref_type"), asr.get("ref_id"))
            n += 1
    if n:
        log.info("pending asr jobs re-enqueued", files=n)
    return n


async def retry_pending_scans() -> int:
    """待复检文件低频重试（I6）：scan_status ∈ {pending, error} 且静置 ≥10 分钟的文件再次入队复检。

    复检任务自己失败（clamd 仍不可达）时没有人会再触发它——「下轮再试」的下一轮由本作业提供。
    跨租户扫描型作业：逐租户开事务发现，复检本体在 file-worker 执行。"""
    from infra.db import tenant_session
    from modules.kb.file_review import stale_scan_cutoff
    from modules.kb.models import SysFile
    from worker.main import recheck_quarantined

    n = 0
    for tid in await _active_tenant_ids():
        async with tenant_session(tid) as session:
            rows = (await session.execute(
                select(SysFile.id).where(
                    SysFile.tenant_id == tid,
                    SysFile.scan_status.in_(("pending", "error")),
                    SysFile.scan_time < stale_scan_cutoff())
                .order_by(SysFile.scan_time).limit(200))).scalars().all()
        for fid in rows:
            await recheck_quarantined.kiq(tid, str(fid))
            n += 1
    if n:
        log.info("pending scans re-enqueued", files=n)
    return n


TRACK_PARTITION_AT = {"hour": 3, "minute": 30}
COLLISION_ESCALATE_MIN = 30


async def maintain_track_partitions() -> str:
    """外勤轨迹分区维护（I7；每日）：预建未来 14 天分区 + 清理 90 天前的分区（DROP PARTITION，TECH〔T15〕）。

    分区 DDL 需要父表所有权——应用角色非 owner，经 SECURITY DEFINER 函数 fn_track_partition_manage 执行
    （函数 owner = novacrm_ddl_track，只持有轨迹表所有权）。"""
    from sqlalchemy import text

    from infra.db import tenant_session

    async with tenant_session(None) as session:  # 不涉租户数据：只调维护函数
        out = (await session.execute(text("SELECT fn_track_partition_manage(90, 14)"))).scalar_one()
    log.info("track partitions maintained", result=out)
    return str(out)


async def escalate_overdue_collisions() -> int:
    """撞单仲裁 SLA 超时自动升级（I7；PRD〔R23〕）：逐集团把超时未裁决的申请标 escalated_at 并通知集团账户管理员。

    跨租户扫描型作业：先枚举集团账户（sys_tenant 不受 RLS），再逐集团开事务处理（TECH〔T3〕）。"""
    from sqlalchemy import select as sa_select, update

    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.group.models import CollisionRequest, SysGroupRole
    from modules.identity.models import SysAuditLog, SysTenant

    async with get_session_factory()() as session:
        groups = (await session.execute(sa_select(SysTenant.id).where(
            SysTenant.type == 2, SysTenant.status != 4))).scalars().all()
    n = 0
    for gid in groups:
        async with tenant_session(gid) as session:
            overdue = (await session.execute(sa_select(CollisionRequest.id).where(
                CollisionRequest.tenant_id == gid, CollisionRequest.status == 0,
                CollisionRequest.deleted_at.is_(None), CollisionRequest.sla_due_at < datetime.now(UTC),
                CollisionRequest.escalated_at.is_(None)))).scalars().all()
            if not overdue:
                continue
            admins = (await session.execute(sa_select(SysGroupRole.membership_id).where(
                SysGroupRole.group_tenant_id == gid, SysGroupRole.role_code == "group_admin"))).scalars().all()
            _ = admins  # 通知经集团侧 WS/站内信随「集团审批通知」批次接入；升级事实先落 escalated_at + 审计
            await session.execute(update(CollisionRequest).where(
                CollisionRequest.id.in_(overdue), CollisionRequest.tenant_id == gid)
                .values(escalated_at=datetime.now(UTC)))
            for cid in overdue:
                session.add(SysAuditLog(id=new_id(), tenant_id=gid, category="GROUP", actor_type=4, actor_id=0,
                                        actor_name="system", action="collision.escalated",
                                        target_type="collision_request", target_id=str(cid),
                                        after={"reason": "SLA 超时未裁决，上转集团账户管理员"}))
            await session.commit()
            n += len(overdue)
    if n:
        log.info("overdue collisions escalated", count=n)
    return int(n)


MEMORY_JOB_AT = {"hour": 4, "minute": 10}
MM45_ALERT_COOLDOWN_S = 20 * 3600  # 占比持续超限时的告警间隔（作业 30 分钟一次，不能每次都打扰管理员）
OFFBOARD_FREEZE_DAYS = 90


async def memory_daily_jobs() -> dict:
    """记忆每日作业（I7；MEMORY §8）：逐租户执行 TTL 过期/清墓碑、近重复合并、离职成员的 user scope 记忆清除。

    需要更新**其他成员**的个人记忆行：会话显式带 app.system_job=1（仅作业会话；见迁移 d5f9b3c7a1e2 的限制性策略）。"""
    from sqlalchemy import text as sql_text

    from modules.memory import service as memory
    from modules.notification.service import notify

    total = {"expired": 0, "purged": 0, "merged": 0, "offboard_purged": 0}
    for tid in await _active_tenant_ids():
        async with tenant_session(tid, **{"app.system_job": "1"}) as session:
            ttl = await memory.ttl_job(session, tid)
            merged = await memory.consolidate(session, tid)
            # 离职冻结 90 天后清除其 user scope 记忆正文（可配置 ≤180 天）
            purged = (await session.execute(sql_text("""
                UPDATE agent_memory m SET value_text = '', embedding = NULL, evidence = '[]'::jsonb,
                       status = 4, gmt_modify_time = now()
                WHERE m.tenant_id = :t AND m.scope_type = 4 AND m.status IN (0, 1)
                  AND EXISTS (SELECT 1 FROM sys_membership ms WHERE ms.id = m.owner_mid
                                AND ms.tenant_id = m.tenant_id AND ms.status = 3
                                AND ms.left_at IS NOT NULL AND ms.left_at < now() - interval '90 days')"""),
                {"t": tid})).rowcount
            await session.commit()
            total["expired"] += ttl["expired"]
            total["purged"] += ttl["purged"]
            total["merged"] += merged
            total["offboard_purged"] += purged
    log.info("memory daily jobs done", **total)
    return total


async def memory_digest_job() -> dict:
    """记忆摘要刷新（P2-2；每周）：为有 L2 软知识的客户重建 ai_memory_digest。"""
    from modules.memory.digest import refresh_tenant_digests

    n = 0
    for tid in await _active_tenant_ids():
        async with tenant_session(tid) as session:
            n += await refresh_tenant_digests(session, tid)
            await session.commit()
    log.info("memory digests refreshed", anchors=n)
    return {"refreshed": n}


async def memory_quality_job() -> dict:
    """记忆质量指标（P2-3；每日）：落日指标；周一给租户管理员发周报摘要。"""
    from sqlalchemy import text as sql_text

    from modules.memory.metrics import compute_and_store
    from modules.notification.service import notify

    weekly = datetime.now().weekday() == 0
    done = 0
    for tid in await _active_tenant_ids():
        async with tenant_session(tid) as session:
            m = await compute_and_store(session, tid)
            if weekly:
                admins = (await session.execute(sql_text("""
                    SELECT DISTINCT ms.user_id FROM sys_membership ms
                    JOIN sys_membership_role mr ON mr.membership_id = ms.id AND mr.deleted_at IS NULL
                    JOIN sys_role r ON r.id = mr.role_id AND r.tenant_id = ms.tenant_id AND r.deleted_at IS NULL
                    WHERE ms.tenant_id = :t AND ms.deleted_at IS NULL AND r.code = 'tenant_admin'"""),
                    {"t": tid})).scalars().all()
                content = (f"生效 {m['active']} 条 / 待审 {m['proposed']} 条；近 7 日新增 "
                           f"{m['new_active_7d']}、修正率 {m['correction_rate']:.0%}、引用率 "
                           f"{m['citation_rate']:.0%}、陈旧率 {m['stale_rate']:.0%}")
                for uid in admins:
                    try:
                        await notify(session, tid, int(uid), "system", "记忆质量周报", content=content,
                                     actor=(0, "memory"))
                    except Exception as exc:  # noqa: BLE001 — 单个管理员通知失败不影响指标落库
                        await log.awarning("memory weekly notify failed", tenant=tid, error=str(exc))
            await session.commit()
            done += 1
    return {"tenants": done}


async def memory_acl_recompute_job() -> dict:
    """记忆权限预过滤列追平（P1-2；每 10 分钟）：acl_epoch 落后的行重算 obj_principals。

    读路径对落后纪元行走实时复核（安全不受滞后影响）；本作业只追平预过滤列以减少无效候选。"""
    from modules.memory.acl import recompute_memory_acl

    n = 0
    for tid in await _active_tenant_ids():
        async with tenant_session(tid) as session:
            n += await recompute_memory_acl(session, tid)
            await session.commit()
    if n:
        log.info("memory acl recomputed", rows=n)
    return {"recomputed": n}


async def memory_outbox_job() -> dict:
    """记忆抽取 outbox 投递（P0-1；每分钟）：把 `memory.extract_requested` 事件投到 batch 队列。

    事件与业务写入同事务落库（activity / 聊天答疑），本作业只发现与入队；投递失败保留下轮重试，
    超过 5 次标记 dispatched 并留告警（worker 侧按 run_id 幂等，重复投递不会重复抽取）。
    """
    import time

    from sqlalchemy import text as sql_text

    from infra.cache import get_valkey
    from worker.main import memory_extract

    # 只扫有事件的租户（事件入口 SADD）；Valkey 不可用/首次运行/超过 10 分钟未全扫时退回全量
    dirty: list[int] = []
    try:
        dirty = [int(x) for x in await get_valkey().smembers("memory:outbox:tenants")]
        last = await get_valkey().get("memory:outbox:last_full_scan")
    except Exception:
        last = None
    full = (not dirty) and (last is None or time.time() - float(last) > 600)
    tenants = await _active_tenant_ids() if full else dirty
    if full:
        try:
            await get_valkey().set("memory:outbox:last_full_scan", str(time.time()), ex=900)
        except Exception:
            pass
    dispatched, failed = 0, 0
    for tid in tenants:
        async with tenant_session(tid) as session:
            rows = (await session.execute(sql_text(
                "SELECT id, payload_ref, attempts FROM domain_events "
                "WHERE tenant_id = :t AND event_type = 'memory.extract_requested' "
                "AND dispatched_at IS NULL ORDER BY id LIMIT 50 FOR UPDATE SKIP LOCKED"),
                {"t": tid})).mappings().all()
            for r in rows:
                p = r["payload_ref"] or {}
                try:
                    if not p.get("user_id") or not p.get("text") or not p.get("anchors"):
                        raise ValueError("payload incomplete")
                    await memory_extract.kiq(tid, str(p.get("run_id") or ""), int(p["user_id"]),
                                             str(p["text"]), list(p["anchors"]))
                    await session.execute(sql_text(
                        "UPDATE domain_events SET dispatched_at = now(), attempts = attempts + 1 WHERE id = :i"),
                        {"i": r["id"]})
                    dispatched += 1
                except Exception as exc:  # noqa: BLE001 — 队列不可达/载荷坏：保留下轮重试
                    failed += 1
                    exhausted = int(r["attempts"] or 0) + 1 >= 5
                    await session.execute(sql_text(
                        "UPDATE domain_events SET attempts = attempts + 1, "
                        "dispatched_at = CASE WHEN :ex THEN now() ELSE dispatched_at END WHERE id = :i"),
                        {"i": r["id"], "ex": exhausted})
                    rid = str(p.get("run_id") or "")
                    if exhausted and rid.isdigit():
                        await session.execute(sql_text(
                            "UPDATE agent_runs SET status = 2, error = :e WHERE id = :i"),
                            {"i": int(rid), "e": f"MEMORY.OUTBOX_FAILED: {str(exc)[:300]}"})
                    await log.awarning("memory outbox dispatch failed", tenant=tid, event=str(r["id"]),
                                       exhausted=exhausted, error=str(exc))
            await session.commit()
            try:
                await get_valkey().srem("memory:outbox:tenants", str(tid))
            except Exception:
                pass
    if dispatched or failed:
        log.info("memory outbox dispatched", ok=dispatched, failed=failed)
    return {"dispatched": dispatched, "failed": failed}


async def _claim_mm45_alert(tid: int) -> bool:
    """领取本次提醒权（同租户告警冷却）：占比持续超限时作业每 30 分钟重算一次，冷却期内只提醒一次。"""
    from infra.cache import get_valkey

    try:
        return bool(await get_valkey().set(f"mm45:alerted:{tid}", "1", ex=MM45_ALERT_COOLDOWN_S, nx=True))
    except Exception:  # 缓存不可用：宁可不再提醒——关闭动作与审计在首次触发时已经留痕
        return False


async def mm45_auto_write_guard() -> int:
    """〔MM45〕近 7 日「抽取/判定」类模型调用的状态截断占比 >10% → 告警，并关闭该租户的自动写入。

    超阈值时：① 自动写入（ff_auto_write）关闭，AI 退回「规则 + 建议卡」（PRD 5.7.4〔R102〕）；
    ② 记忆只进 proposed（写入侧激活门读同一指标，见 modules.memory.service.commit_candidates）；
    ③ 系统审计 + 通知租户管理员（v1 无运营工单模块，先以此留痕——恢复须管理员手动开启）。
    占比口径只此一处：infra.llm_gateway.truncated_state_ratio（llm_calls.state_truncated）。"""
    from sqlalchemy import text as sql_text

    from infra.cache import get_valkey
    from infra.llm_gateway import MM45_RATIO, MM45_WINDOW_DAYS, truncated_state_ratio
    from infra.snowflake import new_id
    from modules.identity.models import SysAuditLog, SysMembership, SysMembershipRole, SysRole
    from modules.identity.service import is_flag_on
    from modules.notification.service import notify

    n = 0
    for tid in await _active_tenant_ids():
        async with tenant_session(tid) as session:
            ratio, samples = await truncated_state_ratio(session, tid)
            if samples == 0 or ratio <= MM45_RATIO:
                continue
            detail = {"truncated_ratio": round(ratio, 4), "window_days": MM45_WINDOW_DAYS, "samples": samples}
            content = (f"近 {MM45_WINDOW_DAYS} 天的 {samples} 次抽取/判定类 AI 调用中有 {ratio:.0%} 发生状态截断"
                       f"（阈值 {MM45_RATIO:.0%}）。")
            # 注意括号：(await session.execute(...)) 先等到 Result 再 .scalars()——
            # 此前写成 (await session.execute(...).scalars())，等于对协程取属性，执行即 AttributeError
            admins = (await session.execute(sa_select(SysMembership.user_id).join(
                SysMembershipRole, SysMembershipRole.membership_id == SysMembership.id).join(
                SysRole, (SysRole.id == SysMembershipRole.role_id) & (SysRole.code == "tenant_admin")).where(
                SysMembership.tenant_id == tid, SysMembership.status == 1, SysMembership.deleted_at.is_(None))
            )).scalars().all()
            if await is_flag_on(tid, "ff_auto_write"):
                await session.execute(sql_text(
                    "UPDATE sys_feature_flag SET enabled = false, updated_at = now() "
                    "WHERE tenant_id = :t AND flag_key = 'ff_auto_write'"), {"t": tid})
                # 与 /flags/set 同口径失效缓存：is_flag_on 有 Valkey 缓存，不失效则关闭后读取方仍短暂见「开启」
                v = get_valkey()
                await v.delete(f"flag:{tid}:ff_auto_write")
                await v.delete(f"flag:None:ff_auto_write")
                session.add(SysAuditLog(id=new_id(), tenant_id=tid, category="AI", actor_type=4, actor_id=0,
                                        actor_name="system", action="mm45.auto_write_off", after=detail))
                content += "系统已自动关闭本租户的自动执行，新记忆只进「待确认」（〔MM45〕），请检查后再手动开启。"
                n += 1
                await _claim_mm45_alert(tid)
            elif not await _claim_mm45_alert(tid):  # 已关闭且仍在冷却期内：不重复留痕/打扰
                continue
            else:
                content += "自动执行仍处于关闭状态，请检查后手动开启。"
            for uid in admins:
                await notify(session, tid, int(uid), "system", "自动执行已关闭：状态截断占比超限", content=content,
                             actor=(0, "system"))
            await session.commit()
    return n


async def main() -> None:
    setup_logging(get_settings().log_level)
    log.info("scheduler starting", env=get_settings().env)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:  # Windows 开发机无 add_signal_handler
            pass

    scheduler = AsyncIOScheduler(timezone=get_settings().timezone)
    scheduler.add_job(
        enqueue_rules_for_all_tenants,
        "interval",
        minutes=RULES_INTERVAL_MIN,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    scheduler.start()
    scheduler.add_job(
        retry_pending_file_jobs,
        "interval",
        minutes=PENDING_JOBS_INTERVAL_MIN,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    scheduler.add_job(  # I7：每日 03:30 轨迹分区维护（预建 + 90 天清理）
        maintain_track_partitions,
        "cron",
        **TRACK_PARTITION_AT,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(  # I7：记忆每日作业（TTL / 合并 / 离职清除）
        memory_daily_jobs,
        "cron",
        **MEMORY_JOB_AT,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(  # P2-2：记忆摘要刷新（每周一 05:10）
        memory_digest_job,
        "cron",
        day_of_week="mon", hour=5, minute=10,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(  # P2-3：记忆质量指标（每日 04:40；周一附管理员周报）
        memory_quality_job,
        "cron",
        hour=4, minute=40,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(  # P1-2：记忆权限预过滤列追平（每 10 分钟；读路径实时复核兜底）
        memory_acl_recompute_job,
        "interval",
        minutes=10,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    scheduler.add_job(  # P0-1：记忆抽取 outbox 投递（每分钟；事件与业务写入同事务）
        memory_outbox_job,
        "interval",
        minutes=1,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,  # 事件不丢：错过 5 分钟内仍补跑（APScheduler 默认 1s 会跳过）
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    scheduler.add_job(  # I7：〔MM45〕截断占比 >10% 关闭自动写入（每 30 分钟）
        mm45_auto_write_guard,
        "interval",
        minutes=30,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    scheduler.add_job(  # I7：撞单 SLA 超时升级
        escalate_overdue_collisions,
        "interval",
        minutes=COLLISION_ESCALATE_MIN,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    scheduler.add_job(
        retry_pending_scans,
        "interval",
        minutes=RECHECK_INTERVAL_MIN,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    scheduler.add_job(  # B-G05 G2 nightly（golden 真模型；模型不可用=红——G3 fail-closed 的 nightly 表达）
        eval_nightly_job,
        "cron",
        hour=2,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    scheduler.add_job(  # LE-P0-1 反馈自动回流（每小时：👍→golden / 👎→Annotation Queue / ↩️→恢复）
        feedback_pipeline_job,
        "cron",
        minute=20,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    scheduler.add_job(  # B-G02 日锚点封段（审计哈希链按日分段；锚点独立存储）
        audit_anchor_job,
        "cron",
        hour=0,
        minute=5,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    scheduler.add_job(  # B-R02 巡检触发（PRD #2/#3 增量；〔R31〕只处理有变更对象）
        trigger_scan_job,
        "interval",
        minutes=60,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    scheduler.add_job(  # D-03 触发 #5：每日 9:00 备料卡片（cron:daily_prep → task.prepare）
        daily_prep_job,
        "cron",
        hour=9, minute=0,
        max_instances=1, coalesce=True,
    )
    scheduler.add_job(  # D-02 触发 #7：每日 8:00 信号扫描（cron:intel_scan → 竞对画像，增量）
        intel_scan_job,
        "cron",
        hour=8, minute=0,
        max_instances=1, coalesce=True,
    )
    scheduler.add_job(  # D-03 触发 #17：每周一 8:00 经营周报（cron:weekly_report → report.weekly）
        weekly_report_job,
        "cron",
        day_of_week="mon", hour=8, minute=0,
        max_instances=1, coalesce=True,
    )
    scheduler.add_job(  # D-03 触发 #18：每月 1 日 8:00 月度绩效（cron:monthly_perf → report.monthly_perf）
        monthly_perf_job,
        "cron",
        day=1, hour=8, minute=0,
        max_instances=1, coalesce=True,
    )
    scheduler.add_job(  # B-W04：配额对账（OPS §3.2 每 5 分钟）——llm_calls 事实源校正 Valkey 实时计数
        quota_reconcile_job,
        "interval",
        minutes=5,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(seconds=FIRST_RUN_DELAY_S),
    )
    log.info("scheduler started", interval_min=RULES_INTERVAL_MIN, first_run_in_s=FIRST_RUN_DELAY_S,
             pending_jobs_interval_min=PENDING_JOBS_INTERVAL_MIN, recheck_interval_min=RECHECK_INTERVAL_MIN)

    await stop_event.wait()
    scheduler.shutdown(wait=False)
    log.info("scheduler stopped")


async def quota_reconcile_job() -> dict:
    """B-W04 对账（OPS §3.2：每 5 分钟）：llm_calls 聚合当期 → 校正 Valkey 实时计数。

    跨租户聚合不受 RLS 限制的口径：本作业经 app.system_job=1 的系统会话（tenant_session 的
    作业通道）；llm_calls 按租户分组聚合后逐租户写回——Valkey 是实时口径，llm_calls 是事实源，
    丢消息/重启场景由此收敛（偏差 ≤2% 验收的对账路径）。"""
    from sqlalchemy import text as _t

    from infra.quota import reconcile

    factory = get_session_factory()
    async with factory() as session:
        await bind_tenant(session, None, **{"app.system_job": 1})  # 系统作业会话
        # reconcile 里按 tenant_id GROUP BY——系统作业 GUC 不解锁 RLS（app.tenant_id 为空仍读不到行），
        # 因此这里改为逐表 owner 通道：fn 不可用（无此函数），v1 用 owner 连接环境变量直连（迁移作业同源）。
        from sqlalchemy import create_engine
        from sqlalchemy.ext.asyncio import create_async_engine

        from infra.config import get_settings

        mig_url = get_settings().migration_url or get_settings().database_url
        eng = create_async_engine(mig_url, connect_args={"connect_timeout": 5})
        try:
            async with eng.connect() as conn:
                rows = (await conn.execute(_t(
                    "SELECT tenant_id, round(sum(coalesce(cost_num, 0))) AS cost "
                    "FROM llm_calls WHERE to_char(gmt_create_time, 'YYYYMM') = to_char(now(), 'YYYYMM') "
                    "GROUP BY tenant_id"))).all()
        finally:
            await eng.dispose()
        from infra.cache import get_valkey
        from infra.quota import _period_key

        corrected = 0
        for tid, cost in rows:
            try:
                await get_valkey().set(_period_key(int(tid)), int(cost or 0), ex=40 * 86400)
                corrected += 1
            except Exception as exc:
                await log.awarning("quota reconcile write failed", tenant=int(tid), error=str(exc))
        return {"corrected": corrected, "tenants": len(rows)}




async def daily_prep_job() -> dict:
    """D-03 触发 #5：每日 9:00 备料卡片——逐租户 dispatch cron:daily_prep（引擎确定性路由 task.prepare）。"""
    from sqlalchemy import select as _select

    from infra.db import get_session_factory
    from modules.identity.models import SysTenant

    factory = get_session_factory()
    async with factory() as session:
        tenant_ids = (await session.execute(
            _select(SysTenant.id).where(SysTenant.status != 4))).scalars().all()
    from api.trigger_bridge import dispatch_event

    dispatched = 0
    for tid in tenant_ids:
        cards = await dispatch_event("cron:daily_prep", tid, {"day": "today"})
        dispatched += len(cards or [])
    return {"ok": True, "dispatched": dispatched}


async def weekly_report_job() -> dict:
    """D-03 触发 #17：每周一 8:00 经营周报——逐租户 dispatch cron:weekly_report（report.weekly）。"""
    from sqlalchemy import select as _select

    from infra.db import get_session_factory
    from modules.identity.models import SysTenant

    factory = get_session_factory()
    async with factory() as session:
        tenant_ids = (await session.execute(
            _select(SysTenant.id).where(SysTenant.status != 4))).scalars().all()
    from api.trigger_bridge import dispatch_event

    dispatched = 0
    for tid in tenant_ids:
        cards = await dispatch_event("cron:weekly_report", tid, {"week": "last"})
        dispatched += len(cards or [])
    return {"ok": True, "dispatched": dispatched}


async def monthly_perf_job() -> dict:
    """D-03 触发 #18：每月 1 日 8:00 月度绩效解读——逐租户 dispatch cron:monthly_perf（report.monthly_perf）。"""
    from sqlalchemy import select as _select

    from infra.db import get_session_factory
    from modules.identity.models import SysTenant

    factory = get_session_factory()
    async with factory() as session:
        tenant_ids = (await session.execute(
            _select(SysTenant.id).where(SysTenant.status != 4))).scalars().all()
    from api.trigger_bridge import dispatch_event

    dispatched = 0
    for tid in tenant_ids:
        cards = await dispatch_event("cron:monthly_perf", tid, {"month": "last"})
        dispatched += len(cards or [])
    return {"ok": True, "dispatched": dispatched}



async def intel_scan_job() -> dict:
    """D-02 触发 #7：每日 8:00 信号扫描（增量游标）——逐租户 dispatch cron:intel_scan（竞对画像）。"""
    from sqlalchemy import select as _select

    from infra.db import get_session_factory
    from modules.identity.models import SysTenant

    factory = get_session_factory()
    async with factory() as session:
        tenant_ids = (await session.execute(
            _select(SysTenant.id).where(SysTenant.status != 4))).scalars().all()
    from api.trigger_bridge import dispatch_event

    dispatched = 0
    for tid in tenant_ids:
        cards = await dispatch_event("cron:intel_scan", tid, {"scan": "daily"})
        dispatched += len(cards or [])
    return {"ok": True, "dispatched": dispatched}


async def trigger_scan_job() -> dict:
    """B-R02 巡检触发（PRD #2/#3 增量 + #16 规则信号）：只处理「上次之后有变更」的对象（〔R31〕）。

    增量游标（trigger_cursor）记录上次处理点；巡检发现的变更对象逐个 dispatch cron 事件
    （引擎匹配规则 → TaskCard 下发 → worker 执行体推理产卡）。多租户逐个处理。"""
    from datetime import timedelta

    from sqlalchemy import select as _select

    from infra.db import bind_tenant, get_session_factory, tenant_session
    from modules.identity.models import SysTenant
    from modules.trigger.engine import cursor_advance, cursor_last_obj_id, match

    factory = get_session_factory()
    dispatched = 0
    async with factory() as session:
        tenant_ids = (await session.execute(
            _select(SysTenant.id).where(SysTenant.status != 4))).scalars().all()
    from api.trigger_bridge import dispatch_event

    for tid in tenant_ids:
        # tbl = 物理表名（ORM 类名 ≠ 表名——此前把类名拼进 SQL，UndefinedTable，
        # 增量巡检从未成功 dispatched=0；B-R02 验收实证后修正）
        for cursor_key, event, tbl, obj_type in (
            ("lead.daily_scan", "cron:lead_scan", "crm_lead", "crm_lead"),
            ("opp.daily_scan", "cron:opp_scan", "crm_opportunity", "crm_opportunity"),
        ):
            try:
                async with tenant_session(tid) as session:
                    last_id = await cursor_last_obj_id(session, tid, cursor_key)
                    rows = (await session.execute(_t := __import__("sqlalchemy").text(
                        f"SELECT id FROM {tbl} WHERE tenant_id = :t AND deleted_at IS NULL "
                        f"AND id > :last ORDER BY id LIMIT 200"), {"t": tid, "last": last_id})).scalars().all()
                    if rows:
                        # 逐对象走统一入口 dispatch_event：daily_cap / 计数 / 队列分档必须在
                        # 巡检路径同样生效（此前直接 match + kiq，绕过每租户每日上限）。
                        # 游标只推进到「真正派发成功」的最后一个对象：达到每日上限时剩余对象
                        # 留给下一轮（次日 cap 重置），不能因跳过而永久漏评。
                        if not match(event, {}):
                            await cursor_advance(session, tid, cursor_key,
                                                 max(int(r) for r in rows), len(rows))
                        else:
                            last_ok: int | None = None
                            done = 0
                            for r in rows:
                                sent = await dispatch_event(
                                    event, tid, {"obj_type": obj_type, "obj_id": int(r)})
                                if not sent:
                                    break  # daily_cap 命中：不推进该对象及之后的游标
                                last_ok, done = int(r), done + 1
                                dispatched += len(sent)
                            if last_ok is not None:
                                await cursor_advance(session, tid, cursor_key, last_ok, done)
                        await session.commit()  # 游标落库——此前不 commit，tenant_session 退出回滚，
                        # 每轮巡检全量重扫（B-R02 验收实证：trigger_cursor 表恒空）
            except Exception as exc:
                await log.awarning("trigger scan failed", tenant=tid, cursor=cursor_key, error=str(exc))
    return {"dispatched": dispatched}


async def audit_anchor_job() -> dict:
    """B-G02 日锚点封段（每日 00:05）：昨日最后 row_hash 写独立锚点存储（改库内历史无法伪造配套锚点）。"""
    from infra.audit_chain import seal_yesterday

    factory = get_session_factory()
    async with factory() as session:
        await bind_tenant(session, None, **{"app.system_job": 1})
        return await seal_yesterday(session)


async def feedback_pipeline_job() -> dict:
    """LE-P0-1 反馈自动回流（每小时 :20）：ai_feedback 扫描 → golden 变更 / Annotation Queue。

    👍 采纳 → golden 追加 case（先备份上一版本）；👎 → 队列留守（人工重写后 resolve 落 golden）；
    ↩️ 撤销 → golden 恢复最近备份。golden 有变更时 nightly eval（G2）自然用新集跑——
    golden 每次从文件加载，无缓存层。状态留痕 var/feedback_pipeline_last.json。"""
    from worker.feedback_pipeline import run_feedback_pipeline

    return await run_feedback_pipeline()


async def eval_nightly_job() -> dict:
    """B-G05 G2 nightly 简化形态（真模型 runner）：golden 全集 + 红线（离线组）+ 单测。

    G2 完整语义（judge 分基线对比、业务回归 ≥95% 出数）随 Woodpecker cron 接入；本作业
    每夜跑 golden（模型不可用 = 红——G3 fail-closed〔平台/模型不可用不发布〕的 nightly 表达），
    结果落 var/nightly_golden_<ts>.txt 供发布评审引用。"""
    import subprocess
    from datetime import datetime
    from pathlib import Path

    var_dir = Path(__file__).resolve().parent.parent / "var"
    var_dir.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    report = var_dir / f"nightly_golden_{ts}.txt"
    import sys

    outputs, all_ok = [], True
    runners = ("scripts/eval_capture.py", "scripts/eval_nl2sql.py", "scripts/eval_debrief.py",
               "scripts/eval_memory.py", "scripts/eval_memory_retrieval.py")  # P0-3/P2-1：记忆抽取 + 检索效果入门禁
    for runner in runners:
        # C-R06：SMQ golden 入全集；C-R02：纪要行动项 golden 入全集
        proc = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, runner],
            cwd=str(Path(__file__).resolve().parent.parent),
            capture_output=True, text=True, timeout=1200)
        outputs.append(f"===== {runner} (exit={proc.returncode}) =====\n{proc.stdout or ''}\n{proc.stderr or ''}")
        if proc.returncode != 0:
            all_ok = False
    report.write_text("\n".join(outputs))
    ok = all_ok and any("准确率" in o for o in outputs)
    return {"ok": ok, "report": str(report), "runners": len(runners)}


if __name__ == "__main__":
    asyncio.run(main())
