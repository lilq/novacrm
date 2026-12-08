"""评测/影子表补齐 FORCE RLS（AI_SECURITY §3.2 / TECH 〔T3〕）

Revision ID: u2c3d4e5f6a7
Revises: t9b4e7c2a1d6
Create Date: 2026-12-08

q4b8c2d6f1a9 建的 8 张表都带 tenant_id，但漏了 ENABLE/FORCE RLS：
- shadow_sys_audit_log / shadow_tool_call_log / shadow_plan（评测影子租户）
- ai_eval_waiver / ai_eval_metric_daily / ai_eval_case_ref / ai_eval_annotation

这些表虽不直接暴露给业务 API，但影子表承载评测写路径、eval 表承载跨租户评测副本；
缺 RLS 会让应用角色在租户上下文之外读写其它租户的行，违背「带 tenant_id 的表必须
全部 ENABLE + FORCE + tenant_isolation」的启动断言（/health 的 rls.enabled 因此为 false）。

策略口径与 r7e2c9a4f1d8 一致：只认事务级 app.tenant_id；未绑定 → 查不到任何行（fail-closed）。
平台作业统一以 tenant_id=0 绑定（scripts/eval_*）；评测标注/删除权作业按行所属租户绑定。
"""
from alembic import op
import sqlalchemy as sa

revision = "u2c3d4e5f6a7"
down_revision = "t9b4e7c2a1d6"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"

_TABLES = (
    "shadow_sys_audit_log",
    "shadow_tool_call_log",
    "shadow_plan",
    "ai_eval_waiver",
    "ai_eval_baseline",
    "ai_eval_metric_daily",
    "ai_eval_case_ref",
    "ai_eval_annotation",
)


def upgrade() -> None:
    for table in _TABLES:
        op.execute(sa.text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation ON {table}"))
        op.execute(sa.text(f"CREATE POLICY tenant_isolation ON {table} "
                           f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})"))


def downgrade() -> None:
    for table in _TABLES:
        op.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation ON {table}"))
        op.execute(sa.text(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY"))
