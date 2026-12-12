"""EV3：记忆修订链 ai_memory_revision（乐观锁基准 + W3 批量回滚数据地基）

背景：`agent_memory` 覆盖型更新（supersede/refresh）此前无「修改者所见值」校验，
存在丢失更新窗口；旧值被覆盖后无历史行，W3「记忆批量回滚」无落点。本表 append-only
记录每次值变更的 before/after 哈希，回滚 = 按链逆向生成反向候选（不直接 UPDATE 历史）。

Revision ID: y2z3a4b5c6d7
Revises: c5e8b2a9f4d7
Create Date: 2026-12-12
"""
from alembic import op

revision = "y2z3a4b5c6d7"
down_revision = "c5e8b2a9f4d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_memory_revision (
            id BIGINT PRIMARY KEY,
            tenant_id BIGINT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            deleted_at TIMESTAMPTZ NULL,
            archive_state SMALLINT NOT NULL DEFAULT 0,
            data_class SMALLINT NOT NULL DEFAULT 2,
            obj_principals TEXT[] NOT NULL DEFAULT '{}',
            memory_id BIGINT NOT NULL,
            seq INTEGER NOT NULL,
            kind VARCHAR(32) NOT NULL,
            before_value_hash VARCHAR(64) NULL,
            after_value_hash VARCHAR(64) NULL,
            diff_summary VARCHAR(400) NULL,
            source_run_id BIGINT NULL,
            author_agent VARCHAR(64) NULL,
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
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_memory_revision_seq ON ai_memory_revision (tenant_id, memory_id, seq)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_ai_memory_revision_mem ON ai_memory_revision (tenant_id, memory_id, gmt_create_time)")
    # append-only 防线：应用角色仅 SELECT/INSERT（与 ai_run_events 同口径，ADR-056/GRANT 面一致）
    op.execute("GRANT SELECT, INSERT ON ai_memory_revision TO novacrm_app")
    # RLS：与其他记忆表同口径
    op.execute("ALTER TABLE ai_memory_revision ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_memory_revision FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE tablename = 'ai_memory_revision' AND policyname = 'ai_memory_revision_tenant'
            ) THEN
                CREATE POLICY ai_memory_revision_tenant ON ai_memory_revision
                    USING (tenant_id = current_setting('app.tenant_id', true)::bigint)
                    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::bigint);
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ai_memory_revision")
