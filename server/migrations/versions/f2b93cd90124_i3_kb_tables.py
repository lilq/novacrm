"""i3_kb_tables

I3 知识库地基（AI_KB_DESIGN §4 权威 DDL 的 v1 落库）：
- kb_space / kb_document / kb_chunk / kb_search_log / sys_file 五表
- kb_chunk.embedding vector(1024) + HNSW(vector_cosine_ops)；tsv tsvector（pg_jieba）GIN
- 写路径以 to_tsvector('jiebacfg', text) 生成 tsv（服务端写时生成，非触发器——可控且可回放）

Revision ID: f2b93cd90124
Revises: e9a4c2d85517
Create Date: 2026-11-22 16:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'f2b93cd90124'
down_revision: Union[str, None] = 'e9a4c2d85517'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _base_cols() -> list[sa.Column]:
    return [
        sa.Column('tenant_id', sa.BigInteger(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('archive_state', sa.SmallInteger(), nullable=False),
        sa.Column('data_class', sa.SmallInteger(), nullable=False),
        sa.Column('obj_principals', sa.ARRAY(sa.Text()), nullable=False),
        sa.Column('acl_epoch', sa.BigInteger(), nullable=False),
        sa.Column('taint', sa.SmallInteger(), nullable=False),
        sa.Column('field_taint', sa.JSON(), nullable=False),
        sa.Column('creator_id', sa.BigInteger(), nullable=True),
        sa.Column('creator_name', sa.String(length=128), nullable=True),
        sa.Column('modifier_id', sa.BigInteger(), nullable=True),
        sa.Column('modifier_name', sa.String(length=128), nullable=True),
        sa.Column('gmt_create_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('gmt_modify_time', sa.DateTime(timezone=True), nullable=True),
        sa.Column('actor_type', sa.SmallInteger(), nullable=False),
    ]


def upgrade() -> None:
    bind = op.get_bind()
    # 扩展（镜像已装；幂等）
    bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
    bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_jieba"))

    # kb_space
    op.create_table('kb_space',
    *_base_cols(),
    sa.Column('id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('space_key', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=128), nullable=False),
    sa.Column('description', sa.String(length=255), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'space_key', name='uq_kb_space_key'),
    postgresql_partition_by=None,
    )

    # kb_document
    op.create_table('kb_document',
    *_base_cols(),
    sa.Column('id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('space_key', sa.String(length=64), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('doc_type', sa.String(length=16), nullable=False),
    sa.Column('doc_version', sa.Integer(), nullable=False),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('source_trust', sa.String(length=32), nullable=False),
    sa.Column('content_sha', sa.String(length=64), nullable=False),
    sa.Column('chunk_count', sa.Integer(), nullable=False),
    sa.Column('file_id', sa.BigInteger(), nullable=True),
    sa.Column('ext', sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('uq_kb_doc_sha', 'kb_document', ['tenant_id', 'space_key', 'content_sha'],
                    unique=True, postgresql_where=sa.text('deleted_at IS NULL'))
    op.create_index('ix_kb_doc_state', 'kb_document', ['tenant_id', 'space_key', 'state'], unique=False)

    # kb_chunk（embedding/tsv 为 PG 专有类型，手写 DDL）
    op.execute("""
    CREATE TABLE kb_chunk (
      id BIGINT NOT NULL,
      tenant_id BIGINT NOT NULL,
      doc_id BIGINT NOT NULL,
      doc_version INTEGER NOT NULL,
      seq INTEGER NOT NULL,
      text TEXT NOT NULL,
      text_tokens INTEGER,
      heading_path TEXT[],
      block_kind SMALLINT NOT NULL DEFAULT 1,
      embedding vector(1024),
      tsv tsvector,
      embed_profile VARCHAR(64),
      source_trust VARCHAR(32) NOT NULL DEFAULT 'tenant_authored',
      data_class SMALLINT NOT NULL DEFAULT 2,
      version INTEGER NOT NULL DEFAULT 1,
      deleted_at TIMESTAMPTZ,
      archive_state SMALLINT NOT NULL DEFAULT 0,
      obj_principals TEXT[] NOT NULL DEFAULT '{}',
      acl_epoch BIGINT NOT NULL DEFAULT 0,
      taint SMALLINT NOT NULL DEFAULT 0,
      field_taint JSONB NOT NULL DEFAULT '{}'::jsonb,
      creator_id BIGINT,
      creator_name VARCHAR(128),
      modifier_id BIGINT,
      modifier_name VARCHAR(128),
      gmt_create_time TIMESTAMPTZ NOT NULL DEFAULT now(),
      gmt_modify_time TIMESTAMPTZ,
      actor_type SMALLINT NOT NULL DEFAULT 1,
      PRIMARY KEY (id),
      CONSTRAINT uq_kb_chunk_seq UNIQUE (doc_id, doc_version, seq)
    )
    """)
    op.execute("CREATE INDEX ix_kb_chunk_doc ON kb_chunk (tenant_id, doc_id, doc_version)")
    op.execute("CREATE INDEX ix_kb_chunk_vec ON kb_chunk USING hnsw (embedding vector_cosine_ops)")
    op.execute("CREATE INDEX ix_kb_chunk_tsv ON kb_chunk USING gin (tsv)")
    # 租户检索走 ix_kb_chunk_doc（tenant_id, doc_id, doc_version）；余弦向量走 ix_kb_chunk_vec

    # kb_search_log
    op.create_table('kb_search_log',
    sa.Column('id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=True),
    sa.Column('query', sa.Text(), nullable=False),
    sa.Column('query_hash', sa.String(length=64), nullable=True),
    sa.Column('hits', sa.JSON(), nullable=True),
    sa.Column('returned', sa.Integer(), nullable=False),
    sa.Column('refused', sa.Boolean(), nullable=False),
    sa.Column('refuse_reason', sa.String(length=255), nullable=True),
    sa.Column('vector_enabled', sa.Boolean(), nullable=False),
    sa.Column('latency_ms', sa.Integer(), nullable=False),
    sa.Column('gmt_create_time', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_kb_search_log_tenant', 'kb_search_log', ['tenant_id', 'gmt_create_time'], unique=False)

    # sys_file
    op.create_table('sys_file',
    *_base_cols(),
    sa.Column('id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('file_name', sa.String(length=255), nullable=False),
    sa.Column('mime', sa.String(length=128), nullable=True),
    sa.Column('size', sa.BigInteger(), nullable=False),
    sa.Column('content_sha', sa.String(length=64), nullable=True),
    sa.Column('storage_path', sa.String(length=512), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_sys_file_tenant', 'sys_file', ['tenant_id', 'gmt_create_time'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_sys_file_tenant', table_name='sys_file')
    op.drop_table('sys_file')
    op.drop_index('ix_kb_search_log_tenant', table_name='kb_search_log')
    op.drop_table('kb_search_log')
    op.execute("DROP TABLE IF EXISTS kb_chunk")
    op.drop_index('ix_kb_doc_state', table_name='kb_document')
    op.drop_index('uq_kb_doc_sha', table_name='kb_document')
    op.drop_table('kb_document')
    op.drop_table('kb_space')
