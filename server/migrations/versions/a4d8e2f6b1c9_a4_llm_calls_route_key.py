"""A-04 路由表：llm_calls 补 route_key 列（子任务路由的成本归因维度，OPS §3.2「四刀归因」）

Revision ID: a4d8e2f6b1c9
Revises: g3b9e5d7c2a4
Create Date: 2026-11-25

口径（实施路线 v1.2 A-04 / AI_DESIGN §8.1）：
- 生产代码只引用路由键；llm_calls 记 route_key 使「单位任务成本按路由键归因」可查
- 只做加法迁移（NULLABLE 列，不回填——历史行为经 endpoint_id join agent_runs 可归因）
- downgrade 同步删列（RLS 不涉及：llm_calls 策略按 tenant_id，本列无租户语义）
"""
from alembic import op
import sqlalchemy as sa

revision = "a4d8e2f6b1c9"
down_revision = "g3b9e5d7c2a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_calls", sa.Column("route_key", sa.String(64), nullable=True))
    op.create_index("ix_llm_calls_route", "llm_calls", ["route_key"])


def downgrade() -> None:
    op.drop_index("ix_llm_calls_route", table_name="llm_calls")
    op.drop_column("llm_calls", "route_key")
