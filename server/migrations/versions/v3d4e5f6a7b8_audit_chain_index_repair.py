"""审计链索引补齐：tenant_id + 日期 + seq（存量库修复）

Revision ID: v3d4e5f6a7b8
Revises: u2c3d4e5f6a7
Create Date: 2026-12-08

s9a1c3e5b7d2 首版只给 tool_call_log 建了 (created_at, seq) 索引，且 sys_audit_log
没有 tenant 维度的链索引；审计链头查询实际是「租户 + 当日 + seq」，缺 tenant_id
在数据量增长后会退化为全表扫描。

s9 文件已修正为新库口径；本迁移为**已应用旧版 s9** 的存量库补建复合索引，并把
tool_call_log 的旧索引替换为同口径。downgrade 不删除索引：索引只影响性能，
删掉会让链头查询退化；回滚到 s9 时由 s9 自身的 downgrade 处理。
"""
from alembic import op

revision = "v3d4e5f6a7b8"
down_revision = "u2c3d4e5f6a7"
branch_labels = None
depends_on = None

_TOOL_INDEX = """
CREATE INDEX IF NOT EXISTS ix_tool_call_chain_day_seq
ON tool_call_log (tenant_id, created_at, seq)
WHERE row_hash IS NOT NULL
"""

_AUDIT_INDEX = """
CREATE INDEX IF NOT EXISTS ix_audit_chain_tenant_day_seq
ON sys_audit_log (tenant_id, gmt_create_time, seq)
WHERE row_hash IS NOT NULL
"""


def upgrade() -> None:
    # 旧索引列序不含 tenant_id，同名前缀无法复用；先删后建（新库重建为等价形态）
    op.execute("DROP INDEX IF EXISTS ix_tool_call_chain_day_seq")
    op.execute(_TOOL_INDEX)
    op.execute(_AUDIT_INDEX)


def downgrade() -> None:
    pass
