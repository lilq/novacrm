"""MCP 数据模型（V3-P1-7）。

- ai_mcp_server：平台预审清单（无 tenant_id，平台管理面写入，不进 RLS）
- ai_mcp_tenant_grant：租户授权 + OAuth/consent/健康状态（进 RLS）
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import ARRAY, JSON, BigInteger, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import Base


class AiMcpServer(Base):
    __tablename__ = "ai_mcp_server"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    endpoint_url: Mapped[str] = mapped_column(String(512), nullable=False)
    transport: Mapped[str] = mapped_column(String(32), nullable=False, default="streamable_http")
    fingerprint_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    scope: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    allowed_tools: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="approved")
    quarantine_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    behavior_canary_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reviewer_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

# ai_mcp_tenant_grant 是 v1 窄表（无 TenantMixin 全列）——授权/consent/健康用 SQL text 读写，
# 不建 ORM 映射，避免 schema 漂移机检把 ORM 多出的治理列误报为缺列。
