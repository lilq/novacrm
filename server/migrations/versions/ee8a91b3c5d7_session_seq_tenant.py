"""会话事件唯一键补 tenant_id：跨租户同名 session_id 不得互撞（多租户缺陷修复）。

原索引 `(session_id, seq)` 把不同租户的短会话标识当成同一空间——两个租户都用 `s1` 时
第二个租户无法写入（UniqueViolation）。改为 `(tenant_id, session_id, seq)`。

Revision ID: ee8a91b3c5d7
Revises: dd7f809203b4
Create Date: 2026-12-13
"""
from alembic import op

revision = "ee8a91b3c5d7"
down_revision = "dd7f809203b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_ai_session_events_session_seq")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_session_events_session_seq "
               "ON ai_session_events (tenant_id, session_id, seq)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_ai_session_events_session_seq")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_session_events_session_seq "
               "ON ai_session_events (session_id, seq)")
