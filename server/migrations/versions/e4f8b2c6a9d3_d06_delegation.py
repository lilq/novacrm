"""D-06 多 Agent 委派：agent_runs 加 parent_run_id（委派链载体——可回放）。

Revision ID: e4f8b2c6a9d3
Revises: c7d2e9a4b8f3
Create Date: 2026-11-27

口径（PRD §5.7.7 hub-and-spoke / 设计 v2.2 §5.0）：子 Agent 不互调，一律 M0 编排；
委派深度 ≤1（origin=agent 的运行重进 M0 时不得再委派）；委派链经 parent_run_id 回放。
"""
import sqlalchemy as sa
from alembic import op

revision = "e4f8b2c6a9d3"
down_revision = "c7d2e9a4b8f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("parent_run_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_agent_runs_parent", "agent_runs", ["parent_run_id"])
    op.add_column("agent_runs", sa.Column("origin", sa.String(16), nullable=False, server_default="user"))
    # origin ∈ user / agent（agent = 委派产生的子运行——重进 M0 不得再委派，深度 ≤1）


def downgrade() -> None:
    op.drop_column("agent_runs", "origin")
    op.drop_index("ix_agent_runs_parent", table_name="agent_runs")
    op.drop_column("agent_runs", "parent_run_id")
