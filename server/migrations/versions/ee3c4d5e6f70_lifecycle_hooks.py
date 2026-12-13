"""CC13 租户 Hook 配置表 ai_hook_config（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §4.2）

只存「启用哪个已注册 Hook + 参数」；Hook 代码永远在服务端代码库，租户不能上传。
FORCE RLS；应用角色 SELECT/INSERT/UPDATE。

Revision ID: ee3c4d5e6f70
Revises: dd2b3c4d5e6f
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa

revision = "ee3c4d5e6f70"
down_revision = "dd2b3c4d5e6f"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"


def _mixins() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),
    ]


def upgrade() -> None:
    op.create_table(
        "ai_hook_config",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("hook_name", sa.String(64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("params", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.create_index("uq_ai_hook_config_name", "ai_hook_config", ["tenant_id", "hook_name"],
                    unique=True)
    op.execute("ALTER TABLE ai_hook_config ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_hook_config FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON ai_hook_config "
        f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})")
    op.execute("REVOKE ALL ON ai_hook_config FROM PUBLIC")
    op.execute("REVOKE ALL ON ai_hook_config FROM novacrm_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON ai_hook_config TO novacrm_app")


def downgrade() -> None:
    op.drop_table("ai_hook_config")
