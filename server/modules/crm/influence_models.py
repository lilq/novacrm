"""联系人影响力派生 ORM（AI_INSIGHT_GOVERNANCE_DESIGN §4.8）。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, Index, Integer, JSON, String, text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class CrmContactInfluence(Base, TenantMixin, AuditMixin):
    __tablename__ = "crm_contact_influence"
    __table_args__ = (
        Index("uq_crm_contact_influence_active", "tenant_id", "customer_id", "contact_id",
              unique=True, postgresql_where=text("deleted_at IS NULL")),
        Index("ix_crm_contact_influence_rank", "tenant_id", "customer_id", "rank"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    contact_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    components: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    reasons: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    rank: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    share: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    rank_version: Mapped[str] = mapped_column(String(32), nullable=False)
