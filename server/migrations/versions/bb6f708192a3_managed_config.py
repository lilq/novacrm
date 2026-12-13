"""CC19 托管配置签名快照 ai_managed_config（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §6.1）

平台资产（无 tenant_id/RLS，同 ai_model_endpoint）：scope + version 唯一，active 每 scope 至多一条
由应用层保证；历史版本只增不删。应用角色 SELECT/INSERT/UPDATE。

Revision ID: bb6f708192a3
Revises: aa5e6f708192
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa

revision = "bb6f708192a3"
down_revision = "aa5e6f708192"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_managed_config",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("scope", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("signature", sa.String(128), nullable=False),
        sa.Column("etag", sa.String(64), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("approved_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
    )
    op.create_index("uq_ai_managed_config_version", "ai_managed_config",
                    ["scope", "version"], unique=True)
    op.create_index("ix_ai_managed_config_active", "ai_managed_config", ["scope", "active"])
    op.execute("REVOKE ALL ON ai_managed_config FROM PUBLIC")
    op.execute("REVOKE ALL ON ai_managed_config FROM novacrm_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON ai_managed_config TO novacrm_app")


def downgrade() -> None:
    op.drop_table("ai_managed_config")
