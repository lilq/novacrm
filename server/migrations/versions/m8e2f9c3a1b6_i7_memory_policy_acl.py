"""I7 记忆治理与权限物化（P1-2 / P1-3）

- ai_memory_key_config：租户键策略（禁用 / 缩短 TTL；只收窄）
- ai_memory_user_setting：成员偏好开关
- ai_memory_key_state：键级熔断（MM11）
- ai_memory_metric_daily：记忆质量日指标（P2-3）
- sys_acl_epoch：租户权限纪元（TECH §2〔T29/T34〕）；权限事件触发器 +1
- agent_memory.data_class 回填：contact.comm_pref 历史行按键声明补到 L3

RLS：新表 ENABLE + FORCE + tenant_isolation；sys_acl_epoch 只 ENABLE（SECURITY DEFINER 触发器
需要以 owner 身份写入纪元，业务角色仍受 RLS 约束）。
"""
from alembic import op
import sqlalchemy as sa

revision = "m8e2f9c3a1b6"
down_revision = "c3e7a1b9d5f2"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"


def upgrade() -> None:
    # ── 策略 / 设置 / 熔断 / 指标 ──────────────────────────────────────────
    op.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS ai_memory_key_config (
          id bigint PRIMARY KEY,
          tenant_id bigint NOT NULL,
          mem_key varchar(64) NOT NULL,
          enabled boolean NOT NULL DEFAULT true,
          ttl_days_override integer NULL,
          updated_by bigint NULL,
          gmt_create_time timestamptz NOT NULL DEFAULT now(),
          gmt_modify_time timestamptz NULL
        )"""))
    op.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS uq_mem_key_config ON ai_memory_key_config (tenant_id, mem_key)"))
    op.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS ai_memory_user_setting (
          id bigint PRIMARY KEY,
          tenant_id bigint NOT NULL,
          membership_id bigint NOT NULL,
          enabled boolean NOT NULL DEFAULT true,
          gmt_create_time timestamptz NOT NULL DEFAULT now(),
          gmt_modify_time timestamptz NULL
        )"""))
    op.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS uq_mem_user_setting ON ai_memory_user_setting (tenant_id, membership_id)"))
    op.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS ai_memory_key_state (
          id bigint PRIMARY KEY,
          tenant_id bigint NOT NULL,
          mem_key varchar(64) NOT NULL,
          status smallint NOT NULL DEFAULT 0,
          reason text NULL,
          tripped_by bigint NULL,
          tripped_at timestamptz NULL,
          restored_by bigint NULL,
          restored_at timestamptz NULL,
          gmt_create_time timestamptz NOT NULL DEFAULT now(),
          gmt_modify_time timestamptz NULL
        )"""))
    op.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS uq_mem_key_state ON ai_memory_key_state (tenant_id, mem_key)"))
    op.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS ai_memory_metric_daily (
          id bigint PRIMARY KEY,
          tenant_id bigint NOT NULL,
          metric_date date NOT NULL,
          metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
          gmt_create_time timestamptz NOT NULL DEFAULT now()
        )"""))
    op.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS uq_mem_metric_day ON ai_memory_metric_daily (tenant_id, metric_date)"))
    # P2-2 记忆摘要（反思产物；只聚合 L2 软知识，独立成表以便按锚点实时鉴权，不进 ai_derived）
    op.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS ai_memory_digest (
          id bigint PRIMARY KEY,
          tenant_id bigint NOT NULL,
          anchor_type varchar(16) NOT NULL,
          anchor_id bigint NOT NULL,
          content jsonb NOT NULL DEFAULT '{}'::jsonb,
          memory_ids bigint[] NOT NULL DEFAULT '{}',
          data_class smallint NOT NULL DEFAULT 2,
          gmt_create_time timestamptz NOT NULL DEFAULT now(),
          gmt_modify_time timestamptz NULL
        )"""))
    op.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS uq_mem_digest_anchor "
                       "ON ai_memory_digest (tenant_id, anchor_type, anchor_id)"))
    for table in ("ai_memory_key_config", "ai_memory_user_setting", "ai_memory_key_state",
                  "ai_memory_metric_daily", "ai_memory_digest"):
        op.execute(sa.text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"CREATE POLICY tenant_isolation ON {table} USING (tenant_id = {_CTX}) "
                           f"WITH CHECK (tenant_id = {_CTX})"))

    # ── 权限纪元（落在 sys_tenant：该表无 tenant_id 列、不受 RLS，避免为计数器新增租户表）──
    op.execute(sa.text("ALTER TABLE sys_tenant ADD COLUMN IF NOT EXISTS acl_epoch bigint NOT NULL DEFAULT 0"))
    op.execute(sa.text("UPDATE sys_tenant SET acl_epoch = 1 WHERE acl_epoch = 0"))
    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION fn_bump_acl_epoch() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
        DECLARE tid bigint;
        BEGIN
          tid := NULLIF(to_jsonb(NEW)->>'tenant_id', '')::bigint;
          IF tid IS NULL THEN
            tid := NULLIF(to_jsonb(OLD)->>'tenant_id', '')::bigint;
          END IF;
          IF tid IS NOT NULL THEN
            UPDATE sys_tenant SET acl_epoch = acl_epoch + 1 WHERE id = tid;
          END IF;
          RETURN COALESCE(NEW, OLD);
        END $$;
    """))
    op.execute(sa.text("GRANT EXECUTE ON FUNCTION fn_bump_acl_epoch() TO novacrm_app"))
    for table, events in (
        ("sys_membership", "INSERT OR UPDATE OR DELETE"),
        ("sys_membership_role", "INSERT OR UPDATE OR DELETE"),
        ("sys_dept", "INSERT OR UPDATE OR DELETE"),
        ("sys_role", "INSERT OR UPDATE OR DELETE"),
        ("crm_customer_collaborator", "INSERT OR UPDATE OR DELETE"),
        ("crm_customer", "INSERT OR UPDATE OF owner_user_id, deleted_at OR DELETE"),
        ("crm_opportunity", "INSERT OR UPDATE OF owner_user_id, deleted_at OR DELETE"),
    ):
        op.execute(sa.text(f"DROP TRIGGER IF EXISTS trg_acl_epoch_{table} ON {table}"))
        op.execute(sa.text(f"CREATE TRIGGER trg_acl_epoch_{table} AFTER {events} ON {table} "
                           f"FOR EACH ROW EXECUTE FUNCTION fn_bump_acl_epoch()"))

    # ── 历史 data_class 回填（键声明 L3；此前 INSERT 硬编码 2）──────────────
    op.execute(sa.text("UPDATE agent_memory SET data_class = 3 "
                       "WHERE mem_key = 'contact.comm_pref' AND data_class < 3"))


def downgrade() -> None:
    for table in ("sys_membership", "sys_membership_role", "sys_dept", "sys_role",
                  "crm_customer_collaborator", "crm_customer", "crm_opportunity"):
        op.execute(sa.text(f"DROP TRIGGER IF EXISTS trg_acl_epoch_{table} ON {table}"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS fn_bump_acl_epoch()"))
    op.execute(sa.text("ALTER TABLE sys_tenant DROP COLUMN IF EXISTS acl_epoch"))
    op.execute(sa.text("DROP TABLE IF EXISTS sys_acl_epoch"))  # 早期版本遗留（已改为 sys_tenant.acl_epoch）
    for table in ("ai_memory_key_config", "ai_memory_user_setting", "ai_memory_key_state",
                  "ai_memory_metric_daily", "ai_memory_digest"):
        op.execute(sa.text(f"DROP TABLE IF EXISTS {table}"))
