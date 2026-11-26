"""修复：llm_calls.trace_id 列缺失（f6a4b8e2c1d7 在本库只落了 agent_runs 一半）

Revision ID: d9f2c4e8b6a1
Revises: c8e5b2a9f4d7
Create Date: 2026-11-26

现象（PC/APP 验收中发现）：alembic_version=head 且 agent_runs.trace_id/索引在，
但 llm_calls.trace_id 与 ix_llm_calls_trace 缺失——网关每次 llm_calls 记账都报
UndefinedColumn（_record_llm_call 失败不阻断主流程但告警，B-G03「trace_id 三处同值」
在 llm_calls 侧断裂）。幂等补列（IF NOT EXISTS），对已正确的环境零影响。
"""
from alembic import op

revision = "d9f2c4e8b6a1"
down_revision = "c8e5b2a9f4d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE llm_calls ADD COLUMN IF NOT EXISTS trace_id VARCHAR(32)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_llm_calls_trace ON llm_calls (trace_id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_llm_calls_trace")
    op.execute("ALTER TABLE llm_calls DROP COLUMN IF EXISTS trace_id")
