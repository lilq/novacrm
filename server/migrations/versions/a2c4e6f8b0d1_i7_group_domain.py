"""I7 批 2：集团域——关系/角色/管辖/邀请/撞单表 + 集团安全视图 + 跨租户 SECURITY DEFINER 函数

Revision ID: a2c4e6f8b0d1
Revises: f1a7c3d9e2b4
Create Date: 2026-11-24

口径（TECH §3/§8；PRD §3.1/§3.3/§5.3；OPS §2.2）：
- 集团账户 = sys_tenant(type=2)；一个子公司只属于一个集团（sys_tenant_relation UNIQUE(biz_tenant_id)）
- 集团角色挂集团账户内的 membership（sys_group_role）；管辖范围默认空 = 无管辖（sys_group_member_scope）
- 跨租户只有三条通道：集团视图（owner-definer 安全视图 + novacrm_group_reader 只授视图）、
  审批投影（随 I7 批 4）、集团查重/撞单（SECURITY DEFINER 函数）
- 跨租户写一律经 SECURITY DEFINER 函数（owner = novacrm_cross_tenant_writer，函数头固定
  SET search_path = pg_catalog, public），函数内校验角色 + 管辖范围 → 切换 app.tenant_id → 写入 →
  双侧 sys_audit_log；**不使用 BYPASSRLS，不放宽 tenant_isolation**
- app.tenant_ids 只由服务端计算（管辖范围 ∩ 集团关系），缺省 → ANY(NULL/空) → 查不到任何行

函数内主键用 seq_system_id（起点 8e18，雪花 ID 可达上限约 2.2e18，二者不相交）。
"""
from alembic import op
import sqlalchemy as sa

revision = "a2c4e6f8b0d1"
down_revision = "f1a7c3d9e2b4"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"
_MEMBER = "NULLIF(current_setting('app.membership_id', true), '')::bigint"
_TENANT_IDS = "NULLIF(string_to_array(current_setting('app.tenant_ids', true), ','), '{}')::bigint[]"
# 纵深防御：视图除 app.tenant_ids 外还要求「该租户确在当前集团的关系表内」——app.tenant_ids 按设计只由
# 服务端计算，但即便它算错（或被人手写进会话），视图也不会放出集团之外任何租户的行
_GROUP_ID = "NULLIF(current_setting('app.group_id', true), '')::bigint"


def _in_group(alias: str) -> str:
    return (f"EXISTS (SELECT 1 FROM sys_tenant_relation gr WHERE gr.group_tenant_id = {_GROUP_ID} "
            f"AND gr.biz_tenant_id = {alias}.tenant_id)")
WRITER = "novacrm_cross_tenant_writer"
VIEW_OWNER = "novacrm_view_owner"
READER = "novacrm_group_reader"
GROUP_TABLES = ("sys_group_role", "sys_group_member_scope", "group_invite", "collision_request")
# 函数需要跨租户读的身份/配置表：对 writer 角色放通 SELECT（该角色 NOLOGIN、应用角色不是其成员，
# 只能经 SECURITY DEFINER 函数体触达——不是对应用连接的放宽）
WRITER_READ_TABLES = ("sys_tenant_relation", "sys_group_role", "sys_group_member_scope", "group_invite",
                      "collision_request", "sys_membership", "sys_role", "sys_membership_role")

_ADMIN_OF = """
      SELECT m.user_id FROM sys_membership m
      JOIN sys_role r ON r.tenant_id = m.tenant_id AND r.code = 'tenant_admin' AND r.deleted_at IS NULL
      JOIN sys_membership_role mr ON mr.role_id = r.id AND mr.membership_id = m.id AND mr.deleted_at IS NULL
      WHERE m.tenant_id = {tid} AND m.status = 1 AND m.deleted_at IS NULL
"""

FUNCTIONS = r"""
-- ─────────────────────────────────────────────────────────────────────
-- 0) 子公司加入集团（子公司管理员持邀请码；双向同意：集团发码 + 子公司输入）
-- ─────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION fn_group_join(p_code text, p_actor_id bigint, p_actor_name text,
                                         p_relation_id bigint, p_audit_id bigint)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_biz bigint := NULLIF(current_setting('app.tenant_id', true), '')::bigint;
  v_group bigint;
  v_name text;
BEGIN
  IF v_biz IS NULL THEN RAISE EXCEPTION 'GROUP.NO_CONTEXT'; END IF;
  -- 调用方须是本租户在职的租户管理员
  IF NOT EXISTS (SELECT 1 FROM sys_membership m
                 JOIN sys_role r ON r.tenant_id = m.tenant_id AND r.code = 'tenant_admin' AND r.deleted_at IS NULL
                 JOIN sys_membership_role mr ON mr.role_id = r.id AND mr.membership_id = m.id AND mr.deleted_at IS NULL
                 WHERE m.tenant_id = v_biz AND m.user_id = p_actor_id AND m.status = 1 AND m.deleted_at IS NULL) THEN
    RAISE EXCEPTION 'GROUP.NOT_TENANT_ADMIN';
  END IF;
  SELECT i.group_tenant_id INTO v_group FROM group_invite i
   WHERE i.code_hash = encode(sha256(p_code::bytea), 'hex') AND i.expires_at > now() AND i.used_at IS NULL;
  IF v_group IS NULL THEN RAISE EXCEPTION 'GROUP.INVITE_INVALID'; END IF;
  IF NOT EXISTS (SELECT 1 FROM sys_tenant WHERE id = v_biz AND type = 1 AND status <> 4) THEN
    RAISE EXCEPTION 'GROUP.NOT_BIZ_TENANT';
  END IF;
  IF EXISTS (SELECT 1 FROM sys_tenant_relation WHERE biz_tenant_id = v_biz) THEN
    RAISE EXCEPTION 'GROUP.ALREADY_IN_GROUP';  -- 一个子公司只属于一个集团
  END IF;
  PERFORM set_config('app.tenant_id', v_group::text, true);
  INSERT INTO sys_tenant_relation (id, group_tenant_id, biz_tenant_id, creator_id, creator_name, gmt_create_time)
  VALUES (p_relation_id, v_group, v_biz, p_actor_id, p_actor_name, now());
  UPDATE group_invite SET used_at = now(), used_by_tenant = v_biz
   WHERE group_tenant_id = v_group AND used_at IS NULL AND expires_at > now();
  INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                             target_id, after, gmt_create_time)
  VALUES (nextval('seq_system_id'), v_group, 'GROUP', 1, p_actor_id, p_actor_name, 'group.join.accepted',
          'sys_tenant', v_biz::text,
          json_build_object('group_tenant_id', v_group::text, 'biz_tenant_id', v_biz::text), now());
  PERFORM set_config('app.tenant_id', v_biz::text, true);
  INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                             target_id, after, gmt_create_time)
  VALUES (p_audit_id, v_biz, 'GROUP', 1, p_actor_id, p_actor_name, 'group.join', 'sys_tenant', v_group::text,
          json_build_object('group_tenant_id', v_group::text), now());
  RETURN v_group;
END $$;

-- ─────────────────────────────────────────────────────────────────────
-- 1) 集团查重：只在同一集团的子公司之间比对；调用方不能指定集团或租户；
--    返回最小必要信息（不含金额、客户、负责人）；每次调用留审计，命中写双侧审计
-- ─────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION fn_group_dedup(p_norm text, p_tender_code text,
                                          p_actor_id bigint, p_actor_name text)
RETURNS TABLE (target_tenant_id bigint, target_opp_id bigint, tenant_name text,
               project_name_mask text, stage_code text, hit_by text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_me bigint := NULLIF(current_setting('app.tenant_id', true), '')::bigint;
  v_group bigint;
  t_rec record;
  o_rec record;
  v_hit boolean;
  v_by text;
  n_hits int := 0;
BEGIN
  IF v_me IS NULL THEN RAISE EXCEPTION 'GROUP.NO_CONTEXT'; END IF;
  SELECT group_tenant_id INTO v_group FROM sys_tenant_relation WHERE biz_tenant_id = v_me;
  IF v_group IS NULL THEN
    RETURN;  -- 独立租户：不同集团、独立租户之间永不查重
  END IF;
  FOR t_rec IN
    SELECT rel.biz_tenant_id AS peer_tenant, t.name AS peer_name
    FROM sys_tenant_relation rel JOIN sys_tenant t ON t.id = rel.biz_tenant_id
    WHERE rel.group_tenant_id = v_group AND rel.biz_tenant_id <> v_me
  LOOP
    PERFORM set_config('app.tenant_id', t_rec.peer_tenant::text, true);  -- 逐个子公司切换上下文读取
    -- 列引用必须带别名：本函数的输出参数（tenant_name / stage_code …）与列同名，裸写会被判为歧义
    FOR o_rec IN
      SELECT o.id, o.project_name, o.stage_code, o.tender_code FROM crm_opportunity o
      WHERE o.deleted_at IS NULL AND o.end_type IS NULL
    LOOP
      v_hit := false; v_by := NULL;
      IF coalesce(p_tender_code, '') <> '' AND o_rec.tender_code = p_tender_code THEN
        v_hit := true; v_by := 'tender_code';
      ELSIF coalesce(p_norm, '') <> '' AND regexp_replace(lower(coalesce(o_rec.project_name, '')),
                                                          '[\s[:punct:]　]', '', 'g') = p_norm THEN
        v_hit := true; v_by := 'name';
      END IF;
      IF v_hit THEN
        n_hits := n_hits + 1;
        INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action,
                                   target_type, target_id, after, gmt_create_time)
        VALUES (nextval('seq_system_id'), t_rec.peer_tenant, 'GROUP', 4, 0, 'system',
                'group.dedup.hit', 'crm_opportunity', o_rec.id::text,
                json_build_object('peer_tenant_id', v_me::text, 'by', v_by), now());
        target_tenant_id := t_rec.peer_tenant; target_opp_id := o_rec.id;
        tenant_name := t_rec.peer_name;
        -- 名称掩码：保留首 4 字与尾 2 字
        project_name_mask := CASE WHEN length(o_rec.project_name) > 8
                                  THEN left(o_rec.project_name, 4) || '***' || right(o_rec.project_name, 2)
                                  ELSE left(o_rec.project_name, 1) || '***' END;
        stage_code := o_rec.stage_code; hit_by := v_by;
        RETURN NEXT;
      END IF;
    END LOOP;
  END LOOP;
  PERFORM set_config('app.tenant_id', v_me::text, true);
  INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                             after, gmt_create_time)
  VALUES (nextval('seq_system_id'), v_me, 'GROUP', 1, p_actor_id, p_actor_name, 'group.dedup.call',
          'group_dedup', json_build_object('hits', n_hits, 'by_name', coalesce(p_norm,'') <> '',
                                           'by_code', coalesce(p_tender_code,'') <> ''), now());
  RETURN;
END $$;

-- ─────────────────────────────────────────────────────────────────────
-- 2) 发起撞单申请：校验同集团 + 确实撞单 + 发起人对该商机有权；双侧标记待仲裁；双侧审计 + 时间线
-- ─────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION fn_collision_create(p_requester_opp bigint, p_target_tenant bigint, p_target_opp bigint,
                                               p_reason text, p_urgent boolean, p_sla_due timestamptz,
                                               p_actor_id bigint, p_actor_name text,
                                               p_request_id bigint, p_activity_id bigint, p_activity_id2 bigint)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_me bigint := NULLIF(current_setting('app.tenant_id', true), '')::bigint;
  v_group bigint;
  v_req crm_opportunity%ROWTYPE;
  v_tgt crm_opportunity%ROWTYPE;
  v_tenant_name text;
  v_is_admin boolean;
BEGIN
  IF v_me IS NULL THEN RAISE EXCEPTION 'GROUP.NO_CONTEXT'; END IF;
  SELECT group_tenant_id INTO v_group FROM sys_tenant_relation WHERE biz_tenant_id = v_me;
  IF v_group IS NULL OR NOT EXISTS (SELECT 1 FROM sys_tenant_relation
                                    WHERE group_tenant_id = v_group AND biz_tenant_id = p_target_tenant) THEN
    RAISE EXCEPTION 'COLLISION.NOT_SAME_GROUP';
  END IF;
  SELECT * INTO v_req FROM crm_opportunity
   WHERE id = p_requester_opp AND deleted_at IS NULL AND end_type IS NULL;
  IF NOT FOUND THEN RAISE EXCEPTION 'COLLISION.REQUESTER_OPP_NOT_FOUND'; END IF;
  -- 发起权限：本人商机，或租户管理员/经理（PRD §3.2「✓（本人商机）」+ 管理员/经理数据范围内）
  v_is_admin := EXISTS (SELECT 1 FROM sys_membership m
                        JOIN sys_role r ON r.tenant_id = m.tenant_id AND r.code IN ('tenant_admin','sales_manager')
                                          AND r.deleted_at IS NULL
                        JOIN sys_membership_role mr ON mr.role_id = r.id AND mr.membership_id = m.id
                                                    AND mr.deleted_at IS NULL
                        WHERE m.tenant_id = v_me AND m.user_id = p_actor_id AND m.status = 1 AND m.deleted_at IS NULL);
  IF v_req.owner_user_id IS NOT NULL AND v_req.owner_user_id <> p_actor_id AND NOT v_is_admin THEN
    RAISE EXCEPTION 'COLLISION.NOT_OWNER';
  END IF;
  IF EXISTS (SELECT 1 FROM collision_request WHERE requester_opp_id = p_requester_opp
             AND target_opp_id = p_target_opp AND status = 0 AND deleted_at IS NULL) THEN
    RAISE EXCEPTION 'COLLISION.PENDING_EXISTS';
  END IF;
  PERFORM set_config('app.tenant_id', p_target_tenant::text, true);
  SELECT * INTO v_tgt FROM crm_opportunity WHERE id = p_target_opp AND deleted_at IS NULL AND end_type IS NULL;
  IF NOT FOUND THEN RAISE EXCEPTION 'COLLISION.TARGET_OPP_NOT_FOUND'; END IF;
  IF NOT ((coalesce(v_req.tender_code, '') <> '' AND v_req.tender_code = v_tgt.tender_code)
          OR regexp_replace(lower(coalesce(v_req.project_name, '')), '[\s[:punct:]　]', '', 'g')
             = regexp_replace(lower(coalesce(v_tgt.project_name, '')), '[\s[:punct:]　]', '', 'g')) THEN
    RAISE EXCEPTION 'COLLISION.NOT_A_MATCH';
  END IF;
  SELECT name INTO v_tenant_name FROM sys_tenant WHERE id = p_target_tenant;

  PERFORM set_config('app.tenant_id', v_group::text, true);  -- 申请单归属集团账户（仲裁人在集团侧）
  INSERT INTO collision_request (id, tenant_id, requester_tenant_id, requester_opp_id, target_tenant_id,
                                 target_opp_id, project_name, tender_code, reason, urgent, status, sla_due_at,
                                 version, archive_state, data_class, obj_principals, acl_epoch, taint, field_taint,
                                 creator_id, creator_name, gmt_create_time)
  VALUES (p_request_id, v_group, v_me, p_requester_opp, p_target_tenant, p_target_opp,
          v_req.project_name, v_req.tender_code, left(coalesce(p_reason, ''), 400), coalesce(p_urgent, false), 0,
          p_sla_due, 1, 0, 2, '{}', 0, 0, '{}', p_actor_id, p_actor_name, now());
  INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                             target_id, after, gmt_create_time)
  VALUES (nextval('seq_system_id'), v_group, 'GROUP', 1, p_actor_id, p_actor_name, 'collision.create',
          'collision_request', p_request_id::text,
          json_build_object('requester_tenant_id', v_me::text, 'target_tenant_id', p_target_tenant::text), now());

  -- 双侧商机：待仲裁 + 回填申请 id + 时间线（系统驱动）+ 审计 + 通知租户管理员
  PERFORM set_config('app.tenant_id', v_me::text, true);
  UPDATE crm_opportunity SET collision_status = 1, collision_request_id = p_request_id,
         gmt_modify_time = now() WHERE id = p_requester_opp;
  INSERT INTO crm_activity (id, tenant_id, activity_type, activity_type_id, category, content, related_ids,
                            actor_type, creator_id, creator_name, gmt_create_time, version, archive_state,
                            data_class, obj_principals, acl_epoch, taint, field_taint, ext)
  VALUES (p_activity_id, v_me, 3, p_requester_opp, 'collision',
          '发起撞单仲裁申请（对方：' || v_tenant_name || '）——裁决前不可提交投标申请',
          json_build_object('collision_request_id', p_request_id::text), 4, p_actor_id, p_actor_name, now(),
          1, 0, 2, '{}', 0, 0, '{}', '{}');
  INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                             target_id, after, gmt_create_time)
  VALUES (nextval('seq_system_id'), v_me, 'GROUP', 1, p_actor_id, p_actor_name, 'collision.marked',
          'crm_opportunity', p_requester_opp::text, json_build_object('collision_status', 1), now());
  INSERT INTO notification (id, tenant_id, user_id, category, title, content, ref, gmt_create_time, version,
                           archive_state, data_class, obj_principals, acl_epoch, taint, field_taint, actor_type)
  SELECT nextval('seq_system_id'), v_me, a.user_id, 'system', '撞单仲裁申请已发起',
         '本项目与集团内「' || v_tenant_name || '」的项目撞单，等待集团仲裁',
         json_build_object('obj_type', 'opportunity', 'obj_id', p_requester_opp::text),
         now(), 1, 0, 2, '{}', 0, 0, '{}', 4 FROM (__ADMIN_OF__) a;

  PERFORM set_config('app.tenant_id', p_target_tenant::text, true);
  UPDATE crm_opportunity SET collision_status = 1, collision_request_id = p_request_id,
         gmt_modify_time = now() WHERE id = p_target_opp;
  INSERT INTO crm_activity (id, tenant_id, activity_type, activity_type_id, category, content, related_ids,
                            actor_type, creator_id, creator_name, gmt_create_time, version, archive_state,
                            data_class, obj_principals, acl_epoch, taint, field_taint, ext)
  VALUES (p_activity_id2, p_target_tenant, 3, p_target_opp, 'collision',
          '被集团内其他子公司申请撞单仲裁——裁决前不可提交投标申请',
          json_build_object('collision_request_id', p_request_id::text), 4, 0, 'system', now(),
          1, 0, 2, '{}', 0, 0, '{}', '{}');
  INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                             target_id, after, gmt_create_time)
  VALUES (nextval('seq_system_id'), p_target_tenant, 'GROUP', 4, 0, 'system', 'collision.marked',
          'crm_opportunity', p_target_opp::text, json_build_object('collision_status', 1, 'by_tenant', v_me::text), now());
  INSERT INTO notification (id, tenant_id, user_id, category, title, content, ref, gmt_create_time, version,
                           archive_state, data_class, obj_principals, acl_epoch, taint, field_taint, actor_type)
  SELECT nextval('seq_system_id'), p_target_tenant, a.user_id, 'system', '收到撞单仲裁申请',
         '集团内其他子公司对本公司的在跟项目发起了撞单仲裁，裁决前双方均不可提交投标申请',
         json_build_object('obj_type', 'opportunity', 'obj_id', p_target_opp::text),
         now(), 1, 0, 2, '{}', 0, 0, '{}', 4 FROM (__ADMIN_OF_TARGET__) a;
  PERFORM set_config('app.tenant_id', v_me::text, true);
  RETURN 'OK';
END $$;

-- ─────────────────────────────────────────────────────────────────────
-- 3) 撞单裁决（人工作出，FORBIDDEN 给 AI）：集团管理人员且双方租户均在其管辖范围内；
--    跨管辖的由集团账户管理员裁决（上转）。决策：1 归申请方 / 2 归原跟进方 / 3 允许并存
-- ─────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION fn_collision_decide(p_request_id bigint, p_decision smallint, p_note text,
                                               p_actor_membership bigint, p_actor_name text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_group bigint := NULLIF(current_setting('app.tenant_id', true), '')::bigint;
  v_actor bigint := NULLIF(current_setting('app.membership_id', true), '')::bigint;
  r collision_request%ROWTYPE;
  v_ok boolean := false;
  v_close_opp bigint;
  v_close_tenant bigint;
  v_label text;
  n int;
BEGIN
  IF v_group IS NULL OR v_actor IS NULL OR p_actor_membership IS DISTINCT FROM v_actor THEN
    RAISE EXCEPTION 'COLLISION.ACTOR_MISMATCH';  -- 执行人必须来自服务端解析的当前主体
  END IF;
  SELECT * INTO r FROM collision_request WHERE id = p_request_id AND tenant_id = v_group AND deleted_at IS NULL;
  IF NOT FOUND THEN RAISE EXCEPTION 'COLLISION.NOT_FOUND'; END IF;
  IF r.status <> 0 THEN RAISE EXCEPTION 'COLLISION.ALREADY_DECIDED'; END IF;
  IF p_decision NOT IN (1, 2, 3) THEN RAISE EXCEPTION 'COLLISION.BAD_DECISION'; END IF;
  IF p_decision IN (1, 2) AND coalesce(p_note, '') = '' THEN RAISE EXCEPTION 'COLLISION.NOTE_REQUIRED'; END IF;

  -- 权限：集团账户管理员（上转裁决）或 双方租户均在管辖范围内的集团管理人员
  v_ok := EXISTS (SELECT 1 FROM sys_group_role g WHERE g.group_tenant_id = v_group
                  AND g.membership_id = v_actor AND g.role_code = 'group_admin');
  IF NOT v_ok AND EXISTS (SELECT 1 FROM sys_group_role g WHERE g.group_tenant_id = v_group
                          AND g.membership_id = v_actor AND g.role_code = 'group_manager') THEN
    v_ok := EXISTS (SELECT 1 FROM sys_group_member_scope s WHERE s.group_tenant_id = v_group
                    AND s.membership_id = v_actor AND s.biz_tenant_id = r.requester_tenant_id)
        AND EXISTS (SELECT 1 FROM sys_group_member_scope s WHERE s.group_tenant_id = v_group
                    AND s.membership_id = v_actor AND s.biz_tenant_id = r.target_tenant_id);
  END IF;
  IF NOT v_ok THEN RAISE EXCEPTION 'COLLISION.NOT_ARBITER'; END IF;

  v_close_opp := CASE p_decision WHEN 1 THEN r.target_opp_id WHEN 2 THEN r.requester_opp_id END;
  v_close_tenant := CASE p_decision WHEN 1 THEN r.target_tenant_id WHEN 2 THEN r.requester_tenant_id END;
  v_label := CASE p_decision WHEN 1 THEN '归申请方' WHEN 2 THEN '归原跟进方' ELSE '允许并存' END;

  UPDATE collision_request SET status = p_decision, arbiter_membership_id = v_actor, arbiter_name = p_actor_name,
         decision_note = left(coalesce(p_note, ''), 500), decided_at = now(), escalated_at = escalated_at
   WHERE id = p_request_id;
  INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                             target_id, before, after, gmt_create_time)
  VALUES (nextval('seq_system_id'), v_group, 'GROUP', 1, 0, p_actor_name, 'collision.decide', 'collision_request',
          p_request_id::text, json_build_object('status', 0), json_build_object('status', p_decision, 'label', v_label,
          'requester_tenant_id', r.requester_tenant_id::text, 'target_tenant_id', r.target_tenant_id::text), now());

  -- 败诉方商机：系统驱动关闭（PRD〔R76〕豁免顺序约束与报告归档闸，时间线记「系统驱动（跳阶段）」）
  IF v_close_opp IS NOT NULL THEN
    PERFORM set_config('app.tenant_id', v_close_tenant::text, true);
    UPDATE crm_opportunity SET
           end_type = 2, stage_code = 'lost', close_reason_code = 'competitor',
           end_reason = left('撞单裁决·' || v_label || '（集团仲裁）：' || coalesce(p_note, ''), 500),
           collision_status = 2, modifier_id = 0, modifier_name = p_actor_name, gmt_modify_time = now(),
           ext = (coalesce(ext::jsonb, '{}'::jsonb) || jsonb_build_object('stage_history',
                 coalesce(ext::jsonb->'stage_history', '[]'::jsonb) || jsonb_build_array(jsonb_build_object(
                   'code', 'lost', 'at', to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
                   'system', true, 'reason', '撞单裁决（集团仲裁，系统驱动跳阶段）'))))::json
     WHERE id = v_close_opp AND deleted_at IS NULL;
    INSERT INTO crm_activity (id, tenant_id, activity_type, activity_type_id, category, content, related_ids,
                              actor_type, creator_id, creator_name, gmt_create_time, version, archive_state,
                              data_class, obj_principals, acl_epoch, taint, field_taint, ext)
    VALUES (nextval('seq_system_id'), v_close_tenant, 3, v_close_opp, 'stage_change',
            '撞单仲裁败诉，商机置「失标」（系统驱动·跳阶段）：' || v_label,
            json_build_object('collision_request_id', p_request_id::text), 4, 0, 'system', now(),
            1, 0, 2, '{}', 0, 0, '{}', '{}');
    INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                               target_id, before, after, gmt_create_time)
    VALUES (nextval('seq_system_id'), v_close_tenant, 'GROUP', 4, 0, 'system', 'collision.closed',
            'crm_opportunity', v_close_opp::text, json_build_object('end_type', NULL, 'collision_status', 1),
            json_build_object('end_type', 2, 'stage_code', 'lost', 'collision_status', 2), now());
  END IF;

  -- 双侧 collision_status：裁决即解除「待仲裁」（并存=无撞单标记但保留申请链接，〔T53〕）
  PERFORM set_config('app.tenant_id', r.requester_tenant_id::text, true);
  UPDATE crm_opportunity SET collision_status = CASE WHEN p_decision = 3 THEN 0 ELSE 2 END, gmt_modify_time = now()
   WHERE id = r.requester_opp_id AND deleted_at IS NULL;
  IF p_decision = 3 THEN
    INSERT INTO crm_activity (id, tenant_id, activity_type, activity_type_id, category, content, related_ids,
                              actor_type, creator_id, creator_name, gmt_create_time, version, archive_state,
                              data_class, obj_principals, acl_epoch, taint, field_taint, ext)
    VALUES (nextval('seq_system_id'), r.requester_tenant_id, 3, r.requester_opp_id, 'collision',
            '集团仲裁：允许并存', json_build_object('collision_request_id', p_request_id::text), 4, 0, 'system',
            now(), 1, 0, 2, '{}', 0, 0, '{}', '{}');
  END IF;
  INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                             target_id, after, gmt_create_time)
  VALUES (nextval('seq_system_id'), r.requester_tenant_id, 'GROUP', 4, 0, 'system', 'collision.decided',
          'crm_opportunity', r.requester_opp_id::text, json_build_object('decision', p_decision), now());
  PERFORM set_config('app.tenant_id', r.target_tenant_id::text, true);
  UPDATE crm_opportunity SET collision_status = CASE WHEN p_decision = 3 THEN 0 ELSE 2 END, gmt_modify_time = now()
   WHERE id = r.target_opp_id AND deleted_at IS NULL;
  IF p_decision = 3 THEN
    INSERT INTO crm_activity (id, tenant_id, activity_type, activity_type_id, category, content, related_ids,
                              actor_type, creator_id, creator_name, gmt_create_time, version, archive_state,
                              data_class, obj_principals, acl_epoch, taint, field_taint, ext)
    VALUES (nextval('seq_system_id'), r.target_tenant_id, 3, r.target_opp_id, 'collision',
            '集团仲裁：允许并存', json_build_object('collision_request_id', p_request_id::text), 4, 0, 'system',
            now(), 1, 0, 2, '{}', 0, 0, '{}', '{}');
  END IF;
  INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, target_type,
                             target_id, after, gmt_create_time)
  VALUES (nextval('seq_system_id'), r.target_tenant_id, 'GROUP', 4, 0, 'system', 'collision.decided',
          'crm_opportunity', r.target_opp_id::text, json_build_object('decision', p_decision), now());
  PERFORM set_config('app.tenant_id', v_group::text, true);
  RETURN v_label;
END $$;

-- ─────────────────────────────────────────────────────────────────────
-- 4) 撞单投影：申请方与被申请方各自只看到与自己相关的申请的投影字段
-- ─────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION fn_collision_projection()
RETURNS TABLE (id bigint, my_role text, my_opp_id bigint, peer_tenant_id bigint, peer_tenant_name text,
               peer_opp_id bigint, project_name text, tender_code text, reason text, urgent boolean,
               status smallint, decision_note text, sla_due_at timestamptz, escalated_at timestamptz,
               decided_at timestamptz, created_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_me bigint := NULLIF(current_setting('app.tenant_id', true), '')::bigint;
BEGIN
  IF v_me IS NULL THEN RETURN; END IF;
  RETURN QUERY
    SELECT c.id,
           CASE WHEN c.requester_tenant_id = v_me THEN 'requester' ELSE 'target' END,
           CASE WHEN c.requester_tenant_id = v_me THEN c.requester_opp_id ELSE c.target_opp_id END,
           CASE WHEN c.requester_tenant_id = v_me THEN c.target_tenant_id ELSE c.requester_tenant_id END,
           (CASE WHEN c.requester_tenant_id = v_me THEN t1.name ELSE t0.name END)::text,
           CASE WHEN c.requester_tenant_id = v_me THEN c.target_opp_id ELSE c.requester_opp_id END,
           c.project_name::text, c.tender_code::text, c.reason, c.urgent, c.status, c.decision_note,
           c.sla_due_at, c.escalated_at, c.decided_at, c.gmt_create_time
    FROM collision_request c
    JOIN sys_tenant t0 ON t0.id = c.requester_tenant_id
    JOIN sys_tenant t1 ON t1.id = c.target_tenant_id
    WHERE c.deleted_at IS NULL AND (c.requester_tenant_id = v_me OR c.target_tenant_id = v_me)
    ORDER BY c.id DESC LIMIT 200;
END $$;
""".replace("__ADMIN_OF__", _ADMIN_OF.format(tid="v_me")) \
   .replace("__ADMIN_OF_TARGET__", _ADMIN_OF.format(tid="p_target_tenant"))


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("CREATE SEQUENCE IF NOT EXISTS seq_system_id START WITH 8000000000000000000"))
    # 序列位置必须越过函数已写入的行：降级会删除序列，但函数写入的审计/时间线/通知行是业务数据会保留——
    # 再升级若从头发号即与旧行主键冲突（降级演练实测）。取这些表中 ≥ 序列起点的最大 id，拨到其后。
    conn.execute(sa.text("""
        SELECT setval('seq_system_id', GREATEST(
            (SELECT coalesce(max(id), 0) FROM sys_audit_log WHERE id >= 8000000000000000000),
            (SELECT coalesce(max(id), 0) FROM crm_activity WHERE id >= 8000000000000000000),
            (SELECT coalesce(max(id), 0) FROM notification WHERE id >= 8000000000000000000),
            8000000000000000000) + 1, false)"""))

    op.create_table(
        "sys_tenant_relation",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("group_tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("biz_tenant_id", sa.BigInteger(), nullable=False, unique=True),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "sys_group_role",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("group_tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("membership_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("role_code", sa.String(32), nullable=False),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("group_tenant_id", "membership_id", "role_code", name="uq_group_role"),
    )
    op.create_table(
        "sys_group_member_scope",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("group_tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("membership_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("biz_tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("membership_id", "biz_tenant_id", name="uq_group_member_scope"),
    )
    op.create_table(
        "group_invite",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("group_tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("code_hash", sa.String(64), nullable=False, index=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_by_tenant", sa.BigInteger(), nullable=True),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "collision_request",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),  # = 集团账户租户
        sa.Column("requester_tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("requester_opp_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("target_tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("target_opp_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("project_name", sa.String(255), nullable=True),
        sa.Column("tender_code", sa.String(128), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("urgent", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("arbiter_membership_id", sa.BigInteger(), nullable=True),
        sa.Column("arbiter_name", sa.String(128), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("sla_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        # TenantMixin 治理列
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
    op.create_index("uq_collision_pending", "collision_request", ["requester_opp_id", "target_opp_id"],
                    unique=True, postgresql_where=sa.text("status = 0 AND deleted_at IS NULL"))

    # ── RLS：集团配置表按集团租户；关系表集团与子公司两侧可见（子公司只能看到自己那一行） ──
    # sys_tenant_relation 没有 tenant_id 列，不在「带 tenant_id 的表」自动集合里——必须在此显式启用
    for t in GROUP_TABLES + ("sys_tenant_relation",):
        conn.execute(sa.text(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY"))
        conn.execute(sa.text(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY"))
    conn.execute(sa.text(f"CREATE POLICY tenant_isolation ON sys_group_role USING (group_tenant_id = {_CTX}) "
                         f"WITH CHECK (group_tenant_id = {_CTX})"))
    conn.execute(sa.text(f"CREATE POLICY tenant_isolation ON sys_group_member_scope USING (group_tenant_id = {_CTX}) "
                         f"WITH CHECK (group_tenant_id = {_CTX})"))
    conn.execute(sa.text(f"CREATE POLICY tenant_isolation ON group_invite USING (group_tenant_id = {_CTX}) "
                         f"WITH CHECK (group_tenant_id = {_CTX})"))
    conn.execute(sa.text("DROP POLICY IF EXISTS tenant_isolation ON sys_tenant_relation"))
    conn.execute(sa.text(f"CREATE POLICY tenant_isolation ON sys_tenant_relation "
                         f"USING (group_tenant_id = {_CTX} OR biz_tenant_id = {_CTX}) "
                         f"WITH CHECK (group_tenant_id = {_CTX})"))
    # collision_request.tenant_id = 集团账户：子公司读不到原始行，只经 fn_collision_projection 看投影
    conn.execute(sa.text(f"CREATE POLICY tenant_isolation ON collision_request USING (tenant_id = {_CTX}) "
                         f"WITH CHECK (tenant_id = {_CTX})"))

    # ── writer 角色权限：跨租户函数体内使用的表 ──
    for t in WRITER_READ_TABLES:
        conn.execute(sa.text(f"GRANT SELECT ON {t} TO {WRITER}"))
        conn.execute(sa.text(f"CREATE POLICY writer_read ON {t} FOR SELECT TO {WRITER} USING (true)"))
    conn.execute(sa.text(f"GRANT INSERT, UPDATE ON sys_tenant_relation, group_invite, collision_request TO {WRITER}"))
    conn.execute(sa.text(f"GRANT SELECT ON sys_tenant TO {WRITER}"))
    conn.execute(sa.text(f"GRANT SELECT, UPDATE ON crm_opportunity TO {WRITER}"))
    conn.execute(sa.text(f"GRANT INSERT ON sys_audit_log, crm_activity, notification TO {WRITER}"))
    conn.execute(sa.text(f"GRANT USAGE, SELECT ON SEQUENCE seq_system_id TO {WRITER}, novacrm_app"))

    conn.execute(sa.text(FUNCTIONS))
    for fn in ("fn_group_join(p_code text, p_actor_id bigint, p_actor_name text, p_relation_id bigint, p_audit_id bigint)",
               "fn_group_dedup(p_norm text, p_tender_code text, p_actor_id bigint, p_actor_name text)",
               "fn_collision_create(p_requester_opp bigint, p_target_tenant bigint, p_target_opp bigint, p_reason text, "
               "p_urgent boolean, p_sla_due timestamptz, p_actor_id bigint, p_actor_name text, p_request_id bigint, "
               "p_activity_id bigint, p_activity_id2 bigint)",
               "fn_collision_decide(p_request_id bigint, p_decision smallint, p_note text, "
               "p_actor_membership bigint, p_actor_name text)",
               "fn_collision_projection()"):
        conn.execute(sa.text(f"ALTER FUNCTION {fn} OWNER TO {WRITER}"))
        conn.execute(sa.text(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC"))
        conn.execute(sa.text(f"GRANT EXECUTE ON FUNCTION {fn} TO novacrm_app"))

    # ── 集团安全视图（owner-definer；租户过滤写在视图 WHERE；敏感列只出 mask/不出） ──
    conn.execute(sa.text(f"GRANT SELECT (id, realname) ON sys_user TO {VIEW_OWNER}"))
    conn.execute(sa.text(f"GRANT SELECT (group_tenant_id, biz_tenant_id) ON sys_tenant_relation TO {VIEW_OWNER}"))
    for tbl, cols in (
        ("crm_opportunity", "id, tenant_id, project_name, customer_id, stage_code, end_type, estimate_amount, "
                            "owner_user_id, collision_status, estimate_bid_date, tender_opening_time, gmt_create_time"),
        ("crm_customer", "id, tenant_id, customer_name, owner_user_id, deal_status, gmt_create_time, last_time"),
        ("crm_lead", "id, tenant_id, project_name, status, owner_user_id, gmt_create_time"),
        ("crm_contract", "id, tenant_id, opp_id, money, sign_date, lifecycle_status, check_status"),
        ("crm_receivables", "id, tenant_id, contract_id, money, return_time, check_status"),
        ("sys_tenant", "id, name, type, status"),
    ):
        # 视图 WHERE 用到 deleted_at（逻辑删两态，TECH〔T1〕）——列级授权必须带上，否则视图 owner 被拒
        # （sys_tenant 是平台目录表，没有逻辑删列）
        if tbl != "sys_tenant":
            cols = cols + ", deleted_at"
        conn.execute(sa.text(f"GRANT SELECT ({cols}) ON {tbl} TO {VIEW_OWNER}"))
        conn.execute(sa.text(f"GRANT SELECT ({cols}) ON {tbl} TO {WRITER}"))
    for tbl in ("crm_opportunity", "crm_customer", "crm_lead", "crm_contract", "crm_receivables"):
        conn.execute(sa.text(f"CREATE POLICY group_view ON {tbl} FOR SELECT TO {VIEW_OWNER} "
                             f"USING (tenant_id = ANY({_TENANT_IDS}))"))
    # 关系表对视图 owner 也受 RLS：只读「当前集团」的关系行（视图的纵深防御 EXISTS 子查询依赖它）
    conn.execute(sa.text(f"CREATE POLICY group_view ON sys_tenant_relation FOR SELECT TO {VIEW_OWNER} "
                         f"USING (group_tenant_id = {_GROUP_ID})"))

    where = f"o.tenant_id = ANY({_TENANT_IDS}) AND {_in_group('o')}"
    views = {
        "v_group_opportunity": f"""
            SELECT o.id AS opp_id, o.tenant_id, t.name AS tenant_name, o.project_name, o.customer_id,
                   o.stage_code, o.end_type, o.estimate_amount, o.estimate_bid_date, o.tender_opening_time,
                   u.realname AS owner_name, o.collision_status, o.gmt_create_time AS created_at
            FROM crm_opportunity o
            JOIN sys_tenant t ON t.id = o.tenant_id
            LEFT JOIN sys_user u ON u.id = o.owner_user_id
            WHERE {where} AND o.deleted_at IS NULL""",
        "v_group_customer": f"""
            SELECT c.id AS customer_id, c.tenant_id, t.name AS tenant_name, c.customer_name,
                   u.realname AS owner_name, c.deal_status, c.last_time, c.gmt_create_time AS created_at
            FROM crm_customer c
            JOIN sys_tenant t ON t.id = c.tenant_id
            LEFT JOIN sys_user u ON u.id = c.owner_user_id
            WHERE c.tenant_id = ANY({_TENANT_IDS}) AND {_in_group('c')} AND c.deleted_at IS NULL""",
        "v_group_lead": f"""
            SELECT l.id AS lead_id, l.tenant_id, t.name AS tenant_name, l.project_name, l.status,
                   u.realname AS owner_name, l.gmt_create_time AS created_at
            FROM crm_lead l
            JOIN sys_tenant t ON t.id = l.tenant_id
            LEFT JOIN sys_user u ON u.id = l.owner_user_id
            WHERE l.tenant_id = ANY({_TENANT_IDS}) AND {_in_group('l')} AND l.deleted_at IS NULL""",
        "v_group_contract": f"""
            SELECT k.id AS contract_id, k.tenant_id, t.name AS tenant_name, k.opp_id, k.money, k.sign_date,
                   k.lifecycle_status, k.check_status
            FROM crm_contract k JOIN sys_tenant t ON t.id = k.tenant_id
            WHERE k.tenant_id = ANY({_TENANT_IDS}) AND {_in_group('k')} AND k.deleted_at IS NULL""",
        "v_group_receivable": f"""
            SELECT v.id AS receivable_id, v.tenant_id, t.name AS tenant_name, v.contract_id, v.money, v.return_time,
                   v.check_status
            FROM crm_receivables v JOIN sys_tenant t ON t.id = v.tenant_id
            WHERE v.tenant_id = ANY({_TENANT_IDS}) AND {_in_group('v')} AND v.deleted_at IS NULL""",
    }
    for name, body in views.items():
        conn.execute(sa.text(f"DROP VIEW IF EXISTS {name}"))
        conn.execute(sa.text(f"CREATE VIEW {name} WITH (security_barrier = true) AS {body}"))
        conn.execute(sa.text(f"ALTER VIEW {name} OWNER TO {VIEW_OWNER}"))
        # 默认权限会把新视图也授给应用角色——这里收回：视图只对 novacrm_group_reader 开放
        conn.execute(sa.text(f"REVOKE ALL ON {name} FROM novacrm_app, PUBLIC"))
        conn.execute(sa.text(f"GRANT SELECT ON {name} TO {READER}"))


def downgrade() -> None:
    conn = op.get_bind()
    for name in ("v_group_opportunity", "v_group_customer", "v_group_lead", "v_group_contract", "v_group_receivable"):
        conn.execute(sa.text(f"DROP VIEW IF EXISTS {name}"))
    for tbl in ("crm_opportunity", "crm_customer", "crm_lead", "crm_contract", "crm_receivables",
                "sys_tenant_relation"):
        conn.execute(sa.text(f"DROP POLICY IF EXISTS group_view ON {tbl}"))
    for sig in ("fn_group_join(text, bigint, text, bigint, bigint)", "fn_group_dedup(text, text, bigint, bigint)",
                "fn_collision_create(bigint, bigint, bigint, text, boolean, timestamptz, bigint, text, bigint, bigint, bigint)",
                "fn_collision_decide(bigint, smallint, text, bigint, text)", "fn_collision_projection()"):
        conn.execute(sa.text(f"DROP FUNCTION IF EXISTS {sig}"))
    for t in WRITER_READ_TABLES:
        conn.execute(sa.text(f"DROP POLICY IF EXISTS writer_read ON {t}"))
    for t in ("collision_request", "group_invite", "sys_group_member_scope", "sys_group_role", "sys_tenant_relation"):
        conn.execute(sa.text(f"DROP TABLE IF EXISTS {t}"))
    conn.execute(sa.text("DROP SEQUENCE IF EXISTS seq_system_id"))
