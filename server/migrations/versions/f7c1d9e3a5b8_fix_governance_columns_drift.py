"""修复治理列漂移：ai_plan / approval_flow / llm_calls / sys_tenant_relation（阶段C/D核查 P0-01/02/03 + P2-05）

Revision ID: f7c1d9e3a5b8
Revises: e4f8b2c6a9d3
Create Date: 2026-11-27

现象（阶段 C/D 核查 2026-11-27）：
- ai_plan 缺 acl_epoch/field_taint → GET /ai/gov/plans 500，任何 create_plan 失败（P0-01）
- approval_flow 缺 field_taint → GET /approvals/flows 500，审批流草案无法生效（P0-02）
- llm_calls 缺 parent_run_id/origin → 每次 LLM 调用记账静默失败，成本/对账/平台 token 恒 0（P0-03）
- sys_tenant_relation 缺审计四列（AuditMixin）→ 集团域 ORM 更新 500（P2-05）

根因：ORM Mixin（TenantMixin/AuditMixin）与迁移不同步——「ORM 已改、迁移没改」。
修复：幂等补列（IF NOT EXISTS），对已正确的环境零影响（先例 d9f2c4e8b6a1）。
sys_tenant_relation.actor_type 表默认值 = 1（与 ORM AuditMixin 一致：1人/2AI/3规则/4系统代理/5集成）；
系统/迁移创建的存量行不靠默认值隐式表达为 AI——本表存量行由集团绑定函数创建，显式回填 actor_type=4。
"""
from alembic import op
import sqlalchemy as sa

revision = "f7c1d9e3a5b8"
down_revision = "e4f8b2c6a9d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # P0-01：ai_plan 治理列（TenantMixin 全套中的缺失两列）
    op.execute("ALTER TABLE ai_plan ADD COLUMN IF NOT EXISTS acl_epoch BIGINT NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE ai_plan ADD COLUMN IF NOT EXISTS field_taint JSON NOT NULL DEFAULT '{}'::json")

    # P0-02：approval_flow（I5 只落了 acl_epoch，漏 field_taint）
    op.execute("ALTER TABLE approval_flow ADD COLUMN IF NOT EXISTS field_taint JSON NOT NULL DEFAULT '{}'::json")

    # P0-03：llm_calls（D-06 只改了 agent_runs，LlmCall ORM 同步加了这两列）
    op.execute("ALTER TABLE llm_calls ADD COLUMN IF NOT EXISTS parent_run_id BIGINT")
    op.execute("ALTER TABLE llm_calls ADD COLUMN IF NOT EXISTS origin VARCHAR(16) NOT NULL DEFAULT 'user'")
    op.execute("CREATE INDEX IF NOT EXISTS ix_llm_calls_parent ON llm_calls (parent_run_id)")

    # P2-05：sys_tenant_relation 审计四列（AuditMixin；actor_type 默认 1 与 ORM 一致，
    # 存量行显式回填 4=系统代理——由迁移内集团绑定函数创建）
    op.execute("ALTER TABLE sys_tenant_relation ADD COLUMN IF NOT EXISTS actor_type SMALLINT NOT NULL DEFAULT 1")
    op.execute("ALTER TABLE sys_tenant_relation ADD COLUMN IF NOT EXISTS modifier_id BIGINT")
    op.execute("ALTER TABLE sys_tenant_relation ADD COLUMN IF NOT EXISTS modifier_name VARCHAR(128)")
    op.execute("ALTER TABLE sys_tenant_relation ADD COLUMN IF NOT EXISTS gmt_modify_time TIMESTAMPTZ")
    op.execute("UPDATE sys_tenant_relation SET actor_type = 4 WHERE actor_type = 1")
    # 审计口径：gmt_create_time 历史行已有；modifier 缺省 NULL 合法（nullable）


def downgrade() -> None:
    op.execute("ALTER TABLE sys_tenant_relation DROP COLUMN IF EXISTS gmt_modify_time")
    op.execute("ALTER TABLE sys_tenant_relation DROP COLUMN IF EXISTS modifier_name")
    op.execute("ALTER TABLE sys_tenant_relation DROP COLUMN IF EXISTS modifier_id")
    op.execute("ALTER TABLE sys_tenant_relation DROP COLUMN IF EXISTS actor_type")
    op.execute("DROP INDEX IF EXISTS ix_llm_calls_parent")
    op.execute("ALTER TABLE llm_calls DROP COLUMN IF EXISTS origin")
    op.execute("ALTER TABLE llm_calls DROP COLUMN IF EXISTS parent_run_id")
    op.execute("ALTER TABLE approval_flow DROP COLUMN IF EXISTS field_taint")
    op.execute("ALTER TABLE ai_plan DROP COLUMN IF EXISTS field_taint")
    op.execute("ALTER TABLE ai_plan DROP COLUMN IF EXISTS acl_epoch")
