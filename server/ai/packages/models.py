"""CC12 技能包 ORM：包注册表 / 不可变版本 / 租户安装（声明式，无可执行代码）。

平台包用 tenant_id=0 表示（与评测租户同哨兵）；租户包用真实 tenant_id。
包表 RLS 策略：tenant_id = 0（平台只读）OR tenant_id = 当前租户。
"""
from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class AiPackage(Base, TenantMixin, AuditMixin):
    __tablename__ = "ai_package"
    __table_args__ = (
        Index("uq_ai_package_key", "tenant_id", "package_id", unique=True),
        Index("ix_ai_package_status", "tenant_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    package_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    author: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    latest_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")


class AiPackageVersion(Base, TenantMixin, AuditMixin):
    __tablename__ = "ai_package_version"
    __table_args__ = (
        Index("uq_ai_package_version", "tenant_id", "package_id", "version", unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    package_id: Mapped[str] = mapped_column(String(64), nullable=False)
    package_version: Mapped[str] = mapped_column(String(32), nullable=False)
    manifest: Mapped[dict] = mapped_column(JSON, nullable=False)
    manifest_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    signature: Mapped[str] = mapped_column(String(128), nullable=False)
    eval_gate_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    changelog: Mapped[str] = mapped_column(Text, nullable=False, default="")


class AiPackageInstall(Base, TenantMixin, AuditMixin):
    __tablename__ = "ai_package_install"
    __table_args__ = (
        Index("uq_ai_package_install", "tenant_id", "package_id", unique=True),
        Index("ix_ai_package_install_status", "tenant_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    package_id: Mapped[str] = mapped_column(String(64), nullable=False)
    installed_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="installed")
    granted_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = ["AiPackage", "AiPackageVersion", "AiPackageInstall"]
