"""HM11 三通道投递（AI_HARNESS_MIGRATION_DESIGN §5.1，dsh followup/steer/inject 同构）。

- **steer**（改变走向）：在最近 step 边界插入的用户消息——multi_step 循环每轮开工前 drain，
  追加为 user 消息影响当前任务走向；
- **inject**（补充背景，不唤醒）：系统注释入——只进后续装配，不触发新 turn；
- followup = 既有 /ai/copilot/chat 新受理（无需新机制）。

通道语义：Valkey list per session（TTL 1h，无消费者自动回收）；steer/inject 是
**会话级**通道——单轮 stream_chat_reply 的排队消息在下一轮受理生效（诚实口径：
单轮生成无 step 边界可停靠）。缓存故障降级为空通道（业务不受阻）。
"""
from __future__ import annotations

from .cache import get_valkey
from .log import get_logger

log = get_logger("session_channels")

CHANNEL_TTL_S = 3600
MAX_PENDING = 20  # 每通道积压上限（防无界堆叠）


def _key(tenant_id: int, session_id: str, kind: str) -> str:
    return f"sess:{kind}:{int(tenant_id)}:{session_id}"


async def push(tenant_id: int, session_id: str, kind: str, text: str) -> bool:
    """投递消息到通道（kind ∈ steer|inject）；溢出丢弃最旧（MAX_PENDING）。"""
    if (text or "").strip() == "":
        return False
    try:
        v = get_valkey()
        key = _key(tenant_id, session_id, kind)
        n = int(await v.rpush(key, (text or "")[:4000]))
        await v.expire(key, CHANNEL_TTL_S)
        while n > MAX_PENDING:
            await v.lpop(key)
            n -= 1
        return True
    except Exception as exc:  # noqa: BLE001 — 通道故障降级（业务不受阻）
        await log.awarning("channel push degraded", kind=kind, error=str(exc))
        return False


async def drain(tenant_id: int, session_id: str, kind: str) -> list[str]:
    """取走通道内全部待处理消息（LPOP 到空；缓存故障降级为空列表）。"""
    out: list[str] = []
    try:
        v = get_valkey()
        key = _key(tenant_id, session_id, kind)
        while True:
            item = await v.lpop(key)
            if not item:
                break
            out.append(str(item))
            if len(out) >= MAX_PENDING:
                break
    except Exception as exc:  # noqa: BLE001
        await log.awarning("channel drain degraded", kind=kind, error=str(exc))
    return out


__all__ = ["CHANNEL_TTL_S", "MAX_PENDING", "drain", "push"]
