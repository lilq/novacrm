"""A-06 检索三修：hnsw 参数显式落库 + ix_kb_chunk_vec 重建带 WITH + kb_search_log 补跨档丢弃计数

Revision ID: b6f1c8a3e5d2
Revises: a4d8e2f6b1c9
Create Date: 2026-11-25

口径（〔N98〕/〔K33〕/CONTRACTS §3.4；实施路线 v1.2 A-06）：
1. **hnsw.iterative_scan 数据库级显式化**——此前该配置只在开发库上手工 ALTER 过（仓库无载体，
   N98 定性「重建即丢」）；本迁移把它变成迁移链的一部分，重建环境自动生效。幂等：重复执行同值。
   会话级兜底（SET LOCAL）在应用层 kb/service.py 检索会话内（连接池不能保证库级设置可见前的时序）。
2. **ix_kb_chunk_vec 重建带 WITH (m=16, ef_construction=128)**——与 ix_mem_vec /〔K25〕调优对齐；
   重建后同库并行（DROP 后 CREATE，数据量小，锁窗口可忽略）。
3. **kb_search_log.dropped_cross_profile**——〔K33〕检索侧 embed_profile 谓词的丢弃计数（可观测）。
"""
from alembic import op
import sqlalchemy as sa

revision = "b6f1c8a3e5d2"
down_revision = "a4d8e2f6b1c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. hnsw 参数数据库级显式化（ALTER DATABASE 随迁移链走，重建环境不再依赖手工步骤）
    op.execute("ALTER DATABASE novacrm SET hnsw.iterative_scan = 'relaxed_order'")
    op.execute("ALTER DATABASE novacrm SET hnsw.max_scan_tuples = 20000")
    op.execute("ALTER DATABASE novacrm SET hnsw.ef_search = 100")

    # 2. 向量索引重建带调优参数（默认 ef_construction=64 → 128；m 默认 16 → 显式 16）
    op.execute("DROP INDEX IF EXISTS ix_kb_chunk_vec")
    op.execute("CREATE INDEX ix_kb_chunk_vec ON kb_chunk "
               "USING hnsw (embedding vector_cosine_ops) WITH (m=16, ef_construction=128)")

    # 3. 跨档丢弃计数（〔K33〕检索侧谓词的可观测）
    op.add_column("kb_search_log", sa.Column("dropped_cross_profile", sa.Integer(),
                                             nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("kb_search_log", "dropped_cross_profile")
    op.execute("DROP INDEX IF EXISTS ix_kb_chunk_vec")
    op.execute("CREATE INDEX ix_kb_chunk_vec ON kb_chunk USING hnsw (embedding vector_cosine_ops)")
    op.execute("ALTER DATABASE novacrm RESET hnsw.iterative_scan")
    op.execute("ALTER DATABASE novacrm RESET hnsw.max_scan_tuples")
    op.execute("ALTER DATABASE novacrm RESET hnsw.ef_search")
