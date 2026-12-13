"""迁移：HM8 凭证存表 sys_credential（$REF:name 引用解析；配置/日志面零明文）

平台级凭证行 tenant_id IS NULL（SELECT 例外策略，与 sys_feature_flag 的
flag_platform_read 同款最小化口径）；租户凭证行走 tenant_isolation 标准策略。

Revision ID: a9b8c7d6e5f4
Revises: f1a2b3c4d5e6
Create Date: 2026-12-13
"""
from alembic import op

revision = "a9b8c7d6e5f4"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS sys_credential (
            id BIGINT PRIMARY KEY,
            tenant_id BIGINT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            deleted_at TIMESTAMPTZ NULL,
            archive_state SMALLINT NOT NULL DEFAULT 0,
            data_class SMALLINT NOT NULL DEFAULT 4,
            obj_principals TEXT[] NOT NULL DEFAULT '{}',
            acl_epoch BIGINT NOT NULL DEFAULT 0,
            taint SMALLINT NOT NULL DEFAULT 0,
            field_taint JSON NOT NULL DEFAULT '{}',
            name VARCHAR(128) NOT NULL,
            value_secret TEXT NOT NULL,
            description VARCHAR(256) NULL,
            creator_id BIGINT NULL,
            creator_name VARCHAR(128) NULL,
            modifier_id BIGINT NULL,
            modifier_name VARCHAR(128) NULL,
            gmt_create_time TIMESTAMPTZ NOT NULL DEFAULT now(),
            gmt_modify_time TIMESTAMPTZ NULL,
            actor_type SMALLINT NOT NULL DEFAULT 4
        )
        """
    )
    # 平台行 tenant_id IS NULL：表达式唯一索引把 NULL 归并为 0，杜绝平台行重复登记
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_sys_credential_name ON sys_credential (name, COALESCE(tenant_id, 0))")
    op.execute("CREATE INDEX IF NOT EXISTS ix_sys_credential_tenant ON sys_credential (tenant_id)")
    op.execute("ALTER TABLE sys_credential ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sys_credential FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE tablename = 'sys_credential' AND policyname = 'sys_credential_tenant'
            ) THEN
                CREATE POLICY sys_credential_tenant ON sys_credential
                    USING (tenant_id = current_setting('app.tenant_id', true)::bigint)
                    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::bigint);
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE tablename = 'sys_credential' AND policyname = 'credential_platform_read'
            ) THEN
                CREATE POLICY credential_platform_read ON sys_credential FOR SELECT
                    USING (tenant_id IS NULL);
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sys_credential")
