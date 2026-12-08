"""影子表 JSON → JSONB 收口（AI_EVAL §7.3）

Revision ID: s8f3d1e6a2c4
Revises: r7e2c9a4f1d8
Create Date: 2026-12-08

q4b8c2d6f1a9 首版影子表用了 sa.JSON()（PG 实际类型 json），而 Effect 断言按 jsonb
比较/索引语义设计。本迁移把已应用环境的影子表 JSON 列统一转 JSONB；新环境由 q4 直接建 JSONB。
"""
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "s8f3d1e6a2c4"
down_revision = "s9a1c3e5b7d2"
branch_labels = None
depends_on = None

_COLUMNS = [
    ("shadow_sys_audit_log", "detail"),
    ("shadow_tool_call_log", "after"),
    ("shadow_plan", "diff"),
    ("shadow_plan", "base_field_versions"),
]


def upgrade() -> None:
    for table, column in _COLUMNS:
        op.alter_column(table, column, type_=postgresql.JSONB(),
                        postgresql_using=f"{column}::jsonb")


def downgrade() -> None:
    from sqlalchemy import JSON

    for table, column in _COLUMNS:
        op.alter_column(table, column, type_=JSON(),
                        postgresql_using=f"{column}::json")
