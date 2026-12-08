"""身份与租户域 ORM（TECH §3 表结构唯一事实源）。"""

from datetime import datetime

from sqlalchemy import ARRAY, BigInteger, Boolean, DateTime, Index, JSON, SmallInteger, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin, utcnow


class SysUser(Base, AuditMixin):
    """统一身份（一人一号跨租户）；无 tenant_id（TECH §3 通用列例外）。"""

    __tablename__ = "sys_user"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True, index=True)
    # 手机号三列制（TECH 〔T11〕）：明文不落库；hash 唯一（盲索引）
    mobile_cipher: Mapped[bytes | None] = mapped_column(nullable=True)
    mobile_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True, index=True)
    mobile_mask: Mapped[str | None] = mapped_column(String(32), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    realname: Mapped[str | None] = mapped_column(String(128), nullable=True)
    avatar: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 〔T6〕0正常/1锁定/2注销
    # P51 MFA（TOTP）：secret 是凭据本身——三列制加密存（〔T11〕），禁明文
    totp_secret_cipher: Mapped[bytes | None] = mapped_column(nullable=True)
    totp_enabled: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    last_login_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


class SysTenant(Base, AuditMixin):
    """工作区/租户（业务租户或集团账户）；自身是租户，无 tenant_id 列。"""

    __tablename__ = "sys_tenant"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1业务/2集团
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 〔R33〕0试用/1正式/2宽限/3欠费只读/4注销
    plan_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    trial_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    grace_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 权限纪元（TECH 〔T29/T34〕）：成员/角色/部门/负责人变更时 +1；记忆等物化行落后即实时复核
    acl_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class SysMembership(Base, TenantMixin, AuditMixin):
    """用户-租户成员关系（一人多租户）；〔T54〕UNIQUE(user_id, tenant_id)。"""

    __tablename__ = "sys_membership"
    __table_args__ = (UniqueConstraint("user_id", "tenant_id", name="uq_membership_user_tenant"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0待激活/1正式/2禁用/3离职
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 设计侧缺口：v1 在此承载成员部门归属（TECH §6 登记项）
    joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    handover_to_membership_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    track_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # I7 轨迹采集授权前置
    track_consent_version: Mapped[str | None] = mapped_column(String(32), nullable=True)


class SysRole(Base, TenantMixin, AuditMixin):
    """租户角色：内置 5（builtin=1）+ 复制裁剪自定义角色（builtin=0）〔ADR-018〕。

    唯一约束：同租户 code 唯一（部分索引 WHERE deleted_at IS NULL，〔T1〕）。
    """

    __tablename__ = "sys_role"
    __table_args__ = (
        Index(
            "uq_role_tenant_code",
            "tenant_id",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    builtin: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 1内置不可删
    data_scope: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1本人/2本部门及以下/3全租户
    permissions: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class SysMembershipRole(Base, TenantMixin, AuditMixin):
    """成员-角色（多角色）；〔T54〕UNIQUE(membership_id, role_id)。"""

    __tablename__ = "sys_membership_role"
    __table_args__ = (
        Index(
            "uq_membership_role_pair",
            "membership_id",
            "role_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    membership_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    role_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)


class SysDept(Base, TenantMixin, AuditMixin):
    """组织树：物化路径 /1/5/12（TECH §3）。"""

    __tablename__ = "sys_dept"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    parent_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    leader_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    path: Mapped[str] = mapped_column(String(512), nullable=False, default="/")


class SysAuditLog(Base):
    """审计日志（append-only；I8 加哈希链 prev_hash/row_hash/seq，TECH §6〔T85〕）。

    不带通用列 mixin：审计是平台事实源，只允许追加，不参与乐观锁/逻辑删。
    应用 DB 角色仅 INSERT/SELECT 由 GRANT 强制（I8；I0 先落列口径）。
    """

    __tablename__ = "sys_audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor_type: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    actor_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    actor_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    target_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # B-G02 哈希链三列（迁移 c1d9e5b3a7f2；写入走 infra/audit_chain.audit_write 裸 SQL，
    # 此处映射使 ORM 读取与 check_schema_drift 一致——2026-11-28 核查修复）
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    row_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    seq: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # 时间可信性（SECURITY §8.1）：记录时间来源（服务端 NTP / DB now），为举证留证
    clock_source: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'db:now()'"))
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True, default=utcnow)


class SysFeatureFlag(Base):
    """功能开关（OPS §1.3）：tenant_id NULL=平台级；全局键承载止血（G0-4）。"""

    __tablename__ = "sys_feature_flag"
    __table_args__ = (
        Index(
            "uq_flag_tenant_key",
            "tenant_id",
            "flag_key",
            unique=True,
            postgresql_where=text("tenant_id IS NOT NULL"),
        ),
        Index(
            "uq_flag_platform_key",
            "flag_key",
            unique=True,
            postgresql_where=text("tenant_id IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)  # NULL=平台级
    flag_key: Mapped[str] = mapped_column(String(128), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    value: Mapped[dict | list | int | float | str | None] = mapped_column(JSON, nullable=True)  # 值型开关载体（h5c8d2f7b9e1；首例 undo_window_hours）
    whitelist: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)  # bigint[]，灰度白名单
    updated_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SysConsent(Base):
    """隐私同意事件流（P51/〔R63〕append-only：grant/revoke 逐条留痕，可导出）。
    用户级资源（跨租户）——RLS 策略 consent_owner（user_id = app.user_id）。"""

    __tablename__ = "sys_consent"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    consent_type: Mapped[str] = mapped_column(String(32), nullable=False)  # track|ocr|asr|contacts|privacy_policy
    action: Mapped[str] = mapped_column(String(16), nullable=False)        # grant|revoke
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1")
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
