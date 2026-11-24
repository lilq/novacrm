"""目标绩效 ORM（TECH §4.6）。"""
from datetime import datetime  # noqa: F401
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, Numeric, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class PerfTarget(Base, TenantMixin, AuditMixin):
    """目标：周期 × 维度 × 对象（集团/子公司/事业部/部门/个人），parent_target_id 构成分解链。

    集团目标的 tenant_id = 集团账户租户；集团分解到子公司时，子公司租户内落一条镜像目标
    （parent_target_id 指向集团侧目标，status=2 生效且对子公司只读）。"""

    __tablename__ = "perf_target"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    owner_type: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1集团/2子公司/3事业部/4部门/5个人
    owner_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    target_tenant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)  # YYYY / YYYY-Qn / YYYY-MM
    dimension: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1合同额/2回款额/3立项数
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    parent_target_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0草稿/1审批中/2生效/3驳回
    approval_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class PerfAssessment(Base, TenantMixin, AuditMixin):
    """周期考核表（自评 + 经理评；同一人同一周期唯一）。"""

    __tablename__ = "perf_assessment"
    __table_args__ = (UniqueConstraint("tenant_id", "period", "user_id", name="uq_perf_assessment_period_user"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)  # 被考核人
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    self_total: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    manager_total: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0草稿/1自评完成/2经理评分完成/3已归档
    manager_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)


class PerfAssessmentItem(Base, TenantMixin, AuditMixin):
    """考核指标项（指标名 + 权重 + 自评分 + 经理分）。"""

    __tablename__ = "perf_assessment_item"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    assessment_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)  # 百分比，合计须 = 100
    self_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    manager_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    order_num: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
