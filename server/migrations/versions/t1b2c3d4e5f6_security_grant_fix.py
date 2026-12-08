"""安全台账表权限收口（AI_SECURITY §8.1）

Revision ID: t1b2c3d4e5f6
Revises: s8f3d1e6a2c4
Create Date: 2026-12-08

问题：initdb 的 `ALTER DEFAULT PRIVILEGES ... GRANT SELECT, INSERT, UPDATE, DELETE`
会让 r7 新建的表自动带上全表 UPDATE/DELETE；r7 里只做了 GRANT 增量，没有撤销默认权限。
结果：security_event / labeling_waiver 仍可被应用角色 DELETE，违背 append-only 与
「豁免登记不可物理删除」的基线。

本迁移在既有库上显式收回；同时 r7 已同步修正（新库直接最小权限）。
"""
from alembic import op
import sqlalchemy as sa

revision = "t1b2c3d4e5f6"
down_revision = "s8f3d1e6a2c4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text(
        "REVOKE UPDATE, DELETE ON security_event, data_egress_event, labeling_waiver FROM novacrm_app"))
    op.execute(sa.text("REVOKE DELETE ON key_registry FROM novacrm_app"))
    op.execute(sa.text(
        "GRANT SELECT, INSERT ON security_event, data_egress_event, labeling_waiver TO novacrm_app"))
    op.execute(sa.text(
        "GRANT UPDATE (status, responded_at, notified_at, closed_at, owner_user_id) "
        "ON security_event TO novacrm_app"))
    op.execute(sa.text(
        "GRANT UPDATE (status, legal_approved_by, effective_from, revoked_by, revoked_at) "
        "ON labeling_waiver TO novacrm_app"))


def downgrade() -> None:
    # 不回滚到宽权限（安全基线不允许回退）；仅恢复表级 UPDATE/DELETE 会扩大攻击面。
    pass
