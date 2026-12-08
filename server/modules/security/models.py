"""平台安全基线 ORM（AI_SECURITY §5.3/§5.4/§7.1/§8.1/§8.2）。

表口径：
- security_event / data_egress_event：追加型台账（DB 角色禁 UPDATE/DELETE，见迁移）
- labeling_waiver：标识豁免登记（双人 + 法务前置 + 有效期；只有状态字段允许更新）
- key_registry：密钥登记（purpose/owner_role/rotate_before；无 owner 不允许存在）
- sys_password_reset / sys_mfa_recovery_code：用户级凭据材料，只存哈希
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, JSON, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import Base, TenantMixin, utcnow


class SecurityEvent(Base, TenantMixin):
    """安全事件台账（SEC-P0/P1/P2；与 AI 事件链并列，§8.2）。"""

    __tablename__ = "security_event"
    __table_args__ = (
        Index("ix_security_event_tenant_sev", "tenant_id", "severity"),
        Index("ix_security_event_detected", "detected_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    severity: Mapped[str] = mapped_column(String(8), nullable=False)  # SEC-P0/P1/P2
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="platform")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")  # open/investigating/contained/closed
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    owner_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    actor_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    actor_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DataEgressEvent(Base, TenantMixin):
    """数据出域台账（§5.3）：谁、什么、多少行、密级、去向、是否带标识。"""

    __tablename__ = "data_egress_event"
    __table_args__ = (
        Index("ix_egress_tenant_time", "tenant_id", "gmt_create_time"),
        Index("ix_egress_actor_time", "tenant_id", "actor_id", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    actor_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    actor_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)  # file.url/file.download/audit.evidence_export/bid.export
    object_type: Mapped[str] = mapped_column(String(64), nullable=False, default="file")
    object_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    row_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    # 密级复用 TenantMixin.data_class（L0–L4），不重复声明
    destination: Mapped[str] = mapped_column(String(64), nullable=False, default="download")
    labeling_applied: Mapped[bool] = mapped_column(nullable=False, default=False)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class LabelingWaiver(Base, TenantMixin):
    """生成内容显式标识豁免（§5.4）：默认必须加标识；仅平台侧双人登记 + 有期限可豁免。"""

    __tablename__ = "labeling_waiver"
    __table_args__ = (Index("ix_labeling_waiver_tenant_type", "tenant_id", "artifact_type", "status"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    artifact_type: Mapped[str] = mapped_column(String(64), nullable=False)  # bid_pdf / ai_export / notify_attachment
    contract_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    applied_by: Mapped[int] = mapped_column(BigInteger, nullable=False)      # 发起人（平台侧）
    legal_approved_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 第二人（法务/平台安全）
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0待确认/1生效/2撤销/3过期
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class KeyRegistry(Base):
    """密钥登记（§7.1）：无 owner 的 key 不允许存在；轮换到期可巡检。"""

    __tablename__ = "key_registry"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    purpose: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)  # jwt-sign/db-field/object-storage/backup
    key_ref: Mapped[str] = mapped_column(String(255), nullable=False)  # 环境变量/OpenBao 路径（不含密钥本体）
    owner_role: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_rotated: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rotate_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escrow_ceremony_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class SysPasswordReset(Base):
    """密码重置一次性令牌（只存哈希；30 分钟有效；使用即失效）。"""

    __tablename__ = "sys_password_reset"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    requested_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class SysMfaRecoveryCode(Base):
    """MFA 恢复码（§3.1）：10 个一次性码，只存哈希，使用即失效。"""

    __tablename__ = "sys_mfa_recovery_code"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
