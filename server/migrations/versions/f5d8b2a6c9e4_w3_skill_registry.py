"""W3 Skill 生命周期注册表（AI_SKILLS_DESIGN §4/§6/§8）

Revision ID: f5d8b2a6c9e4
Revises: d2a6f8c4e1b9
Create Date: 2026-12-05

- ai_skill：平台资产（无 tenant_id），正文仍留 Git；DB 只存状态/投影/灰度租户。
  部分唯一索引强制「同一技能最多一个 active / 一个 gray」（〔S15〕）。
- ai_skill_overlay：租户 overlay（FORCE RLS + tenant_isolation），
  部分唯一索引强制「同一 (tenant, skill) 最多一个 effective」；maker-checker 由应用校验。
"""
from alembic import op

revision = "f5d8b2a6c9e4"
down_revision = "d2a6f8c4e1b9"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE ai_skill (
            skill_id varchar(128) NOT NULL,
            version varchar(32) NOT NULL,
            domain varchar(64) NOT NULL,
            agents text[] NOT NULL DEFAULT '{}',
            status varchar(32) NOT NULL DEFAULT 'candidate',
            frontmatter jsonb NOT NULL DEFAULT '{}'::jsonb,
            body_hash char(64),
            body_ref varchar(255),
            refs jsonb NOT NULL DEFAULT '{}'::jsonb,
            constraints jsonb NOT NULL DEFAULT '{}'::jsonb,
            acceptance jsonb NOT NULL DEFAULT '{}'::jsonb,
            eval_run_id bigint,
            model_binding jsonb NOT NULL DEFAULT '{}'::jsonb,
            author_user_id bigint,
            approved_by varchar(128),
            gray_tenants bigint[] NOT NULL DEFAULT '{}',
            published_at timestamptz,
            retired_at timestamptz,
            superseded_by varchar(32),
            quarantine_reason varchar(255),
            creator_id bigint,
            creator_name varchar(128),
            modifier_id bigint,
            modifier_name varchar(128),
            gmt_create_time timestamptz NOT NULL DEFAULT now(),
            gmt_modify_time timestamptz,
            actor_type smallint NOT NULL DEFAULT 1,
            CONSTRAINT pk_ai_skill PRIMARY KEY (skill_id, version),
            CONSTRAINT ck_ai_skill_status CHECK (
                status IN ('draft','candidate','gray','active','deprecated','retired','quarantined')
            )
        )
    """)
    op.execute("CREATE UNIQUE INDEX uq_ai_skill_active ON ai_skill (skill_id) WHERE status = 'active'")
    op.execute("CREATE UNIQUE INDEX uq_ai_skill_gray ON ai_skill (skill_id) WHERE status = 'gray'")
    op.execute("CREATE INDEX ix_ai_skill_domain ON ai_skill (domain, status)")

    op.execute("""
        CREATE TABLE ai_skill_overlay (
            id bigint PRIMARY KEY,
            tenant_id bigint NOT NULL,
            skill_id varchar(128) NOT NULL,
            overlay_schema_version integer NOT NULL DEFAULT 1,
            base_version varchar(32) NOT NULL,
            patch jsonb NOT NULL DEFAULT '{}'::jsonb,
            state varchar(32) NOT NULL DEFAULT 'pending_confirm',
            proposed_by bigint NOT NULL,
            confirmed_by bigint,
            effective_from timestamptz,
            rebased_to varchar(32),
            audit_note varchar(255),
            cooling_until timestamptz,
            eval_run_id bigint,
            creator_id bigint,
            creator_name varchar(128),
            modifier_id bigint,
            modifier_name varchar(128),
            gmt_create_time timestamptz NOT NULL DEFAULT now(),
            gmt_modify_time timestamptz,
            actor_type smallint NOT NULL DEFAULT 1,
            CONSTRAINT ck_ai_skill_overlay_state CHECK (
                state IN ('pending_confirm','effective','rejected','withdrawn','needs_reconfirm','suspended')
            )
        )
    """)
    op.execute("CREATE INDEX ix_ai_skill_overlay_tenant_skill ON ai_skill_overlay (tenant_id, skill_id)")
    op.execute("CREATE UNIQUE INDEX uq_ai_skill_overlay_effective ON ai_skill_overlay "
               "(tenant_id, skill_id) WHERE state = 'effective'")
    op.execute("ALTER TABLE ai_skill_overlay ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_skill_overlay FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON ai_skill_overlay "
        f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON ai_skill_overlay")
    op.execute("ALTER TABLE ai_skill_overlay NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_skill_overlay DISABLE ROW LEVEL SECURITY")
    op.execute("DROP TABLE IF EXISTS ai_skill_overlay")
    op.execute("DROP TABLE IF EXISTS ai_skill")
