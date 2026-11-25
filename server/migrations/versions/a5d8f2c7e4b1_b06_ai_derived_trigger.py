"""B-R02 派生层表（ai_derived，ADR-047）+ 触发器游标表

Revision ID: a5d8f2c7e4b1
Revises: f4a1e8c6b2d9
Create Date: 2026-11-26

口径（设计 v2.2 §6.13/§6.14）：
- ai_derived：AI 对业务对象的**判断结果**（评分/判定/摘要/建议）落派生层——与人工字段物理隔离；
  Effect 语义 = AUTO_WRITE 但豁免 GATE-2（PRD §5.7.4 自治矩阵「卡片生成/信号扫描=自动」）；
  source_trust=auto_derived（排序权重 0.6，**不得作为授权判定依据**）；可重算覆盖（历史版本留 run_id）
- trigger_cursor：增量巡检游标（〔R31〕只处理上次之后有变更的对象——不做全量扫描）
"""
from alembic import op
import sqlalchemy as sa

revision = "a5d8f2c7e4b1"
down_revision = "f4a1e8c6b2d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_derived",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("obj_type", sa.String(64), nullable=False),   # crm_lead / crm_customer / …
        sa.Column("obj_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(64), nullable=False),       # evaluation / summary / risk / suggestion
        sa.Column("value", sa.JSON(), nullable=False),          # 判断结果（评分/理由/下一步）
        sa.Column("evidence", sa.JSON(), nullable=True),        # 证据（字段/原文回指）
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("skill_id", sa.String(128), nullable=False),
        sa.Column("skill_version", sa.String(32), nullable=True),
        sa.Column("agent_id", sa.String(64), nullable=True),
        sa.Column("run_id", sa.BigInteger(), nullable=True, index=True),
        sa.Column("model", sa.String(128), nullable=True),
        sa.Column("source_trust", sa.String(32), nullable=False, server_default="auto_derived"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("creator_id", sa.BigInteger()),
        sa.Column("creator_name", sa.String(128)),
        sa.Column("modifier_id", sa.BigInteger()),
        sa.Column("modifier_name", sa.String(128)),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True)),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="2"),  # 2=AI
        sa.Index("uq_ai_derived_active_obj_kind", "tenant_id", "obj_type", "obj_id", "kind",
                 unique=True, postgresql_where=sa.text("deleted_at IS NULL")),
    )
    op.create_index("ix_ai_derived_obj", "ai_derived", ["tenant_id", "obj_type", "obj_id"])

    op.create_table(
        "trigger_cursor",
        sa.Column("id", sa.String(128), primary_key=True, autoincrement=False),  # 规则键（如 lead.daily_scan）
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, primary_key=True, autoincrement=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("last_obj_id", sa.BigInteger(), nullable=True),   # 增量游标：上次处理到的对象 id
        sa.Column("last_count", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("trigger_cursor")
    op.drop_index("ix_ai_derived_obj", table_name="ai_derived")
    op.drop_table("ai_derived")
