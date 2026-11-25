"""B-G04 收口：tool_call_log / ai_run_context 进 RLS 体系（87→89 FORCE）

Revision ID: d2f6a9c4e8b3
Revises: c1d9e5b3a7f2
Create Date: 2026-11-26

RLS 单测（test_tenant_tables_force_rls）第三次在落表后立即抓到遗漏——「新增带 tenant_id 的表
必须同迁移配 RLS」已在 B5/B6 两次实证，本次是第三例；机检的存在价值即此。
"""
from alembic import op

revision = "d2f6a9c4e8b3"
down_revision = "c1d9e5b3a7f2"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"
TABLES = ("tool_call_log", "ai_run_context")


def upgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {t} "
            f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY")
