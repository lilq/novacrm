"""存量 KB 来源可信度回填（竞对=external / 先例=auto_derived）

排名融合的 source_trust 权重依赖逐条来源（KB §6.1）：存量竞对文档此前落 tenant_authored（0.8），
会把外部可控内容按租户撰写内容排序，等于给投毒内容加权。按空间回填并同步 chunk。

Revision ID: d2a6f8c4e1b9
Revises: c9f3a7e5d1b8
Create Date: 2026-12-05
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d2a6f8c4e1b9"
down_revision = "c9f3a7e5d1b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text(
        "UPDATE kb_document SET source_trust = 'external' "
        "WHERE space_key = 'competitor' AND source_trust = 'tenant_authored'"))
    op.execute(sa.text(
        "UPDATE kb_document SET source_trust = 'auto_derived' "
        "WHERE space_key = 'precedent' AND source_trust = 'tenant_authored'"))
    op.execute(sa.text(
        "UPDATE kb_chunk c SET source_trust = d.source_trust "
        "FROM kb_document d WHERE c.doc_id = d.id AND c.tenant_id = d.tenant_id"))


def downgrade() -> None:
    op.execute(sa.text(
        "UPDATE kb_document SET source_trust = 'tenant_authored' "
        "WHERE space_key IN ('competitor','precedent')"))
    op.execute(sa.text(
        "UPDATE kb_chunk c SET source_trust = d.source_trust "
        "FROM kb_document d WHERE c.doc_id = d.id AND c.tenant_id = d.tenant_id"))
