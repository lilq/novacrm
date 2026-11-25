"""B-G02/B-G04：审计哈希链三列 + tool_call_log 独立表 + ai_run_context 表

Revision ID: c1d9e5b3a7f2
Revises: b8e3a1f5c7d2
Create Date: 2026-11-26

口径（AI_SECURITY §8.1 / TECH 〔T30〕§6 tool_call_log 全列）：
- sys_audit_log 加 prev_hash/row_hash/seq（按日分段：seq 当日单调；row_hash = sha256(prev_hash ‖ payload)）
- 哈希锚点文件 = 每日封段写独立存储（本地锚点目录 + 备份目录异地副本，KMS 包裹随 §6A-1 I8）
- tool_call_log：每次 registry.call 一行（effect_declared/decided 两列并记 N4；caller_tokens 摘要取证）
- ai_run_context：run 上下文快照独立表（content_manifest_ref 指向；写入随观察面批次——v1 建表）
"""
from alembic import op
import sqlalchemy as sa

revision = "c1d9e5b3a7f2"
down_revision = "b8e3a1f5c7d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sys_audit_log", sa.Column("prev_hash", sa.String(64), nullable=True))
    op.add_column("sys_audit_log", sa.Column("row_hash", sa.String(64), nullable=True))
    op.add_column("sys_audit_log", sa.Column("seq", sa.BigInteger(), nullable=True))
    op.create_index("ix_audit_chain_day_seq", "sys_audit_log", ["gmt_create_time", "seq"],
                    postgresql_where=sa.text("row_hash IS NOT NULL"))

    op.create_table(
        "tool_call_log",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("run_id", sa.BigInteger(), nullable=True, index=True),
        sa.Column("tool", sa.String(128), nullable=False),
        sa.Column("tool_version", sa.String(32), nullable=True),
        sa.Column("effect_declared", sa.String(32), nullable=False),
        sa.Column("effect_decided", sa.String(32), nullable=True),
        sa.Column("effect_source", sa.String(32), nullable=True),
        sa.Column("on_behalf", sa.BigInteger(), nullable=True),
        sa.Column("caller_tokens_digest", sa.String(64), nullable=True),
        sa.Column("data_class_max", sa.SmallInteger(), nullable=True),
        sa.Column("taint_at_call", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("input_digest", sa.String(64), nullable=True),
        sa.Column("result_digest", sa.String(64), nullable=True),
        sa.Column("before", sa.JSON(), nullable=True),
        sa.Column("after", sa.JSON(), nullable=True),
        sa.Column("decided_by", sa.BigInteger(), nullable=True),
        sa.Column("plan_id", sa.BigInteger(), nullable=True),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verdict", sa.String(32), nullable=False, server_default="executed"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_tool_call_log_run", "tool_call_log", ["run_id", "created_at"])

    op.create_table(
        "ai_run_context",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("run_id", sa.BigInteger(), nullable=False, unique=True),
        sa.Column("context", sa.JSON(), nullable=True),          # 装配上下文快照（CAC 分区/预算）
        sa.Column("content_manifest_ref", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )


def downgrade() -> None:
    op.drop_table("ai_run_context")
    op.drop_index("ix_tool_call_log_run", table_name="tool_call_log")
    op.drop_table("tool_call_log")
    op.drop_index("ix_audit_chain_day_seq", table_name="sys_audit_log")
    op.drop_column("sys_audit_log", "seq")
    op.drop_column("sys_audit_log", "row_hash")
    op.drop_column("sys_audit_log", "prev_hash")
