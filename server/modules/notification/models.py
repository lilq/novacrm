"""通知域 ORM（TECH §6 notification；PRD §5.0.5 P0 站内信）。"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class Notification(Base, TenantMixin, AuditMixin):
    """站内信（收件人维度）：业务事件落一行 + WS 实时推送（infra.events）。

    category 词表（v1 最小集，随迭代扩充）：task_assigned / task_completed /
    pool_recalled（自动回收通知原负责人）/ pool_claimed（领取通知原负责人）/ system。
    """

    __tablename__ = "notification"
    __table_args__ = (
        Index("ix_notification_user", "tenant_id", "user_id", "id"),
        Index("ix_notification_unread", "tenant_id", "user_id", "read_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 收件人
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    ref: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {obj_type, obj_id} 跳转定位
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
