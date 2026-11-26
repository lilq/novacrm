"""LE-P0-1 反馈自动回流：ai_feedback 表（Annotation Queue 的载体）

Revision ID: c8e5b2a9f4d7
Revises: f6a4b8e2c1d7
Create Date: 2026-11-26

口径（设计 v2.2 §7.5 反馈闭环 / §6.15 生产线「线上 ai_feedback 的采纳/推翻样本按周回流」）：
- rating 三态：thumb_up（采纳 → golden expected_output 更新）/ thumb_down（推翻 → Annotation
  Queue，status=pending 即队列；人工重写后 resolve）/ undo（撤销 → golden 恢复上一版本）
- status：pending（待回流/待人工）/ resolved（已处理；resolution 记处理方式）——
  pipeline 每小时扫 pending，thumb_down 无人工序不自动过（判定不得静默改评测资产）
- derived_id 回指 ai_derived 行（反馈的对象 = AI 的判断结果）；skill_id 关联 golden 目录
"""
import sqlalchemy as sa
from alembic import op

revision = "c8e5b2a9f4d7"
down_revision = "f6a4b8e2c1d7"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"


def upgrade() -> None:
    op.create_table(
        "ai_feedback",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("derived_id", sa.BigInteger(), nullable=True, index=True),  # 回指 ai_derived
        sa.Column("obj_type", sa.String(64), nullable=False),
        sa.Column("obj_id", sa.BigInteger(), nullable=False),
        sa.Column("skill_id", sa.String(128), nullable=False),   # golden 目录键
        sa.Column("skill_version", sa.String(32), nullable=True),
        sa.Column("agent_id", sa.String(64), nullable=True),
        sa.Column("run_id", sa.BigInteger(), nullable=True, index=True),
        sa.Column("rating", sa.String(16), nullable=False),      # thumb_up / thumb_down / undo
        sa.Column("comment", sa.Text(), nullable=True),          # 用户的推翻理由（人工重写依据）
        sa.Column("expected_output", sa.JSON(), nullable=True),  # 人工重写后的期望输出（resolve 时填）
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("resolution", sa.String(255), nullable=True),  # golden_updated / queue_resolved / golden_restored
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("creator_id", sa.BigInteger()),
        sa.Column("creator_name", sa.String(128)),
        sa.Column("modifier_id", sa.BigInteger()),
        sa.Column("modifier_name", sa.String(128)),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True)),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),  # 1=人工
        sa.Index("ix_ai_feedback_pipeline", "status", "rating"),
        sa.Index("uq_ai_feedback_obj_rating", "tenant_id", "derived_id", "rating",
                 unique=True, postgresql_where=sa.text("deleted_at IS NULL")),
    )
    op.execute("ALTER TABLE ai_feedback ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_feedback FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON ai_feedback "
        f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON ai_feedback")
    op.execute("ALTER TABLE ai_feedback NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_feedback DISABLE ROW LEVEL SECURITY")
    op.drop_table("ai_feedback")
