"""EV6：改进闭环证据链表 ai_improvement_run（聚合索引，不复制证据正文）

一次「失败发现 → 候选修订 → paired 评测 → 灰度发布 → 采用/回退」聚合为一件可追溯的事；
引用指向 ai_eval_gate / ai_run_events / sys_audit_log，与「runlog 不建第二套哈希链」同一分工。

Revision ID: aa1b2c3d4e5f6
Revises: z3a4b5c6d7e8
Create Date: 2026-12-12
"""
from alembic import op

revision = "aa1b2c3d4e5f6"
down_revision = "z3a4b5c6d7e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_improvement_run (
            id BIGINT PRIMARY KEY,
            tenant_id BIGINT NOT NULL DEFAULT 0,
            version INTEGER NOT NULL DEFAULT 1,
            deleted_at TIMESTAMPTZ NULL,
            archive_state SMALLINT NOT NULL DEFAULT 0,
            data_class SMALLINT NOT NULL DEFAULT 2,
            obj_principals TEXT[] NOT NULL DEFAULT '{}',
            acl_epoch BIGINT NOT NULL DEFAULT 0,
            taint SMALLINT NOT NULL DEFAULT 0,
            field_taint JSON NOT NULL DEFAULT '{}',
            kind VARCHAR(32) NOT NULL,
            trigger VARCHAR(32) NOT NULL,
            skill_id VARCHAR(128) NULL,
            baseline_skill_version VARCHAR(32) NULL,
            baseline_body_sha VARCHAR(64) NULL,
            candidate_skill_version VARCHAR(32) NULL,
            candidate_body_sha VARCHAR(64) NULL,
            source_refs JSON NULL,
            paired_gate_id BIGINT NULL,
            publish_gate_id BIGINT NULL,
            draft_id BIGINT NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'proposed',
            proposed_by VARCHAR(128) NULL,
            approved_by VARCHAR(128) NULL,
            published_at TIMESTAMPTZ NULL,
            adopted_at TIMESTAMPTZ NULL,
            rollback_at TIMESTAMPTZ NULL,
            notes VARCHAR(400) NULL,
            creator_id BIGINT NULL,
            creator_name VARCHAR(128) NULL,
            modifier_id BIGINT NULL,
            modifier_name VARCHAR(128) NULL,
            gmt_create_time TIMESTAMPTZ NOT NULL DEFAULT now(),
            gmt_modify_time TIMESTAMPTZ NULL,
            actor_type SMALLINT NOT NULL DEFAULT 1
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_ai_improvement_run_skill ON ai_improvement_run (tenant_id, skill_id, gmt_create_time)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_ai_improvement_run_status ON ai_improvement_run (status, gmt_create_time)")
    # RLS：与 ai_skill 同口径（平台级 tenant_id=0 行对租户不可见由查询侧保证）
    op.execute("ALTER TABLE ai_improvement_run ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_improvement_run FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE tablename = 'ai_improvement_run' AND policyname = 'ai_improvement_run_tenant'
            ) THEN
                CREATE POLICY ai_improvement_run_tenant ON ai_improvement_run
                    USING (tenant_id = current_setting('app.tenant_id', true)::bigint)
                    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::bigint);
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ai_improvement_run")
