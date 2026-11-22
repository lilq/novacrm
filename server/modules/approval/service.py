"""审批流引擎（I5；TECH §5 权威语义；ITERATIONS §8 审批中心）。

v1 范围（ADR 登记）：
- biz_type：contract / receivables（contract_void 等随商务迭代补）；集团审批组节点随 I7
- node_type：dept_manager（部门负责人，v1 解析=租户管理员兜底）与 users_or（指定人或签）
- 提交（同单据同时刻唯一进行中实例）、撤回（仅进行中且本人发起）、同意/拒绝（拒绝必填理由）
- 通过/拒绝回调业务（contract lifecycle 0→1 / receivables check_status + 合同 received_money 回写）
- 审批中字段锁定：业务 update API 拦 check_status==1（TECH §5「审批中单据字段锁定」）
- due_at = now + sla_hours（默认 48h）；超时扫描随 I7 rules
- 全程留痕：approval_log 并入 sys_audit_log（category=APPROVAL）
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.log import get_logger
from infra.snowflake import new_id
from modules.approval.models import (
    ApprovalFlow,
    ApprovalFlowNode,
    ApprovalInstance,
    ApprovalTask,
)
from modules.identity.models import SysAuditLog

log = get_logger("approval")

BIZ_LABEL = {"contract": "合同", "receivables": "回款", "contract_void": "合同作废"}
DEFAULT_SLA_HOURS = 48


class ApprovalError(Exception):
    code = "APPROVAL.INVALID"

    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.errors = [msg]


class ApprovalStale(ApprovalError):
    code = "APPROVAL.STALE"  # CONTRACTS §3.10：审批时业务对象已被变更（base_version 不一致）


def _audit(session: AsyncSession, tenant_id: int, actor: tuple[int, str], action: str,
           instance_id: int, before: dict | None = None, after: dict | None = None) -> None:
    uid, uname = actor
    session.add(SysAuditLog(
        id=new_id(), tenant_id=tenant_id, category="APPROVAL", actor_type=1,
        actor_id=uid, actor_name=uname, action=action,
        target_type="approval_instance", target_id=str(instance_id),
        before=before, after=after,
    ))


async def ensure_default_flow(session: AsyncSession, tenant_id: int, biz_type: str) -> ApprovalFlow:
    """懒创建默认流程：单节点 dept_manager（v1 解析为租户管理员兜底；可视化设计器明确不做）。"""
    flow = (
        await session.execute(
            select(ApprovalFlow).where(ApprovalFlow.tenant_id == tenant_id,
                                       ApprovalFlow.biz_type == biz_type,
                                       ApprovalFlow.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if flow:
        return flow
    fid = new_id()
    flow = ApprovalFlow(id=fid, tenant_id=tenant_id, biz_type=biz_type,
                        name=f"{BIZ_LABEL.get(biz_type, biz_type)}审批（默认）", status=1)
    session.add(flow)
    await session.flush()
    session.add(ApprovalFlowNode(
        id=new_id(), tenant_id=tenant_id, flow_id=fid, seq=1,
        node_type="dept_manager", resolver={"org_up_level": 1}, condition={},
        approver_scope={}, sla_hours=DEFAULT_SLA_HOURS,
        gmt_create_time=datetime.now(UTC),
    ))
    await session.flush()
    return flow


async def _resolve_approvers(session: AsyncSession, tenant_id: int, node: ApprovalFlowNode,
                             submitter_id: int) -> list[int]:
    """解析节点审批人：users_or（指定人）→ dept_manager（v1=租户管理员兜底）。

    解析失败兜底升级租户管理员（TECH §5）；空集=流程配置错误。
    """
    if node.node_type == "users_or":
        users = [int(u) for u in (node.resolver or {}).get("users", [])]
        if users:
            return users
    # dept_manager / 兜底：取租户管理员
    from sqlalchemy import text as sql_text

    rows = (
        await session.execute(sql_text(
            "SELECT DISTINCT u.id FROM sys_user u "
            "JOIN sys_membership m ON m.user_id = u.id AND m.tenant_id = :t AND m.deleted_at IS NULL AND m.status = 1 "
            "JOIN sys_membership_role mr ON mr.membership_id = m.id AND mr.deleted_at IS NULL "
            "JOIN sys_role r ON r.id = mr.role_id AND r.code = 'tenant_admin' "
            "WHERE u.status = 0"  # sys_user.status：0=正常（登录判定 status==0，TECH §3）
        ), {"t": tenant_id})
    ).scalars().all()
    admins = [int(x) for x in rows]
    if not admins:
        raise ApprovalError("审批人解析失败且租户无管理员（流程配置错误）")
    # 排除提交人本人（不 self-approve）；单管理员租户（管理员=提交人）回退允许自审——
    # 「确认人 ≠ 发起人」是 Plan/AI 卡的验收口径（ITERATIONS §8），审批动作由审批流自身留痕约束
    filtered = [u for u in admins if u != submitter_id]
    return filtered or admins


async def submit_approval(session: AsyncSession, *, tenant_id: int, biz_type: str, biz_id: int,
                          submitter: tuple[int, str], base_version: int | None = None) -> dict:
    """提交审批（同单据同时刻只允许一个进行中实例——TECH §5）。"""
    dup = (
        await session.execute(
            select(ApprovalInstance).where(
                ApprovalInstance.tenant_id == tenant_id, ApprovalInstance.biz_type == biz_type,
                ApprovalInstance.biz_id == biz_id, ApprovalInstance.status == 0,
                ApprovalInstance.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if dup:
        raise ApprovalError("该单据已有进行中的审批（同一时刻仅一个进行中实例）")
    flow = await ensure_default_flow(session, tenant_id, biz_type)
    nodes = (
        await session.execute(
            select(ApprovalFlowNode)
            .where(ApprovalFlowNode.tenant_id == tenant_id, ApprovalFlowNode.flow_id == flow.id)
            .order_by(ApprovalFlowNode.seq)
        )
    ).scalars().all()
    if not nodes:
        raise ApprovalError("流程无节点（配置错误）")
    first = nodes[0]
    approvers = await _resolve_approvers(session, tenant_id, first, submitter[0])
    iid = new_id()
    inst = ApprovalInstance(
        id=iid, tenant_id=tenant_id, flow_id=flow.id, biz_type=biz_type, biz_id=biz_id,
        submitter_id=submitter[0], status=0, current_seq=1, base_version=base_version,
        creator_id=submitter[0], creator_name=submitter[1],
    )
    session.add(inst)
    await session.flush()
    sla = first.sla_hours or DEFAULT_SLA_HOURS
    for uid in approvers:
        session.add(ApprovalTask(
            id=new_id(), tenant_id=tenant_id, instance_id=iid, node_id=first.id, seq=1,
            approver_user_id=uid, status=0,
            due_at=datetime.now(UTC) + timedelta(hours=sla),
            gmt_create_time=datetime.now(UTC),
        ))
    _audit(session, tenant_id, submitter, "approval.submit", iid,
           after={"biz_type": biz_type, "biz_id": str(biz_id), "approvers": approvers})
    await session.flush()
    return {"instance_id": str(iid), "status": 0, "approvers": approvers}


async def decide_approval(session: AsyncSession, tenant_id: int, instance_id: int,
                          approver: tuple[int, str], decision: str, comment: str | None,
                          on_done=None) -> dict:
    """同意/拒绝（拒绝必填理由）；最后一节点决定 → 回调 on_done(decided, instance) 落业务结果。"""
    inst = (
        await session.execute(
            select(ApprovalInstance).where(ApprovalInstance.id == instance_id,
                                           ApprovalInstance.tenant_id == tenant_id,
                                           ApprovalInstance.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if inst is None:
        raise ApprovalError("审批单不存在")
    if inst.status != 0:
        raise ApprovalError(f"审批单已处理（status={inst.status}）")
    task = (
        await session.execute(
            select(ApprovalTask).where(
                ApprovalTask.instance_id == instance_id, ApprovalTask.tenant_id == tenant_id,
                ApprovalTask.approver_user_id == approver[0], ApprovalTask.status == 0,
            )
        )
    ).scalar_one_or_none()
    if task is None:
        raise ApprovalError("你不在当前节点的审批人之列（无待办）")
    if decision == "reject" and not (comment or "").strip():
        raise ApprovalError("拒绝必须附理由（审批留痕）")
    task.status = 1 if decision == "approve" else 2
    task.comment = (comment or "")[:500] or None
    task.decided_at = datetime.now(UTC)
    if decision == "reject":
        inst.status = 2
        _audit(session, tenant_id, approver, "approval.reject", inst.id,
               before={"status": 0}, after={"status": 2, "comment": task.comment})
    else:
        # 或签（users_or/dept_manager）：任一同意即节点通过；多节点时推进 seq（v1 单节点）
        next_task = (
            await session.execute(
                select(ApprovalTask).where(
                    ApprovalTask.instance_id == instance_id, ApprovalTask.status == 0,
                    ApprovalTask.seq > task.seq,
                )
            )
        ).scalar_one_or_none()
        if next_task is None:
            inst.status = 1
            _audit(session, tenant_id, approver, "approval.approve", inst.id,
                   before={"status": 0}, after={"status": 1, "comment": task.comment})
        else:
            _audit(session, tenant_id, approver, "approval.advance", inst.id,
                   after={"seq": next_task.seq})
    if on_done is not None and inst.status in (1, 2):
        await on_done(inst.status, inst)
    await session.flush()
    return {"instance_id": str(inst.id), "status": inst.status}


async def withdraw_approval(session: AsyncSession, tenant_id: int, instance_id: int,
                            submitter: tuple[int, str]) -> dict:
    """撤回（仅进行中 + 本人发起；首节点未处理前——v1 单节点即「无任何已处理 task」）。"""
    inst = (
        await session.execute(
            select(ApprovalInstance).where(ApprovalInstance.id == instance_id,
                                           ApprovalInstance.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if inst is None or inst.status != 0:
        raise ApprovalError("仅进行中的审批可撤回")
    if inst.submitter_id != submitter[0]:
        raise ApprovalError("仅发起人可撤回")
    decided = (
        await session.execute(
            select(ApprovalTask).where(
                ApprovalTask.instance_id == instance_id,
                ApprovalTask.status.in_((1, 2)),
            )
        )
    ).scalar_one_or_none()
    if decided is not None:
        raise ApprovalError("已有节点处理，不可撤回（可联系审批人拒绝）")
    inst.status = 3
    from sqlalchemy import update as sql_update

    await session.execute(
        sql_update(ApprovalTask).where(ApprovalTask.instance_id == instance_id, ApprovalTask.status == 0)
        .values(status=3, comment="发起人撤回", decided_at=datetime.now(UTC))
    )
    _audit(session, tenant_id, submitter, "approval.withdraw", inst.id,
           before={"status": 0}, after={"status": 3})
    await session.flush()
    return {"instance_id": str(inst.id), "status": 3}
