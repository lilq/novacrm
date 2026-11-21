"""数据库基础设施：async engine + DeclarativeBase + TECH §2 通用列 mixin。

通用列口径（TECH §2，不自造列名）：
- id bigint（雪花，应用生成）
- tenant_id bigint NOT NULL（例外表显式关闭）
- 审计六件套 creator_id/creator_name/modifier_id/modifier_name/gmt_create_time/gmt_modify_time
- actor_type smallint（1人/2AI-Agent/3规则引擎/4系统代理/5集成）
- version int 乐观锁
- deleted_at + archive_state 逻辑删两态；业务唯一约束=部分唯一索引 WHERE deleted_at IS NULL
- AI 治理列（TECH 〔T29〕）data_class/obj_principals/acl_epoch/taint/field_taint
  —— GATE-0 G0-5「先加列带默认值、后启用判定」：I0 建表即带默认值，判定逻辑后续迭代启用。
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

from sqlalchemy import ARRAY, BigInteger, DateTime, Integer, JSON, SmallInteger, String, Text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .config import get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def utcnow() -> datetime:
    return datetime.now(UTC)


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(get_settings().database_url, pool_pre_ping=True, pool_size=10)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None


async def provide_session() -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：每请求一个会话，事务内 SET LOCAL app.tenant_id（I7 RLS 启用前先落约定）。"""
    factory = get_session_factory()
    async with factory() as session:
        yield session


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSON}


class TenantMixin:
    """业务表通用列。RLS 启用（I7）前先保证列口径一致（BUILD_ARCHITECTURE 前向兼容规则）。"""

    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # 逻辑删两态（TECH 〔T1〕）
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archive_state: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0正常/1回收站/2封存

    # AI 治理列（TECH 〔T29〕）—— I0 只加列带默认值，回填与判定启用按版本分步（〔O12④〕）
    data_class: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)  # L0-L4
    obj_principals: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    acl_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    taint: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    field_taint: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class AuditMixin:
    """审计六件套 + actor_type（TECH §2〔T20〕）。雪花 id 由应用生成（见 BaseColumns）。"""

    creator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    creator_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    modifier_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    modifier_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    gmt_modify_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, onupdate=utcnow)
    actor_type: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1人/2AI/3规则/4系统代理/5集成
