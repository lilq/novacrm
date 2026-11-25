"""B-G03：trace_id 三处同值（agent_runs / llm_calls 加列；TaskCard 随 run 生成携带）

Revision ID: f6a4b8e2c1d7
Revises: e3b7c1d9f5a2
Create Date: 2026-11-26

口径（AI_DESIGN §10.1 / TECH §6 agent_runs.trace_id = OTel trace id = Langfuse trace id）：
- 网关每次调用在 trace_id_hex 上下文内；agent run 与 llm_call 记账行落同值——运维页深链
- 只加法迁移（NULLABLE）；OTLP 导出经 NOVA_OTEL_ENDPOINT 开关（未配置不导出——观测是叠加）
"""
from alembic import op
import sqlalchemy as sa

revision = "f6a4b8e2c1d7"
down_revision = "e3b7c1d9f5a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("trace_id", sa.String(32), nullable=True))
    op.add_column("llm_calls", sa.Column("trace_id", sa.String(32), nullable=True))
    op.create_index("ix_agent_runs_trace", "agent_runs", ["trace_id"])
    op.create_index("ix_llm_calls_trace", "llm_calls", ["trace_id"])


def downgrade() -> None:
    op.drop_index("ix_llm_calls_trace", table_name="llm_calls")
    op.drop_index("ix_agent_runs_trace", table_name="agent_runs")
    op.drop_column("llm_calls", "trace_id")
    op.drop_column("agent_runs", "trace_id")
