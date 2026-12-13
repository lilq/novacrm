"""批量复核 ORM（AI_INSIGHT_GOVERNANCE_DESIGN §4.5/§7）。

用途：采集条目、抽取字段、知识文档、报告外发章节的「清单式人工确认」。
稳定 item_key 保证重跑幂等；部分批准只提交已决策项。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, Index, Integer, JSON, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class AiReviewBatch(Base, TenantMixin, AuditMixin):
    __tablename__ = "ai_review_batch"
    __table_args__ = (
        Index("ix_ai_review_batch_kind", "tenant_id", "kind", "status", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class AiReviewItem(Base, TenantMixin, AuditMixin):
    __tablename__ = "ai_review_item"
    __table_args__ = (
        Index("uq_ai_review_item_key", "tenant_id", "batch_id", "item_key",
              unique=True, postgresql_where=text("deleted_at IS NULL")),
        Index("ix_ai_review_item_decision", "tenant_id", "batch_id", "decision"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    batch_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    item_key: Mapped[str] = mapped_column(String(64), nullable=False)
    item_type: Mapped[str] = mapped_column(String(32), nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    recommended_action: Mapped[str | None] = mapped_column(String(16), nullable=True)
    risk: Mapped[str | None] = mapped_column(String(16), nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    decision: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    decided_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    base_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
