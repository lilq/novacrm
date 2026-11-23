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
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select

from infra.config import get_settings
from infra.db import get_session_factory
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


async def retry_pending_file_jobs() -> int:
    """挂起的语音转写定时重试（I6）：ASR 不可用时任务记 pending_asr——「挂起」不能等于「永久丢失」。

    只重试 status=pending 且 attempts < ASR_MAX_ATTEMPTS 的文件；running/failed/终态不碰。
    独立容器运行的本进程不写业务表，只发现与入队（与规则作业同口径）。
    """
    from sqlalchemy import cast
    from sqlalchemy.dialects.postgresql import JSONB

    from modules.kb.models import SysFile
    from worker.main import transcribe_voice

    factory = get_session_factory()
    async with factory() as session:
        rows = (await session.execute(
            select(SysFile.id, SysFile.tenant_id, SysFile.scan_detail).where(
                SysFile.purpose == "voice",
                cast(SysFile.scan_detail, JSONB)["asr"]["status"].astext == "pending")
        )).all()
    n = 0
    for fid, tid, detail in rows:
        asr = (detail or {}).get("asr") or {}
        if int(asr.get("attempts") or 0) >= ASR_MAX_ATTEMPTS:
            continue  # 多次仍不可用：不再自动重试，等人工处理（巡检可见）
        await transcribe_voice.kiq(int(tid), str(fid), asr.get("ref_type"), asr.get("ref_id"))
        n += 1
    if n:
        log.info("pending asr jobs re-enqueued", files=n)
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
    log.info("scheduler started", interval_min=RULES_INTERVAL_MIN, first_run_in_s=FIRST_RUN_DELAY_S,
             pending_jobs_interval_min=PENDING_JOBS_INTERVAL_MIN)

    await stop_event.wait()
    scheduler.shutdown(wait=False)
    log.info("scheduler stopped")


if __name__ == "__main__":
    asyncio.run(main())
