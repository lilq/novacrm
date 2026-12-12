"""EV9 分布式租约 + fencing token（self-evolving-agent-harness 对标；Kleppmann DDIA 口径）。

对标：`recovery_resume.py:1-9`——SQLite lease + fence，**不确定派发绝不重发**。

问题：scheduler 多实例部署时，旧实例未死透（网络分区/长 GC）可能与新实例并发执行同一
批次——「公海回收」「到期预警」类任务重复执行会产生用户可感知的重复通知/动作。
机制：
- 租约：Valkey `SET NX EX` CAS 抢占，TTL 续约；崩溃后租约自然过期，新实例接管；
- fencing token：每次 acquire 时 `INCR`（单调递增），**旧实例的持久化动作带旧 fence 会被
  拒绝**——租约只防「同时持有」，fence 才防「旧持有者迟到写入」。

使用方式：

    async with acquire_lease("job:rules", ttl_s=900) as lease:
        if lease is None:
            return  # 他实例持有，本实例跳过
        for tid in tenants:
            if not lease.check():      # 续约失败（已被接管）→ 立即自杀不再写
                break
            ...
"""
from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from .cache import get_valkey
from .log import get_logger

log = get_logger("lease")

LEASE_PREFIX = "nova:lease:"
FENCE_PREFIX = "nova:lease_fence:"
DEFAULT_TTL_S = 900


class Lease:
    """一次持有的租约句柄：fence 单调递增；check() 失败 = 已被接管，调用方必须停止写入。"""

    def __init__(self, key: str, token: str, fence: int, ttl_s: int) -> None:
        self.key = key
        self.token = token
        self.fence = fence
        self._ttl_s = ttl_s

    async def renew(self) -> bool:
        """续约（只允许持有者本人：token 不匹配不续）。"""
        v = get_valkey()
        # Lua 保证「token 匹配才续」的原子性（GET+EXPIRE 非原子的中间态会放走旧持有者）
        lua = """
        local t = redis.call('GET', KEYS[1])
        if t == ARGV[1] then
            redis.call('EXPIRE', KEYS[1], ARGV[2])
            return 1
        end
        return 0
        """
        try:
            return bool(await v.eval(lua, 1, LEASE_PREFIX + self.key, self.token, self._ttl_s))
        except Exception as exc:  # noqa: BLE001 —— 缓存不可用按「失去租约」处理（fail-closed）
            await log.awarning("lease renew failed", key=self.key, error=str(exc))
            return False

    async def check(self) -> bool:
        """fence 存活检查：续约失败即 False（旧实例自杀，不再产生任何持久化动作）。"""
        return await self.renew()

    async def release(self) -> None:
        try:
            v = get_valkey()
            lua = """
            local t = redis.call('GET', KEYS[1])
            if t == ARGV[1] then
                return redis.call('DEL', KEYS[1])
            end
            return 0
            """
            await v.eval(lua, 1, LEASE_PREFIX + self.key, self.token)
        except Exception as exc:  # noqa: BLE001,S110 —— 释放失败随 TTL 自然过期，留日志便于排障
            await log.awarning("lease release failed", key=self.key, error=str(exc))


@asynccontextmanager
async def acquire_lease(key: str, *, ttl_s: int = DEFAULT_TTL_S) -> AsyncIterator[Lease | None]:
    """抢占租约；失败 yield None（调用方跳过本轮，绝不重发——harness 语义）。"""
    v = get_valkey()
    token = secrets.token_hex(16)
    try:
        acquired = await v.set(LEASE_PREFIX + key, token, nx=True, ex=ttl_s)
    except Exception as exc:  # noqa: BLE001 —— 缓存不可用时不抢跑：宁可本轮空转（fail-closed）
        await log.awarning("lease acquire failed", key=key, error=str(exc))
        yield None
        return
    if not acquired:
        yield None
        return
    try:
        fence = int(await v.incr(FENCE_PREFIX + key))
    except Exception:  # noqa: BLE001 —— fence 计数失败：租约仍有效但无 fencing 保护，如实标记
        fence = 0
    lease = Lease(key, token, fence, ttl_s)
    try:
        yield lease
    finally:
        await lease.release()


__all__ = ["DEFAULT_TTL_S", "Lease", "acquire_lease"]
