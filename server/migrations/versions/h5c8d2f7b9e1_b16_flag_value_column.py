"""B-W06 收口（P1-9）：sys_feature_flag 加 value 列——值型开关的通用载体。

撤销窗口租户可配（24h–7d）此前恒 72h：flag 只有 enabled 布尔，`undo_window_hours`
读了开关拿不到数值（ai_gov.py 占位注释）。加 value JSON（只做加法迁移），布尔开关
不写 value、行为不变；值型开关（首例 = undo_window_hours，单位小时）从此可配。
"""

import sqlalchemy as sa
from alembic import op

revision = "h5c8d2f7b9e1"
down_revision = "f7c1d9e3a5b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sys_feature_flag", sa.Column("value", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("sys_feature_flag", "value")
