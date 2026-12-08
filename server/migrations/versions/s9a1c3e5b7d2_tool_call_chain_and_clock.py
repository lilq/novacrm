"""审计链补齐：tool_call_log 三列 + sys_audit_log.clock_source

Revision ID: s9a1c3e5b7d2
Revises: r7e2c9a4f1d8
Create Date: 2026-12-08

设计依据（AI_SECURITY §8.1 / TECH §6〔T85〕）：
- `tool_call_log` 与 `sys_audit_log` **各自成链**，每行含 prev_hash/row_hash/seq；
  此前 c1d9e5b3a7f2 只给 sys_audit_log 加了链列，tool_call_log 仍是普通审计行。
- 关键动作记 `clock_source`（服务端 NTP / DB now），为时间可信性留证。

兼容性：三列均可空；历史行不补算（补算会改变已封段锚点结论），
新行由应用写入链头；`seq` 建部分索引（row_hash IS NOT NULL）。
"""
from alembic import op
import sqlalchemy as sa

revision = "s9a1c3e5b7d2"
down_revision = "r7e2c9a4f1d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tool_call_log", sa.Column("prev_hash", sa.String(64), nullable=True))
    op.add_column("tool_call_log", sa.Column("row_hash", sa.String(64), nullable=True))
    op.add_column("tool_call_log", sa.Column("seq", sa.BigInteger(), nullable=True))
    op.create_index("ix_tool_call_chain_day_seq", "tool_call_log",
                    ["tenant_id", "created_at", "seq"],
                    postgresql_where=sa.text("row_hash IS NOT NULL"))

    op.add_column("sys_audit_log",
                  sa.Column("clock_source", sa.String(16), nullable=False,
                            server_default=sa.text("'db:now()'")))
    # 链头查询按「租户 + 当日 + seq」；原 ix_audit_chain_day_seq 无 tenant_id，数据量大时退化为全表扫
    op.create_index("ix_audit_chain_tenant_day_seq", "sys_audit_log",
                    ["tenant_id", "gmt_create_time", "seq"],
                    postgresql_where=sa.text("row_hash IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("ix_audit_chain_tenant_day_seq", table_name="sys_audit_log")
    op.drop_column("sys_audit_log", "clock_source")
    op.drop_index("ix_tool_call_chain_day_seq", table_name="tool_call_log")
    op.drop_column("tool_call_log", "seq")
    op.drop_column("tool_call_log", "row_hash")
    op.drop_column("tool_call_log", "prev_hash")
