"""Valkey 客户端（Redis 协议兼容，TECH 〔T61〕）：会话/限流/配额。"""

from __future__ import annotations

from redis.asyncio import Redis

from .config import get_settings

_client: Redis | None = None


def get_valkey() -> Redis:
    global _client
    if _client is None:
        # socket 超时必设：valkey 不可达时快速失败进各调用点的降级分支，
        # 而不是让请求线程挂在默认 connect 超时上（WSL 实测未监听端口会黑洞到 ~5s）
        _client = Redis.from_url(get_settings().valkey_url, decode_responses=True,
                                 socket_connect_timeout=2, socket_timeout=2)
    return _client


async def close_valkey() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
    _client = None
