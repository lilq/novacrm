"""CC9 会话索引 ai_session_index（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §3.4）

`ai_session_events` 的只读投影：列表/搜索/标题只读本表，事件表仍是唯一事实源，
可随时全量重建。租户/成员双键 + FORCE RLS；应用角色 SELECT/INSERT/UPDATE（投影需要
更新标题/摘要/最后消息），不授 DELETE（重建走 owner 脚本）。

Revision ID: cc1a2b3c4d5e
Revises: ia1b2c3d4e5f
Create Date: 2026-12-13
"""
from alembic import op

revision = "cc1a2b3c4d5e"
down_revision = "ia1b2c3d4e5f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_session_index (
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
            membership_id BIGINT NOT NULL,
            session_id VARCHAR(64) NOT NULL,
            title VARCHAR(128) NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            status VARCHAR(16) NOT NULL DEFAULT 'active',
            last_message_at TIMESTAMPTZ NULL,
            last_seq INTEGER NOT NULL DEFAULT 0,
            tsv TSVECTOR NULL,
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
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_session_index_member_session "
        "ON ai_session_index (tenant_id, membership_id, session_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_ai_session_index_list "
        "ON ai_session_index (tenant_id, membership_id, last_message_at DESC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_ai_session_index_tsv "
        "ON ai_session_index USING GIN (tsv)"
    )
    op.execute("ALTER TABLE ai_session_index ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_session_index FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE tablename = 'ai_session_index' AND policyname = 'ai_session_index_tenant'
            ) THEN
                CREATE POLICY ai_session_index_tenant ON ai_session_index
                    USING (tenant_id = current_setting('app.tenant_id', true)::bigint)
                    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::bigint);
            END IF;
        END $$;
        """
    )
    op.execute("REVOKE ALL ON ai_session_index FROM PUBLIC")
    op.execute("REVOKE ALL ON ai_session_index FROM novacrm_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON ai_session_index TO novacrm_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ai_session_index")
