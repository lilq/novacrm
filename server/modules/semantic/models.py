"""语义层模型（B-R07，〔K12〕）：指标 / 维度 / 术语三表——AI 只读，口径由人定义并评审。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import ARRAY, BigInteger, Index, Integer, JSON, SmallInteger, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import Base, AuditMixin, TenantMixin


class SemanticMetric(Base, TenantMixin, AuditMixin):
    """指标口径（formula_sql 人配、AI 只读；同视图列唯一生效——uq_active 部分唯一索引）。"""

    __tablename__ = "semantic_metric"
    __table_args__ = (
        Index("uq_semantic_metric_active", "tenant_id", "view_name", "column_name",
              unique=True, postgresql_where=text("status = 1 AND deleted_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    view_name: Mapped[str] = mapped_column(String(64), nullable=False)
    column_name: Mapped[str] = mapped_column(String(64), nullable=False)
    formula_sql: Mapped[str | None] = mapped_column(Text, nullable=True)  # 人配；AI 只读
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 0草稿/1生效
    updater_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 迁移有、ORM 曾漏（2026-11-27 对齐）
    # maker-checker 暂存（j2a7c4e9b5d1）：published 行修改先存 pending_change、pending_by 记提交人，
    # 另一人确认（review_metric approve）才落正式列——2026-11-28 核查修复方向倒置
    pending_change: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    pending_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class SemanticDim(Base, TenantMixin, AuditMixin):
    """维度口径（枚举值→含义映射，如 stage_code 的六态）。"""

    __tablename__ = "semantic_dim"
    __table_args__ = (
        Index("uq_semantic_dim_active", "tenant_id", "view_name", "column_name",
              unique=True, postgresql_where=text("status = 1 AND deleted_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    view_name: Mapped[str] = mapped_column(String(64), nullable=False)
    column_name: Mapped[str] = mapped_column(String(64), nullable=False)
    values_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    description: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    updater_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 迁移有、ORM 曾漏（2026-11-27 对齐）


class SemanticTerm(Base, TenantMixin, AuditMixin):
    """业务术语 → 指标/维度映射（同义词表；问数问题归一用）。"""

    __tablename__ = "semantic_term"
    __table_args__ = (Index("ix_semantic_term_term", "tenant_id", "name"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    target_id: Mapped[int] = mapped_column(BigInteger, nullable=False)  # metric/dim id
    # 迁移 e9c2b7d4a8f3 落的是 text[]（此前 ORM 误标 JSON——写入即 DatatypeMismatch；2026-11-27 修正对齐）
    synonyms: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    description: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    # view_name/updater_id 迁移落库而 ORM 漏列（2026-11-27 漂移修正：写入 NotNullViolation 复现）
    view_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    updater_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
