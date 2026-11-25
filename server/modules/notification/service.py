"""通知域服务（I2 通知中心基础版）：站内信落库 + WS 实时推送。

口径（PRD §5.0.5 / TECH §7）：
- 业务事务内落 notification 行（与业务写入同事务，不丢）
- WS 推送经 infra/events.publish_event（Stream 24h 补发 + pub/sub 在线扇出）；
  推送失败不阻断业务（事务仍提交，重连后站内信兜底可见）
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from infra.events import publish_event
from infra.log import get_logger
from infra.snowflake import new_id
from .models import Notification

log = get_logger("notification")

# category 词表（封闭枚举，防各处自造）
CATEGORIES = ("task_assigned", "task_completed", "pool_recalled", "pool_claimed", "system",
              "ai_card")  # B-R02：触发器评估卡片（派生层产出+建议卡，永不直接写业务字段）


async def notify(
    session: AsyncSession,
    tenant_id: int,
    user_id: int,
    category: str,
    title: str,
    content: str | None = None,
    ref: dict | None = None,
    actor: tuple[int, str] | None = None,
) -> Notification:
    """落一行通知 + 实时推送；调用方在业务事务内调用（同事务提交）。"""
    if category not in CATEGORIES:
        raise ValueError(f"非法通知类型 {category}（词表 {CATEGORIES}）")
    uid, uname = actor or (0, "system")
    n = Notification(
        id=new_id(), tenant_id=tenant_id, user_id=user_id, category=category,
        title=title, content=content, ref=ref, actor_type=4, creator_id=uid, creator_name=uname,
    )
    session.add(n)
    await session.flush()
    try:
        await publish_event(tenant_id, user_id, "notification", {
            "notification_id": str(n.id), "category": category, "title": title, "content": content,
        })
    except Exception as exc:  # 推送失败不阻断业务写入
        await log.awarning("ws push failed", notification=str(n.id), error=str(exc))
    return n
