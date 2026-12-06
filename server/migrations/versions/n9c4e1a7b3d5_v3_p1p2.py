"""V3.0 P1/P2：记忆关系图、租户工作流、MCP 授权增强、知识图谱、语音会话

Revision ID: n9c4e1a7b3d5
Revises: m8e2f9c3a1b6
Create Date: 2026-12-06

新增（全部租户表进 RLS）：
- agent_memory_edge：时序记忆关系边（from/to + valid_from/valid_to）
- ai_workflow / ai_workflow_run：租户 AI Action 工作流与运行记录
- ai_mcp_tenant_grant 扩列：scopes/tool_allowlist/consent_at/health_status/oauth_state
- kb_graph_edge：知识图谱边（实体-关系-实体，供多跳检索）
- ai_voice_session：语音 Agent 会话（转写/意图/结果/组件）
"""
from alembic import op
import sqlalchemy as sa

revision = "n9c4e1a7b3d5"
down_revision = "m8e2f9c3a1b6"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"


def _tenant_cols() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
    ]


def _audit_cols() -> list[sa.Column]:
    return [
        sa.Column("creator_id", sa.BigInteger()),
        sa.Column("creator_name", sa.String(128)),
        sa.Column("modifier_id", sa.BigInteger()),
        sa.Column("modifier_name", sa.String(128)),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True)),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),
    ]


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})")


def upgrade() -> None:
    # ── 1. 时序记忆关系边 ────────────────────────────────────────────────
    op.create_table(
        "agent_memory_edge",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        *_tenant_cols(),
        sa.Column("from_type", sa.String(32), nullable=False),
        sa.Column("from_id", sa.String(64), nullable=False),
        sa.Column("relation", sa.String(32), nullable=False),
        sa.Column("to_type", sa.String(32), nullable=False),
        sa.Column("to_id", sa.String(64), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True)),
        sa.Column("valid_to", sa.DateTime(timezone=True)),
        sa.Column("confidence", sa.Numeric(4, 3)),
        sa.Column("source_memory_id", sa.BigInteger()),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="1"),  # 1 active / 2 invalidated
        *_audit_cols(),
    )
    op.create_index("ix_mem_edge_from", "agent_memory_edge", ["tenant_id", "from_type", "from_id"])
    op.create_index("ix_mem_edge_to", "agent_memory_edge", ["tenant_id", "to_type", "to_id"])
    op.create_index("uq_mem_edge_active", "agent_memory_edge",
                    ["tenant_id", "from_type", "from_id", "relation", "to_type", "to_id"],
                    unique=True, postgresql_where=sa.text("deleted_at IS NULL AND status = 1"))
    _rls("agent_memory_edge")

    # ── 2. 租户 AI Action 工作流 ─────────────────────────────────────────
    op.create_table(
        "ai_workflow",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        *_tenant_cols(),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.String(512)),
        sa.Column("dsl", sa.JSON(), nullable=False),
        sa.Column("dsl_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
        *_audit_cols(),
    )
    op.create_index("uq_ai_workflow_name", "ai_workflow", ["tenant_id", "name"], unique=True,
                    postgresql_where=sa.text("deleted_at IS NULL"))
    _rls("ai_workflow")

    op.create_table(
        "ai_workflow_run",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        *_tenant_cols(),
        sa.Column("workflow_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("input", sa.JSON()),
        sa.Column("output", sa.JSON()),
        sa.Column("error", sa.String(512)),
        sa.Column("run_id", sa.BigInteger()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        *_audit_cols(),
    )
    op.create_index("ix_ai_workflow_run_time", "ai_workflow_run", ["tenant_id", "gmt_create_time"])
    _rls("ai_workflow_run")

    # ── 3. MCP 租户授权增强（OAuth/consent/健康）─────────────────────────
    op.add_column("ai_mcp_tenant_grant", sa.Column("scopes", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"))
    op.add_column("ai_mcp_tenant_grant", sa.Column("tool_allowlist", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("ai_mcp_tenant_grant", sa.Column("consent_at", sa.DateTime(timezone=True)))
    op.add_column("ai_mcp_tenant_grant", sa.Column("health_status", sa.String(16), nullable=False, server_default="unknown"))
    op.add_column("ai_mcp_tenant_grant", sa.Column("last_health_at", sa.DateTime(timezone=True)))
    op.add_column("ai_mcp_tenant_grant", sa.Column("oauth_state", sa.String(64)))
    op.add_column("ai_mcp_tenant_grant", sa.Column("oauth_authorization_url", sa.String(512)))

    # ── 4. 知识图谱边（多跳检索）────────────────────────────────────────
    op.create_table(
        "kb_graph_edge",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        *_tenant_cols(),
        sa.Column("from_type", sa.String(32), nullable=False),
        sa.Column("from_id", sa.String(128), nullable=False),
        sa.Column("relation", sa.String(32), nullable=False),
        sa.Column("to_type", sa.String(32), nullable=False),
        sa.Column("to_id", sa.String(128), nullable=False),
        sa.Column("weight", sa.Numeric(4, 3), nullable=False, server_default="0.500"),
        sa.Column("source_doc_id", sa.BigInteger()),
        sa.Column("source_chunk_id", sa.BigInteger()),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="1"),
        *_audit_cols(),
    )
    op.create_index("ix_kb_graph_from", "kb_graph_edge", ["tenant_id", "from_type", "from_id"])
    op.create_index("ix_kb_graph_to", "kb_graph_edge", ["tenant_id", "to_type", "to_id"])
    op.create_index("uq_kb_graph_active", "kb_graph_edge",
                    ["tenant_id", "from_type", "from_id", "relation", "to_type", "to_id"],
                    unique=True, postgresql_where=sa.text("deleted_at IS NULL AND status = 1"))
    _rls("kb_graph_edge")

    # ── 5. 语音 Agent 会话 ──────────────────────────────────────────────
    op.create_table(
        "ai_voice_session",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        *_tenant_cols(),
        sa.Column("user_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("file_id", sa.BigInteger()),
        sa.Column("transcript", sa.Text()),
        sa.Column("intent", sa.String(32)),
        sa.Column("answer", sa.Text()),
        sa.Column("plan_id", sa.BigInteger()),
        sa.Column("components", sa.JSON()),
        sa.Column("status", sa.String(16), nullable=False, server_default="ok"),
        *_audit_cols(),
    )
    op.create_index("ix_ai_voice_user", "ai_voice_session", ["tenant_id", "user_id", "gmt_create_time"])
    _rls("ai_voice_session")


def downgrade() -> None:
    op.drop_table("ai_voice_session")
    op.drop_table("kb_graph_edge")
    op.drop_column("ai_mcp_tenant_grant", "oauth_authorization_url")
    op.drop_column("ai_mcp_tenant_grant", "oauth_state")
    op.drop_column("ai_mcp_tenant_grant", "last_health_at")
    op.drop_column("ai_mcp_tenant_grant", "health_status")
    op.drop_column("ai_mcp_tenant_grant", "consent_at")
    op.drop_column("ai_mcp_tenant_grant", "tool_allowlist")
    op.drop_column("ai_mcp_tenant_grant", "scopes")
    op.drop_table("ai_workflow_run")
    op.drop_table("ai_workflow")
    op.drop_table("agent_memory_edge")
