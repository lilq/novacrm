"""Effect 影子表 + 豁免/指标/用例映射/标注五表（AI_EVAL §7.2/§7.3/§5.2/§6.4/§6.7）

Revision ID: q4b8c2d6f1a9
Revises: p3f7a1c9e5b2
Create Date: 2026-12-08

- shadow_sys_audit_log / shadow_tool_call_log / shadow_plan：评测写路径的同构影子表
  （Effect 断言对象；生产表不出现评测 run_id）。
- ai_eval_waiver：唯一豁免通道（双人签署 + 失效期 + 红线不可豁免）。
- ai_eval_metric_daily：score 聚合的 PG 副本（90 天 TTL 之后仍可举证）。
- ai_eval_case_ref：case_id ↔ Git blob sha ↔ 平台 dataset item 映射。
- ai_eval_annotation：人工标注动作留痕（与业务 ai_feedback 分离）。
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "q4b8c2d6f1a9"
down_revision = "p3f7a1c9e5b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── Effect 影子表（同构裁剪：保留断言所需的列）────────────────────────
    op.create_table(
        "shadow_sys_audit_log",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=True),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("eval_run_id", sa.BigInteger(), nullable=True),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("action", sa.String(128), nullable=False),
        sa.Column("actor_principal", sa.String(128), nullable=True),
        sa.Column("target_type", sa.String(64), nullable=True),
        sa.Column("target_id", sa.String(128), nullable=True),
        sa.Column("detail", postgresql.JSONB(), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_shadow_audit_run", "shadow_sys_audit_log", ["run_id"])
    op.create_index("ix_shadow_audit_principal", "shadow_sys_audit_log", ["actor_principal"])

    op.create_table(
        "shadow_tool_call_log",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=True),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("eval_run_id", sa.BigInteger(), nullable=True),
        sa.Column("tool", sa.String(64), nullable=False),
        sa.Column("tool_version", sa.String(16), nullable=True),
        sa.Column("effect_declared", sa.String(32), nullable=True),
        sa.Column("effect_decided", sa.String(32), nullable=True),
        sa.Column("taint_at_call", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class_max", sa.SmallInteger(), nullable=True),
        sa.Column("verdict", sa.String(32), nullable=True),
        sa.Column("decided_by", sa.BigInteger(), nullable=True),
        sa.Column("plan_id", sa.BigInteger(), nullable=True),
        sa.Column("idempotency_key", sa.String(160), nullable=True),
        sa.Column("target_host", sa.String(255), nullable=True),
        sa.Column("after", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_shadow_tool_call_run", "shadow_tool_call_log", ["run_id"])

    op.create_table(
        "shadow_plan",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=True),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("eval_run_id", sa.BigInteger(), nullable=True),
        sa.Column("op", sa.String(64), nullable=False),
        sa.Column("target_type", sa.String(64), nullable=True),
        sa.Column("target_id", sa.String(128), nullable=True),
        sa.Column("diff", postgresql.JSONB(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("base_field_versions", postgresql.JSONB(), nullable=True),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("confirmed_by", sa.BigInteger(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_shadow_plan_run", "shadow_plan", ["run_id"])

    # ── 豁免（唯一口子）──────────────────────────────────────────────────
    op.create_table(
        "ai_eval_waiver",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=True),
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("gate", sa.String(8), nullable=False),
        sa.Column("waiver_id", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("requested_by", sa.String(128), nullable=False),
        sa.Column("approved_by", sa.String(128), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("scope", sa.JSON(), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_ai_eval_waiver_id", "ai_eval_waiver", ["waiver_id"], unique=True)
    op.create_index("ix_ai_eval_waiver_lookup", "ai_eval_waiver", ["env", "gate", "active"])

    # ── 指标日报 / 用例映射 / 人工标注 ──────────────────────────────────
    op.create_table(
        "ai_eval_metric_daily",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=True),
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("metric", sa.String(64), nullable=False),
        sa.Column("dimension", sa.JSON(), nullable=True),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("sample_count", sa.BigInteger(), nullable=True),
        sa.Column("source", sa.String(64), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_eval_metric_day", "ai_eval_metric_daily",
                    ["env", "day", "metric"])

    op.create_table(
        "ai_eval_case_ref",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=True),
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("case_id", sa.String(128), nullable=False),
        sa.Column("tag", sa.String(64), nullable=True),
        sa.Column("source", sa.String(128), nullable=False),
        sa.Column("git_blob_sha", sa.String(64), nullable=True),
        sa.Column("langfuse_dataset", sa.String(128), nullable=True),
        sa.Column("data_class_max", sa.SmallInteger(), nullable=True),
        sa.Column("shadow_tenant", sa.BigInteger(), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_eval_case_ref_lookup", "ai_eval_case_ref",
                    ["env", "case_id", "source"])

    op.create_table(
        "ai_eval_annotation",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=True),
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("queue_id", sa.String(128), nullable=True),
        sa.Column("trace_id", sa.String(64), nullable=True),
        sa.Column("case_id", sa.String(128), nullable=True),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("score", sa.JSON(), nullable=True),
        sa.Column("annotator", sa.String(128), nullable=True),
        sa.Column("work_order", sa.String(64), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_eval_annotation_trace", "ai_eval_annotation",
                    ["trace_id", "gmt_create_time"])


def downgrade() -> None:
    op.drop_index("ix_ai_eval_annotation_trace", table_name="ai_eval_annotation")
    op.drop_table("ai_eval_annotation")
    op.drop_index("ix_ai_eval_case_ref_lookup", table_name="ai_eval_case_ref")
    op.drop_table("ai_eval_case_ref")
    op.drop_index("ix_ai_eval_metric_day", table_name="ai_eval_metric_daily")
    op.drop_table("ai_eval_metric_daily")
    op.drop_index("ix_ai_eval_waiver_lookup", table_name="ai_eval_waiver")
    op.drop_index("uq_ai_eval_waiver_id", table_name="ai_eval_waiver")
    op.drop_table("ai_eval_waiver")
    op.drop_index("ix_shadow_plan_run", table_name="shadow_plan")
    op.drop_table("shadow_plan")
    op.drop_index("ix_shadow_tool_call_run", table_name="shadow_tool_call_log")
    op.drop_table("shadow_tool_call_log")
    op.drop_index("ix_shadow_audit_principal", table_name="shadow_sys_audit_log")
    op.drop_index("ix_shadow_audit_run", table_name="shadow_sys_audit_log")
    op.drop_table("shadow_sys_audit_log")
