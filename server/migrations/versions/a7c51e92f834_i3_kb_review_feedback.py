"""i3_kb_review_feedback

I3 批次 2：待审区（maker-checker）+ 反馈（P40）+ 有效期（过期不可检索）。

Revision ID: a7c51e92f834
Revises: f2b93cd90124
Create Date: 2026-11-22 17:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7c51e92f834'
down_revision: Union[str, None] = 'f2b93cd90124'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # kb_document：审核人 + 有效期（过期不可检索，KB §7 时效）
    op.add_column('kb_document', sa.Column('reviewer_id', sa.BigInteger(), nullable=True))
    op.add_column('kb_document', sa.Column('review_note', sa.String(length=255), nullable=True))
    op.add_column('kb_document', sa.Column('valid_from', sa.DateTime(timezone=True), nullable=True))
    op.add_column('kb_document', sa.Column('valid_to', sa.DateTime(timezone=True), nullable=True))

    # kb_feedback（P40 问答反馈）
    op.create_table('kb_feedback',
    sa.Column('id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('query', sa.Text(), nullable=False),
    sa.Column('doc_id', sa.BigInteger(), nullable=True),
    sa.Column('chunk_id', sa.BigInteger(), nullable=True),
    sa.Column('useful', sa.Boolean(), nullable=False),
    sa.Column('comment', sa.String(length=500), nullable=True),
    sa.Column('gmt_create_time', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_kb_feedback_tenant', 'kb_feedback', ['tenant_id', 'gmt_create_time'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_kb_feedback_tenant', table_name='kb_feedback')
    op.drop_table('kb_feedback')
    op.drop_column('kb_document', 'valid_to')
    op.drop_column('kb_document', 'valid_from')
    op.drop_column('kb_document', 'review_note')
    op.drop_column('kb_document', 'reviewer_id')
