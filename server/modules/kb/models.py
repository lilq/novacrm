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

from sqlalchemy import ARRAY, BigInteger, DateTime, Index, Integer, JSON, SmallInteger, String, Text, UniqueConstraint, text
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
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="active")  # draft/active（八态 I3 批次2 补）
    source_trust: Mapped[str] = mapped_column(String(32), nullable=False, default="tenant_authored")  # 〔D19〕
    data_class: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)  # 覆盖 TenantMixin 默认（显式）
    content_sha: Mapped[str] = mapped_column(String(64), nullable=False)  # 内容 sha256（幂等）
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    file_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 原文件（sys_file）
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
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class SysFile(Base, TenantMixin, AuditMixin):
    """上传文件登记（TECH §6；原文文件载体——删除权限联到 chunk 的起点）。"""

    __tablename__ = "sys_file"
    __table_args__ = (
        Index("ix_sys_file_tenant", "tenant_id", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    content_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_path: Mapped[str | None] = mapped_column(String(512), nullable=True)  # SeaweedFS 预签名 I3 批次2；v1 本地路径
