"""知识库域 ORM（I3；AI_KB_DESIGN §4 权威 DDL 的 v1 落库）。

- kb_space：五类知识源空间（corp_manual 企业知识 / bid_lib 标书库 / tech_lib 技术库 /
  competitor 竞对情报 / manual_upload 个人上传）
- kb_document：三态（v1：draft 草稿 / active 已上架；proposed 待审与 maker-checker 随批次 2），
  doc_version 版本化（更新即版本+1，旧答案可归因）
- kb_chunk：向量(1024) + tsv(jieba) + heading_path + source_trust（〔K16〕逐 chunk）
- kb_search_log：检索留痕（hits/拒答/时延，KB §6.3）
- sys_file：上传文件登记（TECH §6；解析原文的文件载体）
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (ARRAY, BigInteger, Boolean, DateTime, Index, Integer, JSON, Numeric, SmallInteger,
                        String, Text, UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin, utcnow


class KbSpace(Base, TenantMixin, AuditMixin):
    """知识空间（TECH §6 / KB §2 五类知识源；v1 默认空间，按 space_key 承载）。"""

    __tablename__ = "kb_space"
    __table_args__ = (
        UniqueConstraint("tenant_id", "space_key", name="uq_kb_space_key"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    space_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)


class KbDocument(Base, TenantMixin, AuditMixin):
    """知识文档（KB §3）：state 八态中 v1 落 draft/active；content_sha 幂等（同内容不重建）。"""

    __tablename__ = "kb_document"
    __table_args__ = (
        Index("uq_kb_doc_sha", "tenant_id", "space_key", "content_sha", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
        Index("ix_kb_doc_state", "tenant_id", "space_key", "state"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)  # = doc_id
    space_key: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(16), nullable=False, default="md")  # md/txt/pdf
    doc_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 八态中的 v1 子集：active/proposed/rejected/invalidated（superseded 由版本化达成，批次 2）
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    source_trust: Mapped[str] = mapped_column(String(32), nullable=False, default="tenant_authored")  # 〔D19〕
    data_class: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)  # 覆盖 TenantMixin 默认（显式）
    content_sha: Mapped[str] = mapped_column(String(64), nullable=False)  # 内容 sha256（幂等）
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    file_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 原文件（sys_file）
    # maker-checker 留痕（批次 2；命名裁决：采纳并行会话定稿的 reviewer_id，reviewed_at 为本续迁移补）
    reviewer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 审核人（KB §12：≠作者）
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 有效期（契约 §3.4：valid_from/to 参与召回过滤，过期不可检索；到期预警随 I6 三库）
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ext: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class KbChunk(Base, TenantMixin, AuditMixin):
    """检索块（KB §4 DDL 的 v1 落库）：向量路 + 关键词路（jieba tsv）双路承载。"""

    __tablename__ = "kb_chunk"
    __table_args__ = (
        UniqueConstraint("doc_id", "doc_version", "seq", name="uq_kb_chunk_seq"),
        Index("ix_kb_chunk_doc", "tenant_id", "doc_id", "doc_version"),
        # 向量/关键词索引（ix_kb_chunk_vec HNSW / ix_kb_chunk_tsv GIN）在迁移中手写建
        # （embedding=vector / tsv=tsvector 为 PG 专有类型，不走 ORM）
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    doc_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    doc_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    heading_path: Mapped[list | None] = mapped_column(ARRAY(Text), nullable=True)  # text[]：["3 技术标", "3.2 工期"]
    block_kind: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1段落/2表格/5列表
    # embedding（vector(1024)）与 tsv（tsvector）为 PG 专有类型：不入 ORM 映射，
    # 由 service 层用 SQL 语句读写（SQLAlchemy 无法解析这两个类型的 Python 注解）
    embed_profile: Mapped[str | None] = mapped_column(String(64), nullable=True)  # 〔K33〕同档强一致
    source_trust: Mapped[str] = mapped_column(String(32), nullable=False, default="tenant_authored")
    data_class: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)


class KbGraphEdge(Base, TenantMixin, AuditMixin):
    """知识图谱边（V3-P2-2）：实体-关系-实体，供 Agentic RAG 多跳扩展。"""
    __tablename__ = "kb_graph_edge"
    __table_args__ = (
        Index("ix_kb_graph_from", "tenant_id", "from_type", "from_id"),
        Index("ix_kb_graph_to", "tenant_id", "to_type", "to_id"),
        Index("uq_kb_graph_active", "tenant_id", "from_type", "from_id", "relation", "to_type", "to_id",
              unique=True, postgresql_where=text("deleted_at IS NULL AND status = 1")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    from_type: Mapped[str] = mapped_column(String(32), nullable=False)
    from_id: Mapped[str] = mapped_column(String(128), nullable=False)
    relation: Mapped[str] = mapped_column(String(32), nullable=False)
    to_type: Mapped[str] = mapped_column(String(32), nullable=False)
    to_id: Mapped[str] = mapped_column(String(128), nullable=False)
    weight: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False, default=Decimal("0.500"))
    source_doc_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source_chunk_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)


class KbSearchLog(Base):
    """检索留痕（KB §6.3）：query/命中/拒答/时延（业务审计留存口径 OPS）。"""

    __tablename__ = "kb_search_log"
    __table_args__ = (Index("ix_kb_search_log_tenant", "tenant_id", "gmt_create_time"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    query_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hits: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    returned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    refused: Mapped[bool] = mapped_column(nullable=False, default=False)
    refuse_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    vector_enabled: Mapped[bool] = mapped_column(nullable=False, default=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 批次 2 契约留痕（迁移 a3d71e05cb84）：rerank 降级 / 缓存命中 / 重排后权限复核丢弃数
    rerank_degraded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dropped_unauth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # A-06〔K33〕：embed_profile 检索侧谓词剔除的跨档候选数（多 profile 上线后 >0 即告警）
    dropped_cross_profile: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class KbFeedback(Base):
    """问答反馈（P40，KB §6.1 被采纳率来源；行为记录非业务对象，不带全套治理列）。

    批次 2 定稿（并行会话命名裁决）：useful 布尔 + query/comment 文本；
    doc_version 为本续迁移补（引用版本归因）；chunk 级反馈供被采纳率聚合。"""

    __tablename__ = "kb_feedback"
    __table_args__ = (
        Index("ix_kb_feedback_tenant", "tenant_id", "gmt_create_time"),
        Index("ix_kb_feedback_chunk", "chunk_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    doc_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    doc_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    chunk_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    useful: Mapped[bool] = mapped_column(Boolean, nullable=False)  # True=采纳 / False=不准确
    comment: Mapped[str | None] = mapped_column(String(500), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class SysFile(Base, TenantMixin, AuditMixin):
    """上传文件登记（TECH §6；解析原文的文件载体——删除权限联到 chunk 的起点）。"""

    __tablename__ = "sys_file"
    __table_args__ = (
        Index("ix_sys_file_tenant", "tenant_id", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    content_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_path: Mapped[str | None] = mapped_column(String(512), nullable=True)  # v1 本地路径；I6 起 S3 时存去前缀路径
    # I6 统一闸门扩列（AI_SECURITY §5.1；迁移 c7d81e92f446）
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)   # S3 key 或 local: 前缀路径
    purpose: Mapped[str] = mapped_column(String(32), nullable=False, default="kb")
    scan_status: Mapped[str] = mapped_column(String(16), nullable=False, default="clean")  # clean/pending/quarantined/infected/error
    scan_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scan_detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    quarantined: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
