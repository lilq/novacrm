"""B-G01：MCP 客户端底座两表（ai_mcp_server 平台预审 + ai_mcp_tenant_grant 租户授权）

Revision ID: e3b7c1d9f5a2
Revises: d2f6a9c4e8b3
Create Date: 2026-11-26

口径（TECH §6 / TOOLS §12 / 设计 v2.2 §6.11；PRD §10〔R61〕一期仅客户端，租户不能自助填 endpoint）：
- ai_mcp_server：**平台预审清单**（endpoint_url / transport=streamable_http 唯一合法〔D33〕禁 stdio /
  fingerprint_sha256 工具面指纹钉扎 / status=approved|quarantined（指纹漂移自动隔离〔D24〕）/
  behavior_canary_ref 行为金丝雀）
- ai_mcp_tenant_grant：**租户授权**（server_id 关联预审行；租户授权是第二段闸——两段齐备才可调用；
  未授权调用 = 0 是 GATE 验收）
- scope 白名单：tools/resources/prompts（不含 Tasks——官方 Python SDK 未实现〔D33〕）
"""
from alembic import op
import sqlalchemy as sa

revision = "e3b7c1d9f5a2"
down_revision = "d2f6a9c4e8b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_mcp_server",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("endpoint_url", sa.String(512), nullable=False),   # 仅 https + 内网段白名单（egress）
        sa.Column("transport", sa.String(32), nullable=False, server_default="streamable_http"),
        sa.Column("fingerprint_sha256", sa.String(64), nullable=False),  # tools 面指纹（钉扎基线）
        sa.Column("scope", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),  # tools/resources/prompts
        sa.Column("status", sa.String(32), nullable=False, server_default="approved"),  # approved|quarantined
        sa.Column("quarantine_reason", sa.String(255), nullable=True),
        sa.Column("behavior_canary_ref", sa.String(128), nullable=True),
        sa.Column("reviewer_id", sa.BigInteger(), nullable=False),   # 平台预审人（第二人签署随发布面）
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_table(
        "ai_mcp_tenant_grant",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("server_id", sa.BigInteger(), nullable=False),
        sa.Column("granted_by", sa.BigInteger(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("tenant_id", "server_id", name="uq_mcp_grant_tenant_server"),
    )
    # RLS（〔T3〕）：ai_mcp_tenant_grant 有 tenant_id → 租户隔离；
    # ai_mcp_server 是**平台预审清单**（无 tenant_id 列，平台管理面写入）——不进 RLS 体系
    # （RLS 统计只计「带 tenant_id 列」的表，与其口径一致；server 表的写入面 = 平台预审 REST）
    op.execute("ALTER TABLE ai_mcp_tenant_grant ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_mcp_tenant_grant FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON ai_mcp_tenant_grant "
        f"USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::bigint) "
        f"WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::bigint)")


def downgrade() -> None:
    op.drop_table("ai_mcp_tenant_grant")
    op.drop_table("ai_mcp_server")
