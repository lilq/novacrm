"""I7 批 3：外勤轨迹（按日分区）/ 目标绩效三表 / NL 问数安全视图 + 报价可见性视图 / 集团目标下发

Revision ID: b3d7f2a9c5e
Revises: a2c4e6f8b0d1
Create Date: 2026-11-24

口径：
- crm_location_track（TECH §4.6〔T15〕/ PRD §5.5）：按日分区（pg_partman 以存储过程 + 定时作业替代），
  保留 90 天、到期 DROP PARTITION（不逐行 DELETE——百万级行上会造成表膨胀与长事务）；
  行踪轨迹属《个保法》第 28 条敏感个人信息：data_class 默认 L4，采集前置 sys_membership.track_consent_at。
  分区维护需要父表的 DDL 权限，而应用角色非 owner——由专用 NOLOGIN 角色 novacrm_ddl_track 持有
  父表所有权与分区维护函数（SECURITY DEFINER，search_path 固定），应用角色只拿到该函数的 EXECUTE。
- perf_target（TECH §4.6〔T7〕）：集团目标的 tenant_id 填集团账户租户；分解到子公司时在子公司租户内
  落一条镜像目标（parent_target_id 指向集团侧目标）；约束 Σ下级 ≥ 上级由服务层在提交分解时校验。
- NL 问数（AI_DESIGN §7.4 / PRD §5.8〔R40〕/ CONTRACTS §3.4）：novacrm_nl2sql_ro 只授 v_nl_* 安全视图；
  报价只能读 v_crm_quote_visible（status ∈ {已审定, 已同步}——未审定报价对 AI 工具不可见，〔R15〕）；
  视图列白名单：手机号等敏感字段一律不出；数据范围 scope=1 时按 app.nl_owner 裁剪到本人。
"""
from datetime import date, timedelta

from alembic import op
import sqlalchemy as sa

revision = "b3d7f2a9c5e"
down_revision = "a2c4e6f8b0d1"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"
_MEMBER = "NULLIF(current_setting('app.membership_id', true), '')::bigint"
_NL_OWNER = "NULLIF(current_setting('app.nl_owner', true), '')"
VIEW_OWNER = "novacrm_view_owner"
WRITER = "novacrm_cross_tenant_writer"
NL_ROLE = "novacrm_nl2sql_ro"
DDL_ROLE = "novacrm_ddl_track"
TRACK = "crm_location_track"
KEEP_DAYS, AHEAD_DAYS = 90, 14


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _enable_rls(table: str, *, col: str = "tenant_id") -> None:
    conn = op.get_bind()
    tq = _q(table)
    conn.execute(sa.text(f"ALTER TABLE {tq} ENABLE ROW LEVEL SECURITY"))
    conn.execute(sa.text(f"ALTER TABLE {tq} FORCE ROW LEVEL SECURITY"))
    conn.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation ON {tq}"))
    conn.execute(sa.text(f"CREATE POLICY tenant_isolation ON {tq} USING ({_q(col)} = {_CTX}) "
                         f"WITH CHECK ({_q(col)} = {_CTX})"))


def _track_partition(name: str, d0: date, d1: date | None) -> None:
    """建一个日分区：启用并强制 RLS，并把所有权交给分区维护角色。

    分区是独立的表，所有权属于「建它的角色」、不随父表继承——分区维护函数以 novacrm_ddl_track 身份
    DELETE/DROP 分区时会 permission denied（实测）。父表的策略在 PARTITION OF 时克隆到新分区。"""
    conn = op.get_bind()
    spec = f"FOR VALUES FROM ('{d0.isoformat()}') TO ('{d1.isoformat()}')" if d1 else "DEFAULT"
    conn.execute(sa.text(f"CREATE TABLE IF NOT EXISTS {_q(name)} PARTITION OF {TRACK} {spec}"))
    conn.execute(sa.text(f"ALTER TABLE {_q(name)} ENABLE ROW LEVEL SECURITY"))
    conn.execute(sa.text(f"ALTER TABLE {_q(name)} FORCE ROW LEVEL SECURITY"))
    conn.execute(sa.text(f"ALTER TABLE {_q(name)} OWNER TO {DDL_ROLE}"))


TRACK_FN = r"""
CREATE OR REPLACE FUNCTION fn_track_partition_manage(p_keep_days int, p_ahead_days int)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  d date; part text; created int := 0; dropped int := 0; skipped int := 0; r record; cutoff date;
BEGIN
  p_keep_days := greatest(coalesce(p_keep_days, 90), 7);
  p_ahead_days := least(greatest(coalesce(p_ahead_days, 14), 1), 60);
  -- 预建分区：昨天起向前 p_ahead_days 天（APP 上报的设备时间可能略滞后）
  FOR d IN SELECT generate_series(current_date - 1, current_date + p_ahead_days, '1 day'::interval)::date LOOP
    part := 'crm_location_track_p' || to_char(d, 'YYYYMMDD');
    IF NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                   WHERE n.nspname = 'public' AND c.relname = part) THEN
      -- 对象名一律显式带 public：本函数 search_path 以 pg_catalog 打头，不带前缀的 CREATE TABLE 会尝试
      -- 建到 pg_catalog（permission denied）。分区已存在时走不到这里，所以只在「需要新建分区」的
      -- 那一天才暴露——此前 E2E 恰好都在分区已存在的日期内运行
      EXECUTE format('CREATE TABLE public.%I PARTITION OF public.crm_location_track FOR VALUES FROM (%L) TO (%L)',
                     part, d, d + 1);
      EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', part);
      EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY', part);
      -- 分区所有权不随父表继承：交给本函数的 owner，后续到期 DROP 才有权限
      EXECUTE format('ALTER TABLE public.%I OWNER TO novacrm_ddl_track', part);
      created := created + 1;
    END IF;
  END LOOP;
  -- 到期清理：按日 DROP PARTITION（TECH〔T15〕；不逐行 DELETE）
  cutoff := current_date - p_keep_days;
  FOR r IN
    SELECT c.relname AS name, substring(c.relname from '_p([0-9]{8})$') AS ymd
    FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
    WHERE i.inhparent = 'crm_location_track'::regclass AND c.relname ~ '_p[0-9]{8}$'
  LOOP
    IF to_date(r.ymd, 'YYYYMMDD') + 1 <= cutoff THEN
      -- 逐个分区容错：预建未来分区与删除在同一个事务里，任何一个分区删不掉（例如他人手工建的不归本函数
      -- 属主所有）若让整个函数中止，预建也会一起回滚——第二天的轨迹就落不进日分区。删不掉的计入 skipped 并继续。
      BEGIN
        EXECUTE format('DROP TABLE public.%I', r.name);
        dropped := dropped + 1;
      EXCEPTION WHEN OTHERS THEN
        skipped := skipped + 1;
      END;
    END IF;
  END LOOP;
  -- 落进默认分区的超期行（设备时间异常导致）按行清理，量极小
  DELETE FROM crm_location_track_default WHERE track_date < cutoff;
  RETURN format('created=%s dropped=%s', created, dropped)
         || CASE WHEN skipped > 0 THEN format(' skipped=%s', skipped) ELSE '' END;
END $$;
"""

TARGET_FN = r"""
-- 集团目标下发：在子公司租户内落镜像目标（跨租户写，TECH〔T7〕）。
-- 校验：调用方为当前集团的管理人员（执行人 = 服务端解析的当前 membership），且每个目标子公司均在其管辖范围内。
-- Σ下级 ≥ 上级 由服务层在同一事务内校验（集团侧子目标先落库，本函数失败即整体回滚）。
CREATE OR REPLACE FUNCTION fn_group_target_dispatch(
    p_targets bigint[], p_parent_ids bigint[], p_mirror_ids bigint[], p_dimensions int[],
    p_periods text[], p_amounts numeric[], p_actor_membership bigint, p_actor_name text)
RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_group bigint := NULLIF(current_setting('app.tenant_id', true), '')::bigint;
  v_actor bigint := NULLIF(current_setting('app.membership_id', true), '')::bigint;
  i int; n int := 0;
BEGIN
  IF v_group IS NULL OR v_actor IS NULL OR p_actor_membership IS DISTINCT FROM v_actor THEN
    RAISE EXCEPTION 'GROUP.ACTOR_MISMATCH';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM sys_group_role g WHERE g.group_tenant_id = v_group
                 AND g.membership_id = v_actor AND g.role_code = 'group_manager') THEN
    RAISE EXCEPTION 'TARGET.NOT_GROUP_MANAGER';
  END IF;
  FOR i IN 1 .. coalesce(array_length(p_targets, 1), 0) LOOP
    -- 管辖范围：目标子公司须在集团关系内，且在调用人的管辖范围内（〔R10〕默认空 = 无管辖）
    IF NOT EXISTS (SELECT 1 FROM sys_tenant_relation r WHERE r.group_tenant_id = v_group
                   AND r.biz_tenant_id = p_targets[i])
       OR NOT EXISTS (SELECT 1 FROM sys_group_member_scope s WHERE s.group_tenant_id = v_group
                      AND s.membership_id = v_actor AND s.biz_tenant_id = p_targets[i]) THEN
      RAISE EXCEPTION 'TARGET.OUT_OF_SCOPE';
    END IF;
    PERFORM set_config('app.tenant_id', p_targets[i]::text, true);
    INSERT INTO perf_target (id, tenant_id, owner_type, owner_id, target_tenant_id, period, dimension, amount,
                             parent_target_id, status, version, archive_state, data_class, obj_principals,
                             acl_epoch, taint, field_taint, creator_id, creator_name, gmt_create_time, actor_type)
    VALUES (p_mirror_ids[i], p_targets[i], 2, p_targets[i], p_targets[i], p_periods[i], p_dimensions[i],
            p_amounts[i], p_parent_ids[i], 2, 1, 0, 2, '{}', 0, 0, '{}', 0, p_actor_name, now(), 4);
    INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                               target_id, after, gmt_create_time)
    VALUES (nextval('seq_system_id'), p_targets[i], 'GROUP', 4, 0, 'system', 'group.target.dispatched',
            'perf_target', p_mirror_ids[i]::text,
            json_build_object('group_tenant_id', v_group::text, 'period', p_periods[i], 'dimension', p_dimensions[i],
                              'amount', p_amounts[i]), now());
    n := n + 1;
  END LOOP;
  PERFORM set_config('app.tenant_id', v_group::text, true);
  RETURN n;
END $$;
"""

# ── NL 问数安全视图（owner-definer；租户过滤来自基表 RLS；列白名单；scope=1 按 app.nl_owner 裁剪） ──
_OWN = lambda col: (  # noqa: E731
    f"(NULLIF(current_setting('app.nl_owner', true), '') IS NULL "
    f"OR {col}::text = NULLIF(current_setting('app.nl_owner', true), ''))")

NL_VIEWS = {
    "v_nl_member": """
        SELECT m.id AS membership_id, m.user_id, u.realname, m.dept_id, d.name AS dept_name
        FROM sys_membership m
        JOIN sys_user u ON u.id = m.user_id
        LEFT JOIN sys_dept d ON d.id = m.dept_id
        WHERE m.status = 1 AND m.deleted_at IS NULL""",
    "v_nl_customer": f"""
        SELECT c.id, c.customer_name, u.realname AS owner_name, c.region, c.deal_status,
               c.gmt_create_time AS created_at, c.last_time
        FROM crm_customer c
        LEFT JOIN sys_user u ON u.id = c.owner_user_id
        WHERE c.deleted_at IS NULL AND {_OWN('c.owner_user_id')}""",
    "v_nl_opportunity": f"""
        SELECT o.id, o.project_name, c.customer_name, o.stage_code, o.end_type, o.estimate_amount, o.win_rate,
               o.estimate_bid_date, o.tender_opening_time, u.realname AS owner_name,
               o.gmt_create_time AS created_at
        FROM crm_opportunity o
        LEFT JOIN crm_customer c ON c.id = o.customer_id
        LEFT JOIN sys_user u ON u.id = o.owner_user_id
        WHERE o.deleted_at IS NULL AND {_OWN('o.owner_user_id')}""",
    "v_nl_lead": f"""
        SELECT l.id, l.project_name, l.status, l.source_type, l.intent_amount, l.region,
               u.realname AS owner_name, l.gmt_create_time AS created_at
        FROM crm_lead l
        LEFT JOIN sys_user u ON u.id = l.owner_user_id
        WHERE l.deleted_at IS NULL AND {_OWN('l.owner_user_id')}""",
    "v_nl_contract": f"""
        SELECT k.id, k.name, k.money, k.sign_date, k.lifecycle_status, k.check_status, k.opp_id,
               k.gmt_create_time AS created_at
        FROM crm_contract k
        JOIN crm_opportunity o ON o.id = k.opp_id
        WHERE k.deleted_at IS NULL AND {_OWN('o.owner_user_id')}""",
    "v_nl_receivable": f"""
        SELECT v.id, v.contract_id, k.opp_id, v.money, v.return_time, v.check_status,
               v.gmt_create_time AS created_at
        FROM crm_receivables v
        JOIN crm_contract k ON k.id = v.contract_id
        JOIN crm_opportunity o ON o.id = k.opp_id
        WHERE v.deleted_at IS NULL AND {_OWN('o.owner_user_id')}""",
    "v_nl_activity": f"""
        SELECT a.id, a.activity_type, a.category, a.gmt_create_time AS created_at, u.realname AS creator_name
        FROM crm_activity a
        LEFT JOIN sys_user u ON u.id = a.creator_id
        WHERE a.deleted_at IS NULL AND {_OWN('a.creator_id')}""",
    "v_nl_task": f"""
        SELECT t.id, t.title, t.status, t.deadline, u.realname AS owner_name, t.gmt_create_time AS created_at
        FROM crm_task t
        LEFT JOIN sys_user u ON u.id = t.owner_user_id
        WHERE t.deleted_at IS NULL AND {_OWN('t.owner_user_id')}""",
}
QUOTE_VIEW = """
    SELECT q.id, q.opp_id, q.request_id, q.amount, q.version, q.status, q.reviewer_name, q.reviewed_at,
           q.gmt_create_time AS created_at
    FROM crm_quote q
    WHERE q.status IN (2, 3)"""

# 视图 owner 的列级授权：(表, 列)。只授视图引用到的列——敏感列（手机号密文/哈希等）永不进入
NL_GRANTS = {
    "sys_user": "id, realname",
    "sys_membership": "id, tenant_id, user_id, dept_id, status, deleted_at",
    "sys_dept": "id, tenant_id, name, deleted_at",
    "crm_customer": "id, tenant_id, customer_name, owner_user_id, region, deal_status, last_time, gmt_create_time, deleted_at",
    "crm_opportunity": "id, tenant_id, project_name, customer_id, stage_code, end_type, estimate_amount, win_rate, "
                       "owner_user_id, estimate_bid_date, tender_opening_time, gmt_create_time, deleted_at",
    "crm_lead": "id, tenant_id, project_name, status, source_type, intent_amount, region, owner_user_id, "
                "gmt_create_time, deleted_at",
    "crm_contract": "id, tenant_id, opp_id, name, money, sign_date, lifecycle_status, check_status, "
                    "gmt_create_time, deleted_at",
    "crm_receivables": "id, tenant_id, contract_id, money, return_time, check_status, gmt_create_time, deleted_at",
    "crm_activity": "id, tenant_id, activity_type, category, creator_id, gmt_create_time, deleted_at",
    "crm_task": "id, tenant_id, title, status, deadline, owner_user_id, gmt_create_time, deleted_at",
    # crm_quote（I6 建表）没有逻辑删列——不引用 deleted_at
    "crm_quote": "id, tenant_id, opp_id, request_id, amount, version, status, reviewer_name, reviewed_at, "
                 "gmt_create_time",
}

def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{DDL_ROLE}') THEN "
        f"CREATE ROLE {DDL_ROLE} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS; END IF; END $$"))
    conn.execute(sa.text(f"GRANT USAGE ON SCHEMA public TO {DDL_ROLE}"))
    # 分区维护函数以本角色身份建日分区：除 USAGE 外还需要 schema 的 CREATE。
    # 此前只授了 USAGE——函数走到「新建分区」分支即 permission denied for schema public，
    # 而迁移首日建好的分区让该分支在测试里一直走不到（上线后每天首次维护必挂）
    conn.execute(sa.text(f"GRANT CREATE ON SCHEMA public TO {DDL_ROLE}"))

    # ── 外勤轨迹（按日分区） ──
    conn.execute(sa.text(f"""
        CREATE TABLE {TRACK} (
          id bigint NOT NULL, tenant_id bigint NOT NULL, membership_id bigint NOT NULL,
          track_date date NOT NULL, lat numeric(9,6) NOT NULL, lng numeric(9,6) NOT NULL,
          accuracy_m smallint NOT NULL DEFAULT 50, speed numeric(6,2), source smallint NOT NULL DEFAULT 1,
          collected_at timestamptz NOT NULL, gmt_create_time timestamptz NOT NULL DEFAULT now(),
          creator_id bigint, creator_name varchar(128), actor_type smallint NOT NULL DEFAULT 1,
          version integer NOT NULL DEFAULT 1, archive_state smallint NOT NULL DEFAULT 0,
          data_class smallint NOT NULL DEFAULT 4, obj_principals text[] NOT NULL DEFAULT '{{}}',
          acl_epoch bigint NOT NULL DEFAULT 0, taint smallint NOT NULL DEFAULT 0,
          field_taint json NOT NULL DEFAULT '{{}}',
          PRIMARY KEY (id, track_date)) PARTITION BY RANGE (track_date)"""))
    today = date.today()
    for k in range(-1, AHEAD_DAYS + 1):
        d0 = today + timedelta(days=k)
        _track_partition(f"crm_location_track_p{d0.strftime('%Y%m%d')}", d0, d0 + timedelta(days=1))
    _track_partition("crm_location_track_default", today, None)
    conn.execute(sa.text(f"CREATE INDEX ix_track_member_day ON {TRACK} (tenant_id, membership_id, track_date)"))
    conn.execute(sa.text(f"CREATE INDEX ix_track_tenant_date ON {TRACK} (tenant_id, track_date)"))
    conn.execute(sa.text(f"ALTER TABLE {TRACK} ENABLE ROW LEVEL SECURITY"))
    conn.execute(sa.text(f"ALTER TABLE {TRACK} FORCE ROW LEVEL SECURITY"))
    conn.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation ON {TRACK}"))
    conn.execute(sa.text(f"CREATE POLICY tenant_isolation ON {TRACK} USING (tenant_id = {_CTX}) "
                         f"WITH CHECK (tenant_id = {_CTX})"))
    conn.execute(sa.text(f"ALTER TABLE {TRACK} OWNER TO {DDL_ROLE}"))
    # 父表 FORCE RLS 对 owner 同样生效：分区维护函数清理默认分区超期行的 DELETE 需要一条只属于
    # 维护角色的策略（该角色 NOLOGIN，只能经 fn_track_partition_manage 触达；策略挂在父表，各分区继承）
    conn.execute(sa.text(f"DROP POLICY IF EXISTS ddl_maintain ON {TRACK}"))
    conn.execute(sa.text(f"CREATE POLICY ddl_maintain ON {TRACK} FOR DELETE TO {DDL_ROLE} USING (true)"))
    conn.execute(sa.text(TRACK_FN))
    conn.execute(sa.text("ALTER FUNCTION fn_track_partition_manage(int, int) OWNER TO " + DDL_ROLE))
    conn.execute(sa.text("REVOKE ALL ON FUNCTION fn_track_partition_manage(int, int) FROM PUBLIC"))
    conn.execute(sa.text("GRANT EXECUTE ON FUNCTION fn_track_partition_manage(int, int) TO novacrm_app"))

    # ── 目标 / 考核 ──
    op.create_table(
        "perf_target",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("owner_type", sa.SmallInteger(), nullable=False),  # 1集团/2子公司/3事业部/4部门/5个人
        sa.Column("owner_id", sa.BigInteger(), nullable=False),      # 集团/子公司=租户 id；部门=dept id；个人=user id
        sa.Column("target_tenant_id", sa.BigInteger(), nullable=True, index=True),  # 集团分解到子公司时指向子公司
        sa.Column("period", sa.String(7), nullable=False, index=True),  # YYYY / YYYY-Qn / YYYY-MM
        sa.Column("dimension", sa.SmallInteger(), nullable=False),   # 1合同额/2回款额/3立项数
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("parent_target_id", sa.BigInteger(), nullable=True, index=True),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),  # 0草稿/1审批中/2生效/3驳回
        sa.Column("approval_instance_id", sa.BigInteger(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default=sa.text("2")),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default=sa.text("1")),
    )
    _enable_rls("perf_target")
    op.create_table(
        "perf_assessment",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("period", sa.String(7), nullable=False, index=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False, index=True),  # 被考核人（sys_user.id）
        sa.Column("dept_id", sa.BigInteger(), nullable=True),
        sa.Column("self_total", sa.Numeric(6, 2), nullable=True),
        sa.Column("manager_total", sa.Numeric(6, 2), nullable=True),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),  # 0草稿/1自评完成/2经理评分完成/3已归档
        sa.Column("manager_id", sa.BigInteger(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default=sa.text("2")),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default=sa.text("1")),
        sa.UniqueConstraint("tenant_id", "period", "user_id", name="uq_perf_assessment_period_user"),
    )
    op.create_table(
        "perf_assessment_item",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("assessment_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("weight", sa.Numeric(5, 2), nullable=False),
        sa.Column("self_score", sa.Numeric(6, 2), nullable=True),
        sa.Column("manager_score", sa.Numeric(6, 2), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("order_num", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default=sa.text("2")),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default=sa.text("1")),
    )
    _enable_rls("perf_assessment")
    _enable_rls("perf_assessment_item")

    # ── NL 问数视图 + 报价可见性视图 ──
    # 数据库的 TEMP 权限默认授予 PUBLIC：只读角色因此也能建临时表（实测）。收敛为仅应用与迁移角色持有——
    # 问数/集团只读/跨租户写入/视图/分区维护这五个专用角色一律不得建临时对象
    conn.execute(sa.text("REVOKE TEMP ON DATABASE novacrm FROM PUBLIC"))
    conn.execute(sa.text("GRANT CONNECT, TEMP ON DATABASE novacrm TO novacrm_app, novacrm_owner"))
    conn.execute(sa.text(f"GRANT CONNECT ON DATABASE novacrm TO {NL_ROLE}"))
    for tbl, cols in NL_GRANTS.items():
        conn.execute(sa.text(f"GRANT SELECT ({cols}) ON {tbl} TO {VIEW_OWNER}"))
    # v_crm_quote_visible：视图 WHERE status IN (2,3)；基表 RLS（app.tenant_id）对视图 owner 同样生效
    for name, body in {**NL_VIEWS, "v_crm_quote_visible": QUOTE_VIEW}.items():
        conn.execute(sa.text(f"DROP VIEW IF EXISTS {name}"))
        conn.execute(sa.text(f"CREATE VIEW {name} WITH (security_barrier = true) AS {body.strip()}"))
        conn.execute(sa.text(f"ALTER VIEW {name} OWNER TO {VIEW_OWNER}"))
        conn.execute(sa.text(f"REVOKE ALL ON {name} FROM novacrm_app, PUBLIC"))
        conn.execute(sa.text(f"GRANT SELECT ON {name} TO {NL_ROLE}"))

    # ── 集团目标下发 ──
    conn.execute(sa.text(f"GRANT SELECT, INSERT ON perf_target TO {WRITER}"))
    conn.execute(sa.text(TARGET_FN))
    conn.execute(sa.text(
        "ALTER FUNCTION fn_group_target_dispatch(bigint[], bigint[], bigint[], int[], text[], numeric[], bigint, text) "
        f"OWNER TO {WRITER}"))
    conn.execute(sa.text(
        "REVOKE ALL ON FUNCTION fn_group_target_dispatch(bigint[], bigint[], bigint[], int[], text[], numeric[], bigint, text) FROM PUBLIC"))
    conn.execute(sa.text(
        "GRANT EXECUTE ON FUNCTION fn_group_target_dispatch(bigint[], bigint[], bigint[], int[], text[], numeric[], bigint, text) TO novacrm_app"))


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text(
        "DROP FUNCTION IF EXISTS fn_group_target_dispatch(bigint[], bigint[], bigint[], int[], text[], numeric[], bigint, text)"))
    for name in [*NL_VIEWS, "v_crm_quote_visible"]:
        conn.execute(sa.text(f"DROP VIEW IF EXISTS {name}"))
    for t in ("perf_assessment_item", "perf_assessment", "perf_target"):
        conn.execute(sa.text(f"DROP TABLE IF EXISTS {t}"))
    conn.execute(sa.text("DROP FUNCTION IF EXISTS fn_track_partition_manage(int, int)"))
    conn.execute(sa.text(f"DROP TABLE IF EXISTS {TRACK} CASCADE"))  # 级联删除全部分区
    # 先释放该角色持有的授权（schema USAGE 等会在 pg_shdepend 形成依赖，直接 DROP ROLE 会失败——
    # 与 RLS 地基迁移降级时同一问题）
    conn.execute(sa.text("GRANT TEMP ON DATABASE novacrm TO PUBLIC"))  # 还原默认权限形态
    conn.execute(sa.text(f"DROP OWNED BY {DDL_ROLE}"))
    conn.execute(sa.text(f"DROP ROLE IF EXISTS {DDL_ROLE}"))
