"""C-R03 kb_pipeline_run：管道节点产物表（pydantic-graph 管道断点续跑载体）。

Revision ID: b5e7a3c9f1d2
Revises: d9f2c4e8b6a1
Create Date: 2026-11-26

口径（设计 v2.2 §6.1 / §2-1）：pydantic-graph 官方不在图库内做持久化——断点续跑依赖
「每段产物落库」：一个管道 run 的每个 node 完成即写一行（node+seq 唯一），重跑时从
最后成功 node 之后继续，不重跑已完成段。写限草稿区〔R16〕：标书管道产物只落本表，
正式分册仍由人经 POST /sections 保存（审定=人工，bid_doc.approve 在 global_forbidden）。
"""
import sqlalchemy as sa
from alembic import op

revision = "b5e7a3c9f1d2"
down_revision = "d9f2c4e8b6a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "kb_pipeline_run",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("pipeline_kind", sa.String(64), nullable=False),   # bid_draft / tender_parse（§11-2 三管道）
        sa.Column("run_key", sa.String(128), nullable=False, index=True),  # 业务键（如 bid_request:{id}）——续跑定位
        sa.Column("node", sa.String(64), nullable=False),            # draft / align / risk / finalize
        sa.Column("seq", sa.SmallInteger(), nullable=False),         # 段序（node 内多次尝试递增）
        sa.Column("status", sa.String(16), nullable=False, server_default="ok"),  # ok / failed
        sa.Column("input_summary", sa.Text(), nullable=True),        # 输入摘要（可重跑对照，不落全量素材）
        sa.Column("output", sa.JSON(), nullable=True),               # 节点产物（草稿/对齐矩阵/风险清单）
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("creator_id", sa.BigInteger()),
        sa.Column("creator_name", sa.String(128)),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="2"),  # 2=AI
        schema=None,
    )
    op.create_index("uq_kb_pipeline_node_seq", "kb_pipeline_run",
                    ["tenant_id", "run_key", "node", "seq"], unique=True,
                    postgresql_where=sa.text("deleted_at IS NULL"))
    # RLS 收口（与 b8e3a1f5c7d2 同口径：tenant_isolation FORCE——启动断言要求全表 FORCE）
    op.execute("""
        ALTER TABLE kb_pipeline_run ENABLE ROW LEVEL SECURITY;
        ALTER TABLE kb_pipeline_run FORCE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS kb_pipeline_run_tenant_isolation ON kb_pipeline_run;
        CREATE POLICY kb_pipeline_run_tenant_isolation ON kb_pipeline_run
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::bigint)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::bigint);
    """)


def downgrade() -> None:
    op.drop_table("kb_pipeline_run")
