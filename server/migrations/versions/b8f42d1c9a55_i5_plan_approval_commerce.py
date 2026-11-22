"""I5 Plan/审批/撤销 + 商务基础（ITERATIONS §8；TECH §6/§5 权威 DDL）

- ai_plan：TECH `plan` 施工别名（ADR-012/019）；v1 落 8 态（blocked/superseded 随 I8）
- ai_observed_action：GATE-2 observe 影子档（零副作用，机检证据源）
- ai_agent_overlay：自治 overlay 六键（(tenant,agent,skill) 粒度，只降不升，双人确认）
- approval_flow / approval_flow_node / approval_instance / approval_task：审批流（TECH §5；log 并入 sys_audit_log）
- crm_contract / crm_receivables_plan / crm_receivables / crm_invoice：商务基础（TECH §4.5）
- ai_action kind='plan' 存量一次性迁入 ai_plan（ADR-019 单轨不双写）
"""
from alembic import op
import sqlalchemy as sa


revision = "b8f42d1c9a55"
down_revision = "a3d71e05cb84"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- AI 域三表 ----
    op.create_table(
        "ai_plan",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("agent_id", sa.String(64), nullable=False),  # 产 Plan 的 Profile（m0_copilot/a2_establish/...）
        sa.Column("run_id", sa.BigInteger(), nullable=True, index=True),
        sa.Column("on_behalf", sa.BigInteger(), nullable=True),  # 代表人（membership）
        sa.Column("op", sa.String(64), nullable=False),  # AI_DESIGN §3.5 16 项
        sa.Column("target_type", sa.String(64), nullable=True),
        sa.Column("target_id", sa.String(128), nullable=True),
        sa.Column("diff", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("reason", sa.Text(), nullable=True),  # AI 理由
        sa.Column("status", sa.String(32), nullable=False, server_default="pending",
                  comment="v1 8 态：pending/accepted/modified/rejected/expired/stale/executed/execution_failed"),
        sa.Column("base_field_versions", sa.JSON(), nullable=False, server_default="{}"),  # 〔T21〕字段级 stale
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("skill_version", sa.String(32), nullable=True),
        sa.Column("model", sa.String(128), nullable=True),
        sa.Column("content_manifest_ref", sa.String(128), nullable=True),  # 〔AI30〕批量补救键
        sa.Column("confirmed_by", sa.BigInteger(), nullable=True),  # ≠ proposed_by（maker-checker）
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),  # 24h
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("undo_payload", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        # 审计六件套（creator_id=proposed_by 发起人）
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.Text(), nullable=False),  # text[]，迁移内转类型后补 default
    )
    op.execute("ALTER TABLE ai_plan ALTER COLUMN obj_principals TYPE text[] USING '{}'::text[]")
    op.execute("ALTER TABLE ai_plan ALTER COLUMN obj_principals SET DEFAULT '{}'::text[]")
    op.create_index("ix_ai_plan_status", "ai_plan", ["tenant_id", "status"])
    op.create_index("ix_ai_plan_target", "ai_plan", ["tenant_id", "target_type", "target_id"])

    op.create_table(
        "ai_observed_action",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("agent_id", sa.String(64), nullable=False),
        sa.Column("skill", sa.String(128), nullable=True),
        sa.Column("skill_version", sa.String(32), nullable=True),
        sa.Column("op", sa.String(64), nullable=False),
        sa.Column("intended_effect", sa.String(32), nullable=False),
        sa.Column("effect_decided", sa.String(32), nullable=True),  # 判定链结论（observe 全跑记录）
        sa.Column("intended_tool", sa.String(64), nullable=True),
        sa.Column("args_digest", sa.String(64), nullable=True),
        sa.Column("args_sample", sa.JSON(), nullable=True),  # 脱敏参数样本（对比报告用）
        sa.Column("would_require_plan", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("denied_reason", sa.String(128), nullable=True),  # 判定链拦截原因（rbac/gf/cap）
        sa.Column("model", sa.String(128), nullable=True),
        sa.Column("overlay_key", sa.String(128), nullable=True),  # 生效 overlay 键（agent 或 agent:skill）
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_observed_skill", "ai_observed_action", ["tenant_id", "agent_id", "skill"])

    op.create_table(
        "ai_agent_overlay",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("agent_id", sa.String(64), nullable=False),
        sa.Column("skill", sa.String(128), nullable=True),  # NULL = agent 级；三键粒度 (tenant,agent,skill)
        sa.Column("overlay", sa.JSON(), nullable=False, server_default="{}"),  # 六键白名单 {disable,max_effect,autonomy,tighten,context_vars,locale}
        sa.Column("state", sa.String(32), nullable=False, server_default="pending_confirm",
                  comment="pending_confirm/effective/rejected/withdrawn/suspended"),
        sa.Column("proposed_by", sa.BigInteger(), nullable=False),
        sa.Column("confirmed_by", sa.BigInteger(), nullable=True),  # ≠ proposed_by（〔R46〕本人不能自审）
        sa.Column("cooling_until", sa.DateTime(timezone=True), nullable=True),  # 单管理员租户 24h 冷却
        sa.Column("note", sa.String(255), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_overlay_agent_skill", "ai_agent_overlay", ["tenant_id", "agent_id", "skill"])

    # ---- 审批流四表（TECH §5） ----
    op.create_table(
        "approval_flow",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("biz_type", sa.String(32), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.Text(), nullable=False),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
    )
    op.execute("ALTER TABLE approval_flow ALTER COLUMN obj_principals TYPE text[] USING '{}'::text[]")
    op.execute("ALTER TABLE approval_flow ALTER COLUMN obj_principals SET DEFAULT '{}'::text[]")

    op.create_table(
        "approval_flow_node",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("flow_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("node_type", sa.String(32), nullable=False),  # dept_manager/users_or/users_and/level_up/group_approval
        sa.Column("resolver", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("condition", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("approver_scope", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("sla_hours", sa.Integer(), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "approval_instance",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("flow_id", sa.BigInteger(), nullable=False),
        sa.Column("biz_type", sa.String(32), nullable=False),
        sa.Column("biz_id", sa.BigInteger(), nullable=False),
        sa.Column("submitter_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="0"),  # 0进行中/1通过/2拒绝/3撤回
        sa.Column("current_seq", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("base_version", sa.Integer(), nullable=True),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.Text(), nullable=False),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.execute("ALTER TABLE approval_instance ALTER COLUMN obj_principals TYPE text[] USING '{}'::text[]")
    op.execute("ALTER TABLE approval_instance ALTER COLUMN obj_principals SET DEFAULT '{}'::text[]")

    op.create_table(
        "approval_task",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("instance_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("node_id", sa.BigInteger(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("approver_user_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("approver_tenant_id", sa.BigInteger(), nullable=True),  # 集团节点=集团账户租户（I7）
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="0"),  # 0待办/1同意/2拒绝/3转交/4已改派
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False),
    )

    # ---- 商务四表（TECH §4.5） ----
    commerce_cols = [
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.Text(), nullable=False),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
    ]
    op.create_table(
        "crm_contract",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("opp_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("customer_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("contract_num", sa.String(64), nullable=True),
        sa.Column("money", sa.Numeric(18, 2), nullable=True),
        sa.Column("sign_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payment_type", sa.SmallInteger(), nullable=True),
        sa.Column("received_money", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("unreceived_money", sa.Numeric(18, 2), nullable=True),
        sa.Column("lifecycle_status", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("check_status", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("approval_instance_id", sa.BigInteger(), nullable=True),
        *commerce_cols,
    )
    op.create_index("ix_contract_check", "crm_contract", ["tenant_id", "check_status"])
    op.execute("ALTER TABLE crm_contract ALTER COLUMN obj_principals TYPE text[] USING '{}'::text[]")
    op.execute("ALTER TABLE crm_contract ALTER COLUMN obj_principals SET DEFAULT '{}'::text[]")

    op.create_table(
        "crm_receivables_plan",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("contract_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("period_no", sa.Integer(), nullable=False),
        sa.Column("money", sa.Numeric(18, 2), nullable=False),
        sa.Column("return_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("remind_days", sa.Integer(), nullable=True),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="0"),
        *commerce_cols,
    )
    op.execute("ALTER TABLE crm_receivables_plan ALTER COLUMN obj_principals TYPE text[] USING '{}'::text[]")
    op.execute("ALTER TABLE crm_receivables_plan ALTER COLUMN obj_principals SET DEFAULT '{}'::text[]")

    op.create_table(
        "crm_receivables",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("contract_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("plan_id", sa.BigInteger(), nullable=True),
        sa.Column("money", sa.Numeric(18, 2), nullable=False),
        sa.Column("return_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("return_type", sa.SmallInteger(), nullable=True),
        sa.Column("check_status", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("approval_instance_id", sa.BigInteger(), nullable=True),
        *commerce_cols,
    )
    op.execute("ALTER TABLE crm_receivables ALTER COLUMN obj_principals TYPE text[] USING '{}'::text[]")
    op.execute("ALTER TABLE crm_receivables ALTER COLUMN obj_principals SET DEFAULT '{}'::text[]")

    op.create_table(
        "crm_invoice",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("contract_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("invoice_apply_number", sa.String(64), nullable=True),
        sa.Column("money", sa.Numeric(18, 2), nullable=False),
        sa.Column("title", sa.String(255), nullable=True),
        sa.Column("tax_number", sa.String(64), nullable=True),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="0"),
        *commerce_cols,
    )
    op.execute("ALTER TABLE crm_invoice ALTER COLUMN obj_principals TYPE text[] USING '{}'::text[]")
    op.execute("ALTER TABLE crm_invoice ALTER COLUMN obj_principals SET DEFAULT '{}'::text[]")

    # ---- 存量迁移（ADR-019 单轨不双写）：ai_action kind='plan' → ai_plan ----
    op.execute("""
        INSERT INTO ai_plan (id, tenant_id, agent_id, run_id, on_behalf, op, target_type, target_id,
                             diff, reason, status, base_field_versions, confirmed_by, expires_at,
                             executed_at, error, creator_id, creator_name, gmt_create_time, actor_type,
                             obj_principals)
        SELECT a.id, a.tenant_id,
               COALESCE(a.evidence->>'agent_id', 'm0_copilot'),
               a.run_id, a.proposed_by,
               COALESCE(a.diff->'tool_call'->>'tool_id', 'record.update'),
               a.target_type, a.target_id,
               COALESCE(a.diff, '{}'::json),
               a.evidence->>'quote',
               CASE a.status WHEN 'proposed' THEN 'pending' WHEN 'confirmed' THEN 'accepted'
                             WHEN 'executed' THEN 'executed' WHEN 'failed' THEN 'execution_failed'
                             ELSE a.status END,
               COALESCE(a.base_field_versions, '{}'::json),
               a.confirmed_by,
               a.gmt_create_time + interval '24 hours',
               a.executed_at, a.error,
               a.proposed_by, a.creator_name, a.gmt_create_time, 2,
               ARRAY['p:t:' || a.tenant_id::text]
        FROM ai_action a WHERE a.kind = 'plan'
    """)
    op.execute("UPDATE ai_action SET deleted_at = now() WHERE kind = 'plan' AND deleted_at IS NULL")


def downgrade() -> None:
    op.drop_table("crm_invoice")
    op.drop_table("crm_receivables")
    op.drop_table("crm_receivables_plan")
    op.drop_table("crm_contract")
    op.drop_table("approval_task")
    op.drop_table("approval_instance")
    op.drop_table("approval_flow_node")
    op.drop_table("approval_flow")
    op.drop_index("ix_overlay_agent_skill", table_name="ai_agent_overlay")
    op.drop_table("ai_agent_overlay")
    op.drop_index("ix_observed_skill", table_name="ai_observed_action")
    op.drop_table("ai_observed_action")
    op.drop_index("ix_ai_plan_target", table_name="ai_plan")
    op.drop_index("ix_ai_plan_status", table_name="ai_plan")
    op.drop_table("ai_plan")
