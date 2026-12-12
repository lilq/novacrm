"""记忆 ORM（AI_MEMORY_DESIGN §4；DDL 见迁移 d5f9b3c7a1e2）。只映射业务读写用到的列（embedding 向量列经 SQL 读写）。"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (ARRAY, JSON, BigInteger, Boolean, Date, DateTime, Index, Integer, Numeric, SmallInteger,
                        String, Text, UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class AgentMemory(Base):
    __tablename__ = "agent_memory"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    scope_type: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1 customer/2 project/3 contact/4 user/5 tenant
    anchor_refs: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # [{type, id}]（id 为字符串——bigint 契约）
    evidence: Mapped[list] = mapped_column(JSON, nullable=False, default=list)    # [{run_id, source, quote, trust}]
    extractor: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 向量列 embedding 不入 ORM 映射（同 kb_chunk，ADR-032），经 SQL 读写
    owner_mid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mem_key: Mapped[str] = mapped_column(String(64), nullable=False)
    value_text: Mapped[str] = mapped_column(Text, nullable=False)
    value_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    trust_level: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 0 不可信/1 AI 推断/2 成员陈述/3 业务记录或已审派生/4 人工确认
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    author_agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    on_behalf: Mapped[str] = mapped_column(String(64), nullable=False)  # membership_id 或 system_proxy
    data_class: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0 proposed/1 active/2 superseded/3 invalidated/4 erased/5 expired
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    superseded_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acl_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    source_taint: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    obj_principals: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)
    rejected_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class AgentMemoryEdge(Base, TenantMixin, AuditMixin):
    """时序记忆关系边（V3-P1-2）：谁在何时与谁有关系；valid_from/valid_to 双时态。"""
    __tablename__ = "agent_memory_edge"
    __table_args__ = (
        Index("ix_mem_edge_from", "tenant_id", "from_type", "from_id"),
        Index("ix_mem_edge_to", "tenant_id", "to_type", "to_id"),
        Index("uq_mem_edge_active", "tenant_id", "from_type", "from_id", "relation", "to_type", "to_id",
              unique=True, postgresql_where=text("deleted_at IS NULL AND status = 1")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    from_type: Mapped[str] = mapped_column(String(32), nullable=False)
    from_id: Mapped[str] = mapped_column(String(64), nullable=False)
    relation: Mapped[str] = mapped_column(String(32), nullable=False)
    to_type: Mapped[str] = mapped_column(String(32), nullable=False)
    to_id: Mapped[str] = mapped_column(String(64), nullable=False)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    source_memory_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)


class AiMemoryKeyConfig(Base):
    """租户级记忆键策略（P1-3）：只允许收窄——禁用键或缩短 TTL，不能新增键/延长 TTL。"""
    __tablename__ = "ai_memory_key_config"
    __table_args__ = (UniqueConstraint("tenant_id", "mem_key", name="uq_mem_key_config"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    mem_key: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    ttl_days_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    gmt_modify_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AiMemoryUserSetting(Base):
    """成员级开关（P1-3）：关闭后不再写入/读取该成员的 user scope 偏好（对象记忆不受影响）。"""
    __tablename__ = "ai_memory_user_setting"
    __table_args__ = (UniqueConstraint("tenant_id", "membership_id", name="uq_mem_user_setting"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    membership_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    gmt_modify_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AiMemoryKeyState(Base):
    """记忆键熔断（P1-3；MM11）：tripped 后该键停止读写，抽取器也不再产出。"""
    __tablename__ = "ai_memory_key_state"
    __table_args__ = (UniqueConstraint("tenant_id", "mem_key", name="uq_mem_key_state"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    mem_key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0 normal / 1 tripped
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    tripped_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tripped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    restored_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    gmt_modify_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AiMemoryMetricDaily(Base):
    """记忆质量日指标（P2-3）：修正率/陈旧率/引用率/积压等，供周报与治理台读取。"""
    __tablename__ = "ai_memory_metric_daily"
    __table_args__ = (UniqueConstraint("tenant_id", "metric_date", name="uq_mem_metric_day"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    metric_date: Mapped[date] = mapped_column(Date, nullable=False)
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class AiMemoryRevision(Base, TenantMixin, AuditMixin):
    """记忆修订链（EV3；append-only）：每次覆盖/刷新/失效/擦除/回滚写一行，值为回滚依据。

    - 与 `ai_run_events`（ADR-056）同款 append-only 约定：不建更新通道、不建第二套哈希链，
      完整性靠 seq 单调 + 应用角色仅 INSERT/SELECT 保证；
    - W3「记忆批量回滚」的数据地基：回滚 = 按修订链逆向生成反向候选，仍走校验 a–g 与
      激活门，不直接 UPDATE 历史行；
    - before_value_hash 即 EV3 乐观锁基准：候选携带的 before_value_sha256 与行当前
      value_hash 不一致 → stale_revision 拒绝（409 语义，不静默合并）。
    """
    __tablename__ = "ai_memory_revision"
    __table_args__ = (
        Index("uq_ai_memory_revision_seq", "tenant_id", "memory_id", "seq", unique=True),
        Index("ix_ai_memory_revision_mem", "tenant_id", "memory_id", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    memory_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)  # 同一记忆内单调递增
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # supersede/refresh/invalidate/erase/rollback
    before_value_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    after_value_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    diff_summary: Mapped[str | None] = mapped_column(String(400), nullable=True)
    source_run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    author_agent: Mapped[str | None] = mapped_column(String(64), nullable=True)
