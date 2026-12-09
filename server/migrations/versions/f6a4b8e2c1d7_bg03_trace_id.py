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
    # 幂等化（2026-12-09 全新库从零重建实证）：e521559949eb（i0_core_tables）的建表 DDL 已并入
    # agent_runs.trace_id——本迁移的 add_column 对全新库抛 DuplicateColumn（历史上仅对演进库有效，
    # d9f2c4e8b6a1 幂等补丁的同类先例）。IF NOT EXISTS 对演进库零影响；既有列宽 64 保持（32 hex 写入无影响）。
    op.execute("ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS trace_id VARCHAR(32)")
    op.execute("ALTER TABLE llm_calls ADD COLUMN IF NOT EXISTS trace_id VARCHAR(32)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_agent_runs_trace ON agent_runs (trace_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_llm_calls_trace ON llm_calls (trace_id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_llm_calls_trace")
    op.execute("DROP INDEX IF EXISTS ix_agent_runs_trace")
    op.execute("ALTER TABLE llm_calls DROP COLUMN IF EXISTS trace_id")
    op.execute("ALTER TABLE agent_runs DROP COLUMN IF EXISTS trace_id")
