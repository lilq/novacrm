"""W3 T39 最小只读子集（P2-4）：对外 MCP Server 治理两表（sys_oauth_client + mcp_call_log）

Revision ID: a3b5c7d9e1f3
Revises: x1y2z3a4b5c6
Create Date: 2026-12-12

口径（TOOLS §12 治理规格 / PRD §10〔R61〕的 W3 子集提前——只读三工具，写侧与 crm.* scope 留全量）：
- sys_oauth_client：**平台台账**（无 tenant_id 列 → 不进 RLS；鉴权发生在租户上下文建立之前，
  全局按 client_secret_hash 定位行——ai_mcp_server 同款平台资产口径）。
  租户绑定不在本表：token 绑定 subject_user_id（权限 = 该主体），租户由请求头 X-Tenant-Id
  指定并经 membership 实时校验（与站内 require_principal 同一安全模型）。
  token 明文只在签发响应出现一次，库中只有 sha256。
- mcp_call_log：**逐调用留痕**（带 tenant_id → FORCE RLS；args 只落摘要/截断不落全文）。
"""
from alembic import op
import sqlalchemy as sa

revision = "a3b5c7d9e1f3"
down_revision = "x1y2z3a4b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sys_oauth_client",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("client_id", sa.String(64), nullable=False),
        sa.Column("client_secret_hash", sa.String(64), nullable=False),  # sha256(token)
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("subject_user_id", sa.BigInteger(), nullable=False),
        sa.Column("scopes", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),  # active|revoked
        sa.Column("rate_limit_per_min", sa.SmallInteger(), nullable=False, server_default="30"),
        sa.Column("reviewer_id", sa.BigInteger(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.UniqueConstraint("client_id", name="uq_oauth_client_id"),
    )
    op.create_index("ix_oauth_client_secret_hash", "sys_oauth_client", ["client_secret_hash"])

    op.create_table(
        "mcp_call_log",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("client_id", sa.String(64), nullable=False),
        sa.Column("tool", sa.String(64), nullable=False),
        sa.Column("args_digest", sa.String(32), nullable=False),  # sha256(args)[:32]
        sa.Column("args_query", sa.String(255), nullable=False, server_default=""),
        sa.Column("refused", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("result_hits", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class_max", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
    )
    op.create_index("ix_mcp_call_log_tenant", "mcp_call_log", ["tenant_id"])
    # RLS（〔T3〕）：mcp_call_log 带 tenant_id → 租户隔离（sys_oauth_client 无该列不进 RLS）
    op.execute("ALTER TABLE mcp_call_log ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE mcp_call_log FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON mcp_call_log "
        f"USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::bigint) "
        f"WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::bigint)")


def downgrade() -> None:
    op.drop_table("mcp_call_log")
    op.drop_index("ix_oauth_client_secret_hash", table_name="sys_oauth_client")
    op.drop_table("sys_oauth_client")
