"""M3/ADR-056：ai_run_events —— AI run 过程事件流（append-only，C-10 契约载体）

Revision ID: c5e8b2a9f4d7
Revises: a3b5c7d9e1f3
Create Date: 2026-12-12

口径（ADR-056 / 方案 M3；`docs/review/NovaCRM_Agent内核机制迁移实施方案_prodagent对标_20261212.md`）：
- append-only 在权限层保证：应用角色 novacrm_app 只授 INSERT/SELECT（无 UPDATE/DELETE）——
  「只改状态不删数据」审计哲学的事件流侧落点；不建第二套哈希链（双链漂移无法仲裁，
  合规取证由 sys_audit_log 独占）。
- 序列完整性：UNIQUE(run_id, seq)（run 内单调递增，并发写兜底）。
- RLS（〔T3〕）：带 tenant_id → ENABLE+FORCE + tenant_isolation 双向策略（与 agent_runs 同口径）；
  治理列五件套随 TenantMixin 对齐（governance_baseline 清单外的表也保持同一口径）。
- payload jsonb 只存 digest 与小体量结构化字段（密级正文不进事件；JSON-native 断言在写入入口）。
- 热保留 90 天由 scheduler 日作业归档 jsonl 到 SeaweedFS（不在迁移内做 TTL——归档动作需留痕）。
"""
from alembic import op
import sqlalchemy as sa

revision = "c5e8b2a9f4d7"
down_revision = "a3b5c7d9e1f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_run_events",
        # id/租户（雪花 id 应用生成，autoincrement=False 对齐 agent_runs）
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        # TenantMixin 治理列（TECH 〔T29〕，与 agent_runs 全列一致）
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default=sa.text("2")),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
        # 业务列（C-10 / §3.10a）
        sa.Column("run_id", sa.BigInteger(), nullable=False),  # → agent_runs.id
        sa.Column("parent_run_id", sa.BigInteger(), nullable=True),  # D-06 委派链同源
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),  # v1 15 种闭集（ai/runlog/events.py）
        sa.Column("payload", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("trace_id", sa.String(32), nullable=True),  # B-G03 第四处同值
        # AuditMixin（审计六件套 + actor_type，〔T20〕）
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default=sa.text("1")),
        sa.UniqueConstraint("run_id", "seq", name="uq_ai_run_events_run_seq"),
    )
    op.create_index("ix_ai_run_events_tenant_run", "ai_run_events", ["tenant_id", "run_id", "seq"])
    op.create_index("ix_ai_run_events_trace", "ai_run_events", ["trace_id"])

    # RLS（〔T3〕）：与 agent_runs 同口径
    op.execute("ALTER TABLE ai_run_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_run_events FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON ai_run_events "
        f"USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::bigint) "
        f"WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::bigint)")

    # append-only 权限（ADR-056 决策 1）：建表默认授权含 UPDATE/DELETE（arwd）——必须先
    # REVOKE 全量再授 INSERT/SELECT，否则「权限级 append-only」只是纸面声明（db 用例实测抓到）。
    op.execute("REVOKE ALL ON ai_run_events FROM novacrm_app")
    op.execute("GRANT SELECT, INSERT ON ai_run_events TO novacrm_app")


def downgrade() -> None:
    op.execute("REVOKE ALL ON ai_run_events FROM novacrm_app")
    op.drop_index("ix_ai_run_events_trace", table_name="ai_run_events")
    op.drop_index("ix_ai_run_events_tenant_run", table_name="ai_run_events")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON ai_run_events")
    op.drop_table("ai_run_events")
