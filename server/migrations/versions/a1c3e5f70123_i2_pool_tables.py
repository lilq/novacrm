"""i2_pool_tables

Revision ID: a1c3e5f70123
Revises: 7eaaf133b677
Create Date: 2026-11-22 13:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1c3e5f70123'
down_revision: Union[str, None] = '7eaaf133b677'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 公海池（TECH §4.2 多公海模型；I2 基础版，规则参数内嵌 rule jsonb）
    op.create_table('crm_pool',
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
    sa.Column('name', sa.String(length=128), nullable=False),
    sa.Column('obj_type', sa.SmallInteger(), nullable=False),
    sa.Column('rule', sa.JSON(), nullable=False),
    sa.Column('is_default', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('uq_pool_name', 'crm_pool', ['tenant_id', 'obj_type', 'name'],
                    unique=True, postgresql_where=sa.text('deleted_at IS NULL'))

    # 公海进出记录（冷却期留痕）
    op.create_table('crm_pool_relation',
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
    sa.Column('pool_id', sa.BigInteger(), nullable=False),
    sa.Column('obj_type', sa.SmallInteger(), nullable=False),
    sa.Column('obj_id', sa.BigInteger(), nullable=False),
    sa.Column('entry_reason', sa.SmallInteger(), nullable=False),
    sa.Column('last_owner_user_id', sa.BigInteger(), nullable=True),
    sa.Column('cooldown_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('note', sa.String(length=255), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_pool_rel_obj', 'crm_pool_relation', ['tenant_id', 'obj_type', 'obj_id'], unique=False)
    op.create_index('ix_pool_rel_pool', 'crm_pool_relation', ['tenant_id', 'pool_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_pool_rel_pool', table_name='crm_pool_relation')
    op.drop_index('ix_pool_rel_obj', table_name='crm_pool_relation')
    op.drop_table('crm_pool_relation')
    op.drop_index('uq_pool_name', table_name='crm_pool')
    op.drop_table('crm_pool')
