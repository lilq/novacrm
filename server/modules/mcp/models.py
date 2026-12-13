"""MCP 数据模型（V3-P1-7 + W3 T39 最小只读子集）。

- ai_mcp_server：平台预审清单（无 tenant_id，平台管理面写入，不进 RLS）
- ai_mcp_tenant_grant：租户授权 + OAuth/consent/健康状态（进 RLS）
- sys_oauth_client：对外 client 台账（W3 T39 预留表落库；无 tenant_id——与 ai_mcp_server
  同款平台资产口径：表本身不进 RLS，token 可按 secret_hash 全局定位；
  租户语义 = 请求头 X-Tenant-Id + subject_user_id 的 membership 实时校验，
  与站内 require_principal 的「JWT 绑定 user + 头选租户」同一安全模型）
- mcp_call_log：对外调用留痕（带 tenant_id → 进 RLS，按租户写入）
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import ARRAY, BigInteger, Boolean, DateTime, Integer, SmallInteger, String, Text, UniqueConstraint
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


class SysOauthClient(Base):
    """对外 MCP client 台账（W3 T39；TOOLS §12 治理：sha256 存 hash、scope 闭集、限速维度）。

    窄表（无 TenantMixin）——schema 漂移机检按 ORM↔DB 一一对应（ai_mcp_server 同款先例）。
    """

    __tablename__ = "sys_oauth_client"
    __table_args__ = (UniqueConstraint("client_id", name="uq_oauth_client_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    client_secret_hash: Mapped[str] = mapped_column(String(64), nullable=False)  # sha256(token)
    previous_secret_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)  # 轮换宽限
    previous_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    subject_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 绑定主体（权限=该用户）
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)  # 闭集 {"kb.read"}
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="active")  # active|revoked
    rate_limit_per_min: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="30")
    reviewer_id: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 签发人（租户管理员）
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class McpCallLog(Base):
    """对外 MCP 逐调用留痕（GATE-3 可举证；args 只落摘要/截断——不落全文）。"""

    __tablename__ = "mcp_call_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    tool: Mapped[str] = mapped_column(String(64), nullable=False)
    args_digest: Mapped[str] = mapped_column(String(32), nullable=False)  # sha256(args)[:32]
    args_query: Mapped[str] = mapped_column(String(255), nullable=False, server_default="")
    refused: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    result_hits: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    data_class_max: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="2")
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
