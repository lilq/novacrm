"""CC17 ai_skill_draft 扩展：source_kind / trace_run_id（成功轨迹沉淀新技能）。

Revision ID: dd7f809203b4
Revises: cc6e708192a3
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa

revision = "dd7f809203b4"
down_revision = "cc6e708192a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ai_skill_draft", sa.Column(
        "source_kind", sa.String(16), nullable=False, server_default="failure"))
    op.add_column("ai_skill_draft", sa.Column("trace_run_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_ai_skill_draft_trace", "ai_skill_draft",
                    ["tenant_id", "trace_run_id"])


def downgrade() -> None:
    op.drop_index("ix_ai_skill_draft_trace", table_name="ai_skill_draft")
    op.drop_column("ai_skill_draft", "trace_run_id")
    op.drop_column("ai_skill_draft", "source_kind")
