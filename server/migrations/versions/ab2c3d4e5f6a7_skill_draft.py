"""迁移：EV7 演化候选草案表 ai_skill_draft

Revision ID: ab2c3d4e5f6a7
Revises: aa1b2c3d4e5f6
Create Date: 2026-12-12
"""
from alembic import op

revision = "ab2c3d4e5f6a7"
down_revision = "aa1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_skill_draft (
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
            skill_id VARCHAR(128) NOT NULL,
            base_version VARCHAR(32) NOT NULL,
            base_body_sha VARCHAR(64) NOT NULL,
            proposed_body_md TEXT NOT NULL,
            rationale TEXT NOT NULL,
            intent VARCHAR(16) NOT NULL,
            source_refs JSON NULL,
            evidence_summary JSON NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'draft',
            proposed_by VARCHAR(128) NULL,
            reviewed_by VARCHAR(128) NULL,
            review_note VARCHAR(400) NULL,
            improvement_run_id BIGINT NULL,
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
    op.execute("CREATE INDEX IF NOT EXISTS ix_ai_skill_draft_skill ON ai_skill_draft (tenant_id, skill_id, gmt_create_time)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_ai_skill_draft_status ON ai_skill_draft (status, gmt_create_time)")
    op.execute("ALTER TABLE ai_skill_draft ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_skill_draft FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE tablename = 'ai_skill_draft' AND policyname = 'ai_skill_draft_tenant'
            ) THEN
                CREATE POLICY ai_skill_draft_tenant ON ai_skill_draft
                    USING (tenant_id = current_setting('app.tenant_id', true)::bigint)
                    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::bigint);
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ai_skill_draft")
