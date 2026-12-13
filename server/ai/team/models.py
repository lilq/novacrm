"""CC16 Agent 任务板 ORM（ai_agent_task / ai_agent_task_event）。"""
from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Index, Integer, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class AiAgentTask(Base, TenantMixin, AuditMixin):
    __tablename__ = "ai_agent_task"
    __table_args__ = (
        Index("uq_ai_agent_task_key", "tenant_id", "task_key", unique=True),
        Index("ix_ai_agent_task_queue", "tenant_id", "status", "priority"),
        Index("ix_ai_agent_task_lease", "tenant_id", "status", "lease_until"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    task_key: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(64), nullable=False)
    skill_id: Mapped[str] = mapped_column(String(128), nullable=False)
    skill_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1")
    priority: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=5)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    deps: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    lease_owner: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sla_due: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    parent_task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class AiAgentTaskEvent(Base, TenantMixin, AuditMixin):
    __tablename__ = "ai_agent_task_event"
    __table_args__ = (
        Index("uq_ai_agent_task_event_seq", "task_id", "seq", unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    task_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


__all__ = ["AiAgentTask", "AiAgentTaskEvent"]
