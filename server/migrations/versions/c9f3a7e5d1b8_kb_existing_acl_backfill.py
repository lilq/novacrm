"""存量 KB 文档/ chunk 的 obj_principals 回填（个人空间/竞对情报收口）

背景：v1 早期实现把所有文档的 obj_principals 都写成 [p:t:<tenant>]，等于对全租户公开——
「个人上传」和「竞对情报」因此对普通销售可见。新入库已按空间生成 ACL，但存量数据必须回填，
否则升级后老数据仍然泄露。

- manual_upload：仅 p:u:<creator_id>
- competitor：p:r:sales_manager / p:r:tenant_admin / p:r:bid_head + p:u:<creator_id>
- 其余空间：p:t:<tenant_id>（租户公开）
chunk 跟随文档（chunk 级 ACL 保留，当前与文档一致）。

Revision ID: c9f3a7e5d1b8
Revises: b8e2f4a6c1d3
Create Date: 2026-12-05
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c9f3a7e5d1b8"
down_revision = "b8e2f4a6c1d3"
branch_labels = None
depends_on = None


_DOC_ACL = """
UPDATE kb_document SET obj_principals = CASE
  WHEN space_key = 'manual_upload' THEN
    CASE WHEN creator_id IS NOT NULL THEN ARRAY['p:u:' || creator_id::text] ELSE '{}'::text[] END
  WHEN space_key = 'competitor' THEN
    ARRAY['p:r:sales_manager','p:r:tenant_admin','p:r:bid_head']
    || CASE WHEN creator_id IS NOT NULL THEN ARRAY['p:u:' || creator_id::text] ELSE '{}'::text[] END
  ELSE ARRAY['p:t:' || tenant_id::text]
END
"""


def upgrade() -> None:
    op.execute(sa.text(_DOC_ACL))
    op.execute(sa.text(
        "UPDATE kb_chunk c SET obj_principals = d.obj_principals "
        "FROM kb_document d WHERE c.doc_id = d.id AND c.tenant_id = d.tenant_id"))


def downgrade() -> None:
    op.execute(sa.text(
        "UPDATE kb_document SET obj_principals = ARRAY['p:t:' || tenant_id::text]"))
    op.execute(sa.text(
        "UPDATE kb_chunk c SET obj_principals = d.obj_principals "
        "FROM kb_document d WHERE c.doc_id = d.id AND c.tenant_id = d.tenant_id"))
