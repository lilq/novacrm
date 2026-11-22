"""i2_notification

Revision ID: b7d92aa44561
Revises: a1c3e5f70123
Create Date: 2026-11-22 14:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7d92aa44561'
down_revision: Union[str, None] = 'a1c3e5f70123'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 站内信（TECH §6 notification；PRD §5.0.5 P0）
    op.create_table('notification',
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('archive_state', sa.SmallInteger(), nullable=False),
    sa.Column('data_class', sa.SmallInteger(), nullable=False),
    sa.Column('obj_principals', sa.ARRAY(sa.Text()), nullable=False),
    sa.Column('acl_epoch', sa.BigInteger(), nullable=False),
    sa.Column('taint', sa.SmallInteger(), nullable=False),
    sa.Column('field_taint', sa.JSON(), nullable=False),
    sa.Column('creator_id', sa.BigInteger(), nullable=True),
    sa.Column('creator_name', sa.String(length=128), nullable=True),
    sa.Column('modifier_id', sa.BigInteger(), nullable=True),
    sa.Column('modifier_name', sa.String(length=128), nullable=True),
    sa.Column('gmt_create_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('gmt_modify_time', sa.DateTime(timezone=True), nullable=True),
    sa.Column('actor_type', sa.SmallInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('category', sa.String(length=32), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('content', sa.Text(), nullable=True),
    sa.Column('ref', sa.JSON(), nullable=True),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_notification_user', 'notification', ['tenant_id', 'user_id', 'id'], unique=False)
    op.create_index('ix_notification_unread', 'notification', ['tenant_id', 'user_id', 'read_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_notification_unread', table_name='notification')
    op.drop_index('ix_notification_user', table_name='notification')
    op.drop_table('notification')
