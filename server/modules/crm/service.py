"""CRM 主线服务（TECH §4）：线索 / 客户 / 联系人 / 商机 / 跟进 / 任务 + 立项事务。

立项事务（BUILD_ITERATIONS §3 I0；PRD §5.1 立项规则 5；TECH 〔R27〕）：
  确认后**一个事务**生成 客户+联系人+商机，crm_lead 回填 project_id/customer_id、status=3，
  保留链路（lead_id / lead 侧 project_id）；I0 手动确认，I5 起 A2 经 crm.lead.establish Plan 提案。

写入审计口径：actor_type 1人/3规则（rules/ 写入），AI 写入 2（I1 起经 ai_action）。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from infra.security import blind_index, encrypt_field, mask_mobile
from modules.identity.models import SysAuditLog
from .models import (
    CrmActivity,
    CrmContact,
    CrmCustomer,
    CrmLead,
    CrmLeadLog,
    CrmOpportunity,
    CrmStageTemplate,
    CrmTask,
    CrmOpportunityStage,
    CrmVisit,
)


async def _audit(
    session: AsyncSession, tenant_id: int, actor: tuple[int, str], action: str,
    target_type: str, target_id: int | None, before: dict | None = None, after: dict | None = None,
) -> None:
    """业务写审计（P54 口径：append-only；I8 加哈希链）。"""
    uid, uname = actor
    session.add(
        SysAuditLog(
            id=new_id(), tenant_id=tenant_id, category="CRM", actor_type=1,
            actor_id=uid, actor_name=uname, action=action,
            target_type=target_type, target_id=str(target_id) if target_id else None,
            before=before, after=after,
        )
    )

ACTOR_TYPE_RULE = 3  # rules/ 写入标记（TECH §2〔T20〕：人/AI/规则/系统代理/集成）

DEFAULT_STAGE_TEMPLATE = {
    "code": "core_default",
    "name": "通用项目阶段",
    "stages": [
        {"code": "init", "name": "初步接触", "rate": 10, "order": 1},
        {"code": "research", "name": "方案研究", "rate": 25, "order": 2},
        {"code": "proposal", "name": "方案编制", "rate": 45, "order": 3},
        {"code": "bid", "name": "投标中", "rate": 70, "order": 4},
        {"code": "negotiation", "name": "合同谈判", "rate": 85, "order": 5},
        {"code": "won", "name": "赢单", "rate": 100, "order": 6, "terminal": True, "end_type": 1},
        {"code": "lost", "name": "输单", "rate": 0, "order": 7, "terminal": True, "end_type": 2},
        {"code": "closed", "name": "关闭", "rate": 0, "order": 8, "terminal": True, "end_type": 3},
    ],
}


class NotFound(Exception):
    code = "COMMON.NOT_FOUND"


class ValidationError(Exception):
    code = "COMMON.INVALID"

    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.errors = [msg]


# ---------------- 线索 ----------------

async def create_lead(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmLead:
    uid, uname = actor
    code = payload.get("lead_unique_code") or f"L{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}{new_id() % 1000:03d}"
    # 联系手机号三列制（TECH 〔T11〕）：明文不落库，cipher/hash/mask 三列
    mobile = payload.get("contact_mobile")
    m_cipher = encrypt_field(tenant_id, mobile) if mobile else None
    m_hash = blind_index(tenant_id, mobile) if mobile else None
    m_mask = mask_mobile(mobile) if mobile else None
    lead = CrmLead(
        id=new_id(), tenant_id=tenant_id,
        lead_unique_code=code, project_name=payload["project_name"],
        source_type=payload.get("source_type", 7), channel_code=payload.get("channel_code"),
        intent_amount=payload.get("intent_amount"),
        owner_user_id=payload.get("owner_user_id") or uid,
        assigned_at=datetime.now(UTC),
        region=payload.get("region"), contact_name=payload.get("contact_name"),
        contact_mobile_cipher=m_cipher, contact_mobile_hash=m_hash, contact_mobile_mask=m_mask,
        telephone=payload.get("telephone"), email=payload.get("email"), wechat=payload.get("wechat"),
        industry=payload.get("industry"), project_type=payload.get("project_type"),
        tender_code=payload.get("tender_code"), estimate_bid_date=payload.get("estimate_bid_date"),
        status=0, creator_id=uid, creator_name=uname,
    )
    session.add(lead)
    await session.flush()
    session.add(CrmLeadLog(id=new_id(), tenant_id=tenant_id, lead_id=lead.id, oper_type=1, origin=None, target={"user_id": lead.owner_user_id}, note="创建线索", creator_id=uid, creator_name=uname))
    await _audit(session, tenant_id, actor, "lead.create", "crm_lead", lead.id, after={"project_name": lead.project_name})
    return lead


async def get_lead(session: AsyncSession, tenant_id: int, lead_id: int) -> CrmLead:
    lead = (
        await session.execute(
            select(CrmLead).where(CrmLead.id == lead_id, CrmLead.tenant_id == tenant_id, CrmLead.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if lead is None:
        raise NotFound("线索不存在")
    return lead


async def update_lead_status(session: AsyncSession, tenant_id: int, lead_id: int, status: int, actor: tuple[int, str] | None = None, note: str = "") -> CrmLead:
    lead = await get_lead(session, tenant_id, lead_id)
    uid, uname = actor or (0, "rule")
    lead.status = status
    if actor:
        lead.modifier_id, lead.modifier_name = uid, uname
        lead.actor_type = 1
    else:  # rules/ 写入：actor_type=rule（PRD 原则 12 审计区分）
        lead.actor_type = ACTOR_TYPE_RULE
        lead.modifier_id, lead.modifier_name = 0, "rule"
    await session.flush()
    session.add(CrmLeadLog(id=new_id(), tenant_id=tenant_id, lead_id=lead.id, oper_type=1, target={"status": status}, note=note or f"状态→{status}", actor_type=lead.actor_type, creator_id=uid, creator_name=uname))
    return lead


# ---------------- 立项事务 ----------------

async def establish_lead(
    session: AsyncSession,
    tenant_id: int,
    lead_id: int,
    actor: tuple[int, str],
    customer_name: str | None = None,
    social_credit_code: str | None = None,
) -> tuple[CrmCustomer, CrmContact, CrmOpportunity]:
    """立项事务：一个事务生成 客户+联系人+商机，回填链路（TECH §4.1〔R27〕）。I0 手动确认。"""
    uid, uname = actor
    lead = await get_lead(session, tenant_id, lead_id)
    if lead.status == 3:
        raise ValidationError("线索已立项")
    if lead.status == 4:
        raise ValidationError("无效线索不可立项")

    customer_name = customer_name or lead.project_name
    # 查重：同租户同名客户（部分唯一索引 deleted_at IS NULL；I7 接集团查重）
    dup = (
        await session.execute(
            select(CrmCustomer).where(
                CrmCustomer.tenant_id == tenant_id,
                CrmCustomer.customer_name == customer_name,
                CrmCustomer.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ValidationError(f"客户已存在（撞单校验）：{customer_name}")

    customer = CrmCustomer(
        id=new_id(), tenant_id=tenant_id,
        customer_code=f"C{new_id() % 100000000:08d}", customer_name=customer_name,
        social_credit_code=social_credit_code,
        owner_user_id=lead.owner_user_id or uid,
        mobile_hash=lead.contact_mobile_hash, mobile_mask=lead.contact_mobile_mask,
        creator_id=uid, creator_name=uname,
    )
    contact = CrmContact(
        id=new_id(), tenant_id=tenant_id,
        customer_id=customer.id, name=lead.contact_name or customer_name,
        mobile_cipher=lead.contact_mobile_cipher, mobile_hash=lead.contact_mobile_hash,
        mobile_mask=lead.contact_mobile_mask, telephone=lead.telephone, email=lead.email,
        is_primary=True, creator_id=uid, creator_name=uname,
    )
    customer.primary_contact_id = contact.id

    template = (
        await session.execute(
            select(CrmStageTemplate).where(CrmStageTemplate.tenant_id == tenant_id, CrmStageTemplate.is_default.is_(True), CrmStageTemplate.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    stage_code = None
    if template:
        first = (
            await session.execute(
                select(CrmOpportunityStage)
                .where(CrmOpportunityStage.template_id == template.id, CrmOpportunityStage.deleted_at.is_(None))
                .order_by(CrmOpportunityStage.order_num)
                .limit(1)
            )
        ).scalar_one_or_none()
        stage_code = first.code if first else None

    opportunity = CrmOpportunity(
        id=new_id(), tenant_id=tenant_id,
        project_name=lead.project_name, customer_id=customer.id,
        tender_code=lead.tender_code, owner_user_id=lead.owner_user_id or uid,
        stage_template_id=template.id if template else None, stage_code=stage_code,
        estimate_amount=lead.intent_amount, estimate_bid_date=lead.estimate_bid_date,
        lead_id=lead.id, creator_id=uid, creator_name=uname,
    )

    # 回填链路（同一事务）
    lead.customer_id = customer.id
    lead.project_id = opportunity.id
    lead.status = 3

    session.add_all([customer, contact, opportunity])
    await session.flush()
    session.add(
        CrmLeadLog(id=new_id(), tenant_id=tenant_id, lead_id=lead.id, oper_type=4,
                   target={"customer_id": customer.id, "opportunity_id": opportunity.id},
                   note="立项（一个事务生成客户+联系人+商机）",
                   creator_id=uid, creator_name=uname)
    )
    await _audit(session, tenant_id, actor, "lead.establish", "crm_lead", lead.id,
                 after={"customer_id": customer.id, "opportunity_id": opportunity.id, "lead_status": lead.status})
    return customer, contact, opportunity


# ---------------- 客户 / 联系人 ----------------

async def get_customer(session: AsyncSession, tenant_id: int, customer_id: int) -> CrmCustomer:
    row = (
        await session.execute(
            select(CrmCustomer).where(CrmCustomer.id == customer_id, CrmCustomer.tenant_id == tenant_id, CrmCustomer.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("客户不存在")
    return row


async def list_customers(session: AsyncSession, tenant_id: int, keyword: str | None = None, page: int = 1, page_size: int = 50) -> tuple[list[CrmCustomer], int]:
    """列表：P95 <500ms 基线口径；分页默认 50 硬上限 500（TOOLS §4，I4 起全局生效，先落约定）。"""
    from sqlalchemy import func

    page_size = min(page_size, 500)
    conds = [CrmCustomer.tenant_id == tenant_id, CrmCustomer.deleted_at.is_(None)]
    if keyword:
        conds.append(CrmCustomer.customer_name.ilike(f"%{keyword}%"))
    total = (await session.execute(select(func.count()).select_from(CrmCustomer).where(*conds))).scalar_one()
    rows = (
        await session.execute(
            select(CrmCustomer).where(*conds).order_by(CrmCustomer.id.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()
    return rows, total


# ---------------- 商机 ----------------

async def get_opportunity(session: AsyncSession, tenant_id: int, opp_id: int) -> CrmOpportunity:
    row = (
        await session.execute(
            select(CrmOpportunity).where(CrmOpportunity.id == opp_id, CrmOpportunity.tenant_id == tenant_id, CrmOpportunity.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("商机不存在")
    return row


async def update_opportunity_stage(session: AsyncSession, tenant_id: int, opp_id: int, stage_code: str, actor: tuple[int, str]) -> CrmOpportunity:
    """阶段推进（I0 人工拖拽/编辑；I5 起走 Plan 人确认）。"""
    opp = await get_opportunity(session, tenant_id, opp_id)
    uid, uname = actor
    if opp.stage_code and opp.stage_code == stage_code:
        return opp
    opp.stage_code = stage_code
    opp.modifier_id, opp.modifier_name = uid, uname
    await session.flush()
    await _audit(session, tenant_id, actor, "opportunity.stage", "crm_opportunity", opp.id, after={"stage_code": stage_code})
    session.add(
        CrmActivity(id=new_id(), tenant_id=tenant_id, activity_type=3, activity_type_id=opp.id,
                    category="stage_change", content=f"阶段推进至 {stage_code}", creator_id=uid, creator_name=uname)
    )
    return opp


# ---------------- 跟进 ----------------

async def create_activity(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmActivity:
    """跟进记录：activity_type 1线索/2客户/3商机；同步刷新主表 last_time/last_content。"""
    uid, uname = actor
    act = CrmActivity(
        id=new_id(), tenant_id=tenant_id,
        activity_type=payload["activity_type"], activity_type_id=payload["activity_type_id"],
        category=payload.get("category", "follow"), content=payload.get("content"),
        related_ids=payload.get("related_ids"), next_time=payload.get("next_time"),
        lng=payload.get("lng"), lat=payload.get("lat"), location_text=payload.get("location_text"),
        creator_id=uid, creator_name=uname,
    )
    session.add(act)

    # 冗余最后跟进（TECH §4.1/§4.2 last_time/last_content）
    at, aid = payload["activity_type"], payload["activity_type_id"]
    now = datetime.now(UTC)
    if at == 1:
        lead = await get_lead(session, tenant_id, aid)
        if lead.status == 0:
            lead.status = 1  # 首次跟进：待处理→跟进中
        lead.last_time, lead.last_content = now, (payload.get("content") or "")[:500]
        lead.modifier_id, lead.modifier_name = uid, uname
    elif at == 2:
        cust = await get_customer(session, tenant_id, aid)
        cust.last_time, cust.last_content = now, (payload.get("content") or "")[:500]
        cust.modifier_id, cust.modifier_name = uid, uname
    elif at == 3:
        opp = await get_opportunity(session, tenant_id, aid)
        opp.last_time = now
        opp.modifier_id, opp.modifier_name = uid, uname
    await session.flush()
    return act


# ---------------- 任务 ----------------

async def create_task(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmTask:
    uid, uname = actor
    task = CrmTask(
        id=new_id(), tenant_id=tenant_id, title=payload["title"],
        description=payload.get("description"), owner_user_id=payload.get("owner_user_id") or uid,
        deadline=payload.get("deadline"), related=payload.get("related"),
        status=0, creator_id=uid, creator_name=uname,
    )
    session.add(task)
    await session.flush()
    await _audit(session, tenant_id, actor, "task.create", "crm_task", task.id, after={"title": task.title})
    return task


async def complete_task(session: AsyncSession, tenant_id: int, task_id: int, actor: tuple[int, str], note: str = "") -> CrmTask:
    task = (
        await session.execute(
            select(CrmTask).where(CrmTask.id == task_id, CrmTask.tenant_id == tenant_id, CrmTask.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if task is None:
        raise NotFound("任务不存在")
    uid, uname = actor
    task.status = 1
    task.completed_at = datetime.now(UTC)
    task.complete_note = note or None
    task.modifier_id, task.modifier_name = uid, uname
    await session.flush()
    return task


def ensure_default_stage_template_sync() -> dict:
    return DEFAULT_STAGE_TEMPLATE


# ---------------- 直连建档（老客户直接建/老客户新项目） ----------------

async def create_customer(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmCustomer:
    """直接建客户（不经线索立项）：老客户建档场景。查重：同租户同名客户。"""
    uid, uname = actor
    name = payload["customer_name"]
    dup = (
        await session.execute(
            select(CrmCustomer).where(CrmCustomer.tenant_id == tenant_id, CrmCustomer.customer_name == name, CrmCustomer.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ValidationError(f"客户已存在（撞单校验）：{name}")
    mobile = payload.get("mobile")
    cust = CrmCustomer(
        id=new_id(), tenant_id=tenant_id,
        customer_code=f"C{new_id() % 100000000:08d}", customer_name=name,
        social_credit_code=payload.get("social_credit_code"),
        enterprise_category=payload.get("enterprise_category"), enterprise_nature=payload.get("enterprise_nature"),
        owner_user_id=payload.get("owner_user_id") or uid,
        mobile_cipher=encrypt_field(tenant_id, mobile) if mobile else None,
        mobile_hash=blind_index(tenant_id, mobile) if mobile else None,
        mobile_mask=mask_mobile(mobile) if mobile else None,
        telephone=payload.get("telephone"), email=payload.get("email"), website=payload.get("website"),
        region=payload.get("region"), address=payload.get("address"),
        creator_id=uid, creator_name=uname,
    )
    session.add(cust)
    await session.flush()
    await _audit(session, tenant_id, actor, "customer.create", "crm_customer", cust.id, after={"customer_name": name})
    return cust


async def create_opportunity(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmOpportunity:
    """客户下直接建商机（老客户新项目场景）；customer_id 必填（TECH §4.3 商机必挂客户）。"""
    uid, uname = actor
    await get_customer(session, tenant_id, payload["customer_id"])
    template = (
        await session.execute(
            select(CrmStageTemplate).where(CrmStageTemplate.tenant_id == tenant_id, CrmStageTemplate.is_default.is_(True), CrmStageTemplate.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    stage_code = None
    if template:
        first = (
            await session.execute(
                select(CrmOpportunityStage)
                .where(CrmOpportunityStage.template_id == template.id, CrmOpportunityStage.deleted_at.is_(None))
                .order_by(CrmOpportunityStage.order_num)
                .limit(1)
            )
        ).scalar_one_or_none()
        stage_code = first.code if first else None
    opp = CrmOpportunity(
        id=new_id(), tenant_id=tenant_id,
        project_name=payload["project_name"], customer_id=payload["customer_id"],
        tender_code=payload.get("tender_code"),
        owner_user_id=payload.get("owner_user_id") or uid,
        stage_template_id=template.id if template else None, stage_code=stage_code,
        estimate_amount=payload.get("estimate_amount"), estimate_bid_date=payload.get("estimate_bid_date"),
        bidding_type=payload.get("bidding_type"),
        creator_id=uid, creator_name=uname,
    )
    session.add(opp)
    await session.flush()
    await _audit(session, tenant_id, actor, "opportunity.create", "crm_opportunity", opp.id,
                 after={"customer_id": opp.customer_id, "project_name": opp.project_name})
    return opp


async def create_contact(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmContact:
    """客户下新增联系人（手机号三列制）。"""
    uid, uname = actor
    await get_customer(session, tenant_id, payload["customer_id"])
    mobile = payload.get("mobile")
    contact = CrmContact(
        id=new_id(), tenant_id=tenant_id,
        customer_id=payload["customer_id"], name=payload["name"],
        mobile_cipher=encrypt_field(tenant_id, mobile) if mobile else None,
        mobile_hash=blind_index(tenant_id, mobile) if mobile else None,
        mobile_mask=mask_mobile(mobile) if mobile else None,
        telephone=payload.get("telephone"), email=payload.get("email"),
        post=payload.get("post"), decision_role=payload.get("decision_role"),
        is_primary=bool(payload.get("is_primary", False)),
        creator_id=uid, creator_name=uname,
    )
    session.add(contact)
    await session.flush()
    await _audit(session, tenant_id, actor, "contact.create", "crm_contact", contact.id, after={"name": contact.name, "customer_id": contact.customer_id})
    return contact

# ---------------- 商机终态与软删/回收站（业务闭环补齐） ----------------

async def end_opportunity(session: AsyncSession, tenant_id: int, opp_id: int, actor: tuple[int, str],
                          end_type: int, close_reason_code: str | None = None, end_reason: str | None = None) -> CrmOpportunity:
    """商机终态置位（TECH §4.3 〔T10〕）：1赢单/2输单/3关闭。赢单/输单后商机不再是进行中。"""
    opp = await get_opportunity(session, tenant_id, opp_id)
    if opp.end_type is not None:
        raise ValidationError(f"商机已处于终态（{opp.end_type}），不可重复置位")
    if end_type not in (1, 2, 3):
        raise ValidationError("非法终态")
    uid, uname = actor
    opp.end_type = end_type
    opp.close_reason_code = close_reason_code
    opp.end_reason = end_reason
    opp.modifier_id, opp.modifier_name = uid, uname
    await session.flush()
    await _audit(session, tenant_id, actor, "opportunity.end", "crm_opportunity", opp.id,
                 before={"end_type": None}, after={"end_type": end_type, "close_reason_code": close_reason_code})
    session.add(
        CrmActivity(id=new_id(), tenant_id=tenant_id, activity_type=3, activity_type_id=opp.id,
                    category="end", content=f"商机终态：{['', '赢单', '输单', '关闭'][end_type]}",
                    creator_id=uid, creator_name=uname)
    )
    return opp


async def soft_delete(session: AsyncSession, tenant_id: int, obj_type: str, obj_id: int,
                      actor: tuple[int, str]) -> None:
    """软删两态（TECH 〔T1〕）：deleted_at 置位 + archive_state=1（回收站，30 天可恢复）。

    只对 I0 已交付的对象开放：lead(1) / customer(2) / task(3) / opportunity(4)。
    """
    uid, uname = actor
    model = {1: CrmLead, 2: CrmCustomer, 3: CrmTask, 4: CrmOpportunity}.get(obj_type)
    if model is None:
        raise ValidationError("非法对象类型")
    row = (
        await session.execute(
            select(model).where(model.id == obj_id, model.tenant_id == tenant_id, model.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("对象不存在或已删除")
    row.deleted_at = datetime.now(UTC)
    row.archive_state = 1  # 回收站（可恢复 30 天）
    row.modifier_id, row.modifier_name = uid, uname
    await session.flush()
    await _audit(session, tenant_id, actor, f"{obj_type}.delete", "soft_delete", obj_id,
                 after={"archive_state": 1})


async def restore(session: AsyncSession, tenant_id: int, obj_type: int, obj_id: int, actor: tuple[int, str]) -> None:
    """回收站恢复：deleted_at 清空 + archive_state 归 0。"""
    uid, uname = actor
    model = {1: CrmLead, 2: CrmCustomer, 3: CrmTask, 4: CrmOpportunity}.get(obj_type)
    if model is None:
        raise ValidationError("非法对象类型")
    row = (
        await session.execute(
            select(model).where(
                model.id == obj_id, model.tenant_id == tenant_id,
                model.deleted_at.is_not(None), model.archive_state == 1,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("回收站中不存在该记录（可能已封存）")
    row.deleted_at = None
    row.archive_state = 0
    row.modifier_id, row.modifier_name = uid, uname
    await session.flush()
    await _audit(session, tenant_id, actor, f"{obj_type}.restore", "recycle", obj_id, after={"archive_state": 0})

# ---------------- 拜访/签到（TECH §4.6；I0-M 提前基础版） ----------------

async def create_visit_plan(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmVisit:
    """① 创建拜访计划：拜访哪个客户（的哪个项目）+ 计划时间 + 目的。状态=计划中。

    业务流（用户定案 2026-11-21）：先有计划 → 按计划到场打卡 → 打卡即跟进+签到合一。
    """
    uid, uname = actor
    if not any(payload.get(k) for k in ("customer_id", "opp_id", "lead_id")):
        raise ValidationError("拜访计划必须关联客户/商机/线索至少其一")
    if not payload.get("plan_time"):
        raise ValidationError("计划拜访时间必填")
    # 关联自由组合：客户+商机可同时关联（商机挂客户下）；选商机未选客户 → 自动带出所属客户
    customer_id = payload.get("customer_id")
    opp_id = payload.get("opp_id")
    if opp_id and not customer_id:
        opp = (
            await session.execute(
                select(CrmOpportunity).where(CrmOpportunity.id == opp_id, CrmOpportunity.tenant_id == tenant_id, CrmOpportunity.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if opp is None:
            raise NotFound("关联的商机不存在")
        customer_id = opp.customer_id
    visit = CrmVisit(
        id=new_id(), tenant_id=tenant_id,
        customer_id=customer_id, opp_id=opp_id, lead_id=payload.get("lead_id"),
        plan_time=payload.get("plan_time"), visit_type=payload.get("visit_type", 1),
        purpose=payload.get("purpose"),
        status=0,  # 计划中
        creator_id=uid, creator_name=uname,
    )
    session.add(visit)
    await session.flush()
    await _audit(session, tenant_id, actor, "visit.plan", "crm_visit", visit.id,
                 after={"plan_time": str(payload.get("plan_time")), "purpose": payload.get("purpose")})
    return visit


async def visit_signin(session: AsyncSession, tenant_id: int, visit_id: int, actor: tuple[int, str],
                       sign_lat: float | None, sign_lng: float | None,
                       record_content: str | None, location_text: str | None) -> CrmVisit:
    """② 到场打卡：GPS 自动采集 + 拜访记录提交 —— 签到与跟进记录**合一存储**。

    打卡即跟进：时间线生成带定位的拜访记录（category=visit）。
    """
    uid, uname = actor
    visit = (
        await session.execute(
            select(CrmVisit).where(CrmVisit.id == visit_id, CrmVisit.tenant_id == tenant_id, CrmVisit.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if visit is None:
        raise NotFound("拜访计划不存在")
    if visit.status != 0:
        raise ValidationError(f"该计划状态为 {visit.status}（0计划中），已打卡或取消不可重复操作")

    visit.sign_lat = sign_lat
    visit.sign_lng = sign_lng
    visit.sign_time = datetime.now(UTC)
    visit.location_text = location_text
    visit.record_content = record_content
    visit.status = 1  # 已完成（已签到）
    visit.modifier_id, visit.modifier_name = uid, uname
    await session.flush()

    # 打卡即跟进：时间线生成带定位的拜访记录（这是"提交跟进"的本体）
    target_type = 2 if visit.customer_id else (3 if visit.opp_id else 1)
    target_id = visit.customer_id or visit.opp_id or visit.lead_id
    loc = location_text or (f"{sign_lat:.5f}, {sign_lng:.5f}" if sign_lat is not None else None)
    session.add(
        CrmActivity(id=new_id(), tenant_id=tenant_id, activity_type=target_type, activity_type_id=target_id,
                    category="visit",
                    content=f"[拜访签到] {visit.purpose or ''}{'：' if visit.purpose else ''}{record_content or ''}（位置：{loc}）",
                    lng=sign_lng, lat=sign_lat, location_text=loc,
                    creator_id=uid, creator_name=uname)
    )
    await _audit(session, tenant_id, actor, "visit.signin", "crm_visit", visit.id,
                 after={"status": 1, "sign_lat": sign_lat, "sign_lng": sign_lng, "has_content": bool(record_content)})
    return visit


async def cancel_visit(session: AsyncSession, tenant_id: int, visit_id: int, actor: tuple[int, str], reason: str | None = None) -> CrmVisit:
    """取消拜访计划。"""
    uid, uname = actor
    visit = (
        await session.execute(
            select(CrmVisit).where(CrmVisit.id == visit_id, CrmVisit.tenant_id == tenant_id, CrmVisit.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if visit is None:
        raise NotFound("拜访计划不存在")
    if visit.status != 0:
        raise ValidationError("仅计划中的拜访可取消")
    visit.status = 2
    visit.modifier_id, visit.modifier_name = uid, uname
    if reason:
        visit.purpose = f"{visit.purpose or ''}（取消原因：{reason}）"
    await session.flush()
    await _audit(session, tenant_id, actor, "visit.cancel", "crm_visit", visit.id, after={"status": 2})
    return visit


async def list_visits(session: AsyncSession, tenant_id: int, status: int | None = None,
                      page: int = 1, page_size: int = 50):
    """拜访列表：按状态过滤（0我的计划 / 1已完成拜访）。"""
    from sqlalchemy import func

    page_size = min(page_size, 500)
    conds = [CrmVisit.tenant_id == tenant_id, CrmVisit.deleted_at.is_(None)]
    if status is not None:
        conds.append(CrmVisit.status == status)
    total = (await session.execute(select(func.count()).select_from(CrmVisit).where(*conds))).scalar_one()
    rows = (
        await session.execute(
            select(CrmVisit).where(*conds).order_by(CrmVisit.id.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()
    return rows, total
