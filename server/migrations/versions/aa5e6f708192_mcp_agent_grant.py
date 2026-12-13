"""CC14 MCP per-agent 授权表 ai_mcp_agent_grant（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §4.3）

Agent 只能调用被显式授权的 server/scope；无授权行 = 拒绝（fail-closed）。
FORCE RLS（租户隔离）；应用角色 SELECT/INSERT/UPDATE。

Revision ID: aa5e6f708192
Revises: ff4d5e6f7081
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa

revision = "aa5e6f708192"
down_revision = "ff4d5e6f7081"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"


def upgrade() -> None:
    op.create_table(
        "ai_mcp_agent_grant",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("agent_id", sa.String(64), nullable=False),
        sa.Column("server_id", sa.BigInteger(), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("granted_by", sa.BigInteger(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("uq_ai_mcp_agent_grant", "ai_mcp_agent_grant",
                    ["tenant_id", "agent_id", "server_id"], unique=True)
    op.execute("ALTER TABLE ai_mcp_agent_grant ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_mcp_agent_grant FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON ai_mcp_agent_grant "
        f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})")
    op.execute("REVOKE ALL ON ai_mcp_agent_grant FROM PUBLIC")
    op.execute("REVOKE ALL ON ai_mcp_agent_grant FROM novacrm_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON ai_mcp_agent_grant TO novacrm_app")


def downgrade() -> None:
    op.drop_table("ai_mcp_agent_grant")
