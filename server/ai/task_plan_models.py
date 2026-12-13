"""CC6 任务计划 ORM（与 ai.ledger 分文件：保持 ledger 体积棘轮）。

表结构与语义见 `migrations/versions/dd2b3c4d5e6f_task_plan.py`；
`ai.ledger` 末尾 re-export 这两个模型，保证 Alembic 的 `import ai.ledger` 完成元数据注册。
"""
from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class AiTaskPlan(Base, TenantMixin, AuditMixin):
    """CC6 任务计划（只读探索产出的执行计划，不是写入 Plan）。

    - 状态机：draft → pending_approval → approved/rejected → executing → completed/failed；
    - 批准后创建**新的执行 run**（agent_runs.parent_run_id 指向计划 run），写入仍逐笔走 ai_plan；
    - 计划正文存 plan_json（TaskPlan schema）；步骤镜像到 ai_task_plan_step 供 Todo 投影。
    """

    __tablename__ = "ai_task_plan"
    __table_args__ = (
        Index("uq_ai_task_plan_run", "tenant_id", "run_id", unique=True),
        Index("ix_ai_task_plan_status", "tenant_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    run_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_approval")
    plan_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    approved_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejected_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    execute_run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class AiTaskPlanStep(Base, TenantMixin, AuditMixin):
    """CC6 计划步骤（Todo 投影）：状态变化同时落 PLAN_STEP 事件（双面一致可对账）。"""

    __tablename__ = "ai_task_plan_step"
    __table_args__ = (
        Index("uq_ai_task_plan_step_seq", "plan_id", "seq", unique=True),
        Index("ix_ai_task_plan_step_status", "tenant_id", "plan_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    plan_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    tool_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    evidence_key: Mapped[str | None] = mapped_column(String(128), nullable=True)


__all__ = ["AiTaskPlan", "AiTaskPlanStep"]
