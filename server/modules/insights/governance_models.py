"""洞察治理附属 ORM（AI_INSIGHT_GOVERNANCE_DESIGN §4.9/§4.10）。

- AiContentProvenance：AI 草稿 → 人工终稿的溯源（改写率/复核负担）。
- AiDecisionLedger：人工改判台账（接入 EV6/EV7）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Index, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class AiContentProvenance(Base, TenantMixin, AuditMixin):
    __tablename__ = "ai_content_provenance"
    __table_args__ = (
        Index("ix_ai_content_provenance_obj", "tenant_id", "obj_type", "obj_id", "field_name"),
        Index("ix_ai_content_provenance_run", "tenant_id", "run_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    obj_type: Mapped[str] = mapped_column(String(64), nullable=False)
    obj_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    field_name: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ai_generated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    human_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    edit_distance: Mapped[int | None] = mapped_column(Integer, nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    skill_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    skill_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)


class AiDecisionLedger(Base, TenantMixin, AuditMixin):
    __tablename__ = "ai_decision_ledger"
    __table_args__ = (
        Index("ix_ai_decision_ledger_obj", "tenant_id", "obj_type", "obj_id", "kind"),
        Index("ix_ai_decision_ledger_expire", "tenant_id", "expires_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    obj_type: Mapped[str] = mapped_column(String(64), nullable=False)
    obj_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    ai_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    human_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    caveat: Mapped[str | None] = mapped_column(String(500), nullable=True)
    evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    decided_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    taxonomy_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    skill_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    skill_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
