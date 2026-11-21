"""Valkey 客户端（Redis 协议兼容，TECH 〔T61〕）：会话/限流/配额。"""

from __future__ import annotations

from redis.asyncio import Redis

from .config import get_settings

_client: Redis | None = None


def get_valkey() -> Redis:
    global _client
    if _client is None:
        _client = Redis.from_url(get_settings().valkey_url, decode_responses=True)
    return _client


async def close_valkey() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
    _client = None
