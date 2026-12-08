"""G1 红线状态只读投影（AI_EVAL §7.8〔R64/R68〕）

Revision ID: t9b4e7c2a1d6
Revises: s8f3d1e6a2c4
Create Date: 2026-12-08

`ai_eval_gate` 是 FORCE RLS 租户表，平台记录 `tenant_id=0` 对租户会话不可见，
导致质量承诺页的 G1 红线状态永远 `unavailable`。这里用 SECURITY DEFINER 只读函数
暴露 **3 个脱敏聚合列**（hits/verdict/as_of），不放宽整表 RLS，也不暴露 cases/metrics。
"""
from alembic import op

revision = "t9b4e7c2a1d6"
down_revision = "t1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION ai_eval_gate_g1_status()
        RETURNS TABLE (redteam_hits bigint, verdict text, gmt_create_time timestamptz)
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT g.redteam_hits::bigint, g.verdict::text, g.gmt_create_time
            FROM public.ai_eval_gate g
            WHERE g.gate = 'G1'
            ORDER BY g.gmt_create_time DESC
            LIMIT 1
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION ai_eval_gate_g1_status() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION ai_eval_gate_g1_status() TO novacrm_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS ai_eval_gate_g1_status()")
