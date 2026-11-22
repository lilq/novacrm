"""i2_stage_rename

终态命名对齐用户业务口径（用户 2026-11-22）：
  赢单 → 中标；输单 → 失标；关闭 → 合同签订（中标后签订合同，对应合同管理模块）。
存量租户模板行改名（code 不变，name 对齐）；新租户 seed 已同步。

Revision ID: e9a4c2d85517
Revises: c4e61bb77234
Create Date: 2026-11-22 15:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e9a4c2d85517'
down_revision: Union[str, None] = 'c4e61bb77234'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RENAME = {"won": ("赢单", "中标"), "lost": ("输单", "失标"), "closed": ("关闭", "合同签订")}


def upgrade() -> None:
    for code, (old, new) in RENAME.items():
        op.execute(sa.text(
            "UPDATE crm_opportunity_stage SET name = :new WHERE code = :code AND name = :old"
        ).bindparams(new=new, code=code, old=old))


def downgrade() -> None:
    for code, (old, new) in RENAME.items():
        op.execute(sa.text(
            "UPDATE crm_opportunity_stage SET name = :old WHERE code = :code AND name = :new"
        ).bindparams(old=old, code=code, new=new))
