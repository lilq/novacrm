"""投标域路由（I6；P26-P34 接口面）。

- 申请：发起（销售，撞单校验）/ 列表双视角 / 受理（负责人，商机自动进「投标中」）/ 分配 /
  提交审定（制作面）/ 审定（打回|同步；同步前须有审定报价）/ 递交（发起人——PRD §3.2 商机侧）/
  拒绝（负责人，必填理由）/ 撤回（发起人，仅受理前〔R22〕）
- 分册：三册保存（版本链；负责人保存即审定）/ 版本列表（P29 对比）/ 评论（PRD 5.10 规则 5）
- 报价：草稿 → 提交审定（创建人）→ 审定（负责人；global_forbidden 人工把关）→ 同步 CRM
- 文档：招标文件登记（purpose=tender 校验）/ 重解析 / 人工兜底确认（低置信闭环）
- 三库：资质/业绩/技术 CRUD（〔R43〕only_valid 引用视图）+ 模板 CRUD（负责人）
- 招标信息（P33）：CRUD + 节点倒计时（rules/ 提醒）
- 起草：分册 AI 起草（带引用，人工编辑后才成正式版本——PRD §5.10 AI 能力表）
- 解析：POST /bid/docs → file-worker 队列（LLM 抽取：项目/截止/资质/评分点/保证金）
"""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from infra.snowflake import new_id
from modules.bid import service as bid
from modules.bid.models import (BidDocSection, BidLedger, BidMember, BidRequest,
                                BidTemplate, Performance, Qualify, Quote, TechDoc,
                                TenderDoc, TenderingInfo)
from modules.identity.models import SysUser
from modules.identity.service import PrincipalContext, kb_tokens
from modules.kb.models import SysFile

from ..deps import actor_of, ensure_owner_visible, require_export_slot, require_principal

router = APIRouter(prefix="/bid", tags=["bid"])


async def _ff_bid_on(session: AsyncSession, principal: PrincipalContext) -> None:
    from modules.identity.service import is_flag_on
    if not await is_flag_on(principal.tenant_id, "ff_bid"):
        raise HTTPException(status_code=403, detail={"code": "BID.DISABLED",
                                                     "message": "投标行业包未开启（ff_bid），请管理员在设置页开启"})


def _bid_err(exc: bid.BidError) -> HTTPException:
    if isinstance(exc, bid.BidNotFound):
        return HTTPException(status_code=404, detail={"code": exc.code})
    if isinstance(exc, bid.BidPermError):
        return HTTPException(status_code=403, detail={"code": exc.code, "errors": exc.errors})
    status = 409 if exc.code in ("BID.STATE", "BID.REASON_REQUIRED", "BID.INVALID",
                                 "BID.QUOTE_NOT_APPROVED", "BID.COLLISION_PENDING") else 422
    return HTTPException(status_code=status, detail={"code": exc.code, "errors": exc.errors})


def _require_head(principal: PrincipalContext) -> None:
    if not bid.is_bid_head(principal):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "errors": ["仅投标部负责人/管理员可执行此操作（PRD §3.2）"]})


def _require_maker(principal: PrincipalContext, req: BidRequest) -> None:
    """制作面（分册/报价编辑）：负责人或**被分配**投标人员——发起销售的「本人发起」不含制作权。"""
    if not bid.can_edit_sections(principal, req):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "errors": ["仅被分配的投标人员可制作标书/报价（PRD §3.2）"]})


def _is_admin(principal: PrincipalContext) -> bool:
    """租户管理员面（tenant_admin 角色或全租户数据范围）——与 service.is_bid_head 的管理员口径一致。"""
    return "tenant_admin" in principal.roles or principal.data_scope == 3


def _require_lib_writer(principal: PrincipalContext) -> None:
    """三库编辑权限（PRD §5.10 规则 6「三库按租户共享、编辑权限管理员+被授权者」；被授权者=投标部负责人）。

    此前资质/业绩/技术的增改删没有任何校验——任何成员（含销售代表）都能改删公司资质库（I6 全量测试发现）。"""
    if not (_is_admin(principal) or "bid_head" in principal.roles):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "errors": ["三库编辑仅限管理员与投标部负责人（PRD §5.10 规则 6）"]})


def _can_deliver(principal: PrincipalContext, req: BidRequest) -> bool:
    """递交是**商机侧**动作（PRD §3.2）：发起人 / 租户管理员 / 销售经理；投标线（负责人/投标人员）只读。
    此前放行 is_bid_head（投标部负责人可代销售递交）却不含销售经理——与矩阵相反。"""
    return req.requester_id == principal.user_id or _is_admin(principal) or "sales_manager" in principal.roles


def _has_crm_write(principal: PrincipalContext) -> bool:
    perms = principal.permissions or {}
    return "*" in (perms.get("*") or []) or "*" in (perms.get("crm") or []) or "write" in (perms.get("crm") or [])


def _dto_req(r: BidRequest, principal: PrincipalContext | None = None) -> dict:
    return {"id": str(r.id), "opp_id": str(r.opp_id) if r.opp_id else None,
            "tender_name": r.tender_name, "tender_code": r.tender_code,
            "requester_id": str(r.requester_id), "requester_name": r.requester_name,
            "head_id": str(r.tender_dept_head_id) if r.tender_dept_head_id else None,
            "assignees": r.assignees or [], "required_time": r.required_time,
            "status": r.status, "reject_reason": r.reject_reason,
            "tender_extract": r.tender_extract, "parse_low_confidence": bool(r.parse_low_confidence),
            "time": r.gmt_create_time}


async def _resolve_names(session: AsyncSession, tenant_id: int, uids: set[int]) -> dict[int, str]:
    uids = {u for u in uids if u}
    if not uids:
        return {}
    rows = (await session.execute(select(SysUser.id, SysUser.realname).where(SysUser.id.in_(uids)))).all()
    return {u: (n or f"成员{u}") for u, n in rows}


async def _load_request(session: AsyncSession, principal: PrincipalContext, request_id: int,
                        *, for_view: bool = True) -> BidRequest:
    """取申请 + 查看面校验（IDOR：拒绝与不存在不可区分 404）。"""
    try:
        req = await bid.get_request(session, principal.tenant_id, request_id)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    if for_view and not bid.can_view_request(principal, req):
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    return req


# ── 申请（P26 双视角） ────────────────────────────────────────────────────

class RequestBody(BaseModel):
    opp_id: int
    tender_name: str = Field(min_length=2, max_length=255)
    tender_code: str | None = Field(default=None, max_length=128)
    required_time: datetime | None = None


@router.post("/requests", status_code=201)
async def create_request(body: RequestBody, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """销售发起投标申请（status=0 待受理；撞单待仲裁商机拒绝发起）。

    PRD §3.2：发起投标申请 = 租户管理员/销售经理/销售代表（**本人商机**），投标线不发起。
    此前不校验商机归属——任何成员可对他人商机挂申请，受理后还会把他人商机自动推进到「投标中」，
    并以「发起人」身份拿到该申请的分册/报价/文档查看权（I6 全量测试发现）。"""
    await _ff_bid_on(session, principal)
    if not _has_crm_write(principal):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "errors": ["发起投标申请需商机写权限（销售线/管理员；投标线不发起，PRD §3.2）"]})
    from modules.crm.models import CrmOpportunity
    opp = (await session.execute(select(CrmOpportunity).where(
        CrmOpportunity.id == body.opp_id, CrmOpportunity.tenant_id == principal.tenant_id,
        CrmOpportunity.deleted_at.is_(None)))).scalar_one_or_none()
    if opp is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    ensure_owner_visible(principal, opp.owner_user_id)  # 非本人商机：与「不存在」不可区分
    try:
        req = await bid.create_request(session, principal.tenant_id, actor_of(principal), body.model_dump())
        await session.commit()
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    except IntegrityError as exc:  # 并发双发：预检之间有窗口，唯一索引兜底 → 同样是可读的 409
        await session.rollback()
        raise _bid_err(bid.BidStateError("该商机已有进行中的投标申请（并发发起被在途唯一约束拦截）")) from exc
    return {"code": "OK", "data": _dto_req(req)}


@router.get("/requests")
async def list_requests(view: str = "all", status: int | None = None,
                        session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """申请列表。负责人/管理员 = 全量；其他角色 = 数据范围（本人发起 + 被分配，PRD §3.2）——
    此前 SQL 只按 requester 过滤，被分配的投标人员在「我的」视图看不到被分配项目。"""
    await _ff_bid_on(session, principal)
    conds = [BidRequest.tenant_id == principal.tenant_id, BidRequest.deleted_at.is_(None)]
    if status is not None:
        conds.append(BidRequest.status == status)
    rows = (await session.execute(
        select(BidRequest).where(*conds).order_by(BidRequest.id.desc()).limit(200))).scalars().all()
    if not bid.is_bid_head(principal):
        rows = [r for r in rows if bid.can_view_request(principal, r)]
    names = await _resolve_names(session, principal.tenant_id,
                                 {r.requester_id for r in rows} | {r.tender_dept_head_id for r in rows if r.tender_dept_head_id})
    data = []
    for r in rows:
        d = _dto_req(r)
        d["requester_name"] = names.get(r.requester_id, r.requester_name)
        if r.tender_dept_head_id:
            d["head_name"] = names.get(r.tender_dept_head_id)
        data.append(d)
    return {"code": "OK", "data": data}


@router.get("/requests/{request_id}")
async def get_request(request_id: int, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """申请详情（P27；分册最新版/报价可见过滤/文档列表/台账/可编辑标记）。"""
    await _ff_bid_on(session, principal)
    req = await _load_request(session, principal, request_id)
    sections = {}
    for st in (1, 2, 3):
        rows = (await session.execute(
            select(BidDocSection).where(
                BidDocSection.tenant_id == principal.tenant_id, BidDocSection.request_id == req.id,
                BidDocSection.section_type == st).order_by(BidDocSection.version.desc()).limit(5))).scalars().all()
        sections[str(st)] = [{"id": str(s.id), "version": s.version, "status": s.status,
                              "content": s.content, "citations": s.citations,
                              "creator_name": s.creator_name, "time": s.gmt_modified_time} for s in rows]
    quotes = []
    for q in (await session.execute(
            select(Quote).where(Quote.tenant_id == principal.tenant_id,
                                Quote.request_id == req.id).order_by(Quote.version.desc()))).scalars().all():
        if bid.quote_visible_to(principal, q):
            quotes.append({"id": str(q.id), "amount": float(q.amount), "version": q.version, "status": q.status,
                           "reviewer_name": q.reviewer_name, "reviewed_at": q.reviewed_at, "note": q.note,
                           "creator_name": q.creator_name})
    # 文档列表带文件名 + 解析状态（P26/P33：解析进度轮询）
    file_rows = (await session.execute(
        select(TenderDoc, SysFile)
        .join(SysFile, SysFile.id == TenderDoc.file_id)
        .where(TenderDoc.tenant_id == principal.tenant_id, TenderDoc.request_id == req.id)
        .order_by(TenderDoc.id.desc()))).all()
    docs = [{"id": str(td.id), "file_id": str(td.file_id), "type": td.type,
             "file_name": sf.file_name, "parse_status": td.parse_status,
             "parse_detail": td.parse_detail, "time": td.gmt_create_time} for td, sf in file_rows]
    members = await _resolve_names(session, principal.tenant_id,
                                   {int(a.get("user_id") or 0) for a in (req.assignees or [])})
    data = _dto_req(req)
    data.update({"sections": sections, "quotes": quotes, "docs": docs,
                 "assignee_names": members,
                 "can_head": bid.is_bid_head(principal),
                 "can_edit": bid.can_edit_sections(principal, req),
                 "is_requester": req.requester_id == principal.user_id,
                 "can_deliver": _can_deliver(principal, req)})
    return {"code": "OK", "data": data}


class AcceptBody(BaseModel):
    head_id: int | None = None


@router.post("/requests/{request_id}/accept")
async def accept_request(request_id: int, body: AcceptBody,
                         session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """受理（0→1，负责人；商机自动进入「投标中」——ADR-030 投标申请驱动）。"""
    await _ff_bid_on(session, principal)
    _require_head(principal)
    try:
        req = await _load_request(session, principal, request_id, for_view=False)
        req = await bid.accept_request(session, principal.tenant_id, actor_of(principal),
                                       req, body.head_id or principal.user_id)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    from ..trigger_bridge import dispatch_event

    await dispatch_event("bid.request.accepted", principal.tenant_id,
                         {"obj_type": "bid_request", "obj_id": int(req.id),
                          "opp_id": int(req.opp_id or 0)})  # B-R02 PRD #14
    return {"code": "OK", "data": _dto_req(req)}


class AssignBody(BaseModel):
    members: list[dict] = Field(max_length=20)  # [{user_id, name?, lead?}]


@router.post("/requests/{request_id}/assign")
async def assign_members(request_id: int, body: AssignBody,
                         session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """分配投标人员（负责人；人岗映射 PRD §3.2）。"""
    await _ff_bid_on(session, principal)
    _require_head(principal)
    try:
        req = await _load_request(session, principal, request_id, for_view=False)
        if not body.members:
            raise bid.BidError("至少分配一名投标人员")
        await _require_active_members(session, principal, [m.get("user_id") for m in body.members])
        rows = await bid.assign_members(session, principal.tenant_id, actor_of(principal),
                                        req, body.members)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"members": req.assignees}}


@router.post("/requests/{request_id}/submit")
async def submit_request(request_id: int, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """提交审定（1→2，制作面：被分配投标人员/负责人）。"""
    await _ff_bid_on(session, principal)
    try:
        req = await _load_request(session, principal, request_id)
        _require_maker(principal, req)
        req = await bid.submit_for_review(session, principal.tenant_id, actor_of(principal), req)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": _dto_req(req)}


class DecideBody(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str | None = Field(default=None, max_length=400)


@router.post("/requests/{request_id}/decide")
async def decide_request(request_id: int, body: DecideBody,
                         session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """审定（2→1 打回带理由 / 2→3 同步 CRM；须有审定报价；global_forbidden 人工把关）。"""
    await _ff_bid_on(session, principal)
    _require_head(principal)
    try:
        req = await _load_request(session, principal, request_id, for_view=False)
        req = await bid.decide_review(session, principal.tenant_id, actor_of(principal),
                                      req, body.decision, body.reason)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": _dto_req(req)}


@router.post("/requests/{request_id}/deliver")
async def deliver_request(request_id: int, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """递交（3→4）。PRD §3.2：递交属**商机侧**动作——发起人/管理员/销售经理；投标线只读。"""
    await _ff_bid_on(session, principal)
    try:
        req = await _load_request(session, principal, request_id)
        if not _can_deliver(principal, req):
            raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                         "errors": ["递交属商机侧动作：仅申请发起人/销售经理/管理员可执行（投标线只读，PRD §3.2）"]})
        req = await bid.deliver(session, principal.tenant_id, actor_of(principal), req)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": _dto_req(req)}


class RejectBody(BaseModel):
    target: int = Field(ge=20, le=21)
    reason: str | None = Field(default=None, max_length=400)


@router.post("/requests/{request_id}/close")
async def close_request(request_id: int, body: RejectBody,
                        session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """拒绝受理（0→20 负责人，必填理由）/ 撤回（0→21 发起人，仅受理前〔R22〕）。"""
    await _ff_bid_on(session, principal)
    try:
        req = await _load_request(session, principal, request_id)
        if int(body.target) == 20:
            _require_head(principal)
        elif req.requester_id != principal.user_id:
            raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": ["仅发起人可撤回"]})
        req = await bid.close_request(session, principal.tenant_id, actor_of(principal),
                                      req, int(body.target), body.reason)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": _dto_req(req)}


# ── 分册（P28/P29） ──────────────────────────────────────────────────────

class SectionBody(BaseModel):
    section_type: int = Field(ge=1, le=3)
    content: str = Field(min_length=1, max_length=200_000)
    citations: list[dict] | None = None
    status: int = Field(default=0, ge=0, le=1)


@router.post("/requests/{request_id}/sections")
async def save_section(request_id: int, body: SectionBody,
                       session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """分册保存（追加版本）。负责人保存即审定（status=1）；投标人员保存为草稿。"""
    await _ff_bid_on(session, principal)
    try:
        req = await _load_request(session, principal, request_id)
        _require_maker(principal, req)
        eff_status = body.status if bid.is_bid_head(principal) else 0
        row = await bid.save_section(session, principal.tenant_id, actor_of(principal),
                                     req, body.section_type, body.content, body.citations, eff_status)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id), "version": row.version,
                                   "section_type": row.section_type, "status": row.status}}


@router.get("/requests/{request_id}/sections/{section_type}")
async def section_versions(request_id: int, section_type: int,
                           session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """分册全版本链（P29 版本对比）。"""
    await _ff_bid_on(session, principal)
    req = await _load_request(session, principal, request_id)
    if section_type not in bid.SECTION_NAMES:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["非法分册类型"]})
    rows = (await session.execute(
        select(BidDocSection).where(
            BidDocSection.tenant_id == principal.tenant_id, BidDocSection.request_id == request_id,
            BidDocSection.section_type == section_type).order_by(BidDocSection.version.desc()))).scalars().all()
    return {"code": "OK", "data": [{"id": str(r.id), "version": r.version, "status": r.status,
                                    "content": r.content, "citations": r.citations,
                                    "creator_name": r.creator_name, "time": r.gmt_modified_time}
                                   for r in rows]}


class DraftSectionBody(BaseModel):
    section_type: int = Field(ge=1, le=3)


@router.post("/requests/{request_id}/sections/draft")
async def draft_section(request_id: int, body: DraftSectionBody,
                        session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """分册 AI 起草（PRD §5.10 AI 能力表）：带引用返回**草稿文本**，不落库——
    人审核编辑后经 POST /sections 保存才成正式版本；〔R43〕资信标自动排除过期/将过期资质。"""
    await _ff_bid_on(session, principal)
    from ..deps import ensure_ai_live

    await ensure_ai_live(principal)
    req = await _load_request(session, principal, request_id)
    _require_maker(principal, req)
    from modules.bid.draft import DraftUnavailable, draft_section as _draft
    from infra.llm_gateway import LlmUnavailable, LocalPoolFull
    from ai.skill_registry import try_resolve_skill

    _spec = await try_resolve_skill(session, principal.tenant_id, "bid.draft_section",
                                    agent_id="a5_bid")
    try:
        out = await _draft(session, principal.tenant_id, req, body.section_type,
                           caller_tokens=kb_tokens(principal),
                           skill_version=_spec.version if _spec else "unknown",
                           skill_data_class=_spec.max_data_class if _spec else None)
    except (LlmUnavailable, DraftUnavailable) as exc:
        raise HTTPException(status_code=503, detail={"code": "LLM.UNAVAILABLE", "message": str(exc)}) from exc
    except LocalPoolFull as exc:
        raise HTTPException(status_code=429, detail={"code": "QUEUE.FULL", "message": str(exc)},
                            headers={"Retry-After": "30"}) from exc
    return {"code": "OK", "data": out}


class CommentBody(BaseModel):
    content: str = Field(min_length=1, max_length=1000)
    section_id: str | None = Field(default=None, max_length=32)


@router.post("/requests/{request_id}/pipeline/draft")
async def pipeline_draft(request_id: int, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """C-R03 多轮起草管道（pydantic-graph：起草→要求逐条对齐→废标风险→打回一次）。

    写限草稿区〔R16〕：产物落 kb_pipeline_run，**不落正式分册**——人经 POST /sections 保存
    （审定=人工，bid_doc.approve 在 global_forbidden）。
    P2-08 / §7.12 异步化：API 只做素材组装 + 入队即返（run_key 幂等键；taskiq file-worker
    执行多轮 LLM 管道）——长任务不再占用 API worker、不再有网关超时风险。断点续跑保留：
    同 run_key 重入不重跑已完成节点；前端经 GET /pipeline/status 轮询产物。"""
    await _ff_bid_on(session, principal)
    from ..deps import ensure_ai_live

    await ensure_ai_live(principal)
    req = await _load_request(session, principal, request_id)
    _require_maker(principal, req)
    from modules.bid.pipeline import PIPELINE_KIND
    from ai.skill_registry import try_resolve_skill

    _spec = await try_resolve_skill(session, principal.tenant_id, "bid.draft_section",
                                    agent_id="a5_bid")
    skill_body = _spec.body if _spec else None
    # 素材组装（确定性查询）：招标抽取的要求/评分标准 + 三库条目（资质/业绩/技术——I6 同源）
    extract = getattr(req, "extract_json", None) or {}
    requirements = ([str(r) for r in (extract.get("requirements") or extract.get("qualifications") or [])][:20]
                    or [str(extract.get("project_name") or "按招标文件要求逐条响应")])
    criteria = [str(c) for c in (extract.get("score_points") or [])][:15]
    sources: list[dict] = []
    try:
        quals = await bid.list_library(session, principal.tenant_id, "qualify", only_valid=True, limit=15)
        perfs = await bid.list_library(session, principal.tenant_id, "performance", limit=10)
        techs = await bid.list_library(session, principal.tenant_id, "tech", limit=10)
        for q in quals:
            sources.append({"title": f"资质：{q.name}", "text": f"{q.name}（{q.cert_type or '资质'}"
                            f"{'/' + q.cert_level if q.cert_level else ''}，有效期至 {q.expired_at:%Y-%m-%d}）"})
        for p in perfs:
            sources.append({"title": f"业绩：{p.name}", "text": f"{p.name}（合同额 {p.contract_amount or '—'}，"
                            f"{p.completed_at:%Y-%m} 完成）" if p.completed_at else p.name})
        for d in techs:
            sources.append({"title": f"技术：{d.title}", "text": (d.summary or d.title)[:1500]})
    except Exception:  # 三库不可用 → 仅招标要求为素材（起草引用校验会如实标注无来源）
        sources = []
    run_key = f"bid_request:{request_id}"
    from worker.main import run_bid_pipeline_task

    await run_bid_pipeline_task.kiq(
        tenant_id=principal.tenant_id, request_id=request_id, run_key=run_key,
        materials={"requirements": requirements, "criteria": criteria, "sources": sources},
        skill_body=skill_body,
        skill_version=_spec.version if _spec else "unknown",
        skill_data_class=_spec.max_data_class if _spec else None,
        person=[principal.user_id, principal.realname or f"成员{principal.user_id}"])
    await session.commit()
    return {"code": "OK", "data": {"kind": PIPELINE_KIND, "run_key": run_key, "status": "queued",
                                   "ai_generated": True, "poll": f"/bid/requests/{request_id}/pipeline/status",
                                   "note": "管道已入队异步执行（file-worker）——轮询 status 取产物；"
                                           "重入按断点续跑（不重跑已完成节点）；审定由人（正式保存仍走 POST /sections）"}}


@router.get("/requests/{request_id}/pipeline/status")
async def pipeline_status(request_id: int, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """P2-08 配套：起草管道进度/产物轮询（草稿区 kb_pipeline_run 聚合）。

    done = finalize 产物在库（sections 齐）；否则 running（返回已完成节点清单——前端展示进度）。"""
    await _ff_bid_on(session, principal)
    from sqlalchemy import text as _t

    run_key = f"bid_request:{request_id}"
    rows = (await session.execute(_t(
        "SELECT node, seq, status, output, error, gmt_create_time FROM kb_pipeline_run "
        "WHERE tenant_id = :t AND run_key = :rk AND deleted_at IS NULL ORDER BY id"),
        {"t": principal.tenant_id, "rk": run_key})).mappings().all()
    nodes = [{"node": r["node"], "seq": r["seq"], "status": r["status"],
              "error": r["error"], "time": str(r["gmt_create_time"])} for r in rows]
    final: dict | None = None
    for r in rows:
        out = r["output"] or {}
        if r["node"] == "rewrite" and out.get("sections"):
            final = {"sections": out["sections"], "align_matrix": None, "risk_list": None,
                     "defects": [], "rewritten": True}
        elif r["node"] == "draft" and out.get("sections") and final is None:
            final = {"sections": out["sections"], "align_matrix": None, "risk_list": None,
                     "defects": [], "rewritten": False}
        if final is not None:
            if r["node"] == "align" and out.get("align_matrix"):
                final["align_matrix"] = out["align_matrix"]
            if r["node"] == "risk" and out.get("risk_list"):
                final["risk_list"] = out["risk_list"]
            if r["node"] == "gate" and out.get("defects"):
                final["defects"] = out["defects"]
    ok_nodes = sum(1 for n in nodes if n.get("status") == "ok")
    progress = round(min(1.0, ok_nodes / 6), 2)  # 六节点：draft/align/risk/gate/rewrite/finalize
    if final and final.get("sections"):
        return {"code": "OK", "data": {"run_key": run_key, "status": "done", "nodes": nodes,
                                       "progress": 1.0, "resumable": False, "ai_generated": True,
                                       "note": "草稿区产物——审定由人（正式保存仍走 POST /sections）", **final}}
    return {"code": "OK", "data": {"run_key": run_key,
                                   "status": "running" if nodes else "queued",
                                   "nodes": nodes, "progress": progress, "resumable": True,
                                   "note": "管道执行中（file-worker）——稍后再轮询；失败可 resume 断点续跑"}}


@router.post("/requests/{request_id}/pipeline/resume")
async def pipeline_resume(request_id: int, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """断点续跑（V3-P1-1）：同 run_key 重新入队，已完成节点由管道幂等跳过。"""
    return await pipeline_draft(request_id, session, principal)


class SemanticDiffBody(BaseModel):
    old_text: str = Field(min_length=1, max_length=20000)
    new_text: str = Field(min_length=1, max_length=20000)


@router.post("/sections/semantic-diff")
async def semantic_diff(body: SemanticDiffBody, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """C-R07 版本语义差异：结构化 diff（difflib 确定性——差异召回基线的算法部分）+ LLM 影响归纳。

    只读返回（审定仍由人）；关键条款被删的 hard 预警由代码兜底（不依赖模型找全）。"""
    await _ff_bid_on(session, principal)
    from ..deps import ensure_ai_live

    await ensure_ai_live(principal)
    from infra.llm_gateway import LlmUnavailable
    from modules.bid import semantic_diff as sd

    from ai.skill_registry import try_resolve_skill

    _spec = await try_resolve_skill(session, principal.tenant_id, "semantic.diff",
                                    agent_id="a5_bid")
    skill_body = _spec.body if _spec else None
    try:
        out = await sd.impact_summary(body.old_text, body.new_text, tenant_id=principal.tenant_id,
                                      skill_body=skill_body,
                                      skill_version=_spec.version if _spec else "unknown",
                                      skill_data_class=_spec.max_data_class if _spec else None)
    except LlmUnavailable as exc:
        # LLM 不可用：结构化 diff 是确定性产物——照给，影响归纳降级显式（不静默）
        out = {"diff": sd.structural_diff(body.old_text, body.new_text), "impacts": [],
               "removed_clauses": sorted(sd._clause_ids(body.old_text) - sd._clause_ids(body.new_text)),
               "degraded": True, "model": None}
        out["note"] = "影响归纳不可用（LLM 不可达）——结构化差异仍完整返回"
    return {"code": "OK", "data": {"ai_generated": not out.get("degraded", False), **out}}


class QuoteHintBody(BaseModel):
    estimate_amount: float | None = Field(default=None, ge=0)


@router.post("/requests/{request_id}/quote-hint")
async def quote_hint_api(request_id: int, body: QuoteHintBody | None = None,
                         session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """C-R03 报价测算（算术由代码做——历史报价分位区间；LLM 只解读不产数字；审定=quote.approve 人工）。"""
    await _ff_bid_on(session, principal)
    from ..deps import ensure_ai_live

    await ensure_ai_live(principal)
    req = await _load_request(session, principal, request_id)
    _require_maker(principal, req)
    from modules.bid.quote_hint import quote_hint as _hint
    from ai.skill_registry import try_resolve_skill

    _spec = await try_resolve_skill(session, principal.tenant_id, "bid.quote_hint",
                                    agent_id="a5_bid")
    estimate = (body.estimate_amount if body and body.estimate_amount is not None
                else getattr(req, "estimate_amount", None))
    out = await _hint(session, principal.tenant_id, estimate_amount=estimate,
                      project_name=getattr(req, "project_name", None) or f"投标申请#{request_id}",
                      person=(principal.user_id, principal.realname or f"成员{principal.user_id}"),
                      skill_body=_spec.body if _spec else None,
                      skill_version=_spec.version if _spec else "unknown",
                      skill_data_class=_spec.max_data_class if _spec else None)
    await session.commit()
    return {"code": "OK", "data": {"ai_generated": bool(out.get("ok")), **out}}


@router.post("/requests/{request_id}/comments", status_code=201)
async def add_comment(request_id: int, body: CommentBody,
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """分册/标书评论（PRD 5.10 规则 5「版本快照 + 权限内编辑 + 评论」）。

    评论落商机时间线（crm_activity category=bid_comment，related_ids 指回申请/分册版本）——
    TECH §4.4 十一表无评论表，评论属通用流水（TECH §4.3 crm_status_history 同思路）。
    """
    await _ff_bid_on(session, principal)
    from modules.crm.models import CrmActivity
    req = await _load_request(session, principal, request_id)
    uid, uname = actor_of(principal)
    act = CrmActivity(id=new_id(), tenant_id=principal.tenant_id, activity_type=3,
                      activity_type_id=req.opp_id or 0, category="bid_comment",
                      content=body.content[:1000],
                      related_ids={"request_id": str(req.id), "section_id": body.section_id},
                      creator_id=uid, creator_name=uname, gmt_create_time=datetime.now(UTC))
    session.add(act)
    await session.commit()
    return {"code": "OK", "data": {"id": str(act.id)}}


@router.get("/requests/{request_id}/comments")
async def list_comments(request_id: int, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """标书评论列表（时间倒序）。"""
    await _ff_bid_on(session, principal)
    from sqlalchemy import cast
    from sqlalchemy.dialects.postgresql import JSONB

    from modules.crm.models import CrmActivity
    req = await _load_request(session, principal, request_id)
    rows = (await session.execute(
        select(CrmActivity).where(
            CrmActivity.tenant_id == principal.tenant_id, CrmActivity.category == "bid_comment",
            cast(CrmActivity.related_ids, JSONB)["request_id"].astext == str(req.id))
        .order_by(CrmActivity.id.desc()).limit(100))).scalars().all()
    return {"code": "OK", "data": [{"id": str(a.id), "content": a.content,
                                    "creator_name": a.creator_name, "time": a.gmt_create_time,
                                    "section_id": (a.related_ids or {}).get("section_id")}
                                   for a in rows]}


# ── 报价（P30；审定 global_forbidden 人工把关） ──────────────────────────

class QuoteBody(BaseModel):
    # numeric(18,2)：整数位至多 16 位——不设上限时超大金额触发 DB 溢出错误变 500
    amount: float = Field(gt=0, le=9_999_999_999_999_999)
    note: str | None = Field(default=None, max_length=400)


@router.post("/requests/{request_id}/quotes", status_code=201)
async def save_quote(request_id: int, body: QuoteBody,
                     session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """投标人员录入报价（新版本草稿；制作面权限）。"""
    await _ff_bid_on(session, principal)
    try:
        req = await _load_request(session, principal, request_id)
        _require_maker(principal, req)
        q = await bid.save_quote(session, principal.tenant_id, actor_of(principal),
                                 req, body.amount, body.note)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": str(q.id), "amount": float(q.amount), "version": q.version, "status": q.status}}


@router.post("/quotes/{quote_id}/submit")
async def submit_quote(quote_id: int, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """提交报价待审（0→1；报价创建人本人——此前任何同租户成员可提交他人报价）。"""
    await _ff_bid_on(session, principal)
    q = (await session.execute(select(Quote).where(
        Quote.id == quote_id, Quote.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if q is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    try:
        q = await bid.submit_quote(session, principal.tenant_id, actor_of(principal), q)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": str(q.id), "status": q.status}}


@router.post("/quotes/{quote_id}/review")
async def review_quote(quote_id: int, body: DecideBody,
                       session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """报价审定（负责人；1→2 已审定 / 1→0 打回）。〔R16〕人工把关点不可被 AI 放宽。"""
    await _ff_bid_on(session, principal)
    _require_head(principal)
    q = (await session.execute(select(Quote).where(
        Quote.id == quote_id, Quote.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if q is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    try:
        q = await bid.review_quote(session, principal.tenant_id, actor_of(principal),
                                   q, body.decision, body.reason)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": str(q.id), "status": q.status}}


# ── 招标文件登记 + 解析（file-worker 队列） ──────────────────────────────

async def _load_doc(session: AsyncSession, principal: PrincipalContext, doc_id: int) -> TenderDoc:
    """取招标文档 + 行级可见性（挂接申请的随申请查看面；未挂接的为 P33 公共招标文档，全租户可见）。"""
    td = (await session.execute(select(TenderDoc).where(
        TenderDoc.id == doc_id, TenderDoc.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if td is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    if td.request_id:
        req = await _load_request(session, principal, td.request_id)
        if not bid.can_view_request(principal, req):
            raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    return td


async def _require_active_members(session: AsyncSession, principal: PrincipalContext, uids: list) -> None:
    """分配对象必须是本租户在职成员。此前 user_id 任意整数直达 int()：非数字 → 500，
    他租户成员 id 也会被登记为「投标人员」（I6 全量测试发现）。"""
    from modules.identity.models import SysMembership

    bad = [u for u in uids if not str(u or "").isdigit()]
    if bad:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID",
                                                     "errors": [f"user_id 非法：{bad}（须为数字 ID）"]})
    wanted = {int(u) for u in uids if str(u or "").isdigit()}
    rows = (await session.execute(
        select(SysMembership.user_id).where(
            SysMembership.tenant_id == principal.tenant_id, SysMembership.status == 1,
            SysMembership.deleted_at.is_(None), SysMembership.user_id.in_(wanted)))).scalars().all()
    missing = sorted(wanted - set(rows))
    if missing:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID",
                                                     "errors": [f"以下成员不在本租户或已禁用/离职：{missing}"]})


class DocBody(BaseModel):
    file_id: str = Field(min_length=1, max_length=32)
    type: int = Field(default=1, ge=1, le=3)
    request_id: str | None = Field(default=None, max_length=32)


@router.post("/docs", status_code=201)
async def register_doc(body: DocBody, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """登记已上传文件为招标文档（file_id 来自 POST /files purpose=tender）→ 触发解析。

    此前 file_id 直取 int（非数字 → 500）且不校验用途/隔离区——恶意文件经此绕过闸门直达解析链。
    """
    await _ff_bid_on(session, principal)
    from modules.kb.models import SysFile
    if not body.file_id.isdigit():
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["file_id 非法（数字 ID 字符串）"]})
    f = (await session.execute(select(SysFile).where(
        SysFile.id == int(body.file_id), SysFile.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if f is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    if f.purpose != "tender":
        raise HTTPException(status_code=422, detail={
            "code": "COMMON.INVALID", "errors": [f"文件 purpose={f.purpose} ≠ tender（请在投标文件入口上传）"]})
    if f.quarantined:
        raise HTTPException(status_code=403, detail={"code": "FILE.QUARANTINED",
                                                     "errors": ["隔离区文件不可解析（安全闸门）"]})
    req = None
    if body.request_id:
        if not body.request_id.isdigit():
            raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["request_id 非法"]})
        req = await _load_request(session, principal, int(body.request_id))
    uid, uname = actor_of(principal)
    row = await bid.register_doc(session, principal.tenant_id, (uid, uname), req, f, body.type)
    # 先提交再入队：任务体要读 tender_doc 行——此前 kiq 在 commit 之前，file-worker 抢在提交前取到
    # 任务即「tender_doc 不存在」，文档永久停在「解析中」且无重试（文件模块已修同类问题，此处漏改）
    await session.commit()
    from worker.main import parse_bid_doc

    from .files import _queue_down, _try_enqueue
    if not await _try_enqueue(parse_bid_doc.kiq(principal.tenant_id, str(row.id))):
        row.parse_status = bid.PARSE_FAILED
        row.parse_detail = {**(row.parse_detail or {}), "reason": "任务入队失败（队列不可用）"}
        await session.commit()
        raise _queue_down()
    return {"code": "OK", "data": {"id": str(row.id), "file_id": str(body.file_id), "type": body.type,
                                   "parse_status": row.parse_status}}


@router.get("/docs/{doc_id}")
async def get_doc(doc_id: int, session: AsyncSession = Depends(provide_session),
                  principal: PrincipalContext = Depends(require_principal)):
    """单文档解析状态（P26 解析进度轮询）。行级可见性随所属申请（PRD §5.10 规则 6：
    被分配的投标人员可见其被分配项目的招标信息；非相关成员按 ID 读不到——拒绝与不存在不可区分）。"""
    await _ff_bid_on(session, principal)
    td = await _load_doc(session, principal, doc_id)
    return {"code": "OK", "data": {"id": str(td.id), "request_id": str(td.request_id) if td.request_id else None,
                                   "file_id": str(td.file_id), "parse_status": td.parse_status,
                                   "parse_detail": td.parse_detail}}


@router.post("/docs/{doc_id}/reparse")
async def reparse_doc(doc_id: int, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """重新解析（解析失败/人工兜底后重新上传了更清晰文件时）。

    制作面动作（消耗 LLM/OCR）：挂接申请的须为被分配人/负责人；未挂接的限上传人/投标线/管理员。
    此前不校验可见性——任何成员可按 ID 读他人项目的抽取结果并反复触发重解析（I6 全量测试发现）。"""
    await _ff_bid_on(session, principal)
    td = await _load_doc(session, principal, doc_id)
    if td.request_id:
        req = await _load_request(session, principal, td.request_id)
        _require_maker(principal, req)
    elif not (_is_admin(principal) or "bid_head" in principal.roles
              or td.creator_id == principal.user_id):
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    if td.parse_status == 1:
        raise HTTPException(status_code=409, detail={"code": "BID.STATE",
                                                     "errors": ["文档正在解析中，请等待本轮解析结束"]})
    td.parse_status = 1
    td.parse_detail = {**(td.parse_detail or {}), "reparse_at": datetime.now(UTC).isoformat()}
    session.add(td)
    await session.commit()  # 先提交再入队（同 register_doc：任务体读的是已提交的行）
    from worker.main import parse_bid_doc

    from .files import _queue_down, _try_enqueue
    if not await _try_enqueue(parse_bid_doc.kiq(principal.tenant_id, str(td.id))):
        td.parse_status = bid.PARSE_FAILED
        await session.commit()
        raise _queue_down()
    return {"code": "OK", "data": {"id": str(td.id), "parse_status": 1}}


class ExtractConfirmBody(BaseModel):
    """人工兜底确认（P26 验收：扫描件 OCR 置信低 → 人工兜底队列的闭环动作）。"""

    project_name: str | None = Field(default=None, max_length=255)
    deadline: datetime | None = None
    qualifications: list[str] | None = None
    score_points: list[str] | None = None
    earnest_money: float | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=400)


@router.post("/requests/{request_id}/extract/confirm")
async def confirm_extract(request_id: int, body: ExtractConfirmBody,
                          session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """人工确认/修正抽取结果：覆写 tender_extract + 清低置信标记（制作面/负责人）。

    节点字段回填商机：预计投标时间（estimate_bid_date）为空时以人工确认的截止时间回填。
    """
    await _ff_bid_on(session, principal)
    req = await _load_request(session, principal, request_id)
    if not (bid.is_bid_head(principal) or bid.can_edit_sections(principal, req)):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": ["仅投标线成员可确认抽取结果"]})
    extract = dict(req.tender_extract or {})
    extract.update({"human_review": False, "human_confirmed": True, "reviewer": principal.realname,
                    "reviewed_at": datetime.now(UTC).isoformat(),
                    "project_name": body.project_name or extract.get("project_name"),
                    "deadline": body.deadline.isoformat() if body.deadline else extract.get("deadline"),
                    "qualifications": body.qualifications if body.qualifications is not None else extract.get("qualifications"),
                    "score_points": body.score_points if body.score_points is not None else extract.get("score_points"),
                    "earnest_money": body.earnest_money if body.earnest_money is not None else extract.get("earnest_money")})
    if body.note:
        extract["review_note"] = body.note[:400]
    req.tender_extract = extract
    req.parse_low_confidence = 0  # 人工确认后清除低置信标记
    req.gmt_modify_time = datetime.now(UTC)
    # 回填商机（预计投标时间空缺时）。被分配的投标人员对关联商机「业务信息只读」（PRD §5.10 规则 6），
    # 只有对该商机有写权限的人（负责人/经理/管理员）确认时才回填，否则只落抽取结果。
    if body.deadline and req.opp_id:
        from modules.crm.models import CrmOpportunity
        opp = (await session.execute(select(CrmOpportunity).where(
            CrmOpportunity.id == req.opp_id, CrmOpportunity.tenant_id == principal.tenant_id))).scalar_one_or_none()
        may_write_opp = opp is not None and (
            principal.data_scope != 1 or opp.owner_user_id in (None, principal.user_id))
        if opp is not None and opp.estimate_bid_date is None and may_write_opp:
            opp.estimate_bid_date = body.deadline
            session.add(opp)
    await bid._audit(session, principal.tenant_id, actor_of(principal), "bid.extract.confirm",
                     req.id, {}, {"low_confidence_cleared": True})
    await session.commit()
    return {"code": "OK", "data": _dto_req(req)}


# ── 三库（P32） ──────────────────────────────────────────────────────────

class QualifyBody(BaseModel):
    qtype: int = Field(default=1, ge=1, le=2)
    name: str = Field(min_length=1, max_length=255)
    position: str | None = Field(default=None, max_length=128)
    cert_type: str | None = Field(default=None, max_length=128)
    cert_level: str | None = Field(default=None, max_length=64)
    issuer: str | None = Field(default=None, max_length=255)
    cert_no: str | None = Field(default=None, max_length=128)
    expired_at: datetime
    file_id: int | None = None


def _audit_lib(session: AsyncSession, principal: PrincipalContext, action: str,
               target_type: str, row_id, after: dict) -> None:
    from modules.identity.models import SysAuditLog
    session.add(SysAuditLog(id=new_id(), tenant_id=principal.tenant_id, category="BID", actor_type=1,
                            actor_id=principal.user_id, actor_name=principal.realname, action=action,
                            target_type=target_type, target_id=str(row_id), before=None, after=after))


@router.post("/qualify", status_code=201)
async def create_qualify(body: QualifyBody, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """资质录入。"""
    await _ff_bid_on(session, principal)
    _require_lib_writer(principal)
    uid, uname = actor_of(principal)
    row = Qualify(id=new_id(), tenant_id=principal.tenant_id, **body.model_dump(),
                  creator_id=uid, creator_name=uname,
                  gmt_create_time=datetime.now(UTC), gmt_modify_time=datetime.now(UTC))
    session.add(row)
    _audit_lib(session, principal, "bid.qualify.create", "crm_qualify", row.id, {"name": row.name})
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


class QualifyPatch(BaseModel):
    qtype: int | None = Field(default=None, ge=1, le=2)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    position: str | None = Field(default=None, max_length=128)
    cert_type: str | None = Field(default=None, max_length=128)
    cert_level: str | None = Field(default=None, max_length=64)
    issuer: str | None = Field(default=None, max_length=255)
    cert_no: str | None = Field(default=None, max_length=128)
    expired_at: datetime | None = None
    status: int | None = Field(default=None, ge=1, le=2)


async def _load_lib_row(session: AsyncSession, model, row_id: int, principal: PrincipalContext):
    row = (await session.execute(select(model).where(
        model.id == row_id, model.tenant_id == principal.tenant_id,
        model.deleted_at.is_(None)))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    return row


@router.patch("/qualify/{row_id}")
async def patch_qualify(row_id: int, body: QualifyPatch,
                        session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """资质编辑（复审换证更新有效期等）。"""
    await _ff_bid_on(session, principal)
    _require_lib_writer(principal)
    row = await _load_lib_row(session, Qualify, row_id, principal)
    payload = body.model_dump(exclude_unset=True, exclude_none=True)
    for k, v in payload.items():
        setattr(row, k, v)
    row.modifier_id, row.modifier_name = actor_of(principal)
    row.gmt_modify_time = datetime.now(UTC)
    _audit_lib(session, principal, "bid.qualify.update", "crm_qualify", row.id, payload)
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


@router.delete("/qualify/{row_id}")
async def delete_qualify(row_id: int, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """资质删除（软删）。"""
    await _ff_bid_on(session, principal)
    _require_lib_writer(principal)
    row = await _load_lib_row(session, Qualify, row_id, principal)
    row.deleted_at = datetime.now(UTC)
    row.modifier_id, row.modifier_name = actor_of(principal)
    _audit_lib(session, principal, "bid.qualify.delete", "crm_qualify", row.id, {"name": row.name})
    await session.commit()
    return {"code": "OK", "data": {"deleted": True}}


@router.get("/qualify")
async def list_qualify(only_valid: bool = False, keyword: str | None = None,
                       session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """资质列表（only_valid=true 供 AI 引用——〔R43〕过期不可见）。"""
    await _ff_bid_on(session, principal)
    rows = await bid.list_library(session, principal.tenant_id, "qualify",
                                  only_valid=only_valid, keyword=keyword)
    now = datetime.now(UTC)
    return {"code": "OK", "data": [{
        "id": str(r.id), "qtype": r.qtype, "name": r.name, "position": r.position,
        "cert_type": r.cert_type, "cert_level": r.cert_level, "issuer": r.issuer,
        "cert_no": r.cert_no, "expired_at": r.expired_at, "file_id": str(r.file_id) if r.file_id else None,
        "valid": bid.qualify_visible(r, now), "warn_level": bid.qualify_warn_level(r, now),
        "status": r.status,
    } for r in rows]}


class PerformanceBody(BaseModel):
    project_name: str = Field(min_length=1, max_length=255)
    customer_name: str | None = Field(default=None, max_length=255)
    contract_amount: float | None = Field(default=None, ge=0)
    area: float | None = None
    height: float | None = None
    span: float | None = None
    sign_date: datetime | None = None
    complete_date: datetime | None = None
    role: str | None = Field(default=None, max_length=32)
    awards: list[str] | None = None


@router.post("/performance", status_code=201)
async def create_performance(body: PerformanceBody,
                             session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    """业绩录入。"""
    await _ff_bid_on(session, principal)
    _require_lib_writer(principal)
    uid, uname = actor_of(principal)
    row = Performance(id=new_id(), tenant_id=principal.tenant_id, **body.model_dump(),
                      creator_id=uid, creator_name=uname,
                      gmt_create_time=datetime.now(UTC), gmt_modify_time=datetime.now(UTC))
    session.add(row)
    _audit_lib(session, principal, "bid.performance.create", "crm_performance", row.id,
               {"project_name": row.project_name})
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


class PerformancePatch(BaseModel):
    project_name: str | None = Field(default=None, min_length=1, max_length=255)
    customer_name: str | None = Field(default=None, max_length=255)
    contract_amount: float | None = Field(default=None, ge=0)
    role: str | None = Field(default=None, max_length=32)
    sign_date: datetime | None = None
    complete_date: datetime | None = None
    awards: list[str] | None = None


@router.patch("/performance/{row_id}")
async def patch_performance(row_id: int, body: PerformancePatch,
                            session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    await _ff_bid_on(session, principal)
    _require_lib_writer(principal)
    row = await _load_lib_row(session, Performance, row_id, principal)
    for k, v in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(row, k, v)
    row.modifier_id, row.modifier_name = actor_of(principal)
    row.gmt_modify_time = datetime.now(UTC)
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


@router.delete("/performance/{row_id}")
async def delete_performance(row_id: int, session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    await _ff_bid_on(session, principal)
    _require_lib_writer(principal)
    row = await _load_lib_row(session, Performance, row_id, principal)
    row.deleted_at = datetime.now(UTC)
    row.modifier_id, row.modifier_name = actor_of(principal)
    await session.commit()
    return {"code": "OK", "data": {"deleted": True}}


@router.get("/performance")
async def list_performance(keyword: str | None = None,
                           session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """业绩列表。"""
    await _ff_bid_on(session, principal)
    rows = await bid.list_library(session, principal.tenant_id, "performance", keyword=keyword)
    return {"code": "OK", "data": [{
        "id": str(r.id), "project_name": r.project_name, "customer_name": r.customer_name,
        "contract_amount": r.contract_amount, "area": r.area, "height": r.height,
        "span": r.span, "sign_date": r.sign_date, "complete_date": r.complete_date,
        "role": r.role, "awards": r.awards,
    } for r in rows]}


class TechBody(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    category_path: str | None = Field(default=None, max_length=255)
    file_id: int | None = None
    summary: str | None = Field(default=None, max_length=5000)


@router.post("/tech", status_code=201)
async def create_tech(body: TechBody, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """技术库录入。"""
    await _ff_bid_on(session, principal)
    _require_lib_writer(principal)
    uid, uname = actor_of(principal)
    row = TechDoc(id=new_id(), tenant_id=principal.tenant_id, **body.model_dump(),
                  creator_id=uid, creator_name=uname,
                  gmt_create_time=datetime.now(UTC), gmt_modify_time=datetime.now(UTC))
    session.add(row)
    _audit_lib(session, principal, "bid.tech.create", "crm_tech_doc", row.id, {"title": row.title})
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


class TechPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    category_path: str | None = Field(default=None, max_length=255)
    summary: str | None = Field(default=None, max_length=5000)


@router.patch("/tech/{row_id}")
async def patch_tech(row_id: int, body: TechPatch,
                     session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    await _ff_bid_on(session, principal)
    _require_lib_writer(principal)
    row = await _load_lib_row(session, TechDoc, row_id, principal)
    for k, v in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(row, k, v)
    row.modifier_id, row.modifier_name = actor_of(principal)
    row.gmt_modify_time = datetime.now(UTC)
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


@router.delete("/tech/{row_id}")
async def delete_tech(row_id: int, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    await _ff_bid_on(session, principal)
    _require_lib_writer(principal)
    row = await _load_lib_row(session, TechDoc, row_id, principal)
    row.deleted_at = datetime.now(UTC)
    row.modifier_id, row.modifier_name = actor_of(principal)
    await session.commit()
    return {"code": "OK", "data": {"deleted": True}}


@router.get("/tech")
async def list_tech(keyword: str | None = None,
                    session: AsyncSession = Depends(provide_session),
                    principal: PrincipalContext = Depends(require_principal)):
    """技术库列表。"""
    await _ff_bid_on(session, principal)
    rows = await bid.list_library(session, principal.tenant_id, "tech", keyword=keyword)
    return {"code": "OK", "data": [{
        "id": str(r.id), "title": r.title, "category_path": r.category_path,
        "file_id": str(r.file_id) if r.file_id else None, "summary": r.summary,
    } for r in rows]}


# ── 模板（P34） ──────────────────────────────────────────────────────────

class TemplateBody(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    section_type: int = Field(default=1, ge=1, le=3)
    file_id: int | None = None


@router.post("/templates", status_code=201)
async def create_template(body: TemplateBody, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """模板录入（负责人）。"""
    await _ff_bid_on(session, principal)
    _require_head(principal)
    uid, uname = actor_of(principal)
    row = BidTemplate(id=new_id(), tenant_id=principal.tenant_id, **body.model_dump(),
                      creator_id=uid, creator_name=uname,
                      gmt_create_time=datetime.now(UTC), gmt_modify_time=datetime.now(UTC))
    session.add(row)
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


class TemplatePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    section_type: int | None = Field(default=None, ge=1, le=3)
    latest_version: int | None = Field(default=None, ge=1)


@router.patch("/templates/{row_id}")
async def patch_template(row_id: int, body: TemplatePatch,
                         session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    await _ff_bid_on(session, principal)
    _require_head(principal)
    row = await _load_lib_row(session, BidTemplate, row_id, principal)
    for k, v in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(row, k, v)
    row.modifier_id, row.modifier_name = actor_of(principal)
    row.gmt_modify_time = datetime.now(UTC)
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


@router.delete("/templates/{row_id}")
async def delete_template(row_id: int, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    await _ff_bid_on(session, principal)
    _require_head(principal)
    row = await _load_lib_row(session, BidTemplate, row_id, principal)
    row.deleted_at = datetime.now(UTC)
    row.modifier_id, row.modifier_name = actor_of(principal)
    await session.commit()
    return {"code": "OK", "data": {"deleted": True}}


@router.get("/templates")
async def list_templates(session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """模板列表。"""
    await _ff_bid_on(session, principal)
    rows = (await session.execute(
        select(BidTemplate).where(BidTemplate.tenant_id == principal.tenant_id,
                                  BidTemplate.deleted_at.is_(None))
        .order_by(BidTemplate.id.desc()).limit(100))).scalars().all()
    return {"code": "OK", "data": [{"id": str(r.id), "name": r.name, "section_type": r.section_type,
                                    "file_id": str(r.file_id) if r.file_id else None,
                                    "latest_version": r.latest_version,
                                    "time": r.gmt_create_time} for r in rows]}


# ── 招标信息（P33）CRUD + 台账视图 ────────────────────────────────────────

class TenderingBody(BaseModel):
    """招标信息（PRD 5.10 规则 4：公告链接/报名截止/开标时间/保证金手工录入）。"""

    opp_id: int
    tender_time: datetime | None = None        # 投标/开标节点（倒计时提醒锚点）
    earnest_money: float | None = Field(default=None, ge=0)
    evaluate: str | None = Field(default=None, max_length=8)  # A/B/C
    competitor: str | None = Field(default=None, max_length=255)
    notice_url: str | None = Field(default=None, max_length=512)  # 公告链接（ext 承载）
    note: str | None = Field(default=None, max_length=400)


@router.post("/tendering", status_code=201)
async def create_tendering(body: TenderingBody, session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """录入招标信息（1 商机 1 条；重复录入返回既有行）。"""
    await _ff_bid_on(session, principal)
    from modules.crm.models import CrmOpportunity
    opp = (await session.execute(select(CrmOpportunity).where(
        CrmOpportunity.id == body.opp_id, CrmOpportunity.tenant_id == principal.tenant_id,
        CrmOpportunity.deleted_at.is_(None)))).scalar_one_or_none()
    if opp is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    existing = (await session.execute(select(TenderingInfo).where(
        TenderingInfo.tenant_id == principal.tenant_id, TenderingInfo.opp_id == body.opp_id))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail={"code": "BID.TENDERING_EXISTS",
                                                     "errors": ["该商机已有招标信息（id=%s），请编辑而非重录" % existing.id]})
    uid, uname = actor_of(principal)
    ext = {"notice_url": body.notice_url} if body.notice_url else None
    if body.note:
        ext = {**(ext or {}), "note": body.note[:400]}
    row = TenderingInfo(id=new_id(), tenant_id=principal.tenant_id, opp_id=body.opp_id,
                        tender_time=body.tender_time, earnest_money=body.earnest_money,
                        evaluate=body.evaluate, competitor=body.competitor, ext=ext,
                        creator_id=uid, creator_name=uname, gmt_create_time=datetime.now(UTC))
    session.add(row)
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


@router.patch("/tendering/{row_id}")
async def patch_tendering(row_id: int, body: TenderingBody,
                          session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """编辑招标信息（节点变更后倒计时重算，rules/ 下一轮生效）。"""
    await _ff_bid_on(session, principal)
    row = await _load_lib_row(session, TenderingInfo, row_id, principal)
    row.tender_time = body.tender_time
    row.earnest_money = body.earnest_money
    row.evaluate = body.evaluate
    row.competitor = body.competitor
    ext = dict(row.ext or {})
    if body.notice_url is not None:
        ext["notice_url"] = body.notice_url
    if body.note is not None:
        ext["note"] = body.note[:400]
    row.ext = ext
    row.modifier_id, row.modifier_name = actor_of(principal)
    row.gmt_modified_time = datetime.now(UTC)
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id), "due_days": bid.tendering_due_days(row)}}


@router.get("/tendering")
async def list_tendering(session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """招标视图（P33）：投标申请 + 台账 + 招标信息合并列表（带倒计时）。

    行级口径与 /bid/requests 一致（负责人/管理员全量；其他角色 = 本人发起 + 被分配）。此前本端点
    不做行级过滤——销售代表可经此看到全租户申请（含抽取结果）、台账报价与保证金（I6 全量测试发现）。"""
    await _ff_bid_on(session, principal)
    reqs = (await session.execute(
        select(BidRequest).where(BidRequest.tenant_id == principal.tenant_id,
                                 BidRequest.deleted_at.is_(None))
        .order_by(BidRequest.id.desc()).limit(200))).scalars().all()
    ledgers = (await session.execute(
        select(BidLedger).where(BidLedger.tenant_id == principal.tenant_id)
        .order_by(BidLedger.id.desc()).limit(200))).scalars().all()
    infos = (await session.execute(
        select(TenderingInfo).where(TenderingInfo.tenant_id == principal.tenant_id)
        .order_by(TenderingInfo.id.desc()).limit(200))).scalars().all()
    if not bid.is_bid_head(principal):
        reqs = [r for r in reqs if bid.can_view_request(principal, r)]
        visible_opps = {r.opp_id for r in reqs if r.opp_id}
        ledgers = [l for l in ledgers if l.opp_id in visible_opps]
        infos = [i for i in infos if i.opp_id in visible_opps or i.opp_id is None]
    return {"code": "OK", "data": {
        "requests": [_dto_req(r) for r in reqs],
        "ledger": [{"id": str(l.id), "opp_id": str(l.opp_id), "bid_amount": float(l.bid_amount) if l.bid_amount is not None else None,
                    "bid_date": l.bid_date, "quote_situation": l.quote_situation} for l in ledgers],
        "info": [{"id": str(i.id), "opp_id": str(i.opp_id), "tender_time": i.tender_time,
                  "earnest_money": float(i.earnest_money) if i.earnest_money is not None else None,
                  "evaluate": i.evaluate, "competitor": i.competitor,
                  "due_days": bid.tendering_due_days(i),
                  "notice_url": (i.ext or {}).get("notice_url")} for i in infos],
    }}


# ── P31/P29 导出：三分册 DOCX 合成 → doc-convert → PDF（〔T101〕唯一版式路径） ──

@router.post("/requests/{request_id}/export-pdf")
async def export_volume_pdf(request_id: int,
                            x_confirm_token: str | None = Header(default=None, alias="X-Confirm-Token"),
                            _slot: None = Depends(require_export_slot),
                            session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    """标书导出：最新分册合成 DOCX（python-docx）→ doc-convert 转 PDF（fonts_required 内置清单）
    → sys_file（purpose=export，15min 预签名）。字体缺失返回 422 fonts_missing——绝不产出
    「版式差不多」的 PDF（〔T101〕交付级风险：版式漂移的标书等于废标）。

    export 属内部产物（非外部上传），不经病毒闸——sys_file 巡检口径按用途区分。
    """
    from fastapi.concurrency import run_in_threadpool

    from infra.doc_convert import DocConvertError, convert_to_pdf

    await _ff_bid_on(session, principal)
    req = await _load_request(session, principal, request_id)
    if req.status not in (1, 2, 3, 4):
        raise _bid_err(bid.BidError("仅制作中/审定中/已同步/已递交的申请可导出标书", code="BID.STATE"))

    # 取各分册最新版合成（无任何已存分册 → 422）
    parts: list[tuple[str, str]] = []
    for st in (1, 2, 3):
        latest = (await session.execute(
            select(BidDocSection).where(
                BidDocSection.tenant_id == principal.tenant_id, BidDocSection.request_id == req.id,
                BidDocSection.section_type == st).order_by(BidDocSection.version.desc()).limit(1)
        )).scalars().first()
        if latest is not None and latest.content:
            parts.append((bid.SECTION_NAMES[st], latest.content))
    if not parts:
        # 此前直接 raise BidError（未映射）→ 落到兜底 500；业务拒绝应是可读的 422/409
        raise _bid_err(bid.BidError("无任何分册内容可导出（先在分册 Tab 保存）", code="BID.EMPTY"))

    import io

    from docx import Document

    from infra import file_ticket
    from infra.labeling import ai_content_meta, apply_docx_meta
    from modules.security import service as sec

    # 标识豁免（SECURITY §5.4）：只有平台双人登记且在有效期内的合同豁免才能省略显式标识；
    # 隐式三要素无条件写入（不可关闭）。
    waiver = await sec.waiver_active(session, principal.tenant_id, "bid_pdf")
    labeling_applied = waiver is None

    doc = Document()
    # 隐式标识三要素（〔R50〕/GB 45438-2025；2026-11-28 核查补运行时）：AI 起草内容导出
    # 无条件写文档属性——producer/content_id/attr，展示层剥离不掉；显式标识由分册内容
    # 页脚「本标书由 AI 辅助生成，经人工审定」承载（审定人可见）。
    body_text = "\n".join(f"【{label}】\n{content}" for label, content in parts)
    apply_docx_meta(doc, ai_content_meta(
        producer="nova-crm/bid-draft", content=body_text,
        run_id=req.id, trace_id=getattr(req, "trace_id", None)))
    doc.add_heading(req.tender_name, level=0)
    if req.tender_code:
        doc.add_paragraph(f"招标编号：{req.tender_code}")
    for label, content in parts:
        doc.add_heading(label, level=1)
        for para in content.split("\n"):
            if para.strip():
                doc.add_paragraph(para.strip())
    if labeling_applied:
        # 显式标识（不可由租户自助关闭；豁免时省略）
        doc.add_paragraph("本标书由 AI 辅助生成，经人工审定。")
    buf = io.BytesIO()
    doc.save(buf)

    # 〔T101〕fonts_required 内置清单（doc-convert 镜像基线字族；缺失即 fonts_missing 422 透传）
    try:
        pdf_bytes = await run_in_threadpool(
            convert_to_pdf, buf.getvalue(), ".docx",
            fonts_required=["Noto Sans CJK SC", "DejaVu Sans"])
    except DocConvertError as exc:
        status = 422 if exc.code not in ("CONVERT.SERVICE_DOWN", "CONVERT.TIMEOUT") else 503
        raise HTTPException(status_code=status,
                            detail={"code": exc.code, "errors": [exc.msg]}) from exc

    # 落 export 对象（预签名 15min 档；转 PDF 同步 SDK 一并放线程池执行完毕）
    uid, uname = actor_of(principal)
    from infra import storage

    file_id = new_id()
    key, sha = await run_in_threadpool(
        storage.put_object, principal.tenant_id, file_id, pdf_bytes,
        purpose="export", original_name=f"{req.tender_name}.pdf")
    sf = SysFile(id=file_id, tenant_id=principal.tenant_id,
                 file_name=f"{req.tender_name[:200]}.pdf", mime="application/pdf",
                 size=len(pdf_bytes), content_sha=sha, storage_path=key.removeprefix("local:"),
                 creator_id=uid, creator_name=uname)
    sf.storage_key = key
    sf.purpose = "export"
    sf.scan_status = "clean"  # 内部产物（非外部上传），不经病毒闸——巡检口径按用途区分
    session.add(sf)
    await session.flush()
    epoch = await sec.tenant_acl_epoch(session, principal.tenant_id)
    ticket = file_ticket.issue_ticket(principal.tenant_id, file_id, epoch, tier="export")
    url = f"/api/v1/files/{file_id}/content?ticket={ticket}"
    await bid._audit(session, principal.tenant_id, actor_of(principal), "bid.export",
                     req.id, {}, {"file_id": str(file_id), "parts": [p[0] for p in parts],
                                  "labeling_applied": labeling_applied,
                                  "waiver_id": str(waiver.id) if waiver else None})
    uid, uname = actor_of(principal)
    egress = await sec.record_egress(
        session, principal.tenant_id, actor_id=uid, actor_name=uname, action="bid.export",
        object_type="file", object_id=str(file_id), row_count=1,
        destination="download", labeling_applied=labeling_applied,
        detail={"parts": [p[0] for p in parts], "waiver_id": str(waiver.id) if waiver else None})
    if egress["requires_second_confirm"]:
        if not await sec.consume_egress_confirm(principal.tenant_id, "bid.export",
                                                x_confirm_token or "", uid):
            await session.rollback()
            raise HTTPException(status_code=409, detail={
                "code": "EGRESS.SECOND_CONFIRM_REQUIRED",
                "message": "24h 导出量超过阈值，需另一位租户管理员先调用 POST /security/egress/confirm（scope=bid.export）",
                "stats": egress})
    await session.commit()
    return {"code": "OK", "data": {"file_id": str(file_id), "url": url,
                                   "size": len(pdf_bytes), "parts": [p[0] for p in parts],
                                   "labeling": {"explicit": labeling_applied,
                                                "waiver_id": str(waiver.id) if waiver else None},
                                   "egress": egress}}
