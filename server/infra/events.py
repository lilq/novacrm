"""事件发布（TECH §7〔T13〕/〔T20〕）：Valkey Stream（24h 补发）+ pub/sub（在线扇出）。

放在 infra/（而非 api/ws_gateway）的原因：业务模块（modules/rules）也要发事件——
模块层 import api/ 是反向依赖；ws/ 只消费 domain_events，真正的实时通道载体在此。
api/ws_gateway 复用同一组 key 与 publish_event，保证 key 口径一处定义。
"""

from __future__ import annotations

import json

from infra.cache import get_valkey
from infra.log import get_logger

log = get_logger("events")

STREAM_TTL = 24 * 3600  # TECH §7：Valkey Stream 保留 24h


def stream_key(tenant_id: int, user_id: int) -> str:
    return f"ws:stream:{tenant_id}:{user_id}"


def channel_key(tenant_id: int, user_id: int) -> str:
    return f"ws:chan:{tenant_id}:{user_id}"


async def publish_event(tenant_id: int, user_id: int, event_type: str, payload: dict) -> str:
    """业务侧事件发布入口：写 Stream（补发用）+ pub/sub（在线扇出）。返回 Stream entry id（单调）。"""
    v = get_valkey()
    event_id = await v.xadd(
        stream_key(tenant_id, user_id),
        {"e": json.dumps({"type": event_type, **payload}, ensure_ascii=False, default=str)},
    )
    entry_id = event_id.decode() if isinstance(event_id, bytes) else str(event_id)
    await v.expire(stream_key(tenant_id, user_id), STREAM_TTL)
    await v.publish(
        channel_key(tenant_id, user_id),
        json.dumps({"event_id": entry_id, "type": event_type, **payload}, ensure_ascii=False, default=str),
    )
    return entry_id
