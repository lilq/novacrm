"""llm_calls 降级归因列（AI_DESIGN §8.3：fallback 生效的调用单独度量）

多候选端点 fallback 上线后，一次成功调用可能已经历过端点切换；degraded/degraded_reason
使「同一 skill 在主档 vs 降级档」的质量与成本对比可查询，避免降级被洗成整体波动。

Revision ID: e3b7c1a9d5f2
Revises: m7d1e8f2a9b4
Create Date: 2026-12-05
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e3b7c1a9d5f2"
down_revision = "m7d1e8f2a9b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_calls", sa.Column("degraded", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("llm_calls", sa.Column("degraded_reason", sa.String(128), nullable=True))


def downgrade() -> None:
    op.drop_column("llm_calls", "degraded_reason")
    op.drop_column("llm_calls", "degraded")
