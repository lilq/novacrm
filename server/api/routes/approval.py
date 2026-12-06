"""审批中心路由（I5；P18 待我审批/我发起/已处理）+ 商务（合同/回款/发票）路由。

- /approvals/todo      待我审批
- /approvals/mine      我发起
- /approvals/done      已处理（我决定过的）
- /approvals/{id}/decide  同意/拒绝（拒绝必填理由）
- /approvals/{id}/withdraw 撤回（仅进行中 + 本人发起）
- /contracts / /receivables / /invoices：商务基础 CRUD + 审批提交
"""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from infra.log import get_logger
from infra.snowflake import new_id
from modules.approval.models import ApprovalInstance, ApprovalTask
from modules.approval.service import (ApprovalError, apply_biz_result, configure_flow, decide_approval,
                                     list_flows, submit_approval, withdraw_approval)
from modules.crm import service as crm
from modules.identity.models import SysAuditLog, SysUser
from modules.identity.service import PrincipalContext

from ..deps import actor_of, require_principal

router = APIRouter(tags=["approval"])


def _appr_err(exc: ApprovalError) -> HTTPException:
    status = {"APPROVAL.STALE": 409, "APPROVAL.INVALID": 422}.get(exc.code, 422)
    return HTTPException(status_code=status, detail={"code": exc.code, "errors": exc.errors})


async def _user_names(session: AsyncSession, uids: set[int]) -> dict[int, str]:
    if not uids:
        return {}
    rows = (
        await session.execute(select(SysUser.id, SysUser.realname).where(SysUser.id.in_(uids)))
    ).all()
    return {int(r[0]): (r[1] or f"成员{r[0]}") for r in rows}


@router.get("/approvals/todo")
async def approvals_todo(session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """待我审批（当前节点待办；附单据摘要与 SLA）。"""
    rows = (
        await session.execute(
            select(ApprovalTask, ApprovalInstance)
            .join(ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id)
            .where(ApprovalTask.tenant_id == principal.tenant_id,
                   ApprovalTask.approver_user_id == principal.user_id,
                   ApprovalTask.status == 0, ApprovalInstance.status == 0)
            .order_by(ApprovalTask.id.desc()).limit(100)
        )
    ).all()
    detail = await _biz_details(session, principal.tenant_id, {(i.biz_type, i.biz_id) for _, i in rows})
    submitter_names = await _user_names(session, principal.tenant_id, {i.submitter_id for _, i in rows})
    return {"code": "OK", "data": [
        {"task_id": str(t.id), "instance_id": str(i.id), "biz_type": i.biz_type,
         "biz_id": str(i.biz_id),
         "biz": detail.get((i.biz_type, i.biz_id), {}),
         "submitter_id": str(i.submitter_id),
         "submitter_name": submitter_names.get(i.submitter_id, f"成员{i.submitter_id}"),
         "due_at": t.due_at,
         "time": t.gmt_create_time}
        for t, i in rows
    ]}


@router.get("/approvals/mine")
async def approvals_mine(session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """我发起的审批（全部状态）。"""
    rows = (
        await session.execute(
            select(ApprovalInstance).where(
                ApprovalInstance.tenant_id == principal.tenant_id,
                ApprovalInstance.submitter_id == principal.user_id,
                ApprovalInstance.deleted_at.is_(None),
            ).order_by(ApprovalInstance.id.desc()).limit(100)
        )
    ).scalars().all()
    detail = await _biz_details(session, principal.tenant_id, {(i.biz_type, i.biz_id) for i in rows})
    return {"code": "OK", "data": [
        {"instance_id": str(i.id), "biz_type": i.biz_type, "status": i.status,
         "biz": detail.get((i.biz_type, i.biz_id), {}), "time": i.gmt_create_time}
        for i in rows
    ]}


@router.get("/approvals/done")
async def approvals_done(session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """已处理（我决定过的任务 + 单据当前状态）。"""
    rows = (
        await session.execute(
            select(ApprovalTask, ApprovalInstance)
            .join(ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id)
            .where(ApprovalTask.tenant_id == principal.tenant_id,
                   ApprovalTask.approver_user_id == principal.user_id,
                   ApprovalTask.status.in_((1, 2)))
            .order_by(ApprovalTask.id.desc()).limit(100)
        )
    ).all()
    detail = await _biz_details(session, principal.tenant_id, {(i.biz_type, i.biz_id) for _, i in rows})
    return {"code": "OK", "data": [
        {"task_id": str(t.id), "instance_id": str(i.id), "biz_type": i.biz_type,
         "task_status": t.status, "comment": t.comment, "decided_at": t.decided_at,
         "instance_status": i.status, "biz": detail.get((i.biz_type, i.biz_id), {})}
        for t, i in rows
    ]}


async def _user_names(session: AsyncSession, tenant_id: int, user_ids: set[int]) -> dict[int, str]:
    """批量取成员姓名（审批卡片显示姓名而非裸 ID）；sys_user 是全局身份（无 tenant_id，TECH §3）。"""
    from modules.identity.models import SysUser

    if not user_ids:
        return {}
    rows = (
        await session.execute(
            select(SysUser.id, SysUser.realname).where(SysUser.id.in_(user_ids))
        )
    ).all()
    return {uid: (realname or f"成员{uid}") for uid, realname in rows}


async def _approval_opportunity(session: AsyncSession, tenant_id: int, instance_id: int) -> int | None:
    """审批实例 → 关联商机（PRD #3「审批决定后」触发 A3 商机复评的上下文来源）。

    contract 审批直接取合同 opp_id；receivables 审批经合同反查。目标/绩效类无商机返回 None。
    """
    from modules.crm.models import CrmContract, CrmReceivables

    inst = (await session.execute(select(ApprovalInstance).where(
        ApprovalInstance.id == instance_id,
        ApprovalInstance.tenant_id == tenant_id))).scalar_one_or_none()
    if inst is None:
        return None
    if inst.biz_type == "contract":
        opp_id = (await session.execute(select(CrmContract.opp_id).where(
            CrmContract.id == inst.biz_id, CrmContract.tenant_id == tenant_id))).scalar_one_or_none()
        return int(opp_id) if opp_id else None
    if inst.biz_type == "receivables":
        contract_id = (await session.execute(select(CrmReceivables.contract_id).where(
            CrmReceivables.id == inst.biz_id,
            CrmReceivables.tenant_id == tenant_id))).scalar_one_or_none()
        if not contract_id:
            return None
        opp_id = (await session.execute(select(CrmContract.opp_id).where(
            CrmContract.id == contract_id,
            CrmContract.tenant_id == tenant_id))).scalar_one_or_none()
        return int(opp_id) if opp_id else None
    return None


async def _biz_details(session: AsyncSession, tenant_id: int, keys: set[tuple[str, int]]) -> dict:
    """单据摘要投影（approver_scope 白名单随 I7 完整 ACL；v1 金额/名称/编号）。"""
    from modules.crm.models import CrmContract, CrmReceivables

    out: dict[tuple[str, int], dict] = {}
    contract_ids = [b for (t, b) in keys if t == "contract"]
    recv_ids = [b for (t, b) in keys if t == "receivables"]
    if contract_ids:
        rows = (
            await session.execute(
                select(CrmContract).where(CrmContract.tenant_id == tenant_id, CrmContract.id.in_(contract_ids))
            )
        ).scalars().all()
        for c in rows:
            out[("contract", c.id)] = {"name": c.name, "money": float(c.money or 0),
                                       "lifecycle_status": c.lifecycle_status, "check_status": c.check_status}
    if recv_ids:
        rows = (
            await session.execute(
                select(CrmReceivables).where(CrmReceivables.tenant_id == tenant_id, CrmReceivables.id.in_(recv_ids))
            )
        ).scalars().all()
        for r in rows:
            out[("receivables", r.id)] = {"money": float(r.money), "check_status": r.check_status,
                                          "contract_id": str(r.contract_id)}
    return out


class DecideBody(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    comment: str | None = Field(default=None, max_length=500)


@router.post("/approvals/{instance_id}/decide")
async def decide_route(instance_id: int, body: DecideBody,
                       session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """同意/拒绝（拒绝必填理由；通过/拒绝回调业务——合同生效/回款核销）。"""
    uid, uname = actor_of(principal)

    async def on_done(status: int, inst: ApprovalInstance) -> None:
        await apply_biz_result(session, principal.tenant_id, inst, status)  # 合同/回款/目标，与集团审批共用

    try:
        result = await decide_approval(session, principal.tenant_id, instance_id, (uid, uname),
                                       body.decision, body.comment, on_done)
    except ApprovalError as exc:
        raise _appr_err(exc) from exc
    await session.commit()
    # 审批终态 → KB 先例自动归档（先例 RAG 的数据源；事务提交后入队，失败不回滚审批）
    if result.get("status") in (1, 2):
        try:
            from worker.main import kb_precedent_ingest

            await kb_precedent_ingest.kiq(principal.tenant_id, instance_id)
        except Exception as exc:  # noqa: BLE001 — 队列不可用不阻断审批；先例可后续补录
            get_logger("approval").warning("precedent enqueue failed", error=str(exc))
        # PRD #3「审批决定后」→ A3 商机复评：合同/回款审批结果会改变项目风险与阶段判断，
        # 此前只有商机阶段变更一个触发入口，审批通过/拒绝后 A3 不会复评（AI 覆盖缺口）。
        try:
            opp_id = await _approval_opportunity(session, principal.tenant_id, instance_id)
            if opp_id:
                from ..trigger_bridge import dispatch_event

                await dispatch_event("crm.approval.decided", principal.tenant_id,
                                     {"obj_type": "crm_opportunity", "obj_id": opp_id,
                                      "approval_status": result.get("status")})
        except Exception as exc:  # noqa: BLE001 — 触发失败不阻断审批主流程（与先例归档同口径）
            get_logger("approval").warning("approval decided trigger failed", error=str(exc))
    return {"code": "OK", "data": result}


@router.post("/approvals/{instance_id}/withdraw")
async def withdraw_route(instance_id: int,
                         session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    uid, uname = actor_of(principal)
    try:
        result = await withdraw_approval(session, principal.tenant_id, instance_id, (uid, uname))
    except ApprovalError as exc:
        raise _appr_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": result}


# ---------------- 商务（P15/P16/P17） ----------------

commerce_router = APIRouter(tags=["commerce"])


class ContractBody(BaseModel):
    opp_id: int
    customer_id: int
    name: str = Field(min_length=2, max_length=255)
    money: float | None = Field(default=None, ge=0)
    sign_date: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    payment_type: int | None = None
    attachment_file_id: int | None = None  # D-03：合同附件（上传即触发条款初筛）


def _parse_dt(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": [f"时间格式非法：{v}"]}) from exc


@commerce_router.post("/contracts", status_code=201)
async def create_contract(body: ContractBody, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """新建合同（草稿）。〔T9〕前置：核心模板 opp 已赢单（end_type=3 合同签订/终态赢单口径路由层判）。"""
    from modules.crm.models import CrmOpportunity

    opp = (
        await session.execute(
            select(CrmOpportunity).where(CrmOpportunity.id == body.opp_id,
                                         CrmOpportunity.tenant_id == principal.tenant_id,
                                         CrmOpportunity.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if opp is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    # 〔T9〕行业包：opp.end_type=1（中标）；核心模板：opp 处于「赢单」阶段即可
    if not (opp.end_type in (1, 3) or opp.stage_code == "won"):
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID",
                                                     "errors": ["仅赢单（或中标/合同签订）商机可建合同（TECH 〔T9〕）"]})
    payload = body.model_dump()
    payload["sign_date"] = _parse_dt(body.sign_date)
    payload["start_time"] = _parse_dt(body.start_time)
    payload["end_time"] = _parse_dt(body.end_time)
    c = await crm.create_contract(session, principal.tenant_id, actor_of(principal), payload)
    # D-03「合同附件上传 → 条款初筛」（PRD §5.7.5 新增行）：带附件创建即 dispatch（a4 条款初筛）
    if body.attachment_file_id:
        from ..trigger_bridge import dispatch_event

        await dispatch_event("contract.attachment_uploaded", principal.tenant_id,
                             {"obj_type": "crm_contract", "obj_id": str(c.id),
                              "contract_id": str(c.id), "file_id": str(body.attachment_file_id)})
    await session.commit()
    return {"code": "OK", "data": {"id": str(c.id), "name": c.name, "lifecycle_status": c.lifecycle_status}}


@commerce_router.get("/contracts")
async def list_contracts(session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    from modules.crm.models import CrmContract

    rows = (
        await session.execute(
            select(CrmContract)
            .where(CrmContract.tenant_id == principal.tenant_id,
                   CrmContract.deleted_at.is_(None))
            .order_by(CrmContract.id.desc()).limit(100)
        )
    ).scalars().all()
    return {"code": "OK", "data": [
        {"id": str(c.id), "name": c.name, "contract_num": c.contract_num, "opp_id": str(c.opp_id),
         "customer_id": str(c.customer_id), "money": float(c.money or 0),
         "received_money": float(c.received_money or 0),
         "lifecycle_status": c.lifecycle_status, "check_status": c.check_status,
         "sign_date": c.sign_date, "time": c.gmt_create_time}
        for c in rows
    ]}


class ApprovalSubmitBody(BaseModel):
    base_version: int | None = None


@commerce_router.post("/contracts/{contract_id}/submit")
async def submit_contract(contract_id: int, body: ApprovalSubmitBody,
                          session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """合同提交审批（check_status 0→1；审批中字段锁定由 update 口径拦）。"""
    from modules.crm.models import CrmContract

    c = (
        await session.execute(
            select(CrmContract).where(CrmContract.id == contract_id,
                                      CrmContract.tenant_id == principal.tenant_id,
                                      CrmContract.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    if c.check_status == 1:
        raise HTTPException(status_code=422, detail={"code": "APPROVAL.INVALID", "errors": ["已提交审批中"]})
    try:
        result = await submit_approval(session, tenant_id=principal.tenant_id, biz_type="contract",
                                       biz_id=contract_id, submitter=actor_of(principal),
                                       base_version=c.version)
    except ApprovalError as exc:
        raise _appr_err(exc) from exc
    c.check_status = 1
    c.approval_instance_id = int(result["instance_id"])
    await session.commit()
    from ..trigger_bridge import dispatch_event

    await dispatch_event("approval.submitted", principal.tenant_id,
                         {"obj_type": "approval", "biz_type": "contract",
                          "instance_id": str(result["instance_id"])})  # B-R02 PRD #4
    return {"code": "OK", "data": result}


class ReceivablesBody(BaseModel):
    contract_id: int
    plan_id: int | None = None
    money: float = Field(gt=0)
    return_time: str | None = None
    return_type: int | None = None


@commerce_router.post("/receivables", status_code=201)
async def create_receivables(body: ReceivablesBody, session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    payload = body.model_dump()
    payload["return_time"] = _parse_dt(body.return_time)
    r = await crm.create_receivables(session, principal.tenant_id, actor_of(principal), payload)
    await session.commit()
    return {"code": "OK", "data": {"id": str(r.id), "money": float(r.money)}}


@commerce_router.get("/receivables")
async def list_receivables(contract_id: int | None = None,
                           session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    from modules.crm.models import CrmReceivables

    conds = [CrmReceivables.tenant_id == principal.tenant_id, CrmReceivables.deleted_at.is_(None)]
    if contract_id:
        conds.append(CrmReceivables.contract_id == contract_id)
    rows = (
        await session.execute(
            select(CrmReceivables).where(*conds).order_by(CrmReceivables.id.desc()).limit(200)
        )
    ).scalars().all()
    return {"code": "OK", "data": [
        {"id": str(r.id), "contract_id": str(r.contract_id), "plan_id": str(r.plan_id) if r.plan_id else None,
         "money": float(r.money), "return_time": r.return_time, "return_type": r.return_type,
         "check_status": r.check_status, "time": r.gmt_create_time}
        for r in rows
    ]}


@commerce_router.post("/receivables/{receivables_id}/submit")
async def submit_receivables(receivables_id: int, session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    from modules.crm.models import CrmReceivables

    r = (
        await session.execute(
            select(CrmReceivables).where(CrmReceivables.id == receivables_id,
                                         CrmReceivables.tenant_id == principal.tenant_id,
                                         CrmReceivables.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if r is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    if r.check_status == 1:
        raise HTTPException(status_code=422, detail={"code": "APPROVAL.INVALID", "errors": ["已提交审批中"]})
    try:
        result = await submit_approval(session, tenant_id=principal.tenant_id, biz_type="receivables",
                                       biz_id=receivables_id, submitter=actor_of(principal),
                                       base_version=r.version)
    except ApprovalError as exc:
        raise _appr_err(exc) from exc
    r.check_status = 1
    r.approval_instance_id = int(result["instance_id"])
    await session.commit()
    from ..trigger_bridge import dispatch_event

    await dispatch_event("approval.submitted", principal.tenant_id,
                         {"obj_type": "approval", "biz_type": "receivables",
                          "instance_id": str(result["instance_id"])})  # B-R02 PRD #4
    return {"code": "OK", "data": result}


class InvoiceBody(BaseModel):
    contract_id: int
    money: float = Field(gt=0)
    title: str | None = Field(default=None, max_length=255)
    tax_number: str | None = Field(default=None, max_length=64)


@commerce_router.post("/invoices", status_code=201)
async def create_invoice(body: InvoiceBody, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    inv = await crm.create_invoice(session, principal.tenant_id, actor_of(principal), body.model_dump())
    await session.commit()
    return {"code": "OK", "data": {"id": str(inv.id), "money": float(inv.money)}}


@commerce_router.get("/invoices")
async def list_invoices(session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    from modules.crm.models import CrmInvoice

    rows = (
        await session.execute(
            select(CrmInvoice).where(CrmInvoice.tenant_id == principal.tenant_id,
                                     CrmInvoice.deleted_at.is_(None))
            .order_by(CrmInvoice.id.desc()).limit(100)
        )
    ).scalars().all()
    return {"code": "OK", "data": [
        {"id": str(i.id), "contract_id": str(i.contract_id), "invoice_apply_number": i.invoice_apply_number,
         "money": float(i.money), "title": i.title, "tax_number": i.tax_number,
         "status": i.status, "time": i.gmt_create_time}
        for i in rows
    ]}


# ── I7：审批流配置（P62 审批组策略） ──────────────────────────────────────

class FlowNodeBody(BaseModel):
    node_type: str = Field(pattern="^(dept_manager|users_or|group_approval)$")
    resolver: dict = Field(default_factory=dict)
    sla_hours: int | None = Field(default=None, ge=1, le=720)


class FlowBody(BaseModel):
    nodes: list[FlowNodeBody] = Field(min_length=1, max_length=5)


def _require_tenant_admin(principal) -> None:
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "reason": "仅租户管理员可配置审批流"})


@router.get("/approvals/flows")
async def list_flows_route(session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """本租户已配置的审批流（P62 审批组策略）。"""
    _require_tenant_admin(principal)
    return {"code": "OK", "data": await list_flows(session, principal.tenant_id)}


@router.put("/approvals/flows/{biz_type}")
async def configure_flow_route(biz_type: str, body: FlowBody, session: AsyncSession = Depends(provide_session),
                               principal: PrincipalContext = Depends(require_principal)):
    """配置单据类型的审批流（可含集团审批节点：按管辖范围匹配 / 集团角色全员 / 指定人员）。

    在途实例已解析的节点不变更，未解析的后续节点按新配置解析（PRD §5.4）。"""
    _require_tenant_admin(principal)
    try:
        data = await configure_flow(session, principal.tenant_id, actor_of(principal), biz_type,
                                    [n.model_dump() for n in body.nodes])
        await session.commit()
    except ApprovalError as exc:
        raise _appr_err(exc) from exc
    return {"code": "OK", "data": data}
