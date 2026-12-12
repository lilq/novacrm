"""迁移：EV8 逐笔授权表 ai_stepup_grant（challenge → confirm → 一次性 consume）

Revision ID: ac3d4e5f6a7b8
Revises: ab2c3d4e5f6a7
Create Date: 2026-12-12
"""
from alembic import op

revision = "ac3d4e5f6a7b8"
down_revision = "ab2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_stepup_grant (
            id BIGINT PRIMARY KEY,
            tenant_id BIGINT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            deleted_at TIMESTAMPTZ NULL,
            archive_state SMALLINT NOT NULL DEFAULT 0,
            data_class SMALLINT NOT NULL DEFAULT 2,
            obj_principals TEXT[] NOT NULL DEFAULT '{}',
            acl_epoch BIGINT NOT NULL DEFAULT 0,
            taint SMALLINT NOT NULL DEFAULT 0,
            field_taint JSON NOT NULL DEFAULT '{}',
            target_type VARCHAR(32) NOT NULL,
            target_id VARCHAR(128) NOT NULL,
            challenge VARCHAR(64) NOT NULL,
            code_hash VARCHAR(64) NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            consumed_at TIMESTAMPTZ NULL,
            consumed_by VARCHAR(128) NULL,
            created_by VARCHAR(128) NULL,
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
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_stepup_grant_challenge ON ai_stepup_grant (tenant_id, challenge)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_ai_stepup_grant_target ON ai_stepup_grant (tenant_id, target_type, target_id, gmt_create_time)")
    op.execute("ALTER TABLE ai_stepup_grant ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_stepup_grant FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE tablename = 'ai_stepup_grant' AND policyname = 'ai_stepup_grant_tenant'
            ) THEN
                CREATE POLICY ai_stepup_grant_tenant ON ai_stepup_grant
                    USING (tenant_id = current_setting('app.tenant_id', true)::bigint)
                    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::bigint);
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ai_stepup_grant")
