"""审批流引擎 ORM（I5；TECH §5 权威 DDL 的 v1 落库，替代基线开源 CRM三表语义兼容）。

- approval_flow / approval_flow_node：流程定义（v1 内置 contract/receivables 两类单节点模板）
- approval_instance：审批单（status 0进行中/1通过/2拒绝/3撤回；★归属发起租户）
- approval_task：审批任务（status 0待办/1同意/2拒绝/3转交/4已改派；tenant_id=发起租户）
- approval_log 并入 sys_audit_log（category=APPROVAL，append-only；ADR 登记）
"""
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, JSON, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin, utcnow


class ApprovalFlow(Base, TenantMixin, AuditMixin):
    """流程定义（biz_type: contract/contract_void/receivables/...；v1 内置模板 + 租户复制裁剪）。"""

    __tablename__ = "approval_flow"
    __table_args__ = (Index("ix_flow_biz", "tenant_id", "biz_type"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    biz_type: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1启用/0停用
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ApprovalFlowNode(Base):
    """流程节点（轻量流程记录表，不带治理列全套——先例 kb_feedback；tenant_id 显式）。"""

    __tablename__ = "approval_flow_node"
    __table_args__ = (
        Index("ix_flow_node_flow", "tenant_id", "flow_id", "seq"),
        # node_type 词表（TECH §5）：dept_manager 部门负责人 / users_or 或签（任一通过）/
        # users_and 会签（全部通过）/ level_up 逐级上找 / group_approval 集团审批组
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    flow_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    node_type: Mapped[str] = mapped_column(String(32), nullable=False)
    resolver: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # {org_up_level} 或 {users:[...]}（v1 简化）
    condition: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # {field,op,value}（v1 未启用）
    approver_scope: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # 本节点可见字段白名单（投影）
    sla_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ApprovalInstance(Base, TenantMixin, AuditMixin):
    """审批单（★归属发起租户；base_version 为发起时业务对象版本，冲突检测用）。"""

    __tablename__ = "approval_instance"
    __table_args__ = (
        Index("ix_appr_inst_biz", "tenant_id", "biz_type", "biz_id"),
        Index("ix_appr_inst_submitter", "tenant_id", "submitter_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    flow_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    biz_type: Mapped[str] = mapped_column(String(32), nullable=False)
    biz_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    submitter_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0进行中/1通过/2拒绝/3撤回
    current_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    base_version: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ApprovalTask(Base):
    """审批任务（轻量流程记录表；tenant_id=发起租户；集团节点随 I7）。"""

    __tablename__ = "approval_task"
    __table_args__ = (
        Index("ix_appr_task_approver", "tenant_id", "approver_user_id", "status"),
        Index("ix_appr_task_inst", "tenant_id", "instance_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    instance_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    node_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    approver_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    approver_tenant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0待办/1同意/2拒绝/3转交/4已改派
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
