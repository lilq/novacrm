"""B-R07 收口：semantic_metric 加暂存列——published 行任何修改都要第二人确认。

2026-11-28 核查发现 maker-checker 方向倒置：creator 自改直接 published、他人改反被
搁置且变更内容不落库（第二人无从审起）。标准 maker-checker（SKILLS §8.2 / 〔K12〕）：
maker 提交的变更存 pending_change（jsonb 整包），pending_by 记提交人；另一人确认后
才落正式列。只做加法迁移。
"""

import sqlalchemy as sa
from alembic import op

revision = "j2a7c4e9b5d1"
down_revision = "h5c8d2f7b9e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("semantic_metric", sa.Column("pending_change", sa.JSON(), nullable=True))
    op.add_column("semantic_metric", sa.Column("pending_by", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("semantic_metric", "pending_by")
    op.drop_column("semantic_metric", "pending_change")
