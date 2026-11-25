"""B-R02 收口：ai_derived / trigger_cursor 进 RLS 体系

Revision ID: b8e3a1f5c7d2
Revises: a5d8f2c7e4b1
Create Date: 2026-11-26

口径（f4a1e8c6b2d9 同款——RLS 单测形态的启动断言在 B-R02 落表后立即抓到遗漏，85→87 表）：
- ai_derived：租户行等值隔离；派生层是 AI 对租户对象的判断结果，跨租户零可见
- trigger_cursor：游标按租户隔离（增量巡检的处理点也是租户资产）
"""
from alembic import op

revision = "b8e3a1f5c7d2"
down_revision = "a5d8f2c7e4b1"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"
TABLES = ("ai_derived", "trigger_cursor")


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
