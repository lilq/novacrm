"""B-R07 语义层三表（〔K12〕AI_KB §10）：semantic_metric / semantic_dim / semantic_term

Revision ID: e9c2b7d4a8f3
Revises: c7a3f9e1d5b8
Create Date: 2026-11-26

口径：
- formula_sql 由人配置、**AI 只读**（不接受模型生成——写入面仅 REST 租户管理员）
- 变更 maker-checker：published 行的修改要求 updater ≠ creator（单人租户 = 待第二人确认 pending）
- 口径冲突 = 同 (view_name, column_name) 多条 published metric → 问数命中时返回「口径冲突」交人裁
- AI 只读：novacrm_app 角色可 SELECT（RLS 租户隔离），写入面只有租户管理员 REST
"""
from alembic import op
import sqlalchemy as sa

revision = "e9c2b7d4a8f3"
down_revision = "c7a3f9e1d5b8"
branch_labels = None
depends_on = None


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("view_name", sa.String(64), nullable=False),
        sa.Column("column_name", sa.String(64), nullable=False),
        sa.Column("description", sa.String(512), nullable=False),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="1"),  # 0草稿/1生效
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("creator_id", sa.BigInteger()),
        sa.Column("creator_name", sa.String(128)),
        sa.Column("modifier_id", sa.BigInteger()),
        sa.Column("modifier_name", sa.String(128)),
        sa.Column("updater_id", sa.BigInteger()),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True)),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),
    ]


def upgrade() -> None:
    metric = _base_columns()
    metric.insert(6, sa.Column("formula_sql", sa.Text(), nullable=True))  # 人配；AI 只读
    metric.insert(7, sa.Column("unit", sa.String(32)))
    op.create_table("semantic_metric", *metric,
                    sa.Index("uq_semantic_metric_active", "tenant_id", "view_name", "column_name",
                             unique=True, postgresql_where=sa.text("status = 1 AND deleted_at IS NULL")))

    dim = _base_columns()
    dim.insert(6, sa.Column("values_json", sa.JSON(), nullable=True))  # 枚举值→含义映射（如 stage_code）
    op.create_table("semantic_dim", *dim,
                    sa.Index("uq_semantic_dim_active", "tenant_id", "view_name", "column_name",
                             unique=True, postgresql_where=sa.text("status = 1 AND deleted_at IS NULL")))

    term = _base_columns()
    term.remove(next(c for c in term if c.name == "column_name"))
    term.insert(6, sa.Column("target_id", sa.BigInteger(), nullable=False))  # 指向 metric/dim id
    term.insert(7, sa.Column("synonyms", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"))
    op.create_table("semantic_term", *term,
                    sa.Index("ix_semantic_term_term", "tenant_id", "name"))


def downgrade() -> None:
    op.drop_table("semantic_term")
    op.drop_table("semantic_dim")
    op.drop_table("semantic_metric")
