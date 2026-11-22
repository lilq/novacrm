"""事务性 outbox（TECH 〔T20〕）：domain_events 表 ORM。

跨域共享：ai/（ai.capture.proposed）、rules/（后续触发器）、业务写入同事务落库；
dispatcher 轮询投递，消费方按 id 幂等。放 infra/（而非 modules/ai_support）的原因：
它是消息基础设施（同 db/cache/queue 一类），ai/ 与 rules/ 都要写——放任何一侧
都会造成跨域反向依赖（2026-11-22 check_architecture 红灯修复）。
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, JSON, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import Base


class DomainEvent(Base):
    """事务性 outbox（TECH 〔T20〕）：业务写入与事件同事务落库；dispatcher 轮询投递，消费方按 id 幂等。"""

    __tablename__ = "domain_events"
    __table_args__ = (Index("ix_domain_events_dispatch", "dispatched_at", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    actor: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_type: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    payload_ref: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
