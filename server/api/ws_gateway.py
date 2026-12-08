"""WebSocket 网关（TECH §7〔T13〕）：Valkey pub/sub 扇出 + Stream 24h 补发。

口径：
- 连接鉴权后按 membership 订阅 `ws:{tenant_id}:{user_id}`
- 每个事件带单调 event_id；重连携带 last_event_id 从 Valkey Stream 补发
- WS 建连 <2s 是 I0 验收项（BUILD_ITERATIONS §3）
- 发布入口下沉 infra/events.py（模块层复用同一 key 口径），本文件只承载 WS 会话
"""

from __future__ import annotations

import asyncio
import json

from fastapi import WebSocket, WebSocketDisconnect

from infra.cache import get_valkey
from infra.events import channel_key, publish_event, stream_key  # noqa: F401  # 兼容旧 import
from infra.log import get_logger

log = get_logger("ws")

STREAM_TTL = 24 * 3600  # TECH §7：Valkey Stream 保留 24h


def _redact_qparams(params) -> dict:
    """日志脱敏：`token` 属凭据，入日志等于把 15 分钟有效令牌写到磁盘/采集端。"""
    out = dict(params)
    for key in ("token", "access_token", "refresh_token"):
        if key in out:
            out[key] = "***"
    return out


async def ws_endpoint(ws: WebSocket, auth_fn) -> None:
    """WS 会话：鉴权 → 订阅 pub/sub → 补发 → 收发循环。"""
    log.info("ws handshake", path=str(ws.url.path), qparams=_redact_qparams(ws.query_params))
    try:
        # FastAPI 参数注入不便，这里直接读 header/query
        payload, tenant_id = await auth_fn(ws, ws.query_params.get("X-Tenant-Id") or ws.headers.get("x-tenant-id"))
    except Exception as exc:
        import traceback

        traceback.print_exc()  # fail-closed 排障：鉴权失败必须可归因（生产日志走 structlog）
        log.warning("ws auth failed", error=str(exc), qparams=_redact_qparams(ws.query_params))
        await ws.close(code=4401)
        return

    user_id = int(payload["sub"])
    # 子协议回显：客户端以 ["nova.v1", "nova.bearer.<jwt>"] 建连时，服务端必须选一个它支持的
    requested = ws.scope.get("subprotocols") or []
    await ws.accept(subprotocol="nova.v1" if "nova.v1" in requested else None)
    v = get_valkey()
    pubsub = v.pubsub()
    await pubsub.subscribe(channel_key(tenant_id, user_id))
    last_event_id = ws.query_params.get("last_event_id")

    # 补发（TECH §7：断线重连不丢卡片；超出保留期全量刷新由客户端判断）
    if last_event_id:
        entries = await v.xrange(stream_key(tenant_id, user_id), min=f"({last_event_id}", max="+")
        for _eid, data in entries:
            await ws.send_text(data["e"].decode() if isinstance(data["e"], bytes) else data["e"])

    stop = asyncio.Event()

    async def reader():
        try:
            while not stop.is_set():
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if message and message.get("type") == "message":
                    body = message["data"]
                    await ws.send_text(body.decode() if isinstance(body, bytes) else body)
        except Exception:
            stop.set()

    async def pinger():
        try:
            while not stop.is_set():
                await asyncio.sleep(20)
                await ws.send_text(json.dumps({"type": "ping", "ts": asyncio.get_event_loop().time()}))
        except Exception:
            stop.set()

    reader_task = asyncio.create_task(reader())
    pinger_task = asyncio.create_task(pinger())
    try:
        while True:
            await ws.receive_text()  # 客户端消息：I0 只支持 pong/close
    except WebSocketDisconnect:
        pass
    finally:
        stop.set()
        for t in (reader_task, pinger_task):
            t.cancel()
        await pubsub.unsubscribe(channel_key(tenant_id, user_id))
        await pubsub.aclose()
