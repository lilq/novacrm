"""安全基线补齐（AI_SECURITY §5.3/§5.4/§7.1/§8.1/§8.2）

内容：
1. 审计台账 DB 角色强制 append-only：收回 novacrm_app 对 sys_audit_log / tool_call_log /
   kb_search_log 的 UPDATE/DELETE（此前只靠代码约定，删除审计无法阻止）
2. security_event：SEC-P0/P1/P2 安全事件台账（状态列受控更新）
3. data_egress_event：数据出域台账（append-only）
4. labeling_waiver：标识豁免双人登记（发起/确认分离、有效期内生效）
5. key_registry：密钥登记（purpose 唯一、owner 必填）
6. sys_password_reset / sys_mfa_recovery_code：密码重置与 MFA 恢复码（只存哈希）

RLS：带 tenant_id 的新表 ENABLE + FORCE + tenant_isolation（启动断言会校验 FORCE 覆盖率）。
"""
from alembic import op
import sqlalchemy as sa

revision = "r7e2c9a4f1d8"
down_revision = "q4b8c2d6f1a9"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"

_TENANT_COLS = """
  id bigint PRIMARY KEY,
  tenant_id bigint NOT NULL,
  version integer NOT NULL DEFAULT 1,
  deleted_at timestamptz NULL,
  archive_state smallint NOT NULL DEFAULT 0,
  data_class smallint NOT NULL DEFAULT 2,
  obj_principals text[] NOT NULL DEFAULT '{}',
  acl_epoch bigint NOT NULL DEFAULT 0,
  taint smallint NOT NULL DEFAULT 0,
  field_taint jsonb NOT NULL DEFAULT '{}'::jsonb,
  gmt_create_time timestamptz NOT NULL DEFAULT now()
"""


def upgrade() -> None:
    # ── 1. 审计台账 append-only（数据库层强制，不是代码约定）────────────────
    for table in ("sys_audit_log", "tool_call_log"):
        op.execute(sa.text(f"REVOKE UPDATE, DELETE ON {table} FROM novacrm_app"))
        op.execute(sa.text(f"GRANT SELECT, INSERT ON {table} TO novacrm_app"))
    # kb_search_log 的唯一合法变更 = 删除权行使时剔除正文引用（PRD 原则 8 的法定例外）。
    # 直接 UPDATE 会造成「应用可随意改写检索审计」，改为只暴露一个受控 SECURITY DEFINER 函数。
    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION fn_kb_search_log_redact_doc(p_tenant bigint, p_doc text)
        RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
        DECLARE n integer;
        BEGIN
          UPDATE kb_search_log s SET hits = (
              SELECT COALESCE(jsonb_agg(e), '[]'::jsonb)
              FROM jsonb_array_elements(s.hits::jsonb) e
              WHERE e->>'doc_id' <> p_doc
          )::json
          WHERE s.tenant_id = p_tenant AND s.hits IS NOT NULL
            AND jsonb_typeof(s.hits::jsonb) = 'array'
            AND EXISTS (SELECT 1 FROM jsonb_array_elements(s.hits::jsonb) e
                        WHERE e->>'doc_id' = p_doc);
          GET DIAGNOSTICS n = ROW_COUNT;
          RETURN n;
        END $$;
    """))
    op.execute(sa.text("REVOKE ALL ON FUNCTION fn_kb_search_log_redact_doc(bigint, text) FROM PUBLIC"))
    op.execute(sa.text("GRANT EXECUTE ON FUNCTION fn_kb_search_log_redact_doc(bigint, text) TO novacrm_app"))
    op.execute(sa.text("REVOKE UPDATE, DELETE ON kb_search_log FROM novacrm_app"))
    op.execute(sa.text("GRANT SELECT, INSERT ON kb_search_log TO novacrm_app"))

    # ── 2. security_event ─────────────────────────────────────────────────
    op.execute(sa.text(f"""
        CREATE TABLE IF NOT EXISTS security_event (
          {_TENANT_COLS},
          severity varchar(8) NOT NULL,
          category varchar(64) NOT NULL,
          title varchar(255) NOT NULL,
          detail jsonb NOT NULL DEFAULT '{{}}'::jsonb,
          source varchar(64) NOT NULL DEFAULT 'platform',
          status varchar(16) NOT NULL DEFAULT 'open',
          detected_at timestamptz NOT NULL DEFAULT now(),
          responded_at timestamptz NULL,
          notified_at timestamptz NULL,
          closed_at timestamptz NULL,
          owner_user_id bigint NULL,
          actor_id bigint NULL,
          actor_name varchar(128) NULL
        )"""))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_security_event_tenant_sev ON security_event (tenant_id, severity)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_security_event_detected ON security_event (detected_at)"))

    # ── 3. data_egress_event ──────────────────────────────────────────────
    op.execute(sa.text(f"""
        CREATE TABLE IF NOT EXISTS data_egress_event (
          {_TENANT_COLS},
          actor_id bigint NULL,
          actor_name varchar(128) NULL,
          action varchar(64) NOT NULL,
          object_type varchar(64) NOT NULL DEFAULT 'file',
          object_id varchar(128) NULL,
          row_count bigint NOT NULL DEFAULT 1,
          destination varchar(64) NOT NULL DEFAULT 'download',
          labeling_applied boolean NOT NULL DEFAULT false,
          detail jsonb NOT NULL DEFAULT '{{}}'::jsonb
        )"""))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_egress_tenant_time ON data_egress_event (tenant_id, gmt_create_time)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_egress_actor_time ON data_egress_event (tenant_id, actor_id, gmt_create_time)"))

    # ── 4. labeling_waiver ────────────────────────────────────────────────
    op.execute(sa.text(f"""
        CREATE TABLE IF NOT EXISTS labeling_waiver (
          {_TENANT_COLS},
          artifact_type varchar(64) NOT NULL,
          contract_ref varchar(255) NOT NULL,
          applied_by bigint NOT NULL,
          legal_approved_by bigint NULL,
          status smallint NOT NULL DEFAULT 0,
          effective_from timestamptz NULL,
          effective_to timestamptz NULL,
          revoked_by bigint NULL,
          revoked_at timestamptz NULL,
          note text NULL
        )"""))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_labeling_waiver_tenant_type "
                       "ON labeling_waiver (tenant_id, artifact_type, status)"))

    # ── 5. key_registry（平台级，无 tenant_id）────────────────────────────
    op.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS key_registry (
          id bigint PRIMARY KEY,
          purpose varchar(64) NOT NULL UNIQUE,
          key_ref varchar(255) NOT NULL,
          owner_role varchar(64) NOT NULL,
          status varchar(16) NOT NULL DEFAULT 'active',
          created_at timestamptz NOT NULL DEFAULT now(),
          last_rotated timestamptz NULL,
          rotate_before timestamptz NULL,
          escrow_ceremony_id varchar(128) NULL,
          detail jsonb NOT NULL DEFAULT '{}'::jsonb
        )"""))

    # ── 6. 密码重置 / MFA 恢复码（全局用户级，只存哈希）──────────────────
    op.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS sys_password_reset (
          id bigint PRIMARY KEY,
          user_id bigint NOT NULL,
          token_hash varchar(64) NOT NULL UNIQUE,
          expires_at timestamptz NOT NULL,
          used_at timestamptz NULL,
          requested_ip varchar(64) NULL,
          gmt_create_time timestamptz NOT NULL DEFAULT now()
        )"""))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_pwd_reset_user ON sys_password_reset (user_id)"))
    op.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS sys_mfa_recovery_code (
          id bigint PRIMARY KEY,
          user_id bigint NOT NULL,
          code_hash varchar(64) NOT NULL,
          used_at timestamptz NULL,
          gmt_create_time timestamptz NOT NULL DEFAULT now()
        )"""))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_mfa_recovery_user ON sys_mfa_recovery_code (user_id)"))

    # ── 7. RLS：租户表 ENABLE + FORCE + tenant_isolation ─────────────────
    for table in ("security_event", "data_egress_event", "labeling_waiver"):
        op.execute(sa.text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation ON {table}"))
        op.execute(sa.text(f"CREATE POLICY tenant_isolation ON {table} "
                           f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})"))

    # ── 8. 应用角色授权（最小权限）───────────────────────────────────────
    # 先收回 initdb 的 ALTER DEFAULT PRIVILEGES 带来的全表 UPDATE/DELETE：
    # 只 GRANT 增量不会移除既有默认权限（实测 information_schema 仍显示 DELETE）。
    op.execute(sa.text("REVOKE UPDATE, DELETE ON security_event, data_egress_event, labeling_waiver FROM novacrm_app"))
    op.execute(sa.text("REVOKE DELETE ON key_registry FROM novacrm_app"))
    op.execute(sa.text("GRANT SELECT, INSERT ON security_event, data_egress_event, labeling_waiver TO novacrm_app"))
    # 事件状态流转与豁免审批只允许受控列更新；DELETE 一律不授予（保留期靠归档策略）
    op.execute(sa.text("GRANT UPDATE (status, responded_at, notified_at, closed_at, owner_user_id) "
                       "ON security_event TO novacrm_app"))
    op.execute(sa.text("GRANT UPDATE (status, legal_approved_by, effective_from, revoked_by, revoked_at) "
                       "ON labeling_waiver TO novacrm_app"))
    op.execute(sa.text("GRANT SELECT, INSERT, UPDATE ON key_registry TO novacrm_app"))
    op.execute(sa.text("GRANT SELECT, INSERT, UPDATE, DELETE ON sys_password_reset TO novacrm_app"))
    op.execute(sa.text("GRANT SELECT, INSERT, UPDATE, DELETE ON sys_mfa_recovery_code TO novacrm_app"))


def downgrade() -> None:
    for table in ("security_event", "data_egress_event", "labeling_waiver",
                  "key_registry", "sys_password_reset", "sys_mfa_recovery_code"):
        op.execute(sa.text(f"DROP TABLE IF EXISTS {table}"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS fn_kb_search_log_redact_doc(bigint, text)"))
    # 恢复旧的宽权限形态（仅用于回滚；生产不应回退到可改删审计）
    for table in ("sys_audit_log", "tool_call_log", "kb_search_log"):
        op.execute(sa.text(f"GRANT UPDATE, DELETE ON {table} TO novacrm_app"))
