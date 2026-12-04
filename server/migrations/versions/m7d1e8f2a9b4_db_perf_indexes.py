"""db perf indexes: list queries (tenant + owner + id desc) and llm_calls tenant timeline

2026-12 容量修复：列表查询在 RLS 注入 tenant_id 后仍按 (tenant_id, owner_user_id, deleted_at)
过滤并按 id DESC 排序；此前只有单列索引，数据量上来后易走 bitmap + sort（8s 级慢查询的来源）。
部分索引同时匹配 soft-delete 条件，索引更小、命中更稳。

Revision ID: m7d1e8f2a9b4
Revises: l5c8e7f1a9d2
Create Date: 2026-12-04
"""
from __future__ import annotations

from alembic import op

revision = "m7d1e8f2a9b4"
down_revision = "l5c8e7f1a9d2"
branch_labels = None
depends_on = None


_INDEXES = (
    # 列表：tenant_id + 负责人 + 未删除 + id DESC
    ("ix_crm_lead_list", "crm_lead", "tenant_id, owner_user_id, id DESC", True),
    ("ix_crm_opportunity_list", "crm_opportunity", "tenant_id, owner_user_id, id DESC", True),
    ("ix_crm_customer_list", "crm_customer", "tenant_id, owner_user_id, id DESC", True),
    # 轨迹：按对象类型 + 对象 id 的顺序回放
    ("ix_crm_activity_list", "crm_activity", "tenant_id, activity_type, activity_type_id, id DESC", False),
    # 治理/报表：按租户 + 时间聚合（llm_calls 无 soft-delete 列）
    ("ix_llm_calls_tenant_time", "llm_calls", "tenant_id, gmt_create_time DESC", False),
)


def upgrade() -> None:
    for name, table, cols, soft_delete in _INDEXES:
        where = " WHERE deleted_at IS NULL" if soft_delete else ""
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({cols}){where}")


def downgrade() -> None:
    for name, _table, _cols, _soft_delete in _INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {name}")
