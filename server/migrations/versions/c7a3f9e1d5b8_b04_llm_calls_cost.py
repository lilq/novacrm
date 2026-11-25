"""B-W04：llm_calls 折算快照列（cost_num/rate_version；OPS §3.2 〔O29〕版本化口径）

Revision ID: c7a3f9e1d5b8
Revises: b6f1c8a3e5d2
Create Date: 2026-11-26
"""
from alembic import op
import sqlalchemy as sa

revision = "c7a3f9e1d5b8"
down_revision = "b6f1c8a3e5d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_calls", sa.Column("cost_num", sa.Float(), nullable=True))
    op.add_column("llm_calls", sa.Column("rate_version", sa.String(16), nullable=True))
    op.create_index("ix_llm_calls_period_cost", "llm_calls", ["gmt_create_time", "cost_num"])


def downgrade() -> None:
    op.drop_index("ix_llm_calls_period_cost", table_name="llm_calls")
    op.drop_column("llm_calls", "rate_version")
    op.drop_column("llm_calls", "cost_num")
