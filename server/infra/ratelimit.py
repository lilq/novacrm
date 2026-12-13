"""限流：Valkey 固定窗口计数器（SECURITY §4.2；自研不引 slowapi）。

原子性：旧实现 `HGET → HINCRBY` 两步非原子，并发请求可同时读到旧计数而整体放行（超卖）。
改为 `INCR` + 首次设置过期（Redis 单命令原子），窗口键按分钟分隔，天然滚动过期。

维度：调用方拼 key（登录=账号 + IP；注册=IP；写操作=成员/工具令牌）。
键空间：rl:{key}:{minute}。
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import AsyncIterator

from .cache import get_valkey
from .log import get_logger

log = get_logger("ratelimit")

# SECURITY §4.2：每租户并发导出 = 2；单文件行/页上限在业务侧（export.max_rows）。
EXPORT_CONCURRENCY = 2
_EXPORT_SLOT_TTL = 300  # 进程崩溃后自动回收槽位，避免租户被永久判定为「导出中」


def write_scope(path: str) -> str:
    """写操作限流的作用域：按资源前缀（每成员每工具令牌桶），而非整站一个桶。"""
    parts = [p for p in path.split("/") if p]
    # /api/v1/{resource}/... → resource；/api/v1/ai/{tool}/... → ai/{tool}
    if len(parts) >= 3:
        return "/".join(parts[2:4]) if parts[2] == "ai" and len(parts) >= 4 else parts[2]
    return "root"


async def acquire_export_slot(tenant_id: int, limit: int = EXPORT_CONCURRENCY) -> bool | None:
    """获取导出并发槽：True=已占槽 / False=已满 / None=缓存不可用（降级放行，不占槽）。

    降级必须返回 None 而不是 True——否则 release 会对从未 INCR 的键执行 DECR，
    留下 -1 且无 TTL 的脏计数。
    """
    key = f"export_slots:{int(tenant_id)}"
    try:
        v = get_valkey()
        n = int(await v.incr(key))
        if n == 1:
            await v.expire(key, _EXPORT_SLOT_TTL)
        if n > max(1, int(limit)):
            await v.decr(key)
            from .metrics import SECURITY_CONTROL_REJECTS

            SECURITY_CONTROL_REJECTS.inc("export_concurrency")
            return False
        return True
    except Exception as exc:  # noqa: BLE001 — 限流依赖故障不得让导出整体不可用
        log.warning("export slot acquire degraded", error=str(exc))
        return None


async def release_export_slot(tenant_id: int) -> None:
    try:
        await get_valkey().decr(f"export_slots:{int(tenant_id)}")
    except Exception:  # noqa: BLE001
        pass


@asynccontextmanager
async def export_guard(tenant_id: int, limit: int = EXPORT_CONCURRENCY) -> AsyncIterator[bool]:
    """导出并发闸：超出直接拒绝（调用方返回 429 EXPORT.BUSY + Retry-After）。

    yield True 表示允许（含降级），False 表示并发已满；只有真正占槽才释放。
    """
    acquired = await acquire_export_slot(tenant_id, limit)
    try:
        yield acquired is not False
    finally:
        if acquired is True:
            await release_export_slot(tenant_id)


async def allow(key: str, rate_per_min: int = 60, burst: int | None = None) -> tuple[bool, int]:
    """固定窗口计数。返回 (是否放行, 建议重试秒数)。

    burst 保留参数位（调用方历史口径）；当前窗口上限 = rate_per_min。
    """
    if rate_per_min <= 0:
        return True, 0
    limit = max(rate_per_min, int(burst or 0))
    now = int(time.time())
    bucket_key = f"rl:{key}:{now // 60}"
    v = get_valkey()
    n = int(await v.incr(bucket_key))
    if n == 1:
        await v.expire(bucket_key, 120)  # 跨窗口再保留一分钟，便于观察与排障
    if n > limit:
        return False, max(1, 60 - now % 60)
    return True, 0


# ── HM2 并行委派并发闸（AI_HARNESS_MIGRATION_DESIGN §4.2）────────────────────
# 语义与 export slot 同构：INCR→首获者 EXPIRE（崩溃自回收）→超限 DECR→故障降级 None。
# 三态 True/False/None 必须保留：None（降级放行）不能当 True 用，否则 release 会 DECR 出脏计数。
DELEGATE_SLOT_TTL = 600
DELEGATE_DEFAULT_CONCURRENCY = 4


async def acquire_delegate_slot(tenant_id: int, limit: int = DELEGATE_DEFAULT_CONCURRENCY) -> bool | None:
    """获取委派并发槽（每租户）：True=已占 / False=已满 / None=缓存不可用（降级放行）。"""
    key = f"deleg:slots:{int(tenant_id)}"
    try:
        v = get_valkey()
        n = int(await v.incr(key))
        if n == 1:
            await v.expire(key, DELEGATE_SLOT_TTL)
        if n > max(1, int(limit)):
            await v.decr(key)
            from .metrics import SECURITY_CONTROL_REJECTS

            SECURITY_CONTROL_REJECTS.inc("delegate_concurrency")
            return False
        return True
    except Exception as exc:  # noqa: BLE001 — 缓存故障不得让委派整体不可用
        log.warning("delegate slot acquire degraded", error=str(exc))
        return None


async def release_delegate_slot(tenant_id: int) -> None:
    try:
        await get_valkey().decr(f"deleg:slots:{int(tenant_id)}")
    except Exception:  # noqa: BLE001
        pass


@asynccontextmanager
async def delegate_slot_guard(tenant_id: int, limit: int = DELEGATE_DEFAULT_CONCURRENCY) -> AsyncIterator[bool]:
    """委派并发闸上下文：yield True 允许（含降级）/ False 已满；只有真占槽才释放。"""
    acquired = await acquire_delegate_slot(tenant_id, limit)
    try:
        yield acquired is not False
    finally:
        if acquired is True:
            await release_delegate_slot(tenant_id)


async def mark_delegate_cancel(child_run_id: int, ttl_s: int = 600) -> bool:
    """标记委派子任务取消（HM2 agent_interrupt）：Valkey 标记 + TTL；故障降级 False。"""
    try:
        await get_valkey().set(f"deleg:cancel:{int(child_run_id)}", "1", ex=ttl_s)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("delegate cancel mark degraded", error=str(exc))
        return False


async def is_delegate_cancelled(child_run_id: int) -> bool:
    try:
        return bool(await get_valkey().get(f"deleg:cancel:{int(child_run_id)}"))
    except Exception:  # noqa: BLE001
        return False
