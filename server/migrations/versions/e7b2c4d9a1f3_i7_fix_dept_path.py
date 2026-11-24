"""I7：修复子部门物化路径缺分隔符——按 parent_id 链重算全部部门路径（TECH §3：/1/5/12）。

Revision ID: e7b2c4d9a1f3
Revises: d5f9b3c7a1e2
Create Date: 2026-11-25

背景：POST /org/depts 建子部门时把路径拼成 f"{parent_path}{id}"（父 /1 + 子 5 → "/15"），段之间没有
分隔符。路径被用于「本部门及以下」数据范围的令牌展开（identity.service）、绩效/轨迹的子树过滤、
部门负责人审批人解析——二级及以下部门这些能力全部失效。建部门的代码已修；本迁移按 parent_id 递归
重算存量路径（根部门 = /id；孤儿与成环的部门不会被触达，保持原值）。
"""
from alembic import op
import sqlalchemy as sa

revision = "e7b2c4d9a1f3"
down_revision = "d5f9b3c7a1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        WITH RECURSIVE tree AS (
            SELECT d.id, '/' || d.id::text AS new_path, 0 AS lvl
            FROM sys_dept d WHERE d.parent_id IS NULL
            UNION ALL
            SELECT c.id, t.new_path || '/' || c.id::text, t.lvl + 1
            FROM sys_dept c JOIN tree t ON c.parent_id = t.id
            WHERE t.lvl < 32
        )
        UPDATE sys_dept d SET path = tree.new_path
        FROM tree WHERE d.id = tree.id AND d.path <> tree.new_path"""))


def downgrade() -> None:
    # 数据修复不回退：修正后的路径带分隔符，对任何版本的代码都只会更正确（旧代码只做等值/前缀匹配）
    pass
