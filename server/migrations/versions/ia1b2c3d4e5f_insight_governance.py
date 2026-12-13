"""AI 洞察与报告治理地基（AI_INSIGHT_GOVERNANCE_DESIGN 波次 0）

Revision ID: ia1b2c3d4e5f
Revises: c4d5e6f7a8b9
Create Date: 2026-12-13

内容：
- 报告制品：ai_fact_bundle / ai_report / ai_report_revision / ai_report_publish_attempt / ai_report_render_metric
- 批量复核：ai_review_batch / ai_review_item
- 治理附属：ai_content_provenance / ai_decision_ledger / crm_contact_influence / tenant_agent_manifest
- MCP client token 轮换宽限列
- 新能力 Feature Flag（默认关闭）
"""
from alembic import op
import sqlalchemy as sa

revision = "ia1b2c3d4e5f"
down_revision = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"


def _mixins() -> list[sa.Column]:
    """TenantMixin + AuditMixin 的通用列（与 infra/db.py 保持同口径）。"""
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


def _rlS(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})")


def _drop_rlS(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    # ── 报告制品 ─────────────────────────────────────────────────────
    op.create_table(
        "ai_fact_bundle",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("payload_sha", sa.String(64), nullable=False),
        sa.Column("data_quality", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
    )
    op.create_index("ix_ai_fact_bundle_period", "ai_fact_bundle",
                    ["tenant_id", "kind", "period_start", "period_end"])

    op.create_table(
        "ai_report",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("current_revision_id", sa.BigInteger(), nullable=True),
        sa.Column("latest_published_revision_id", sa.BigInteger(), nullable=True),
        sa.Column("approved_by", sa.BigInteger(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("uq_ai_report_active", "ai_report",
                    ["tenant_id", "kind", "period_start", "period_end"], unique=True,
                    postgresql_where=sa.text("deleted_at IS NULL"))
    op.create_index("ix_ai_report_period", "ai_report",
                    ["tenant_id", "kind", "gmt_create_time"])

    op.create_table(
        "ai_report_revision",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("report_id", sa.BigInteger(), nullable=False),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("content_md", sa.Text(), nullable=False),
        sa.Column("content_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("content_sha", sa.String(64), nullable=False),
        sa.Column("fact_bundle_id", sa.BigInteger(), nullable=True),
        sa.Column("generated_by", sa.String(16), nullable=False, server_default="llm"),
        sa.Column("skill_id", sa.String(128), nullable=True),
        sa.Column("skill_version", sa.String(32), nullable=True),
        sa.Column("model", sa.String(128), nullable=True),
        sa.Column("degraded", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("degraded_reason", sa.String(64), nullable=True),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
    )
    op.create_index("uq_ai_report_revision_no", "ai_report_revision",
                    ["tenant_id", "report_id", "revision_no"], unique=True)
    op.create_index("ix_ai_report_revision_report", "ai_report_revision",
                    ["tenant_id", "report_id", "gmt_create_time"])

    op.create_table(
        "ai_report_publish_attempt",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("report_id", sa.BigInteger(), nullable=False),
        sa.Column("revision_id", sa.BigInteger(), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("external_id", sa.String(128), nullable=True),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
    )
    op.create_index("uq_ai_report_publish_attempt_sent", "ai_report_publish_attempt",
                    ["tenant_id", "idempotency_key"], unique=True,
                    postgresql_where=sa.text("status = 'sent'"))
    op.create_index("ix_ai_report_publish_attempt_key", "ai_report_publish_attempt",
                    ["tenant_id", "idempotency_key", "attempted_at"])
    op.create_index("ix_ai_report_publish_attempt_report", "ai_report_publish_attempt",
                    ["tenant_id", "report_id", "revision_id", "channel"])

    op.create_table(
        "ai_report_render_metric",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("report_id", sa.BigInteger(), nullable=False),
        sa.Column("revision_id", sa.BigInteger(), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("degraded", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("score", sa.Float(), nullable=True),
    )
    op.create_index("ix_ai_report_render_metric_report", "ai_report_render_metric",
                    ["tenant_id", "report_id", "gmt_create_time"])

    # ── 批量复核 ─────────────────────────────────────────────────────
    op.create_table(
        "ai_review_batch",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("source", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("total", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_ai_review_batch_kind", "ai_review_batch",
                    ["tenant_id", "kind", "status", "gmt_create_time"])

    op.create_table(
        "ai_review_item",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("batch_id", sa.BigInteger(), nullable=False),
        sa.Column("item_key", sa.String(64), nullable=False),
        sa.Column("item_type", sa.String(32), nullable=False),
        sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("recommended_action", sa.String(16), nullable=True),
        sa.Column("risk", sa.String(16), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("decision", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("decided_by", sa.BigInteger(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("base_version", sa.Integer(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("uq_ai_review_item_key", "ai_review_item",
                    ["tenant_id", "batch_id", "item_key"], unique=True,
                    postgresql_where=sa.text("deleted_at IS NULL"))
    op.create_index("ix_ai_review_item_decision", "ai_review_item",
                    ["tenant_id", "batch_id", "decision"])

    # ── 治理附属 ─────────────────────────────────────────────────────
    op.create_table(
        "ai_content_provenance",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("obj_type", sa.String(64), nullable=False),
        sa.Column("obj_id", sa.BigInteger(), nullable=False),
        sa.Column("field_name", sa.String(64), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("ai_generated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("human_edited", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("edit_distance", sa.Integer(), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("skill_id", sa.String(128), nullable=True),
        sa.Column("skill_version", sa.String(32), nullable=True),
        sa.Column("model", sa.String(128), nullable=True),
    )
    op.create_index("ix_ai_content_provenance_obj", "ai_content_provenance",
                    ["tenant_id", "obj_type", "obj_id", "field_name"])
    op.create_index("ix_ai_content_provenance_run", "ai_content_provenance",
                    ["tenant_id", "run_id"])

    op.create_table(
        "ai_decision_ledger",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("obj_type", sa.String(64), nullable=False),
        sa.Column("obj_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("ai_value", sa.JSON(), nullable=True),
        sa.Column("human_value", sa.JSON(), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("caveat", sa.String(500), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=True),
        sa.Column("decided_by", sa.BigInteger(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("taxonomy_version", sa.String(32), nullable=True),
        sa.Column("skill_id", sa.String(128), nullable=True),
        sa.Column("skill_version", sa.String(32), nullable=True),
    )
    op.create_index("ix_ai_decision_ledger_obj", "ai_decision_ledger",
                    ["tenant_id", "obj_type", "obj_id", "kind"])
    op.create_index("ix_ai_decision_ledger_expire", "ai_decision_ledger",
                    ["tenant_id", "expires_at"])

    op.create_table(
        "crm_contact_influence",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("customer_id", sa.BigInteger(), nullable=False),
        sa.Column("contact_id", sa.BigInteger(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("components", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("reasons", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("rank", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("share", sa.Float(), nullable=False, server_default="0"),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rank_version", sa.String(32), nullable=False),
    )
    op.create_index("uq_crm_contact_influence_active", "crm_contact_influence",
                    ["tenant_id", "customer_id", "contact_id"], unique=True,
                    postgresql_where=sa.text("deleted_at IS NULL"))
    op.create_index("ix_crm_contact_influence_rank", "crm_contact_influence",
                    ["tenant_id", "customer_id", "rank"])

    op.create_table(
        "tenant_agent_manifest",
        *_mixins(),
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("manifest_version", sa.Integer(), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("content_sha", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("approved_by", sa.BigInteger(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("uq_tenant_agent_manifest_version", "tenant_agent_manifest",
                    ["tenant_id", "manifest_version"], unique=True,
                    postgresql_where=sa.text("deleted_at IS NULL"))

    # ── MCP client token 轮换宽限 ─────────────────────────────────────
    op.add_column("sys_oauth_client", sa.Column("previous_secret_hash", sa.String(64), nullable=True))
    op.add_column("sys_oauth_client", sa.Column("previous_expires_at", sa.DateTime(timezone=True),
                                                nullable=True))
    op.create_index("ix_oauth_client_prev_hash", "sys_oauth_client", ["previous_secret_hash"])

    # ── RLS（所有带 tenant_id 的新表）────────────────────────────────
    for table in (
        "ai_fact_bundle", "ai_report", "ai_report_revision", "ai_report_publish_attempt",
        "ai_report_render_metric", "ai_review_batch", "ai_review_item",
        "ai_content_provenance", "ai_decision_ledger", "crm_contact_influence",
        "tenant_agent_manifest",
    ):
        _rlS(table)

    # ── Feature Flag（默认关闭；公开设置界面可见）────────────────────
    flags = (
        ("ff_report_artifact", "off"),
        ("ff_ranking_v2", "off"),
        ("ff_prefilter", "off"),
        ("ff_taxonomy_v2", "off"),
        ("ff_batch_review", "off"),
        ("ff_report_publish", "off"),
        ("ff_contact_influence", "off"),
        ("ff_collab_metrics", "off"),
        ("ff_decision_ledger", "off"),
        ("ff_agent_manifest", "off"),
    )
    for i, (key, value) in enumerate(flags, start=1):
        op.execute(
            "INSERT INTO sys_feature_flag (id, tenant_id, flag_key, enabled, value, updated_at) "
            f"VALUES ({407000000000000000 + i}, NULL, '{key}', false, '\"{value}\"'::json, now()) "
            "ON CONFLICT (flag_key) WHERE tenant_id IS NULL DO NOTHING")


def downgrade() -> None:
    for table in (
        "tenant_agent_manifest", "crm_contact_influence", "ai_decision_ledger",
        "ai_content_provenance", "ai_review_item", "ai_review_batch",
        "ai_report_render_metric", "ai_report_publish_attempt", "ai_report_revision",
        "ai_report", "ai_fact_bundle",
    ):
        _drop_rlS(table)
        op.drop_table(table)
    op.drop_index("ix_oauth_client_prev_hash", table_name="sys_oauth_client")
    op.drop_column("sys_oauth_client", "previous_expires_at")
    op.drop_column("sys_oauth_client", "previous_secret_hash")
