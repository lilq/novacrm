"""CC13 租户 Hook 配置（只能启用已注册 Hook + 参数，不能写代码）。"""
from sqlalchemy import JSON, BigInteger, Boolean, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class AiHookConfig(Base, TenantMixin, AuditMixin):
    __tablename__ = "ai_hook_config"
    __table_args__ = (
        Index("uq_ai_hook_config_name", "tenant_id", "hook_name", unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    hook_name: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


__all__ = ["AiHookConfig"]
