"""评测门禁账本补列 + 基线表（AI_EVAL §5.3〔E22〕/§9.3）

Revision ID: p3f7a1c9e5b2
Revises: n9c4e1a7b3d5
Create Date: 2026-12-08

- ai_eval_gate 补可复现钉扎列：case_set_sha / grader_sha / baseline_ref / waiver_id /
  evidence_tier / source / gate_version（结论永久保留，明细仍在 Git/Langfuse）
- 新增 ai_eval_baseline：已批准基线摘要（权威工件为 Git `ai/evals/baselines/*.json`）
"""
from alembic import op
import sqlalchemy as sa

revision = "p3f7a1c9e5b2"
down_revision = "n9c4e1a7b3d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ai_eval_gate", sa.Column("case_set_sha", sa.String(64)))
    op.add_column("ai_eval_gate", sa.Column("grader_sha", sa.String(64)))
    op.add_column("ai_eval_gate", sa.Column("baseline_ref", sa.String(255)))
    op.add_column("ai_eval_gate", sa.Column("waiver_id", sa.String(64)))
    op.add_column("ai_eval_gate", sa.Column("evidence_tier", sa.String(16),
                                            nullable=False, server_default="production"))
    op.add_column("ai_eval_gate", sa.Column("source", sa.String(128)))
    op.add_column("ai_eval_gate", sa.Column("gate_version", sa.String(64)))
    op.create_index("ix_ai_eval_gate_gate_time", "ai_eval_gate", ["gate", "gmt_create_time"],
                    unique=False)
    op.create_index("ix_ai_eval_gate_case_set", "ai_eval_gate", ["case_set_sha"], unique=False)

    op.create_table(
        "ai_eval_baseline",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=True),
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("gate", sa.String(8), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False, server_default="1"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("metrics", sa.JSON(), nullable=True),
        sa.Column("cases", sa.JSON(), nullable=True),
        sa.Column("envelope", sa.JSON(), nullable=True),
        sa.Column("approved_by", sa.String(128), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_eval_baseline_tenant_id", "ai_eval_baseline", ["tenant_id"])
    op.create_index("ix_ai_eval_baseline_lookup", "ai_eval_baseline",
                    ["env", "gate", "name", "version"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_ai_eval_baseline_lookup", table_name="ai_eval_baseline")
    op.drop_index("ix_ai_eval_baseline_tenant_id", table_name="ai_eval_baseline")
    op.drop_table("ai_eval_baseline")
    op.drop_index("ix_ai_eval_gate_case_set", table_name="ai_eval_gate")
    op.drop_index("ix_ai_eval_gate_gate_time", table_name="ai_eval_gate")
    for col in ("gate_version", "source", "evidence_tier", "waiver_id",
                "baseline_ref", "grader_sha", "case_set_sha"):
        op.drop_column("ai_eval_gate", col)
