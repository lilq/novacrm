"""投标域服务（I6）：状态机流转 + 报价审定制 + 三库 + 到期预警口径。

- 状态机〔T22〕/PRD〔R22〕：待受理(0)→制作中(1)→已提交审定(2)→已同步CRM(3)→已递交(4)；
  拒绝(20)/撤回(21)。「已撤回」= 销售在**受理前**撤回（仅 0→21）；打回（2→1）必填理由。
- 权限矩阵（PRD §3.2）：受理/分配/审定（标书+报价）/同步 CRM = 投标部负责人；分册与报价制作 =
  被分配投标人员；**递交 = 商机侧（发起人/管理员），投标线只读**；查看 = 负责人全量、
  投标人员=被分配、销售=本人发起（IDOR：拒绝与不存在不可区分 404）。
- 报价审定制（PRD §5.10/§3.3〔R15〕）：审定通过（status=2）才对销售可见——数据层谓词强制，
  同步 CRM 把审定报价回写商机 estimate_amount + 台账；**报价未经审定不得同步 CRM**。
- 分册版本：每次保存 version+1 追加行（P29 版本对比读全链）；负责人审定置 status=1（已审）。
- 资质到期：〔R43〕expired_at < now 即检索/引用不可见；60/30 天预警由 rules/ 作业执行。
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from modules.identity.models import SysAuditLog

from .models import (BidDocSection, BidLedger, BidMember, BidRequest, BidTemplate,
                     Performance, Qualify, Quote, TechDoc, TenderDoc, TenderingInfo)


class BidError(Exception):
    def __init__(self, msg: str, code: str = "BID.INVALID", errors: list[str] | None = None) -> None:
        super().__init__(msg)
        self.code, self.errors = code, errors or [msg]


class BidNotFound(BidError):
    def __init__(self) -> None:
        super().__init__("投标记录不存在", code="COMMON.NOT_FOUND")


class BidStateError(BidError):
    def __init__(self, msg: str) -> None:
        super().__init__(msg, code="BID.STATE")


class BidPermError(BidError):
    def __init__(self, msg: str) -> None:
        super().__init__(msg, code="PERM.DENIED")


async def _audit(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                 action: str, target_id: int, before: dict, after: dict) -> None:
    session.add(SysAuditLog(
        id=new_id(), tenant_id=tenant_id, category="BID", actor_type=1,
        actor_id=actor[0], actor_name=actor[1], action=action,
        target_type="bid_request", target_id=target_id, before=before, after=after,
    ))


# ── 角色判定（PRD §3.2 投标双角色；行业包租户生效） ──────────────────────────

def is_bid_head(principal) -> bool:
    """投标部负责人面（受理/分配/审定/同步）：bid_head 角色或全租户范围（管理员）。"""
    return "bid_head" in principal.roles or principal.data_scope == 3 or "tenant_admin" in principal.roles


def is_assigned_staff(principal, req: BidRequest) -> bool:
    """被分配投标人员（制作面：分册/报价编辑）——**不含**仅发起人身份。"""
    for a in (req.assignees or []):
        if int(a.get("user_id") or 0) == principal.user_id:
            return True
    return False


def is_bid_member_of(principal, req: BidRequest) -> bool:
    """查看面：被分配 or 本人发起。"""
    if req.requester_id == principal.user_id:
        return True
    return is_assigned_staff(principal, req)


def can_view_request(principal, req: BidRequest) -> bool:
    """查看面（P26/P27）：负责人/管理员全量；投标人员=被分配；销售=本人发起。"""
    if is_bid_head(principal):
        return True
    return is_bid_member_of(principal, req)


def can_edit_sections(principal, req: BidRequest) -> bool:
    """制作面（分册/报价编辑，PRD §3.2「标书三分册制作与报价」列）：负责人可写（兜底），
    投标人员仅**被分配**项目——发起销售的「本人发起」不获得制作权。"""
    return is_bid_head(principal) or is_assigned_staff(principal, req)


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise BidPermError(msg)


async def create_request(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                         payload: dict) -> BidRequest:
    """销售发起投标申请（〔T22〕status=0 待受理；同商机唯一进行中由部分唯一索引兜底）。
    撞单校验（PRD 5.10）：商机 collision_status=1（待仲裁）→ 拒绝发起。"""
    req = BidRequest(
        id=new_id(), tenant_id=tenant_id,
        opp_id=payload.get("opp_id"), tender_name=(payload.get("tender_name") or "")[:255],
        tender_code=(payload.get("tender_code") or "")[:128] or None,
        requester_id=actor[0], requester_name=actor[1],
        required_time=payload.get("required_time"), status=0,
        creator_id=actor[0], creator_name=actor[1], gmt_create_time=datetime.now(UTC),
    )
    if not req.tender_name:
        raise BidError("tender_name 必填")
    if not req.opp_id:
        raise BidError("opp_id 必填（投标申请挂商机）")
    from modules.crm.models import CrmOpportunity
    opp = (await session.execute(
        select(CrmOpportunity).where(CrmOpportunity.id == req.opp_id,
                                     CrmOpportunity.tenant_id == tenant_id))).scalar_one_or_none()
    if opp is None:
        raise BidError("关联商机不存在")
    if opp.collision_status == 1:
        raise BidError("该商机存在未裁决的跨租户撞单，须待集团仲裁后方可发起投标申请（PRD §5.10）",
                       code="BID.COLLISION_PENDING")
    # 在途唯一预检：同商机同时只允许一张进行中的申请单（〔T22〕）。此前只靠部分唯一索引「兜底」，
    # 但 IntegrityError 没有被映射——重复发起直接 500（I6 全量测试发现）；索引仍保留防并发
    active = (await session.execute(
        select(BidRequest.id).where(
            BidRequest.tenant_id == tenant_id, BidRequest.opp_id == req.opp_id,
            BidRequest.status.in_((0, 1, 2, 3)), BidRequest.deleted_at.is_(None)).limit(1))).scalar_one_or_none()
    if active is not None:
        raise BidStateError("该商机已有进行中的投标申请（被拒/撤回/递交后方可重新发起，〔T22〕在途唯一）")
    session.add(req)
    await _audit(session, tenant_id, actor, "bid.request.create", req.id, {},
                 {"tender_name": req.tender_name, "opp_id": str(req.opp_id)})
    await session.flush()
    return req


async def _auto_advance_bidding(session: AsyncSession, tenant_id: int, opp_id: int | None,
                                actor: tuple[int, str]) -> bool:
    """受理联动：商机进入「投标中」（ADR-030：I6 投标申请驱动，bidding=system_driven，
    人工不可拖入、由本联动推进）。商机已在此阶段/已终态则跳过；无模板静默跳过。"""
    if not opp_id:
        return False
    from modules.crm.models import CrmActivity, CrmOpportunity
    opp = (await session.execute(
        select(CrmOpportunity).where(CrmOpportunity.id == opp_id,
                                     CrmOpportunity.tenant_id == tenant_id,
                                     CrmOpportunity.deleted_at.is_(None)))).scalar_one_or_none()
    if opp is None or opp.end_type is not None or opp.stage_code == "bidding":
        return False
    uid, uname = actor
    opp.stage_code = "bidding"
    opp.win_rate = 50
    opp.modifier_id, opp.modifier_name = uid, uname
    opp.gmt_modify_time = datetime.now(UTC)
    ext = dict(opp.ext or {})
    history = list(ext.get("stage_history") or [])
    history.append({"code": "bidding", "at": datetime.now(UTC).isoformat(timespec="seconds"),
                    "system": True, "reason": "投标申请受理自动推进"})
    ext["stage_history"] = history
    opp.ext = ext
    session.add(CrmActivity(
        id=new_id(), tenant_id=tenant_id, activity_type=3, activity_type_id=opp.id,
        category="stage_change", content="投标申请已受理，商机自动进入「投标中」（system_driven）",
        creator_id=uid, creator_name=uname))
    return True


async def accept_request(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                         req: BidRequest, head_id: int) -> BidRequest:
    """投标部负责人受理（0→1）并登记负责人；商机自动进入「投标中」（ADR-030）。"""
    if not req.can(1):
        raise BidStateError(f"非法流转 {req.status} → 1（〔T22〕状态机）")
    req.status, req.tender_dept_head_id = 1, head_id
    req.modifier_id, req.modifier_name = actor
    req.gmt_modify_time = datetime.now(UTC)
    await _audit(session, tenant_id, actor, "bid.request.accept", req.id,
                 {"status": 0}, {"status": 1, "head_id": head_id})
    await _auto_advance_bidding(session, tenant_id, req.opp_id, actor)
    await session.flush()
    return req


async def assign_members(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                         req: BidRequest, members: list[dict]) -> list[BidMember]:
    """负责人分配投标人员（覆盖式；[{user_id, name, lead}]）。仅制作中/审定中可调整。"""
    if req.status not in (1, 2):
        raise BidStateError(f"仅制作中/审定中可调整分配（当前 {req.status}）")
    rows = await session.execute(
        select(BidMember).where(BidMember.tenant_id == tenant_id, BidMember.request_id == req.id))
    for old in rows.scalars():
        await session.delete(old)
    out = []
    for m in members[:20]:
        row = BidMember(id=new_id(), tenant_id=tenant_id, request_id=req.id,
                        user_id=int(m["user_id"]), user_name=(m.get("name") or "")[:128] or None,
                        role=1 if m.get("lead") else 2, gmt_create_time=datetime.now(UTC))
        session.add(row)
        out.append(row)
    req.assignees = [{"user_id": int(m["user_id"]), "name": m.get("name"), "lead": bool(m.get("lead"))}
                     for m in members[:20]]
    req.gmt_modify_time = datetime.now(UTC)
    await _audit(session, tenant_id, actor, "bid.request.assign", req.id, {},
                 {"members": req.assignees})
    await session.flush()
    return out


async def submit_for_review(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                            req: BidRequest) -> BidRequest:
    """投标人员提交审定（1→2）。制作面权限（被分配人/负责人）在路由层持真实 principal 判定。"""
    if not req.can(2):
        raise BidStateError(f"非法流转 {req.status} → 2（〔T22〕状态机）")
    req.status = 2
    req.gmt_modify_time = datetime.now(UTC)
    await _audit(session, tenant_id, actor, "bid.request.submit", req.id,
                 {"status": 1}, {"status": 2})
    await session.flush()
    return req


async def decide_review(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                        req: BidRequest, decision: str, reason: str | None) -> BidRequest:
    """负责人审定（2→1 打回 / 2→3 同步 CRM）。打回必填理由；同步 CRM 前须有**已审定报价**
    （PRD §5.10「报价必须审定」——无审定报价的标书不得同步）。"""
    if req.status != 2:
        raise BidStateError(f"仅审定中（2）可审（当前 {req.status}）")
    if decision == "reject":
        if not (reason or "").strip():
            raise BidError("打回必填理由", code="BID.REASON_REQUIRED")
        req.status, req.reject_reason = 1, reason[:400]
    else:  # approve → 同步 CRM（审定报价回写商机 + 台账行；人工把关）
        quotes = (await session.execute(
            select(Quote).where(Quote.tenant_id == tenant_id, Quote.request_id == req.id,
                                Quote.status == 2).order_by(Quote.version.desc()))).scalars().all()
        if not quotes:
            raise BidError("同步 CRM 前须有审定通过的报价（PRD §5.10 报价必须审定）——先在报价 Tab 完成审定",
                           code="BID.QUOTE_NOT_APPROVED")
        req.status = 3
        for q in quotes:  # 审定报价标记已同步（〔T54〕状态机 2→3）
            q.status = 3
        from modules.crm.models import CrmOpportunity
        opp = (await session.execute(
            select(CrmOpportunity).where(CrmOpportunity.id == req.opp_id,
                                         CrmOpportunity.tenant_id == tenant_id))).scalar_one_or_none()
        if opp is not None and quotes[0].amount:
            opp.estimate_amount = quotes[0].amount  # 审定报价 → 商机预估金额
        ledger = (await session.execute(
            select(BidLedger).where(BidLedger.tenant_id == tenant_id, BidLedger.opp_id == req.opp_id))).scalar_one_or_none()
        if ledger is None and req.opp_id:
            ledger = BidLedger(id=new_id(), tenant_id=tenant_id, opp_id=req.opp_id,
                               creator_id=actor[0], creator_name=actor[1],
                               gmt_create_time=datetime.now(UTC))
            session.add(ledger)
        if ledger is not None:
            ledger.bid_amount = quotes[0].amount
            ledger.gmt_modified_time = datetime.now(UTC)
    req.gmt_modify_time = datetime.now(UTC)
    await _audit(session, tenant_id, actor, f"bid.request.{decision}", req.id,
                 {"status": 2}, {"status": req.status, "reason": reason})
    await session.flush()
    return req


async def deliver(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                  req: BidRequest) -> BidRequest:
    """递交（3→4）。PRD §3.2 权限矩阵：递交是**商机侧**动作（发起人/管理员），投标线只读——
    权限在路由层判定（requester/admin）。"""
    if not req.can(4):
        raise BidStateError(f"非法流转 {req.status} → 4（须先同步 CRM）")
    req.status = 4
    req.gmt_modify_time = datetime.now(UTC)
    await _audit(session, tenant_id, actor, "bid.request.deliver", req.id,
                 {"status": 3}, {"status": 4})
    await session.flush()
    return req


async def close_request(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                        req: BidRequest, target: int, reason: str | None) -> BidRequest:
    """拒绝受理（0→20，负责人，必填理由）/ 撤回（0→21，发起人——PRD〔R22〕「受理前撤回」）。

    此前实现允许制作中(1)/审定中(2)撤回且不允许待受理撤回——与〔R22〕状态机相反：
    PRD 原文「已撤回（销售在受理前撤回）」，受理后只能走负责人「拒绝受理」旁路。
    """
    if not req.can(target):
        raise BidStateError(f"非法流转 {req.status} → {target}（〔R22〕：撤回仅受理前，拒绝须填理由）")
    if target == 20 and not (reason or "").strip():
        raise BidError("拒绝受理必填理由", code="BID.REASON_REQUIRED")
    prev_status = req.status
    req.status = target
    if target == 20:
        req.reject_reason = (reason or "")[:400]
    req.gmt_modify_time = datetime.now(UTC)
    action = "reject" if target == 20 else "withdraw"
    # before 须取流转前的状态（此前在赋值之后才取，审计里 before/after 同值）
    await _audit(session, tenant_id, actor, f"bid.request.{action}", req.id,
                 {"status": prev_status}, {"status": target, "reason": reason})
    await session.flush()
    return req


# ── 三分册 ────────────────────────────────────────────────────────────────

SECTION_NAMES = {1: "商务标", 2: "资信标", 3: "技术标"}


async def save_section(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                       req: BidRequest, section_type: int, content: str,
                       citations: list | None = None, status: int = 0) -> BidDocSection:
    """分册保存（追加新版本行——P29 版本对比读全链）。

    负责人保存即审定（status=1，PRD §3.2「审定标书三分册」）；投标人员保存为草稿（status=0）。
    被打回（reject_reason 非空）后重存草稿清空打回标记。
    """
    if section_type not in SECTION_NAMES:
        raise BidError(f"非法分册类型 {section_type}（1商务/2资信/3技术）")
    last = (await session.execute(
        select(BidDocSection).where(
            BidDocSection.tenant_id == tenant_id, BidDocSection.request_id == req.id,
            BidDocSection.section_type == section_type).order_by(BidDocSection.version.desc())
    )).scalars().first()
    row = BidDocSection(
        id=new_id(), tenant_id=tenant_id, request_id=req.id, section_type=section_type,
        content=content, version=(last.version + 1) if last else 1, status=status,
        citations=citations, creator_id=actor[0], creator_name=actor[1],
        gmt_create_time=datetime.now(UTC), gmt_modified_time=datetime.now(UTC))
    session.add(row)
    if status == 1:
        await _audit(session, tenant_id, actor, "bid.section.approve", req.id, {},
                     {"section_type": section_type, "version": row.version})
    if req.reject_reason:
        req.reject_reason = None
        req.gmt_modify_time = datetime.now(UTC)
    await session.flush()
    return row


# ── 报价（〔T54〕唯一版本 + 审定制） ──────────────────────────────────────

async def save_quote(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                     req: BidRequest, amount: float, note: str | None = None) -> Quote:
    """投标人员报价（草稿→新版本行；同版本覆盖由 UNIQUE(tenant,opp,version) 兜底）。"""
    if amount is None or amount <= 0:
        raise BidError("报价金额必须大于 0")
    last = (await session.execute(
        select(Quote).where(Quote.tenant_id == tenant_id, Quote.opp_id == req.opp_id)
        .order_by(Quote.version.desc()).limit(1))).scalars().first()
    version = (last.version + 1) if last else 1
    row = Quote(id=new_id(), tenant_id=tenant_id, opp_id=req.opp_id, request_id=req.id,
                amount=amount, version=version, status=0, note=(note or "")[:400] or None,
                creator_id=actor[0], creator_name=actor[1],
                gmt_create_time=datetime.now(UTC))
    session.add(row)
    await session.flush()
    return row


def quote_visible_to(principal, q: Quote) -> bool:
    """报价可见性（〔R15〕数据层口径）：审定（2）/已同步（3）全员可见；
    草稿/待审定仅投标角色（负责人/创建人）可见——sales 不可见未审定报价。"""
    if q.status in (2, 3):
        return True
    return q.creator_id == principal.user_id or principal.data_scope == 3 or "tenant_admin" in principal.roles or "bid_head" in principal.roles


async def review_quote(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                       q: Quote, decision: str, note: str | None = None) -> Quote:
    """负责人审定报价（1待审定 → 2已审定 / 0打回）。报价审定属 global_forbidden——仅人工。"""
    if q.status != 1:
        raise BidStateError(f"仅待审定（1）报价可审（当前 {q.status}）")
    q.status = 2 if decision == "approve" else 0
    q.reviewer_id, q.reviewer_name, q.reviewed_at = actor[0], actor[1], datetime.now(UTC)
    if note:
        q.note = note[:400]
    session.add(SysAuditLog(
        id=new_id(), tenant_id=tenant_id, category="BID", actor_type=1,
        actor_id=actor[0], actor_name=actor[1], action=f"bid.quote.{decision}",
        target_type="crm_quote", target_id=q.id,
        before={"amount": q.amount, "status": 1}, after={"status": q.status}))
    await session.flush()
    return q


async def submit_quote(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                       q: Quote) -> Quote:
    """投标人员提交报价待审（0→1；创建人本人）。"""
    if q.status != 0:
        raise BidStateError(f"仅草稿（0）报价可提交（当前 {q.status}）")
    if q.creator_id != actor[0]:
        raise BidPermError("仅报价创建人可提交审定")
    q.status = 1
    await session.flush()
    return q


# ── 招标文件 ──────────────────────────────────────────────────────────────

PARSE_STATUS = {0: "待解析", 1: "解析中", 2: "已解析", 3: "低置信待人工", 4: "解析失败"}
PARSE_PENDING, PARSE_RUNNING, PARSE_DONE, PARSE_LOWCONF, PARSE_FAILED = 0, 1, 2, 3, 4


async def register_doc(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                       req: BidRequest | None, file_row, doc_type: int) -> TenderDoc:
    """登记招标文件（file 须 purpose=tender 且未隔离）；置解析中并入 file-worker 队列（路由层 kiq）。"""
    row = TenderDoc(id=new_id(), tenant_id=tenant_id, request_id=req.id if req is not None else None,
                    file_id=file_row.id, type=doc_type, parse_status=1,
                    creator_id=actor[0], creator_name=actor[1],
                    gmt_create_time=datetime.now(UTC))
    session.add(row)
    await session.flush()
    return row


# ── 资质到期（〔R43〕/ 60/30 预警） ────────────────────────────────────────

def qualify_visible(q: Qualify, now: datetime | None = None) -> bool:
    """〔R43〕已过期资质对 AI 检索与标书引用不可见（列表页仍可管理查看）。"""
    now = now or datetime.now(UTC)
    expired = q.expired_at if q.expired_at.tzinfo else q.expired_at.replace(tzinfo=UTC)
    return q.status == 1 and expired >= now


def qualify_warn_level(q: Qualify, now: datetime | None = None) -> int | None:
    """预警档位：60 天/30 天（rules/ 每轮调用）；无预警返回 None。"""
    now = now or datetime.now(UTC)
    expired = q.expired_at if q.expired_at.tzinfo else q.expired_at.replace(tzinfo=UTC)
    days = (expired - now).days
    if 0 <= days <= 60:
        return 60 if days > 30 else 30
    return None


async def list_library(session: AsyncSession, tenant_id: int, kind: str, *,
                       only_valid: bool = False, keyword: str | None = None,
                       limit: int = 100):
    """三库列表（资质/业绩/技术）。only_valid=True 供 AI 引用（〔R43〕过滤过期）。"""
    model = {"qualify": Qualify, "performance": Performance, "tech": TechDoc}[kind]
    q = select(model).where(model.tenant_id == tenant_id, model.deleted_at.is_(None))
    if only_valid and kind == "qualify":
        q = q.where(Qualify.expired_at >= datetime.now(UTC), Qualify.status == 1)
    if keyword:
        kw = f"%{keyword}%"
        if kind == "qualify":
            q = q.where(Qualify.name.ilike(kw))
        elif kind == "performance":
            q = q.where(Performance.project_name.ilike(kw) | Performance.customer_name.ilike(kw))
        else:
            q = q.where(TechDoc.title.ilike(kw))
    rows = (await session.execute(q.order_by(model.id.desc()).limit(min(limit, 200)))).scalars().all()
    return list(rows)


async def get_request(session: AsyncSession, tenant_id: int, request_id: int) -> BidRequest:
    row = (await session.execute(
        select(BidRequest).where(BidRequest.id == request_id, BidRequest.tenant_id == tenant_id,
                                 BidRequest.deleted_at.is_(None)))).scalar_one_or_none()
    if row is None:
        raise BidNotFound()
    return row


async def get_tendering_info(session: AsyncSession, tenant_id: int, info_id: int) -> TenderingInfo:
    row = (await session.execute(
        select(TenderingInfo).where(TenderingInfo.id == info_id, TenderingInfo.tenant_id == tenant_id,
                                    TenderingInfo.id.isnot(None)))).scalar_one_or_none()
    if row is None:
        raise BidNotFound()
    return row


def tendering_due_days(info: TenderingInfo, now: datetime | None = None) -> int | None:
    """距投标/开标节点剩余天数（P33 倒计时；节点字段 tender_time）。"""
    if info.tender_time is None:
        return None
    now = now or datetime.now(UTC)
    t = info.tender_time if info.tender_time.tzinfo else info.tender_time.replace(tzinfo=UTC)
    return (t - now).days
