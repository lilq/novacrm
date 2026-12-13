"""CC12 技能包三表（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §4.1）

ai_package / ai_package_version / ai_package_install：
- 平台包 tenant_id=0，租户包 tenant_id=真实租户；
- 包/版本表 RLS：可读平台行与自有行，只可写自有行；安装表标准租户隔离；
- 版本不可变（同 package_id+version 唯一），应用角色不授 DELETE。

Revision ID: ff4d5e6f7081
Revises: ee3c4d5e6f70
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa

revision = "ff4d5e6f7081"
down_revision = "ee3c4d5e6f70"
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


def _grant(table: str) -> None:
    op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
    op.execute(f"REVOKE ALL ON {table} FROM novacrm_app")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO novacrm_app")


def _package_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_or_platform ON {table} "
        f"USING (tenant_id = 0 OR tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})")
    _grant(table)


def upgrade() -> None:
    op.create_table(
        "ai_package",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("package_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("author", sa.String(64), nullable=False),
        sa.Column("approved_by", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("latest_version", sa.String(32), nullable=True),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
    )
    op.create_index("uq_ai_package_key", "ai_package", ["tenant_id", "package_id"],
                    unique=True)
    op.create_index("ix_ai_package_status", "ai_package", ["tenant_id", "status"])

    op.create_table(
        "ai_package_version",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("package_id", sa.String(64), nullable=False),
        sa.Column("package_version", sa.String(32), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("manifest_sha", sa.String(64), nullable=False),
        sa.Column("signature", sa.String(128), nullable=False),
        sa.Column("eval_gate_id", sa.String(128), nullable=True),
        sa.Column("changelog", sa.Text(), nullable=False, server_default=""),
    )
    op.create_index("uq_ai_package_version", "ai_package_version",
                    ["tenant_id", "package_id", "package_version"], unique=True)

    op.create_table(
        "ai_package_install",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("package_id", sa.String(64), nullable=False),
        sa.Column("installed_version", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="installed"),
        sa.Column("granted_by", sa.BigInteger(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("uq_ai_package_install", "ai_package_install",
                    ["tenant_id", "package_id"], unique=True)
    op.create_index("ix_ai_package_install_status", "ai_package_install",
                    ["tenant_id", "status"])

    _package_rls("ai_package")
    _package_rls("ai_package_version")
    op.execute("ALTER TABLE ai_package_install ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_package_install FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON ai_package_install "
        f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})")
    _grant("ai_package_install")


def downgrade() -> None:
    op.drop_table("ai_package_install")
    op.drop_table("ai_package_version")
    op.drop_table("ai_package")
