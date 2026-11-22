"""I3 批次 2（续 a7c51e92f834）：检索契约列 + obj_principals GIN/回填 + 审核时间戳

- kb_document 补 reviewed_at（审核时间——待审 SLA 3 工作日计时起点；reviewer_id/review_note/valid_* 已由 a7c51e92f834 建）；
- obj_principals 回填 {p:t:<tenant>} + GIN 索引（契约 §3.4：权限过滤在召回 SQL 内；
  不回填则新过滤条件把存量文档全部拒掉）；
- kb_search_log 加 rerank_degraded/cache_hit/dropped_unauth（rerank 降级与重排后权限复核留痕）；
- kb_feedback 加 chunk 维度索引（被采纳率按 chunk 聚合）+ doc_version 列（引用版本可归因）。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a3d71e05cb84'
down_revision: Union[str, None] = 'a7c51e92f834'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    # 1) 审核时间戳（待审 SLA 计时）
    op.add_column('kb_document', sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True))

    # 2) obj_principals 回填 + GIN（先回填再建索引）
    bind.execute(sa.text(
        "UPDATE kb_document SET obj_principals = ARRAY['p:t:' || tenant_id::text] "
        "WHERE obj_principals IS NULL OR cardinality(obj_principals) = 0"))
    bind.execute(sa.text(
        "UPDATE kb_chunk c SET obj_principals = ARRAY['p:t:' || c.tenant_id::text] "
        "WHERE c.obj_principals IS NULL OR cardinality(c.obj_principals) = 0"))
    bind.execute(sa.text("CREATE INDEX ix_kb_doc_principals ON kb_document USING gin (obj_principals)"))
    bind.execute(sa.text("CREATE INDEX ix_kb_chunk_principals ON kb_chunk USING gin (obj_principals)"))

    # 3) kb_search_log 契约留痕列
    op.add_column('kb_search_log', sa.Column('rerank_degraded', sa.Boolean(), nullable=False,
                                             server_default=sa.false()))
    op.add_column('kb_search_log', sa.Column('cache_hit', sa.Boolean(), nullable=False,
                                             server_default=sa.false()))
    op.add_column('kb_search_log', sa.Column('dropped_unauth', sa.Integer(), nullable=False,
                                             server_default="0"))

    # 4) kb_feedback：引用版本归因列 + chunk 聚合索引
    op.add_column('kb_feedback', sa.Column('doc_version', sa.Integer(), nullable=False,
                                           server_default="1"))
    op.create_index('ix_kb_feedback_chunk', 'kb_feedback', ['chunk_id'])


def downgrade() -> None:
    op.drop_index('ix_kb_feedback_chunk', table_name='kb_feedback')
    op.drop_column('kb_feedback', 'doc_version')
    op.drop_column('kb_search_log', 'dropped_unauth')
    op.drop_column('kb_search_log', 'cache_hit')
    op.drop_column('kb_search_log', 'rerank_degraded')
    op.execute("DROP INDEX IF EXISTS ix_kb_chunk_principals")
    op.execute("DROP INDEX IF EXISTS ix_kb_doc_principals")
    op.drop_column('kb_document', 'reviewed_at')
