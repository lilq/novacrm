"""CC16 任务板调度作业：租约过期回收（逐租户，`ff_agent_task_board` 门控）。

为什么单独成文件：`scheduler/main.py` 已接近文件大小棘轮上限；作业函数与注册同处，
与 `runlog_jobs.py` 的既有拆分口径一致。租约回收只把「认领后失联」的任务放回队列，
不改变重试次数（次数由 `fail` 的指数退避与上限 3 次承担）。
"""
from __future__ import annotations

from sqlalchemy import select

from infra.log import get_logger

log = get_logger("scheduler.board")


async def _active_tenant_ids() -> list[int]:
    from infra.db import get_session_factory
    from modules.identity.models import SysTenant

    async with get_session_factory()() as session:
        rows = (await session.execute(
            select(SysTenant.id).where(SysTenant.status != 4).order_by(SysTenant.id))).scalars().all()
    return [int(t) for t in rows]


async def board_reap_job() -> dict:
    """租约过期回收（每 5 分钟）：claimed/running 且 lease_until 已过 → queued 并留事件。"""
    from ai.team.board import reap_expired
    from infra.db import tenant_session
    from modules.identity.service import is_flag_on

    total = 0
    for tid in await _active_tenant_ids():
        if not await is_flag_on(tid, "ff_agent_task_board"):
            continue
        async with tenant_session(tid) as session:
            total += await reap_expired(session, tid)
            await session.commit()
    if total:
        log.info("agent task board reaped", count=total)
    return {"reaped": total}


async def board_dispatch_job() -> dict:
    """认领任务板里的触发器任务并投递到 taskiq（`ff_agent_task_board=on` 时触发通道走板）。"""
    from ai.team.board import claim, complete, fail
    from api.trigger_bridge import dispatch_card
    from infra.db import tenant_session
    from modules.identity.service import is_flag_on

    dispatched, failed = 0, 0
    for tid in await _active_tenant_ids():
        if not await is_flag_on(tid, "ff_agent_task_board"):
            continue
        for _ in range(10):  # 每轮最多 10 张，避免单租户饿死其他租户
            async with tenant_session(tid) as session:
                task = await claim(session, tenant_id=tid, agent_id="scheduler-board",
                                   lease_s=120, kind="trigger")
                await session.commit()
            if not task:
                break
            card = (task.get("payload") or {}).get("card") or {}
            try:
                await dispatch_card(tid, card)
            except Exception as exc:  # noqa: BLE001 —— 失败重投（指数退避，3 次后 failed）
                async with tenant_session(tid) as session:
                    await fail(session, tenant_id=tid, task_id=int(task["id"]),
                               agent_id="scheduler-board", error=f"dispatch: {exc}"[:200])
                    await session.commit()
                failed += 1
                continue
            async with tenant_session(tid) as session:
                await complete(session, tenant_id=tid, task_id=int(task["id"]),
                               agent_id="scheduler-board",
                               result={"digest": str(task.get("task_key"))})
                await session.commit()
            dispatched += 1
    if dispatched or failed:
        log.info("agent task board dispatched", dispatched=dispatched, failed=failed)
    return {"dispatched": dispatched, "failed": failed}


def register(scheduler) -> None:
    """注册任务板作业（scheduler/main.py 引用）。"""
    from apscheduler.triggers.interval import IntervalTrigger

    scheduler.add_job(  # CC16：租约过期回收（每 5 分钟；与 run_rearm 同频）
        board_reap_job,
        IntervalTrigger(minutes=5),
        max_instances=1, coalesce=True,
    )
    scheduler.add_job(  # CC16：触发器任务派发（每 30 秒；板关闭时任务空转）
        board_dispatch_job,
        IntervalTrigger(seconds=30),
        max_instances=1, coalesce=True,
    )


__all__ = ["board_reap_job", "board_dispatch_job", "register"]
