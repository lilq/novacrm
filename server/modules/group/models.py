"""集团域 ORM（TECH §3 身份与租户域 + §6 collision_request）。

- 集团账户 = sys_tenant(type=2)；成员 = 集团租户内的 sys_membership；集团角色挂 membership（sys_group_role）
- 管辖范围默认空 = 无管辖（sys_group_member_scope，〔R10〕）
- 一个子公司只属于一个集团（sys_tenant_relation UNIQUE(biz_tenant_id)，〔T5〕）
- 这些表没有 tenant_id 列：RLS 策略显式写在迁移 a2c4e6f8b0d1（group_tenant_id / biz_tenant_id）
"""
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, SmallInteger, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class SysTenantRelation(Base, AuditMixin):
    """集团 ↔ 子公司关系（一个子公司只属于一个集团账户）。"""

    __tablename__ = "sys_tenant_relation"
    __table_args__ = (UniqueConstraint("biz_tenant_id", name="uq_tenant_relation_biz"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    group_tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    biz_tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)


class SysGroupRole(Base):
    """集团侧角色授予（group_admin / group_manager / group_approver），引用集团账户内的 membership。"""

    __tablename__ = "sys_group_role"
    __table_args__ = (UniqueConstraint("group_tenant_id", "membership_id", "role_code", name="uq_group_role"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    group_tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    membership_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    role_code: Mapped[str] = mapped_column(String(32), nullable=False)
    creator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    creator_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class SysGroupMemberScope(Base):
    """管辖范围：集团成员 ↔ 子公司。〔R10〕默认空 = 无管辖，须由 group_admin 显式授予。"""

    __tablename__ = "sys_group_member_scope"
    __table_args__ = (UniqueConstraint("membership_id", "biz_tenant_id", name="uq_group_member_scope"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    group_tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    membership_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    biz_tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class GroupInvite(Base):
    """集团邀请码（一次性；只存哈希，明文仅创建时返回一次）。"""

    __tablename__ = "group_invite"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    group_tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_by_tenant: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    creator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    creator_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CollisionRequest(Base, TenantMixin, AuditMixin):
    """撞单仲裁申请：归属集团账户租户（tenant_id = 集团），仲裁人在集团侧（TECH §6）。"""

    __tablename__ = "collision_request"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    requester_tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    requester_opp_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    target_tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    target_opp_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    project_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tender_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    urgent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0待仲裁/1归申请方/2归原跟进方/3允许并存/4已撤回
    arbiter_membership_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    arbiter_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    sla_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
