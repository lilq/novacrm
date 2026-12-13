"""llm_calls 流式中断定格列（HM9，AI_HARNESS_MIGRATION_DESIGN §2.4）

断连/已交付中断的调用此前零记账（tokens 已消费但不落账）——租户账单争议点。
interrupted=True 行与 delivered_chars 一起构成"成本告知面与真实交付一致"的诚实口径：
token usage 末帧未到记 NULL（缺失不填 0），delivered_chars 为真实交付上界。

Revision ID: f1a2b3c4d5e6
Revises: ac3d4e5f6a7b8
Create Date: 2026-12-13
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f1a2b3c4d5e6"
down_revision = "ac3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_calls", sa.Column("interrupted", sa.Boolean(), nullable=False,
                                         server_default=sa.text("false")))
    op.add_column("llm_calls", sa.Column("delivered_chars", sa.BigInteger(), nullable=True))
    op.create_index("ix_llm_calls_interrupted", "llm_calls", ["interrupted"])


def downgrade() -> None:
    op.drop_index("ix_llm_calls_interrupted", table_name="llm_calls")
    op.drop_column("llm_calls", "delivered_chars")
    op.drop_column("llm_calls", "interrupted")
