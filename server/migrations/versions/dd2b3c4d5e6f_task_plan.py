"""CC6 任务计划模式 ai_task_plan / ai_task_plan_step（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §3.1）

计划 = 只读探索产出，不是写入 Plan；批准后创建新的执行 run（agent_runs.parent_run_id）。
两表 FORCE RLS（租户隔离）；应用角色 SELECT/INSERT/UPDATE（步骤状态机需要更新），
不授 DELETE（审计事实不物理删）。

Revision ID: dd2b3c4d5e6f
Revises: cc1a2b3c4d5e
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa

revision = "dd2b3c4d5e6f"
down_revision = "cc1a2b3c4d5e"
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
        "ai_task_plan",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("goal", sa.Text(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending_approval"),
        sa.Column("plan_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("approved_by", sa.BigInteger(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_by", sa.BigInteger(), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reject_reason", sa.Text(), nullable=True),
        sa.Column("execute_run_id", sa.BigInteger(), nullable=True),
    )
    op.create_index("uq_ai_task_plan_run", "ai_task_plan", ["tenant_id", "run_id"], unique=True)
    op.create_index("ix_ai_task_plan_status", "ai_task_plan", ["tenant_id", "status"])

    op.create_table(
        "ai_task_plan_step",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("tool_ids", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("evidence_key", sa.String(128), nullable=True),
    )
    op.create_index("uq_ai_task_plan_step_seq", "ai_task_plan_step", ["plan_id", "seq"],
                    unique=True)
    op.create_index("ix_ai_task_plan_step_status", "ai_task_plan_step",
                    ["tenant_id", "plan_id", "status"])
    _rls("ai_task_plan_step")
    _rls("ai_task_plan")


def downgrade() -> None:
    op.drop_table("ai_task_plan_step")
    op.drop_table("ai_task_plan")
