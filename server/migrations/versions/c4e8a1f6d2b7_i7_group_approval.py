"""I7 批 4a：集团审批——SECURITY DEFINER 函数（审批人解析 / 集团待办 / 只读投影 / 裁决校验）

Revision ID: c4e8a1f6d2b7
Revises: b3d7f2a9c5e
Create Date: 2026-11-24

口径（TECH §5 / §8 通道 2；PRD §5.4「跨租户审批参与」/§3.1）：
- 审批记录与单据数据归属**发起子公司租户**；集团审批人经只读投影参与、写 approval_task；
  集团账户侧同步留操作日志（双侧留痕）
- 集团审批组解析三策略：按管辖范围匹配（默认）/ 集团角色全员 / 指定人员；解析失败兜底升级
- 裁决权校验在数据库函数内完成（fn_group_approval_guard）：执行人须持有该实例的待办、且发起租户在其
  管辖范围内；返回发起租户 id 后，应用层才在**该租户上下文**内执行既有的审批写入——不放宽任何策略
- 只读投影按单据类型出白名单字段（合同/回款/目标），附件不提供下载
"""
from alembic import op
import sqlalchemy as sa

revision = "c4e8a1f6d2b7"
down_revision = "b3d7f2a9c5e"
branch_labels = None
depends_on = None

WRITER = "novacrm_cross_tenant_writer"

FUNCTIONS = r"""
-- 集团审批人解析：发起子公司所属集团内、持有指定集团角色、且（managed 时）管辖范围包含发起租户的成员
CREATE OR REPLACE FUNCTION fn_group_approvers(p_biz_tenant bigint, p_group_role text, p_match_scope text)
-- 输出参数名不得与查询里的列同名（group_tenant_id / user_id）：PL/pgSQL 会把裸列引用判为歧义
RETURNS TABLE (grp_id bigint, usr_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_group bigint;
  v_mgr_only boolean := (coalesce(p_match_scope, 'managed') = 'managed');
BEGIN
  SELECT rel.group_tenant_id INTO v_group FROM sys_tenant_relation rel WHERE rel.biz_tenant_id = p_biz_tenant;
  IF v_group IS NULL THEN
    RETURN;  -- 独立租户没有集团审批组：由调用方按「解析失败 → 升级节点」兜底
  END IF;
  RETURN QUERY
    SELECT v_group, m.user_id
    FROM sys_group_role g
    JOIN sys_membership m ON m.id = g.membership_id AND m.status = 1 AND m.deleted_at IS NULL
    JOIN sys_user u ON u.id = m.user_id AND u.status = 0
    WHERE g.group_tenant_id = v_group AND g.role_code = p_group_role
      AND (NOT v_mgr_only OR EXISTS (
             SELECT 1 FROM sys_group_member_scope s
             WHERE s.group_tenant_id = v_group AND s.membership_id = g.membership_id
               AND s.biz_tenant_id = p_biz_tenant));
END $$;

-- 集团审批待办（P56）：执行人在管辖范围内各子公司的待办任务投影
CREATE OR REPLACE FUNCTION fn_group_approval_todo(p_actor_user bigint, p_group bigint, p_actor_membership bigint)
RETURNS TABLE (task_id bigint, instance_id bigint, biz_tenant_id bigint, tenant_name text, biz_type text,
               biz_id bigint, seq int, due_at timestamptz, created_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  t_rec record;
  r2 record;
BEGIN
  FOR t_rec IN
    SELECT rel.biz_tenant_id AS peer_tenant, tn.name AS peer_name
    FROM sys_tenant_relation rel
    JOIN sys_tenant tn ON tn.id = rel.biz_tenant_id
    WHERE rel.group_tenant_id = p_group
      AND (EXISTS (SELECT 1 FROM sys_group_role g WHERE g.group_tenant_id = p_group
                   AND g.membership_id = p_actor_membership AND g.role_code = 'group_admin')
           OR EXISTS (SELECT 1 FROM sys_group_member_scope s WHERE s.group_tenant_id = p_group
                      AND s.membership_id = p_actor_membership AND s.biz_tenant_id = rel.biz_tenant_id))
  LOOP
    PERFORM set_config('app.tenant_id', t_rec.peer_tenant::text, true);
    FOR r2 IN
      SELECT t.id AS t_id, t.instance_id AS i_id, t.seq AS t_seq, t.due_at AS t_due, t.gmt_create_time AS t_at, i.biz_type AS b_type, i.biz_id AS b_id
      FROM approval_task t JOIN approval_instance i ON i.id = t.instance_id
      WHERE t.status = 0 AND t.approver_user_id = p_actor_user AND i.status = 0
        AND i.deleted_at IS NULL
    LOOP
      task_id := r2.t_id; instance_id := r2.i_id; biz_tenant_id := t_rec.peer_tenant;
      tenant_name := t_rec.peer_name; biz_type := r2.b_type; biz_id := r2.b_id; seq := r2.t_seq;
      due_at := r2.t_due; created_at := r2.t_at;
      RETURN NEXT;
    END LOOP;
  END LOOP;
  PERFORM set_config('app.tenant_id', p_group::text, true);
END $$;

-- 只读投影：按单据类型出白名单字段（附件不提供）；执行人须对该实例有任务或为集团账户管理员，且发起租户在管辖内
-- 注意：行变量不得与查询别名同名（plpgsql 会把「别名.列」判为歧义）
CREATE OR REPLACE FUNCTION fn_group_approval_projection(p_instance bigint, p_actor_user bigint, p_group bigint,
                                                        p_actor_membership bigint)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_tenant bigint;
  v_inst record;  -- 只取所需列：writer 角色对审批表只有列级只读授权（最小化）
  v_doc jsonb := '{}'::jsonb;
  v_is_admin boolean;
  v_ok boolean := false;
BEGIN
  SELECT i.tenant_id INTO v_tenant FROM approval_instance i WHERE i.id = p_instance AND i.deleted_at IS NULL;
  IF v_tenant IS NULL THEN RAISE EXCEPTION 'APPROVAL.NOT_FOUND'; END IF;
  v_is_admin := EXISTS (SELECT 1 FROM sys_group_role g WHERE g.group_tenant_id = p_group
                        AND g.membership_id = p_actor_membership AND g.role_code = 'group_admin');
  v_ok := v_is_admin OR EXISTS (
            SELECT 1 FROM approval_task t
            JOIN approval_instance i ON i.id = t.instance_id
            JOIN sys_tenant_relation rel ON rel.biz_tenant_id = i.tenant_id AND rel.group_tenant_id = p_group
            JOIN sys_group_member_scope s ON s.group_tenant_id = p_group AND s.membership_id = p_actor_membership
                 AND s.biz_tenant_id = i.tenant_id
            WHERE i.id = p_instance AND t.approver_user_id = p_actor_user);
  IF NOT v_ok THEN RAISE EXCEPTION 'APPROVAL.NOT_ARBITER'; END IF;
  PERFORM set_config('app.tenant_id', v_tenant::text, true);  -- 单据正文受发起租户的 RLS 约束
  SELECT i.id, i.tenant_id, i.biz_type, i.biz_id, i.status, i.current_seq, i.creator_name, i.gmt_create_time
    INTO v_inst FROM approval_instance i WHERE i.id = p_instance;
  IF v_inst.biz_type = 'contract' THEN
    SELECT jsonb_build_object('name', c.name, 'money', c.money, 'sign_date', c.sign_date,
                              'lifecycle_status', c.lifecycle_status, 'check_status', c.check_status,
                              'customer_id', c.customer_id::text, 'opp_id', c.opp_id::text)
      INTO v_doc FROM crm_contract c WHERE c.id = v_inst.biz_id;
  ELSIF v_inst.biz_type = 'receivables' THEN
    SELECT jsonb_build_object('contract_id', r.contract_id::text, 'money', r.money, 'return_time', r.return_time,
                              'check_status', r.check_status)
      INTO v_doc FROM crm_receivables r WHERE r.id = v_inst.biz_id;
  ELSIF v_inst.biz_type = 'target_review' THEN
    SELECT jsonb_build_object('period', g.period, 'dimension', g.dimension, 'amount', g.amount,
                              'owner_type', g.owner_type, 'owner_id', g.owner_id::text)
      INTO v_doc FROM perf_target g WHERE g.id = v_inst.biz_id;
  ELSE
    v_doc := jsonb_build_object('biz_id', v_inst.biz_id::text);
  END IF;
  PERFORM set_config('app.tenant_id', p_group::text, true);
  RETURN jsonb_build_object(
    'instance_id', v_inst.id::text, 'biz_tenant_id', v_inst.tenant_id::text,
    'biz_type', v_inst.biz_type, 'biz_id', v_inst.biz_id::text,
    'status', v_inst.status, 'current_seq', v_inst.current_seq, 'submitted_at', v_inst.gmt_create_time,
    'submitter_name', v_inst.creator_name, 'document', coalesce(v_doc, '{}'::jsonb),
    'attachments', 'forbidden'::text);
END $$;

-- 裁决校验：执行人持有该实例的待办 + 发起租户在其管辖范围内（或为集团账户管理员）→ 返回发起租户 id
CREATE OR REPLACE FUNCTION fn_group_approval_guard(p_instance bigint, p_actor_user bigint, p_group bigint,
                                                  p_actor_membership bigint)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_tenant bigint;
BEGIN
  SELECT i.tenant_id INTO v_tenant
  FROM approval_instance i
  JOIN sys_tenant_relation rel ON rel.biz_tenant_id = i.tenant_id AND rel.group_tenant_id = p_group
  WHERE i.id = p_instance AND i.status = 0 AND i.deleted_at IS NULL
    AND EXISTS (SELECT 1 FROM approval_task t WHERE t.instance_id = i.id AND t.status = 0
                AND t.approver_user_id = p_actor_user AND t.approver_tenant_id = p_group)
    -- 管辖约束：集团账户管理员，**或者**发起租户在该成员的管辖范围内。
    -- 曾误写成「持有任一集团角色 或 租户在管辖内」——审批人被收回管辖后仍可裁决（E2E 实测），属越权
    AND (EXISTS (SELECT 1 FROM sys_group_role g WHERE g.group_tenant_id = p_group
                 AND g.membership_id = p_actor_membership AND g.role_code = 'group_admin')
         OR EXISTS (SELECT 1 FROM sys_group_member_scope s WHERE s.group_tenant_id = p_group
                    AND s.membership_id = p_actor_membership AND s.biz_tenant_id = i.tenant_id));
  IF v_tenant IS NULL THEN RAISE EXCEPTION 'APPROVAL.NOT_ARBITER'; END IF;
  PERFORM set_config('app.tenant_id', v_tenant::text, true);
  -- 双侧留痕：发起租户侧记一条「集团审批人已获裁决授权」的审计（集团侧由应用层写）
  INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                             target_id, after, gmt_create_time)
  VALUES (nextval('seq_system_id'), v_tenant, 'APPROVAL', 4, p_actor_user, 'group_approver',
          'approval.group_authorized', 'approval_instance', p_instance::text,
          json_build_object('group_tenant_id', p_group::text), now());
  RETURN v_tenant;
END $$;
"""

SIGS = {
    "fn_group_approvers": "fn_group_approvers(bigint, text, text)",
    "fn_group_approval_todo": "fn_group_approval_todo(bigint, bigint, bigint)",
    "fn_group_approval_projection": "fn_group_approval_projection(bigint, bigint, bigint, bigint)",
    "fn_group_approval_guard": "fn_group_approval_guard(bigint, bigint, bigint, bigint)",
}


def upgrade() -> None:
    conn = op.get_bind()
    for tbl, cols in {
        "approval_task": "id, tenant_id, instance_id, node_id, seq, approver_user_id, approver_tenant_id, status, due_at, gmt_create_time",
        "approval_instance": "id, tenant_id, flow_id, biz_type, biz_id, submitter_id, status, current_seq, creator_name, gmt_create_time, deleted_at",
        "crm_contract": "id, tenant_id, customer_id, opp_id, name, money, sign_date, lifecycle_status, check_status, deleted_at",
        "crm_receivables": "id, tenant_id, contract_id, money, return_time, check_status, deleted_at",
        "perf_target": "id, tenant_id, period, dimension, amount, owner_type, owner_id, deleted_at",
    }.items():
        conn.execute(sa.text(f"GRANT SELECT ({cols}) ON {tbl} TO {WRITER}"))
    conn.execute(sa.text(f"GRANT SELECT (id, status) ON sys_user TO {WRITER}"))
    # 函数入口处的上下文是集团账户，而审批单归属子公司租户：行级安全会把它过滤掉。
    # 审批**元数据**两张表对 writer 角色放通只读（与身份/集团配置表同一做法：该角色 NOLOGIN，
    # 应用角色不是其成员，只能经本文件的 SECURITY DEFINER 函数体触达）。
    # 单据正文（合同/回款/目标）不放通：函数内定位到发起租户后切换上下文再读，受 tenant_isolation 约束。
    for tbl in ("approval_instance", "approval_task"):
        conn.execute(sa.text(f"DROP POLICY IF EXISTS writer_read ON {tbl}"))
        conn.execute(sa.text(f"CREATE POLICY writer_read ON {tbl} FOR SELECT TO {WRITER} USING (true)"))
    conn.execute(sa.text(FUNCTIONS))
    for name, sig in SIGS.items():
        conn.execute(sa.text(f"ALTER FUNCTION {sig} OWNER TO {WRITER}"))
        conn.execute(sa.text(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC"))
        conn.execute(sa.text(f"GRANT EXECUTE ON FUNCTION {sig} TO novacrm_app"))


def downgrade() -> None:
    conn = op.get_bind()
    for tbl in ("approval_instance", "approval_task"):
        conn.execute(sa.text(f"DROP POLICY IF EXISTS writer_read ON {tbl}"))
    for sig in SIGS.values():
        conn.execute(sa.text(f"DROP FUNCTION IF EXISTS {sig}"))
