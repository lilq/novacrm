"""投标域路由（I6；P26-P34 接口面）。

- 申请：发起（销售）/ 待受理列表（投标部双视角）/ 受理 / 分配 / 提交审定 / 审定（打回|同步）/ 递交 / 拒绝|撤回
- 分册：三册保存（版本链）/ 版本列表（P29 对比）
- 报价：草稿 → 提交审定 → 审定（global_forbidden 人工把关，无 AI 路径）→ 同步 CRM
- 文档：招标文件上传走 /files（purpose=tender）后在此登记 crm_tender_doc
- 三库：资质/业绩/技术 CRUD + only_valid 引用视图（〔R43〕过期不可见）；模板 CRUD
- 解析：POST /bid/requests/{id}/parse → file-worker 队列（LLM 抽取：项目/截止/资质/评分点/保证金）
"""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from infra.snowflake import new_id
from modules.bid import service as bid
from modules.bid.models import (BidDocSection, BidLedger, BidMember, BidRequest,
                                BidTemplate, Performance, Qualify, Quote, TechDoc,
                                TenderDoc, TenderingInfo)
from modules.identity.models import SysUser
from modules.identity.service import PrincipalContext

from ..deps import actor_of, require_principal

router = APIRouter(prefix="/bid", tags=["bid"])


async def _ff_bid_on(session: AsyncSession, principal: PrincipalContext) -> None:
    from .flags import is_flag_on
    if not await is_flag_on(principal.tenant_id, "ff_bid"):
        raise HTTPException(status_code=403, detail={"code": "BID.DISABLED",
                                                     "message": "投标行业包未开启（ff_bid），请管理员在设置页开启"})


def _bid_err(exc: bid.BidError) -> HTTPException:
    if isinstance(exc, bid.BidNotFound):
        return HTTPException(status_code=404, detail={"code": exc.code})
    status = 409 if exc.code in ("BID.STATE", "BID.REASON_REQUIRED", "BID.INVALID") else 422
    return HTTPException(status_code=status, detail={"code": exc.code, "errors": exc.errors})


def _require_head(principal: PrincipalContext) -> None:
    if not bid.is_bid_head(principal):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "errors": ["仅投标部负责人/管理员可执行此操作（PRD §3.2）"]})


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
    if not uids:
        return {}
    rows = (await session.execute(select(SysUser.id, SysUser.realname).where(SysUser.id.in_(uids)))).all()
    return {u: (n or f"成员{u}") for u, n in rows}


# ── 申请（P26 双视角） ────────────────────────────────────────────────────

class RequestBody(BaseModel):
    opp_id: int
    tender_name: str = Field(min_length=2, max_length=255)
    tender_code: str | None = Field(default=None, max_length=128)
    required_time: datetime | None = None


@router.post("/requests", status_code=201)
async def create_request(body: RequestBody, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """销售发起投标申请（status=0 待受理）。"""
    await _ff_bid_on(session, principal)
    try:
        req = await bid.create_request(session, principal.tenant_id, actor_of(principal), body.model_dump())
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": _dto_req(req)}


@router.get("/requests")
async def list_requests(view: str = "all", status: int | None = None,
                        session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """申请列表：view=all 负责人/管理员全量；view=mine 本人发起/被分配（P26 双视角）。"""
    await _ff_bid_on(session, principal)
    uid = principal.user_id
    conds = [BidRequest.tenant_id == principal.tenant_id, BidRequest.deleted_at.is_(None)]
    if view == "mine" and not bid.is_bid_head(principal):
        conds.append((BidRequest.requester_id == uid))  # 本人发起；被分配过滤在 Python 侧（jsonb）
    if status is not None:
        conds.append(BidRequest.status == status)
    rows = (await session.execute(
        select(BidRequest).where(*conds).order_by(BidRequest.id.desc()).limit(100))).scalars().all()
    if view == "mine" and not bid.is_bid_head(principal):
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
    """申请详情（P27；含分册最新版/报价可见过滤/文档列表/台账）。"""
    await _ff_bid_on(session, principal)
    try:
        req = await bid.get_request(session, principal.tenant_id, request_id)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    if not bid.can_view_request(principal, req):
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})  # IDOR 不可区分
    sections = {}
    for st in (1, 2, 3):
        rows = (await session.execute(
            select(BidDocSection).where(
                BidDocSection.tenant_id == principal.tenant_id, BidDocSection.request_id == req.id,
                BidDocSection.section_type == st).order_by(BidDocSection.version.desc()).limit(5))).scalars().all()
        sections[str(st)] = [{"id": str(s.id), "version": s.version, "status": s.status,
                              "content": s.content, "citations": s.citations,
                              "time": s.gmt_modified_time} for s in rows]
    quotes = []
    for q in (await session.execute(
            select(Quote).where(Quote.tenant_id == principal.tenant_id,
                                Quote.request_id == req.id).order_by(Quote.version.desc()))).scalars().all():
        if bid.quote_visible_to(principal, q):
            quotes.append({"id": str(q.id), "amount": q.amount, "version": q.version, "status": q.status,
                           "reviewer_name": q.reviewer_name, "reviewed_at": q.reviewed_at, "note": q.note})
    docs = (await session.execute(
        select(TenderDoc).where(TenderDoc.tenant_id == principal.tenant_id,
                                TenderDoc.request_id == req.id).order_by(TenderDoc.id.desc()))).scalars().all()
    members = await _resolve_names(session, principal.tenant_id,
                                   {int(a.get("user_id") or 0) for a in (req.assignees or [])})
    data = _dto_req(req)
    data.update({"sections": sections, "quotes": quotes,
                 "docs": [{"id": str(d.id), "file_id": str(d.file_id), "type": d.type,
                           "time": d.gmt_create_time} for d in docs],
                 "assignee_names": members,
                 "can_head": bid.is_bid_head(principal)})
    return {"code": "OK", "data": data}


class AcceptBody(BaseModel):
    head_id: int | None = None


@router.post("/requests/{request_id}/accept")
async def accept_request(request_id: int, body: AcceptBody,
                         session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """受理（0→1，负责人；head_id 缺省=当前用户）。"""
    await _ff_bid_on(session, principal)
    _require_head(principal)
    try:
        req = await bid.get_request(session, principal.tenant_id, request_id)
        req = await bid.accept_request(session, principal.tenant_id, actor_of(principal),
                                       req, body.head_id or principal.user_id)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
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
        req = await bid.get_request(session, principal.tenant_id, request_id)
        rows = await bid.assign_members(session, principal.tenant_id, actor_of(principal),
                                        req, body.members)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"members": req.assignees}}


@router.post("/requests/{request_id}/submit")
async def submit_request(request_id: int, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """提交审定（1→2，投标人员）。"""
    await _ff_bid_on(session, principal)
    try:
        req = await bid.get_request(session, principal.tenant_id, request_id)
        if not bid.can_view_request(principal, req):
            raise bid.BidNotFound()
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
    """审定（2→1 打回带理由 / 2→3 同步 CRM；global_forbidden 人工把关，无 AI 路径）。"""
    await _ff_bid_on(session, principal)
    _require_head(principal)
    try:
        req = await bid.get_request(session, principal.tenant_id, request_id)
        req = await bid.decide_review(session, principal.tenant_id, actor_of(principal),
                                      req, body.decision, body.reason)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": _dto_req(req)}


@router.post("/requests/{request_id}/deliver")
async def deliver_request(request_id: int, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """递交（3→4）。"""
    await _ff_bid_on(session, principal)
    _require_head(principal)
    try:
        req = await bid.get_request(session, principal.tenant_id, request_id)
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
    """拒绝受理（0→20 负责人）/ 撤回（1/2→21 发起人）。"""
    await _ff_bid_on(session, principal)
    try:
        req = await bid.get_request(session, principal.tenant_id, request_id)
        if int(body.target) == 20:
            _require_head(principal)
        elif req.requester_id != principal.user_id and not bid.is_bid_head(principal):
            raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": ["仅发起人可撤回"]})
        req = await bid.withdraw_or_reject(session, principal.tenant_id, actor_of(principal),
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
    """分册保存（追加版本；投标人员/负责人）。"""
    await _ff_bid_on(session, principal)
    try:
        req = await bid.get_request(session, principal.tenant_id, request_id)
        if not bid.can_view_request(principal, req):
            raise bid.BidNotFound()
        row = await bid.save_section(session, principal.tenant_id, actor_of(principal),
                                     req, body.section_type, body.content, body.citations, body.status)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id), "version": row.version, "section_type": row.section_type}}


@router.get("/requests/{request_id}/sections/{section_type}")
async def section_versions(request_id: int, section_type: int,
                           session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """分册全版本链（P29 版本对比）。"""
    await _ff_bid_on(session, principal)
    req = await bid.get_request(session, principal.tenant_id, request_id)
    if not bid.can_view_request(principal, req):
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    rows = (await session.execute(
        select(BidDocSection).where(
            BidDocSection.tenant_id == principal.tenant_id, BidDocSection.request_id == request_id,
            BidDocSection.section_type == section_type).order_by(BidDocSection.version.desc()))).scalars().all()
    return {"code": "OK", "data": [{"id": str(r.id), "version": r.version, "status": r.status,
                                    "content": r.content, "citations": r.citations,
                                    "creator_name": r.creator_name, "time": r.gmt_modified_time}
                                   for r in rows]}


# ── 报价（P30；审定 global_forbidden 人工把关） ──────────────────────────

class QuoteBody(BaseModel):
    amount: float = Field(gt=0)
    note: str | None = Field(default=None, max_length=400)


@router.post("/requests/{request_id}/quotes", status_code=201)
async def save_quote(request_id: int, body: QuoteBody,
                     session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """投标人员录入报价（新版本草稿）。"""
    await _ff_bid_on(session, principal)
    try:
        req = await bid.get_request(session, principal.tenant_id, request_id)
        if not bid.can_view_request(principal, req):
            raise bid.BidNotFound()
        q = await bid.save_quote(session, principal.tenant_id, actor_of(principal),
                                 req, body.amount, body.note)
    except bid.BidError as exc:
        raise _bid_err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": str(q.id), "amount": q.amount, "version": q.version, "status": q.status}}


@router.post("/quotes/{quote_id}/submit")
async def submit_quote(quote_id: int, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """提交报价待审（0→1）。"""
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

class DocBody(BaseModel):
    file_id: int
    type: int = Field(default=1, ge=1, le=3)
    request_id: int | None = None


@router.post("/docs", status_code=201)
async def register_doc(body: DocBody, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """登记已上传文件为招标文档（file_id 来自 POST /files purpose=tender）。"""
    await _ff_bid_on(session, principal)
    from modules.kb.models import SysFile
    f = (await session.execute(select(SysFile).where(
        SysFile.id == body.file_id, SysFile.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if f is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    uid, uname = actor_of(principal)
    row = TenderDoc(id=new_id(), tenant_id=principal.tenant_id, request_id=body.request_id,
                    file_id=body.file_id, type=body.type, creator_id=uid, creator_name=uname,
                    gmt_create_time=datetime.now(UTC))
    session.add(row)
    await session.flush()
    # 触发解析（file-worker 队列；抽取=项目/截止/资质/评分点/保证金）
    from worker.main import parse_bid_doc
    await parse_bid_doc.kiq(principal.tenant_id, str(row.id))
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id), "file_id": str(body.file_id), "type": body.type}}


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


@router.post("/qualify", status_code=201)
async def create_qualify(body: QualifyBody, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """资质录入。"""
    await _ff_bid_on(session, principal)
    uid, uname = actor_of(principal)
    row = Qualify(id=new_id(), tenant_id=principal.tenant_id, **body.model_dump(),
                  creator_id=uid, creator_name=uname,
                  gmt_create_time=datetime.now(UTC), gmt_modify_time=datetime.now(UTC))
    session.add(row)
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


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
    uid, uname = actor_of(principal)
    row = Performance(id=new_id(), tenant_id=principal.tenant_id, **body.model_dump(),
                      creator_id=uid, creator_name=uname,
                      gmt_create_time=datetime.now(UTC), gmt_modify_time=datetime.now(UTC))
    session.add(row)
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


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
    uid, uname = actor_of(principal)
    row = TechDoc(id=new_id(), tenant_id=principal.tenant_id, **body.model_dump(),
                  creator_id=uid, creator_name=uname,
                  gmt_create_time=datetime.now(UTC), gmt_modify_time=datetime.now(UTC))
    session.add(row)
    await session.commit()
    return {"code": "OK", "data": {"id": str(row.id)}}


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
                                    "latest_version": r.latest_version} for r in rows]}


# ── 招标信息列表（P33：线索/商机的招标口径视图 + 投标台账） ────────────────

@router.get("/tendering")
async def list_tendering(session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """招标视图（P33）：投标申请 + 台账 + 商机招标字段合并列表。"""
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
    return {"code": "OK", "data": {
        "requests": [_dto_req(r) for r in reqs],
        "ledger": [{"id": str(l.id), "opp_id": str(l.opp_id), "bid_amount": l.bid_amount,
                    "bid_date": l.bid_date, "quote_situation": l.quote_situation} for l in ledgers],
        "info": [{"id": str(i.id), "opp_id": str(i.opp_id), "tender_time": i.tender_time,
                  "earnest_money": i.earnest_money, "evaluate": i.evaluate,
                  "competitor": i.competitor} for i in infos],
    }}
