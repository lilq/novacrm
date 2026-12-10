"""阶段 3.2：runner 影子对比表 ai_runner_shadow_pair（实施计划 13.1）

背景：runner 从 legacy 切 pydantic-ai 前必须先在 shadow 档双跑——legacy 结果生效，
新路径结果只落本表做对比。为什么不是「另建一套账本」：tokens/成本仍写 `llm_calls`
（`kind='shadow'` → `cost_pool='platform'`），本表只存**指针与差异**，避免双份事实源。

Revision ID: w4e5f6a7b8c9
Revises: v3d4e5f6a7b8
Create Date: 2026-12-10
"""
from alembic import op

revision = "w4e5f6a7b8c9"
down_revision = "v3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 幂等（与 B-G03 迁移同口径）：全新库从零重建时重复执行不报错
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_runner_shadow_pair (
            id BIGINT PRIMARY KEY,
            tenant_id BIGINT NOT NULL,
            run_id BIGINT NULL,
            agent_id VARCHAR(64) NOT NULL,
            skill VARCHAR(64) NOT NULL,
            skill_version VARCHAR(32) NULL,
            legacy_call_id BIGINT NULL,
            shadow_call_id BIGINT NULL,
            parse_ok_legacy BOOLEAN NOT NULL DEFAULT false,
            parse_ok_shadow BOOLEAN NOT NULL DEFAULT false,
            field_diff JSON NULL,
            latency_ms_legacy INTEGER NULL,
            latency_ms_shadow INTEGER NULL,
            verdict VARCHAR(16) NOT NULL,
            gmt_create_time TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_shadow_pair_agent ON ai_runner_shadow_pair (tenant_id, agent_id, gmt_create_time)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_shadow_pair_verdict ON ai_runner_shadow_pair (verdict, gmt_create_time)")
    # RLS：与 llm_calls 同口径（租户只能看自己的影子对）
    op.execute("ALTER TABLE ai_runner_shadow_pair ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_runner_shadow_pair FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE tablename = 'ai_runner_shadow_pair' AND policyname = 'ai_runner_shadow_pair_tenant'
            ) THEN
                CREATE POLICY ai_runner_shadow_pair_tenant ON ai_runner_shadow_pair
                    USING (tenant_id = current_setting('app.tenant_id', true)::bigint)
                    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::bigint);
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ai_runner_shadow_pair")
