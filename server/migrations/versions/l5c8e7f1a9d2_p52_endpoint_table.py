"""P52 完整版：ai_model_endpoint 落表（TECH §6；ADR-023「契约冻结在 I0、载体可后置」）。

口径（运行期单一来源不变）：
- 本表是 **YAML 注册表的登记快照**（seed_endpoints.py 从 ai/config/model_endpoints*.yaml
  幂等 UPSERT），运行期读取仍在 ai/contracts（YAML）——两者由 check_endpoint_sync.py
  机检锁定一致；运行期切表需先完成异步调用链改造（独立 ADR），不在本迁移内。
- 平台资产表（TECH §2 通用列例外：无 tenant_id，不进 RLS 体系——同 ai_mcp_server 口径）。

Revision ID: l5c8e7f1a9d2
Revises: k4b9f6d2e8c1
"""
from alembic import op
import sqlalchemy as sa

revision = "l5c8e7f1a9d2"
down_revision = "k4b9f6d2e8c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_model_endpoint",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("endpoint_id", sa.String(64), nullable=False, unique=True),
        sa.Column("kind", sa.String(8), nullable=False),               # prod | dev
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("model", sa.String(255), nullable=True),
        sa.Column("ctx_window", sa.BigInteger(), nullable=False),      # NOT NULL：CAC 预算基数（CONTRACTS §3.2）
        sa.Column("out_max", sa.BigInteger(), nullable=True),
        sa.Column("capabilities", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
        sa.Column("serving", sa.String(32), nullable=False),
        sa.Column("data_policy_fit", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="candidate"),
        sa.Column("max_concurrency", sa.BigInteger(), nullable=True),
        sa.Column("first_token_p95_ms", sa.BigInteger(), nullable=True),
        sa.Column("data_class_max", sa.SmallInteger(), nullable=True),
        sa.Column("streaming", sa.Boolean(), nullable=True),
        sa.Column("structured_json", sa.Boolean(), nullable=True),
        sa.Column("tool_calling", sa.Boolean(), nullable=True),
        sa.Column("tier", sa.String(16), nullable=True),               # local | cloud-masked | cloud
        sa.Column("byok", sa.Boolean(), nullable=True),
        sa.Column("weight_revision", sa.String(64), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("base_url", sa.String(255), nullable=True),
        sa.Column("evidence_tier", sa.String(16), nullable=True),      # smoke（kind=dev）——ADR-011
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_ai_model_endpoint_kind", "ai_model_endpoint", ["kind", "status"])


def downgrade() -> None:
    op.drop_index("ix_ai_model_endpoint_kind", table_name="ai_model_endpoint")
    op.drop_table("ai_model_endpoint")
