"""Tool 加固：DB 幂等账本 + MCP 工具级 allowlist

Revision ID: c3e7a1b9d5f2
Revises: f5d8b2a6c9e4
Create Date: 2026-12-05

背景（2026-12-05 工具专项评审）：
- Valkey 24h 幂等只在单实例/缓存可用时有效，进程崩溃或并发重放仍可能双写。
  新增 ai_tool_idempotency 作为**持久化幂等账本**：唯一 (tenant_id, idem_key)，
  先占坑后执行，完成后回填结果；重放读回首结果。tool_call_log 加 idempotency_key
  仅用于审计关联（不建唯一索引——每次重放也要留一行审计）。
- ai_mcp_server 原先只登记 server 级能力面（scope=tools/resources/prompts），
  任何已预审 server 的任意工具都能被 mcp.call 调用。新增 allowed_tools，
  平台预审必须**逐工具**登记；空数组 = 拒绝（fail-closed）。
"""
from alembic import op
import sqlalchemy as sa

revision = "c3e7a1b9d5f2"
down_revision = "f5d8b2a6c9e4"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"


def upgrade() -> None:
    # ── MCP 工具级 allowlist ────────────────────────────────────────────
    op.add_column("ai_mcp_server", sa.Column(
        "allowed_tools", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"))
    # 已登记的演示 server 按既有工具面回填（真实 server 留空，等平台复审后逐个登记）
    op.execute(
        "UPDATE ai_mcp_server SET allowed_tools = ARRAY['company_info', 'bid_notice_list']::text[] "
        "WHERE name IN ('nova-demo-intel', 'd8-rugpull-demo')")

    # ── DB 幂等账本 ─────────────────────────────────────────────────────
    op.create_table(
        "ai_tool_idempotency",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("idem_key", sa.String(160), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("tool", sa.String(128), nullable=False),
        sa.Column("args_digest", sa.String(64), nullable=True),
        sa.Column("state", sa.String(16), nullable=False, server_default="running"),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "idem_key", name="uq_tool_idem_tenant_key"),
    )
    op.create_index("ix_tool_idem_tenant_expires", "ai_tool_idempotency",
                    ["tenant_id", "expires_at"])
    op.execute("ALTER TABLE ai_tool_idempotency ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_tool_idempotency FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON ai_tool_idempotency "
        f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})")

    # ── 审计关联列（非唯一：重放也要留审计行）─────────────────────────────
    op.add_column("tool_call_log", sa.Column("idempotency_key", sa.String(160), nullable=True))
    op.create_index("ix_tool_call_log_idem", "tool_call_log", ["tenant_id", "idempotency_key"])


def downgrade() -> None:
    op.drop_index("ix_tool_call_log_idem", table_name="tool_call_log")
    op.drop_column("tool_call_log", "idempotency_key")
    op.execute("DROP INDEX IF EXISTS ix_tool_idem_tenant_expires")
    op.execute("DROP INDEX IF EXISTS ix_tool_idem_expires")
    op.drop_table("ai_tool_idempotency")
    op.drop_column("ai_mcp_server", "allowed_tools")
