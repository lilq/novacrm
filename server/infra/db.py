"""数据库基础设施：async engine + DeclarativeBase + TECH §2 通用列 mixin + 租户上下文（I7 RLS）。

通用列口径（TECH §2，不自造列名）：
- id bigint（雪花，应用生成）
- tenant_id bigint NOT NULL（例外表显式关闭）
- 审计六件套 creator_id/creator_name/modifier_id/modifier_name/gmt_create_time/gmt_modify_time
- actor_type smallint（1人/2AI-Agent/3规则引擎/4系统代理/5集成）
- version int 乐观锁
- deleted_at + archive_state 逻辑删两态；业务唯一约束=部分唯一索引 WHERE deleted_at IS NULL
- AI 治理列（TECH 〔T29〕）data_class/obj_principals/acl_epoch/taint/field_taint
  —— GATE-0 G0-5「先加列带默认值、后启用判定」：I0 建表即带默认值，判定逻辑后续迭代启用。

租户上下文（I7，TECH 〔T3〕/ BUILD_ITERATIONS §10）：
- 所有带 tenant_id 的表 ENABLE + FORCE RLS，策略 tenant_isolation（USING/WITH CHECK 双向）；
- 应用角色 novacrm_app 非 owner、无 BYPASSRLS；
- **只允许事务内**设置 app.tenant_id（set_config(..., true) = SET LOCAL 语义，事务结束即失效）；
  禁止会话级 set_config(..., false)——连接池复用会把上一个请求的租户带到下一个请求；
- 上下文缺失 → current_setting(..., true) 为 NULL → 比较结果为 NULL → 查不到任何行（fail-closed）。

绑定方式（三选一，按调用场景）：
- 请求：provide_session 读 X-Tenant-Id 绑定；require_principal 再绑定 user_id/membership_id；
- 请求内自建会话（工具 handler / LLM 记账）：同样用 tenant_session(tid)——只认显式绑定；
- 作业（worker/scheduler/脚本）：async with tenant_session(tid) 拿到已绑定的会话。
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import Header
from sqlalchemy import ARRAY, BigInteger, DateTime, Integer, JSON, SmallInteger, String, Text, event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session

from .config import get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None

# 没有 tenant_id 列、但策略显式按集团租户写的表（迁移 a2c4e6f8b0d1）——计入 RLS 启用状态的分母
RLS_EXPLICIT_TABLES = ("sys_tenant_relation", "sys_group_role", "sys_group_member_scope", "group_invite")


def utcnow() -> datetime:
    return datetime.now(UTC)


def _build_connect_args(settings) -> dict:  # noqa: ANN001
    """SQL 超时与连接预算（2026-12 容量修复）。

    - statement_timeout：普通业务 SQL 上限，避免统计信息失真时一条 SQL 无限占用连接
    - idle_in_transaction_session_timeout：回收忘记 commit 的事务（LLM 场景由调用方先提交释放）
    - application_name：pg_stat_activity 可直接定位是哪个进程的角色
    - psycopg 用 options 字符串；asyncpg 用 server_settings（两者不通用）
    """
    stmt = int(settings.db_statement_timeout_ms)
    idle = int(settings.db_idle_in_transaction_timeout_ms)
    app_name = f"novacrm-{settings.role}"
    if "+asyncpg" in settings.database_url:
        return {"server_settings": {
            "statement_timeout": str(stmt),
            "idle_in_transaction_session_timeout": str(idle),
            "application_name": app_name,
        }}
    return {"options": (f"-c statement_timeout={stmt} "
                        f"-c idle_in_transaction_session_timeout={idle} "
                        f"-c application_name={app_name}")}


def get_engine(override_connect_args: dict | None = None) -> AsyncEngine:
    """override_connect_args：门禁脚本等场景的快速失败（如 {"timeout": 5}）——
    仅在首次创建引擎时生效；显式传参的调用方负责自行 dispose（不走全局单例复用语义）。"""
    global _engine
    if _engine is None:
        settings = get_settings()
        connect_args = _build_connect_args(settings)
        if override_connect_args:
            connect_args = {**connect_args, **override_connect_args}
        kwargs: dict = {
            "pool_pre_ping": True,
            "pool_size": int(settings.db_pool_size),
            "max_overflow": int(settings.db_max_overflow),
            "pool_timeout": float(settings.db_pool_timeout),
            "pool_recycle": int(settings.db_pool_recycle),
            "connect_args": connect_args,
        }
        _engine = create_async_engine(settings.database_url, **kwargs)
    elif override_connect_args:
        # 已有全局引擎时不再重建：调用方（门禁脚本）通常紧跟 dispose，
        # 这里提示而不是静默忽略，避免「以为加了超时」。
        import warnings
        warnings.warn("get_engine(override_connect_args=...) 在引擎已创建时不生效", stacklevel=2)
    return _engine


def pool_stats() -> dict:
    """连接池即时状态（/metrics 与 /health/ready 用），不触发建连。"""
    if _engine is None:
        return {"size": 0, "checkedout": 0, "checkedin": 0, "overflow": 0}
    pool = _engine.pool
    out = {"size": 0, "checkedout": 0, "checkedin": 0, "overflow": 0}
    try:
        out["size"] = int(pool.size())
    except Exception:  # noqa: S110
        pass
    try:
        out["checkedout"] = int(pool.checkedout())
    except Exception:  # noqa: S110
        pass
    try:
        out["checkedin"] = int(pool.checkedin())
    except Exception:  # noqa: S110
        pass
    try:
        out["overflow"] = int(pool.overflow())
    except Exception:  # noqa: S110
        pass
    return out


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False,
                                              sync_session_class=TenantSession)
    return _session_factory


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None


# ── 租户上下文 ────────────────────────────────────────────────────────────

TENANT_GUC = "app.tenant_id"
_GUC_NAME = re.compile(r"^[a-z_][a-z0-9_.]{0,62}$")


class TenantSession(Session):
    """带租户上下文的会话（AsyncSession 的同步侧类）。

    每个事务开始时按 session.info 里的绑定值执行 set_config(..., true)。commit/rollback 后再查询会
    开新事务，钩子随之再执行一次——SET LOCAL 只活一个事务，所以必须在「每次 begin」而不是
    「创建会话时」设置。只认**显式绑定**（bind_tenant / tenant_session）：本钩子运行在 SQLAlchemy
    的 greenlet 里，任务级 ContextVar 不保证可见，不能作为上下文来源。"""


def _apply_tenant_gucs(connection, info: dict) -> None:
    tid = info.get("tenant_id")  # 未绑定 / 显式 None → 不设置 → RLS 查不到任何行（fail-closed）
    if tid is not None:
        connection.exec_driver_sql("SELECT set_config(%s, %s, true)", (TENANT_GUC, str(int(tid))))
    for key, value in (info.get("gucs") or {}).items():
        connection.exec_driver_sql("SELECT set_config(%s, %s, true)", (key, value))


@event.listens_for(TenantSession, "after_begin")
def _tenant_session_after_begin(session: TenantSession, transaction, connection) -> None:
    _apply_tenant_gucs(connection, session.info)


async def bind_tenant(session: AsyncSession, tenant_id: int | None, **gucs: object) -> None:
    """显式绑定会话的租户上下文（可附带 app.user_id / app.membership_id 等事务级 GUC）。

    会话已在事务中（例如注册流程先查了邮箱再拿到新租户 id）则立即设置；否则留给事务开始钩子。
    GUC 名只允许 app.* 风格的标识符——名字最终拼进 SQL，不接受任意字符串。"""
    info = session.info
    info["tenant_id"] = None if tenant_id is None else int(tenant_id)
    for key, value in gucs.items():
        if not _GUC_NAME.match(key):
            raise ValueError(f"非法 GUC 名：{key}")
        info.setdefault("gucs", {})[key] = str(value)
    if session.in_transaction():
        # 已在事务中：立即设置（否则要等下一次 begin，当前事务内的写入会被 WITH CHECK 拒）。
        # 必须经异步连接执行——会话 IO 只能发生在 greenlet 上下文里，直接用同步连接会 MissingGreenlet。
        conn = await session.connection()
        await _apply_tenant_gucs_async(conn, info)


async def _apply_tenant_gucs_async(connection, info: dict) -> None:
    tid = info.get("tenant_id")
    if tid is not None:
        await connection.exec_driver_sql("SELECT set_config(%s, %s, true)", (TENANT_GUC, str(int(tid))))
    for key, value in (info.get("gucs") or {}).items():
        await connection.exec_driver_sql("SELECT set_config(%s, %s, true)", (key, value))


@asynccontextmanager
async def tenant_session(tenant_id: int | None, **gucs) -> AsyncIterator[AsyncSession]:
    """已绑定租户的会话（worker / scheduler / 脚本 / E2E 辅助执行用）；退出时关闭并回滚未提交内容。

    gucs：随每个事务设置的附加 GUC（事务级）。只有系统作业会话可设置 app.system_job=1——
    业务请求会话永不设置（它会让记忆 user scope 的限制性策略对作业放行）。"""
    async with get_session_factory()() as session:
        await bind_tenant(session, tenant_id, **gucs)
        yield session


async def provide_session(
    x_tenant_id: str | None = Header(default=None),
) -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：每请求一个会话；按 X-Tenant-Id 在**事务内**绑定租户上下文（TECH 〔T3〕）。

    此处的头是未认证输入——绑定只决定「数据库返回哪些租户的行」，不构成授权；能否以该租户身份
    操作由 require_principal 判定（非成员 403 TENANT.NOT_MEMBER，端点体不会执行）。
    头缺失/非数字 → 不绑定 → RLS 下查不到任何租户行（fail-closed；require_principal 先返回 400）。"""
    # 兼容直接调用（如 is_flag_on 的 provide_session()）：此时拿到的是 FastAPI 的 Header 默认对象而非字符串
    raw = x_tenant_id if isinstance(x_tenant_id, str) else None
    async with get_session_factory()() as session:
        tid = raw.strip() if raw else ""
        if tid.isdigit():
            await bind_tenant(session, int(tid))
        yield session


async def rls_status() -> dict:
    """RLS 启用状态（启动断言与 /health 用）：带 tenant_id 的表是否全部 FORCE、应用角色是否绕过。"""
    async with get_engine().connect() as conn:
        role = (await conn.execute(text(
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"))).first()
        counts = (await conn.execute(text("""
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE c.relrowsecurity AND c.relforcerowsecurity) AS forced
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
              AND (EXISTS (SELECT 1 FROM information_schema.columns col
                           WHERE col.table_schema = 'public' AND col.table_name = c.relname
                             AND col.column_name = 'tenant_id')
                   OR c.relname = ANY(:names))"""), {"names": list(RLS_EXPLICIT_TABLES)})).first()
    total, forced = int(counts[0]), int(counts[1])
    return {"enabled": total > 0 and forced == total, "tables_total": total, "tables_forced": forced,
            "app_role_bypassrls": bool(role[1]), "app_role_superuser": bool(role[0])}


async def assert_rls_ready() -> dict:
    """启动断言（ITERATIONS §10 验收句「BYPASSRLS 在应用角色上不存在（启动断言）」）：
    生产环境不满足即拒绝启动；开发环境只告警（便于迁移窗口内滚动升级）。"""
    from .log import get_logger

    status = await rls_status()
    log = get_logger("db")
    bad = status["app_role_bypassrls"] or status["app_role_superuser"] or not status["enabled"]
    if bad and get_settings().env == "prod":
        raise RuntimeError(f"RLS 启动断言失败：{status}——应用角色不得 BYPASSRLS/超管，租户表必须全部 FORCE RLS")
    if bad:
        await log.awarning("RLS not fully enabled (non-prod)", **status)
    return status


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


# 审计哈希链全量覆盖：Base 定义后安装 Session 级 before_flush 钩子。业务模块散点
# `session.add(SysAuditLog(...))` 在 flush 前自动补 prev_hash/row_hash/seq（AI_SECURITY §8.1）。
from .audit_chain import install_session_listener  # noqa: E402  （必须晚于 Base 定义）

install_session_listener()
