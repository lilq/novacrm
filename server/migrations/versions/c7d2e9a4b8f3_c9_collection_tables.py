"""C-R09 采集管道四表：collection_source / fetch_log / item / review。

Revision ID: c7d2e9a4b8f3
Revises: b5e7a3c9f1d2
Create Date: 2026-11-26

口径（BUILD_ITERATIONS §11 I8 / PRD §5.9 / 设计 v2.2 §5.5）：
- 三入口：P68 采集源管理 / P69 抓取日志 / P70 复核队列
- `collection_item.confidence` 由代码计算（来源可信度 × 字段齐全度；<0.8 进复核队列，
  不升云——单机本地档无云升级链，登记 OPS §1.2）；`collection_source` 建表上限默认 5
  （行业包 10，max_sources 列承载）
- 外部内容一律先进待审（proposal：competitor 空间入库即 proposed 已有 KB 闸）；来源可溯
  （source_url + fetch_log_id 链）；污点降级：外部内容 taint+1（消费侧按 trust_class 压 Effect）
"""
import sqlalchemy as sa
from alembic import op

revision = "c7d2e9a4b8f3"
down_revision = "b5e7a3c9f1d2"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"


def _base_cols() -> list[sa.Column]:
    return [
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("creator_id", sa.BigInteger()),
        sa.Column("creator_name", sa.String(128)),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True)),
    ]


def upgrade() -> None:
    op.create_table(
        "collection_source",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False, server_default="manual"),  # manual/mcp/http_import
        sa.Column("endpoint_url", sa.String(512), nullable=True),   # mcp server_id 或内网 URL（egress 白名单内）
        sa.Column("scope_key", sa.String(64), nullable=False, server_default="competitor"),  # 入池 KB 空间
        sa.Column("schedule_cron", sa.String(64), nullable=True),   # 每日信号扫描（触发 #7）
        sa.Column("max_sources", sa.SmallInteger(), nullable=False, server_default="5"),  # 行业包 10
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="1"),  # 1启用/0停用
        *_base_cols())
    op.create_table(
        "collection_fetch_log",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("source_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("trigger", sa.String(32), nullable=False, server_default="manual"),  # manual/schedule/api
        sa.Column("status", sa.String(16), nullable=False, server_default="running"),  # running/ok/failed
        sa.Column("items_new", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("items_review", sa.SmallInteger(), nullable=False, server_default="0"),  # 进复核队列数
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        *_base_cols())
    op.create_table(
        "collection_item",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("source_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("fetch_log_id", sa.BigInteger(), nullable=True, index=True),  # 来源可溯链
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("source_url", sa.String(512), nullable=True),
        sa.Column("confidence", sa.SmallInteger(), nullable=True),   # ×100 整数（代码计算：来源可信×字段齐全）
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="1"),  # 外部内容污点基线 1（消费侧降级）
        sa.Column("pool_status", sa.String(16), nullable=False, server_default="review"),  # review/pooled/imported
        sa.Column("kb_doc_id", sa.BigInteger(), nullable=True),      # 入库（competitor 空间 proposed）回链
        *_base_cols())
    op.create_index("uq_collection_item_title", "collection_item",
                    ["tenant_id", "source_id", "title"], unique=True,
                    postgresql_where=sa.text("deleted_at IS NULL"))  # 幂等：同源同题不重复入池
    op.create_table(
        "collection_review",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("item_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),  # pending/approved/rejected
        sa.Column("reason", sa.String(255), nullable=True),          # 驳回理由（KB 待审区同口径）
        sa.Column("reviewer_id", sa.BigInteger()),
        sa.Column("reviewer_name", sa.String(128)),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        *_base_cols())
    for tbl in ("collection_source", "collection_fetch_log", "collection_item", "collection_review"):
        op.execute(f"""
            ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;
            DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};
            CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX});
        """)


def downgrade() -> None:
    for tbl in ("collection_review", "collection_item", "collection_fetch_log", "collection_source"):
        op.drop_table(tbl)
