"""迁移：HM1 会话事件表 ai_session_events（AI_HARNESS_MIGRATION_DESIGN §3.1）

copilot 会话交互史 append-only 唯一事实源：LLM 历史=纯函数派生、压缩=遮蔽不删除、
fork=前缀继承。应用角色仅 INSERT/SELECT（权限级 append-only，与 ai_run_events 同款）；
RLS 双向策略；UNIQUE(session_id, seq) 兜底并发 seq。

Revision ID: c4d5e6f7a8b9
Revises: a9b8c7d6e5f4
Create Date: 2026-12-13
"""
from alembic import op

revision = "c4d5e6f7a8b9"
down_revision = "a9b8c7d6e5f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_session_events (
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
            seq INTEGER NOT NULL,
            kind VARCHAR(32) NOT NULL,
            payload JSON NOT NULL DEFAULT '{}',
            trace_id VARCHAR(32) NULL,
            creator_id BIGINT NULL,
            creator_name VARCHAR(128) NULL,
            modifier_id BIGINT NULL,
            modifier_name VARCHAR(128) NULL,
            gmt_create_time TIMESTAMPTZ NOT NULL DEFAULT now(),
            gmt_modify_time TIMESTAMPTZ NULL,
            actor_type SMALLINT NOT NULL DEFAULT 2
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_session_events_session_seq ON ai_session_events (session_id, seq)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_ai_session_events_tenant_session ON ai_session_events (tenant_id, membership_id, session_id, seq)")
    op.execute("ALTER TABLE ai_session_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_session_events FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE tablename = 'ai_session_events' AND policyname = 'ai_session_events_tenant'
            ) THEN
                CREATE POLICY ai_session_events_tenant ON ai_session_events
                    USING (tenant_id = current_setting('app.tenant_id', true)::bigint)
                    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::bigint);
            END IF;
        END $$;
        """
    )
    # 权限级 append-only（与 ai_run_events c5e8b2a9f4d7 同款）：建表默认授权含 UPDATE/DELETE
    # （arwd）——必须先 REVOKE 全量再授 INSERT/SELECT，否则 append-only 只是纸面声明
    op.execute("REVOKE ALL ON ai_session_events FROM PUBLIC")
    op.execute("REVOKE ALL ON ai_session_events FROM novacrm_app")
    op.execute("GRANT SELECT, INSERT ON ai_session_events TO novacrm_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ai_session_events")
