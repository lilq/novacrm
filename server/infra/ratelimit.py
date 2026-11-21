"""限流：Valkey 令牌桶（SECURITY §4.2〔T106〕；自研不引 slowapi）。

I0 单维（按 membership/user）；I8 扩三维。429 + Retry-After 由调用方转换。
"""

from __future__ import annotations

import time

from .cache import get_valkey


async def allow(key: str, rate_per_min: int = 60, burst: int | None = None) -> tuple[bool, int]:
    """令牌桶。返回 (是否放行, 建议重试秒数)。键空间：rl:{key}。"""
    v = get_valkey()
    burst = burst or rate_per_min
    now = time.time()
    bucket_key = f"rl:{key}"
    # 简化令牌桶：滑动窗口计数（I0 单维足够；I8 换三维令牌桶）
    window_start = await v.hget(bucket_key, "win")
    count = await v.hget(bucket_key, "n")
    if window_start is None or count is None or now - float(window_start) > 60:
        async with v.pipeline(transaction=True) as pipe:
            pipe.hset(bucket_key, mapping={"win": now, "n": 1})
            pipe.expire(bucket_key, 120)
            await pipe.execute()
        return True, 0
    n = int(count)
    if n >= rate_per_min:
        retry_after = max(1, int(61 - (now - float(window_start))))
        return False, retry_after
    await v.hincrby(bucket_key, "n", 1)
    return True, 0
