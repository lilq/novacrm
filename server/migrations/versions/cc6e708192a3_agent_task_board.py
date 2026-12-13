"""CC16 Agent 任务板 ai_agent_task / ai_agent_task_event（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §5.1）

- task_key 租户内唯一（幂等入队）；租约 lease_owner/lease_until 支持 SKIP LOCKED 认领；
- 任务板事件独立账本（不进 ai_run_events 闭集）；
- 两表 FORCE RLS；应用角色 SELECT/INSERT/UPDATE（不授 DELETE）。

Revision ID: cc6e708192a3
Revises: bb6f708192a3
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa

revision = "cc6e708192a3"
down_revision = "bb6f708192a3"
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


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})")
    op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
    op.execute(f"REVOKE ALL ON {table} FROM novacrm_app")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO novacrm_app")


def upgrade() -> None:
    op.create_table(
        "ai_agent_task",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("task_key", sa.String(128), nullable=False),
        sa.Column("role", sa.String(64), nullable=False),
        sa.Column("skill_id", sa.String(128), nullable=False),
        sa.Column("skill_version", sa.String(32), nullable=False, server_default="v1"),
        sa.Column("priority", sa.SmallInteger(), nullable=False, server_default="5"),
        sa.Column("status", sa.String(32), nullable=False, server_default="queued"),
        sa.Column("deps", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("lease_owner", sa.String(64), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sla_due", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("parent_task_id", sa.BigInteger(), nullable=True),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("error", sa.String(500), nullable=True),
    )
    op.create_index("uq_ai_agent_task_key", "ai_agent_task", ["tenant_id", "task_key"],
                    unique=True)
    op.create_index("ix_ai_agent_task_queue", "ai_agent_task",
                    ["tenant_id", "status", "priority"])
    op.create_index("ix_ai_agent_task_lease", "ai_agent_task",
                    ["tenant_id", "status", "lease_until"])

    op.create_table(
        "ai_agent_task_event",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("task_id", sa.BigInteger(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False, server_default="system"),
        sa.Column("payload", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.create_index("uq_ai_agent_task_event_seq", "ai_agent_task_event",
                    ["task_id", "seq"], unique=True)
    _rls("ai_agent_task_event")
    _rls("ai_agent_task")


def downgrade() -> None:
    op.drop_table("ai_agent_task_event")
    op.drop_table("ai_agent_task")
