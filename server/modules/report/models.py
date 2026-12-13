"""报告制品 ORM（AI_INSIGHT_GOVERNANCE_DESIGN §4.1/§7）。

口径：
- 事实包、报告、版本、发布尝试分开存；报告不再覆盖 `ai_derived`；
- 报告正文与事实包解耦：revision 引用 fact_bundle，可基于历史事实包重生成；
- 发布尝试按渠道记录，idempotency_key 只约束「成功」一条（failed 可多条，便于重试审计）。
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, Index, Integer, JSON, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin, utcnow


class AiFactBundle(Base, TenantMixin, AuditMixin):
    """事实包快照（确定性聚合结果 + 数据质量 + 口径）。"""

    __tablename__ = "ai_fact_bundle"
    __table_args__ = (
        Index("ix_ai_fact_bundle_period", "tenant_id", "kind", "period_start", "period_end"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    payload_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    data_quality: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class AiReport(Base, TenantMixin, AuditMixin):
    """报告主表（同一租户/类型/周期唯一 active 报告）。"""

    __tablename__ = "ai_report"
    __table_args__ = (
        Index("uq_ai_report_active", "tenant_id", "kind", "period_start", "period_end",
              unique=True, postgresql_where=text("deleted_at IS NULL")),
        Index("ix_ai_report_period", "tenant_id", "kind", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    current_revision_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    latest_published_revision_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    approved_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AiReportRevision(Base, TenantMixin, AuditMixin):
    """报告版本（不可变；version 为 TenantMixin 乐观锁，revision_no 为业务版本号）。"""

    __tablename__ = "ai_report_revision"
    __table_args__ = (
        Index("uq_ai_report_revision_no", "tenant_id", "report_id", "revision_no", unique=True),
        Index("ix_ai_report_revision_report", "tenant_id", "report_id", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    report_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    content_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    content_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    fact_bundle_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    generated_by: Mapped[str] = mapped_column(String(16), nullable=False, default="llm")
    skill_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    skill_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    degraded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    degraded_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class AiReportPublishAttempt(Base):
    """发布尝试（不可变；同一 idempotency_key 至多一条 sent）。"""

    __tablename__ = "ai_report_publish_attempt"
    __table_args__ = (
        Index("uq_ai_report_publish_attempt_sent", "tenant_id", "idempotency_key",
              unique=True, postgresql_where=text("status = 'sent'")),
        Index("ix_ai_report_publish_attempt_key", "tenant_id", "idempotency_key", "attempted_at"),
        Index("ix_ai_report_publish_attempt_report", "tenant_id", "report_id", "revision_id", "channel"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    report_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    revision_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AiReportRenderMetric(Base, TenantMixin, AuditMixin):
    """报告渲染指标（可选：渠道裁剪/字数/耗时；不存正文）。"""

    __tablename__ = "ai_report_render_metric"
    __table_args__ = (
        Index("ix_ai_report_render_metric_report", "tenant_id", "report_id", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    report_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    revision_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    degraded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
