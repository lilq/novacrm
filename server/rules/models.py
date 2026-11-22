"""rules/ 域 ORM：rule_job_log（TECH §6：rules/ 执行留痕，供「为什么被回收/为什么自动推进」追溯）。"""

from sqlalchemy import BigInteger, Index, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class RuleJobLog(Base, TenantMixin, AuditMixin):
    """rules/ 执行留痕（TECH §6）：供「为什么被回收/为什么自动推进」追溯。"""

    __tablename__ = "rule_job_log"
    __table_args__ = (Index("ix_rule_job_time", "tenant_id", "rule_code", "gmt_create_time"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    rule_code: Mapped[str] = mapped_column(String(128), nullable=False)
    target_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=True)
    result: Mapped[str] = mapped_column(String(32), nullable=False, default="ok")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
