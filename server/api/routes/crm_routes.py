"""CRM 业务路由（线索/客户/商机/跟进/任务）。响应形态 {code, data, total}（TECH §7）。"""

from __future__ import annotations

from datetime import datetime
import json

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, func, text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.crm import service as crm
from modules.crm.models import CrmLead, CrmOpportunity
from ..deps import actor_of, ensure_owner_visible, require_principal
from modules.identity.service import PrincipalContext, kb_tokens

router = APIRouter(tags=["crm"])


class LeadCreate(BaseModel):
    project_name: str = Field(min_length=2, max_length=255)
    source_type: int = 7
    intent_amount: float | None = None
    owner_user_id: int | None = None
    contact_name: str | None = Field(default=None, max_length=128)
    contact_mobile: str | None = Field(default=None, max_length=32)
    tender_code: str | None = Field(default=None, max_length=128)
    estimate_bid_date: str | None = None
    industry: str | None = None
    project_type: str | None = None


class EstablishBody(BaseModel):
    customer_name: str | None = Field(default=None, max_length=255)
    social_credit_code: str | None = Field(default=None, max_length=32)


class FollowBody(BaseModel):
    activity_type: int = Field(ge=1, le=12)
    activity_type_id: int
    content: str | None = None
    next_time: str | None = None
    category: str = "follow"
    lng: float | None = None
    lat: float | None = None
    location_text: str | None = None


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None
    owner_user_id: int | None = None
    deadline: str | None = None
    related: dict | None = None


def _lead_dto(lead: CrmLead) -> dict:
    return {
        "id": lead.id, "lead_unique_code": lead.lead_unique_code, "project_name": lead.project_name,
        "source_type": lead.source_type, "status": lead.status, "intent_amount": lead.intent_amount,
        "owner_user_id": lead.owner_user_id, "contact_name": lead.contact_name,
        "contact_mobile_mask": lead.contact_mobile_mask, "tender_code": lead.tender_code,
        "estimate_bid_date": lead.estimate_bid_date, "last_time": lead.last_time,
        "stale": bool((lead.ext or {}).get("stale")), "project_id": lead.project_id,
        "customer_id": lead.customer_id, "gmt_create_time": lead.gmt_create_time,
    }


def _opp_dto(opp: CrmOpportunity) -> dict:
    return {
        "id": opp.id, "project_name": opp.project_name, "customer_id": opp.customer_id,
        "stage_code": opp.stage_code, "win_rate": opp.win_rate, "estimate_amount": opp.estimate_amount,
        "owner_user_id": opp.owner_user_id, "end_type": opp.end_type,
        "close_reason_code": opp.close_reason_code, "end_reason": opp.end_reason,
        "estimate_bid_date": opp.estimate_bid_date, "tender_code": opp.tender_code,
        "bidding_type": opp.bidding_type, "tender_opening_time": opp.tender_opening_time,
        "window_expired": bool((opp.ext or {}).get("window_expired")), "lead_id": opp.lead_id,
        "last_time": opp.last_time, "gmt_create_time": opp.gmt_create_time,
    }


# ---------------- 线索（P03/P04） ----------------

@router.get("/leads")
async def list_leads(
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
    scene: str | None = None,
    keyword: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
):
    from sqlalchemy import func, select

    conds = [CrmLead.tenant_id == principal.tenant_id, CrmLead.deleted_at.is_(None)]
    # 数据范围（v1：本人/全租户；本部门含子树随 dept_path 展开，I1 令牌闭包判定接管）
    if principal.data_scope == 1:
        conds.append(CrmLead.owner_user_id == principal.user_id)
    if keyword:
        conds.append(CrmLead.project_name.ilike(f"%{keyword}%"))
    if scene == "pending":
        conds.append(CrmLead.status == 0)
    elif scene == "following":
        conds.append(CrmLead.status == 1)
    elif scene == "nurture":
        conds.append(CrmLead.status == 2)
    elif scene == "stale":
        conds.append(CrmLead.status.in_([0, 1]))
    total = (await session.execute(select(func.count()).select_from(CrmLead).where(*conds))).scalar_one()
    rows = (await session.execute(select(CrmLead).where(*conds).order_by(CrmLead.id.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return {"code": "OK", "data": [_lead_dto(r) for r in rows], "total": total}


@router.post("/leads", status_code=201)
async def create_lead(body: LeadCreate, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    lead = await crm.create_lead(session, principal.tenant_id, actor_of(principal), body.model_dump())
    from ..trigger_bridge import dispatch_event

    await dispatch_event("crm.lead.created", principal.tenant_id,
                         {"obj_type": "crm_lead", "obj_id": int(lead.id),
                          "owner_user_id": lead.owner_user_id})  # B-R02 PRD #1
    await session.commit()
    return {"code": "OK", "data": _lead_dto(lead)}


@router.get("/leads/{lead_id}")
async def get_lead(lead_id: int, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    lead = await crm.get_lead(session, principal.tenant_id, lead_id)
    ensure_owner_visible(principal, lead.owner_user_id)  # scope=1 详情不可越权读（G1-1：与不存在不可区分）
    return {"code": "OK", "data": _lead_dto(lead)}


@router.post("/leads/{lead_id}/establish")
async def establish(lead_id: int, body: EstablishBody, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """立项（手动确认；I0 一个事务生成 客户+联系人+商机并回填链路）。"""
    lead = await crm.get_lead(session, principal.tenant_id, lead_id)
    ensure_owner_visible(principal, lead.owner_user_id)
    try:
        customer, contact, opp = await crm.establish_lead(
            session, principal.tenant_id, lead_id, actor_of(principal),
            body.customer_name, body.social_credit_code,
        )
    except crm.ValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    await session.commit()
    from ..trigger_bridge import dispatch_event

    await dispatch_event("crm.lead.established", principal.tenant_id,
                         {"obj_type": "crm_lead", "obj_id": int(lead_id),
                          "customer_id": int(customer.id), "opportunity_id": int(opp.id),
                          "owner_user_id": lead.owner_user_id})  # B-R02 PRD #13
    return {
        "code": "OK",
        "data": {
            "customer": {"id": customer.id, "customer_name": customer.customer_name, "customer_code": customer.customer_code},
            "contact": {"id": contact.id, "name": contact.name},
            "opportunity": _opp_dto(opp),
        },
    }


@router.post("/leads/{lead_id}/status")
async def set_lead_status(lead_id: int, body: dict, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    status = int(body.get("status", -1))
    # 3=已立项只能经 /establish 立项事务置位（一个事务生成客户+联系人+商机并回填链路，
    # PRD §5.1 立项规则 5；2026-11-22 修复：此前手动置 3 产生「已立项但无客户/商机」脏状态）
    if status not in (0, 1, 2, 4):
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID",
                                                     "errors": ["非法状态（3=已立项须经立项事务）"]})
    lead = await crm.get_lead(session, principal.tenant_id, lead_id)
    ensure_owner_visible(principal, lead.owner_user_id)
    lead = await crm.update_lead_status(session, principal.tenant_id, lead_id, status, actor_of(principal), body.get("note", ""))
    await session.commit()
    return {"code": "OK", "data": _lead_dto(lead)}


# ---------------- 客户（P07/P08） ----------------

@router.get("/customers")
async def list_customers(
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
    keyword: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
):
    rows, total = await crm.list_customers(
        session, principal.tenant_id, keyword, page, page_size,
        only_owner_user_id=principal.user_id if principal.data_scope == 1 else None,
    )
    return {
        "code": "OK", "total": total,
        "data": [
            {"id": c.id, "customer_code": c.customer_code, "customer_name": c.customer_name,
             "owner_user_id": c.owner_user_id, "mobile_mask": c.mobile_mask, "last_time": c.last_time,
             "protect_until": c.protect_until}
            for c in rows
        ],
    }


@router.post("/customers/{customer_id}/ai-profile")
async def customer_ai_profile(customer_id: int, session: AsyncSession = Depends(provide_session),
                              principal: PrincipalContext = Depends(require_principal)):
    """C-R07 客户 360 AI 画像：确定性投影事实包 → LLM 摘要（结论回指事实包字段）→ 派生层草案。

    判断归模型、事实归代码〔§5.0〕：计数/金额合计为确定性查询；画像可重算（同 kind 覆盖）；
    前端渲染带「AI 生成」标识（C-R10）。"""
    from ..deps import ensure_ai_live
    from .flags import is_flag_on

    await ensure_ai_live(principal)
    if not await is_flag_on(principal.tenant_id, "ff_tools"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED",
                                                     "message": "AI 画像未开启（ff_tools）"})
    from sqlalchemy import select as _select
    from sqlalchemy import text as _t

    from ai.ledger import AgentRun
    from infra.llm_gateway import LlmUnavailable
    from infra.snowflake import new_id
    from modules.crm.customer360_ai import AGENT_ID, SKILL_ID, build_factpack, memory_notes, profile_summary

    cust = await crm.get_customer(session, principal.tenant_id, customer_id)
    ensure_owner_visible(principal, cust.owner_user_id)  # 与 360 页同口径（scope=1 不越权）
    factpack = await build_factpack(session, principal.tenant_id, customer_id)
    if not factpack:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    from ai.skill_registry import try_resolve_skill

    _spec = await try_resolve_skill(session, principal.tenant_id, SKILL_ID, agent_id=AGENT_ID)
    skill_body = _spec.body if _spec else None
    uid, uname = actor_of(principal)
    try:
        memories = await memory_notes(session, principal, customer_id)  # B-W06 记忆消费面扩面
        out = await profile_summary(session, principal.tenant_id, customer_id, factpack,
                                    skill_body=skill_body, memories=memories,
                                    skill_version=_spec.version if _spec else "unknown",
                                    skill_data_class=_spec.max_data_class if _spec else None)
    except (LlmUnavailable, ValueError) as exc:
        raise HTTPException(status_code=503 if isinstance(exc, LlmUnavailable) else 422,
                            detail={"code": "LLM.UNAVAILABLE" if isinstance(exc, LlmUnavailable) else "PROFILE.INVALID",
                                    "message": str(exc)}) from exc
    # 派生层：同对象同 kind 覆盖（可重算）
    await session.execute(_t(
        "DELETE FROM ai_derived WHERE tenant_id = :t AND obj_type = 'crm_customer' AND obj_id = :cid "
        "AND kind = 'customer.profile.summary'"), {"t": principal.tenant_id, "cid": customer_id})
    await session.execute(_t(
        "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, confidence, "
        "skill_id, skill_version, agent_id, run_id, model, source_trust, actor_type, creator_id, creator_name, "
        "gmt_create_time) VALUES (:id, :t, 'crm_customer', :cid, 'customer.profile.summary', "
        "CAST(:v AS jsonb), CAST(:ev AS jsonb), :cf, :sk, :sv, :ag, :rid, :m, 'auto_derived', 2, :c, :cn, now())"),
        {"id": new_id(), "t": principal.tenant_id, "cid": customer_id,
         "v": json.dumps({"summary": out["summary"], "risks": out["risks"], "next_step": out["next_step"]},
                         ensure_ascii=False, default=str),
         "ev": json.dumps({"factpack": factpack,
                           "risks_evidence_keys": [r["evidence_key"] for r in out["risks"]]},
                          ensure_ascii=False, default=str),
         "cf": 0.9, "sk": SKILL_ID, "sv": _spec.version if _spec else "unknown",
         "ag": AGENT_ID, "rid": new_id(), "m": out["model"],
         "c": uid, "cn": uname})
    session.add(AgentRun(id=new_id(), tenant_id=principal.tenant_id, agent_id=AGENT_ID, skill=SKILL_ID,
                         skill_version=_spec.version if _spec else "unknown", trigger="web_ui",
                         queue_class="interactive", status=1, turns=1,
                         tokens_in=out["usage"]["tokens_in"], tokens_out=out["usage"]["tokens_out"],
                         model=out["model"], endpoint_id=None, latency_ms=None, first_token_ms=None,
                         degraded=False, tool_calls=[], creator_id=uid, creator_name=uname))
    await session.commit()
    return {"code": "OK", "data": {"summary": out["summary"], "risks": out["risks"],
                                   "next_step": out["next_step"], "factpack": factpack,
                                   "ai_generated": True, "note": "AI 画像可重算；判断由模型、事实数字为系统聚合"}}


@router.get("/customers/{customer_id}")
async def get_customer(customer_id: int, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """客户 360（P08）：客户 + 联系人 + 商机 + 时间线聚合。"""
    from sqlalchemy import select

    cust = await crm.get_customer(session, principal.tenant_id, customer_id)
    ensure_owner_visible(principal, cust.owner_user_id)  # scope=1 客户 360 不可越权读
    contacts = (await session.execute(select(crm.CrmContact).where(crm.CrmContact.customer_id == customer_id, crm.CrmContact.tenant_id == principal.tenant_id, crm.CrmContact.deleted_at.is_(None)))).scalars().all()
    opps = (await session.execute(select(CrmOpportunity).where(CrmOpportunity.customer_id == customer_id, CrmOpportunity.tenant_id == principal.tenant_id, CrmOpportunity.deleted_at.is_(None)))).scalars().all()
    acts = (await session.execute(select(crm.CrmActivity).where(crm.CrmActivity.activity_type == 2, crm.CrmActivity.activity_type_id == customer_id, crm.CrmActivity.tenant_id == principal.tenant_id, crm.CrmActivity.deleted_at.is_(None)).order_by(crm.CrmActivity.id.desc()).limit(50))).scalars().all()
    return {
        "code": "OK",
        "data": {
            "customer": {"id": cust.id, "customer_name": cust.customer_name, "customer_code": cust.customer_code,
                         "social_credit_code": cust.social_credit_code, "owner_user_id": cust.owner_user_id,
                         "mobile_mask": cust.mobile_mask, "address": cust.address, "last_time": cust.last_time},
            "contacts": [{"id": c.id, "name": c.name, "mobile_mask": c.mobile_mask, "is_primary": c.is_primary} for c in contacts],
            "opportunities": [_opp_dto(o) for o in opps],
            "timeline": [{"id": a.id, "category": a.category, "content": a.content, "time": a.gmt_create_time} for a in acts],
        },
    }


# ---------------- 商机（P11/P13） ----------------

@router.get("/opportunities")
async def list_opportunities(
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
    keyword: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
):
    from sqlalchemy import func, select

    conds = [CrmOpportunity.tenant_id == principal.tenant_id, CrmOpportunity.deleted_at.is_(None)]
    if principal.data_scope == 1:
        conds.append(CrmOpportunity.owner_user_id == principal.user_id)
    if keyword:
        conds.append(CrmOpportunity.project_name.ilike(f"%{keyword}%"))
    total = (await session.execute(select(func.count()).select_from(CrmOpportunity).where(*conds))).scalar_one()
    rows = (await session.execute(select(CrmOpportunity).where(*conds).order_by(CrmOpportunity.id.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return {"code": "OK", "data": [_opp_dto(r) for r in rows], "total": total}


@router.get("/opportunities/{opp_id}")
async def get_opportunity(opp_id: int, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    from sqlalchemy import select

    opp = await crm.get_opportunity(session, principal.tenant_id, opp_id)
    ensure_owner_visible(principal, opp.owner_user_id)  # scope=1 商机详情不可越权读
    acts = (await session.execute(select(crm.CrmActivity).where(crm.CrmActivity.activity_type == 3, crm.CrmActivity.activity_type_id == opp_id, crm.CrmActivity.tenant_id == principal.tenant_id, crm.CrmActivity.deleted_at.is_(None)).order_by(crm.CrmActivity.id.desc()).limit(50))).scalars().all()
    reports = (await session.execute(select(crm.CrmWinLossReport).where(crm.CrmWinLossReport.tenant_id == principal.tenant_id, crm.CrmWinLossReport.opp_id == opp_id, crm.CrmWinLossReport.deleted_at.is_(None)).order_by(crm.CrmWinLossReport.id.desc()))).scalars().all()
    return {
        "code": "OK",
        "data": {**_opp_dto(opp),
                 "reports": [{"id": r.id, "type": r.type, "status": r.status, "sections": r.sections,
                              "time": r.gmt_create_time} for r in reports],
                 "timeline": [{"id": a.id, "category": a.category, "content": a.content, "time": a.gmt_create_time} for a in acts]},
    }


@router.post("/opportunities/{opp_id}/stage")
async def advance_stage(opp_id: int, body: dict, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    stage = (body.get("stage_code") or "").strip()
    if not stage:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["stage_code 必填"]})
    opp = await crm.get_opportunity(session, principal.tenant_id, opp_id)
    ensure_owner_visible(principal, opp.owner_user_id)
    try:
        opp = await crm.update_opportunity_stage(session, principal.tenant_id, opp_id, stage, actor_of(principal))
    except crm.ValidationError as exc:  # 非法阶段码（模板校验）→ 422 可解释错误
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    except crm.StageGateError as exc:  # 阶段准入闸门 → 422 + 结构化缺失清单（前端当场补全）
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": [str(exc)], "missing": exc.missing}) from exc
    # 事件补埋（C-R09）：#3 商机阶段变更（opp.evaluate）与 #15 开标结果回填（终态/开标阶段 → 赢输报告通道）
    from ..trigger_bridge import dispatch_event

    await dispatch_event("crm.opportunity.stage_changed", principal.tenant_id,
                         {"opp_id": str(opp_id), "stage_code": stage})
    if stage in ("opened", "won", "lost"):
        await dispatch_event("crm.bid.result_filled", principal.tenant_id,
                             {"opp_id": str(opp_id), "stage_code": stage})
    await session.commit()
    return {"code": "OK", "data": _opp_dto(opp)}


class OppUpdate(BaseModel):
    """投标关键信息编辑（阶段准入闸门的补全落点）。"""

    estimate_bid_date: str | None = None
    bidding_type: int | None = Field(default=None, ge=1, le=3)  # 1公开/2邀请/3定向议标
    tender_opening_time: str | None = None
    estimate_amount: float | None = None
    tender_code: str | None = Field(default=None, max_length=128)


@router.patch("/opportunities/{opp_id}")
async def update_opportunity(opp_id: int, body: OppUpdate, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """编辑投标关键信息（仅负责人/全租户权限者；字段级编辑落审计）。"""
    opp_existing = await crm.get_opportunity(session, principal.tenant_id, opp_id)
    ensure_owner_visible(principal, opp_existing.owner_user_id)
    payload = body.model_dump(exclude_unset=True)
    if "estimate_bid_date" in payload and payload["estimate_bid_date"]:
        try:
            payload["estimate_bid_date"] = datetime.fromisoformat(payload["estimate_bid_date"]).replace(tzinfo=None)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["estimate_bid_date 格式非法"]}) from exc
    if "tender_opening_time" in payload and payload["tender_opening_time"]:
        try:
            payload["tender_opening_time"] = datetime.fromisoformat(payload["tender_opening_time"]).replace(tzinfo=None)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["tender_opening_time 格式非法"]}) from exc
    try:
        opp = await crm.update_opportunity(session, principal.tenant_id, opp_id, actor_of(principal), payload)
    except crm.NotFound as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    await session.commit()
    return {"code": "OK", "data": _opp_dto(opp)}


# ---------------- 跟进 ----------------

@router.post("/activities", status_code=201)
async def create_activity(body: FollowBody, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    act = await crm.create_activity(session, principal.tenant_id, actor_of(principal), body.model_dump())
    # 记忆自动抽取（P0-1）：跟进/拜访原文是软知识的主要来源；事件与业务写入同事务，scheduler 负责投递
    if body.content:
        from ..memory_jobs import add_activity_extract_event

        await add_activity_extract_event(session, tenant_id=principal.tenant_id, user_id=principal.user_id,
                                         content=body.content, activity_type=body.activity_type,
                                         activity_type_id=body.activity_type_id,
                                         membership_id=principal.membership_id)
    await session.commit()
    return {"code": "OK", "data": {"id": act.id, "content": act.content}}


@router.get("/activities")
async def list_activities(
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
    activity_type: int | None = None,
    activity_type_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
):
    from sqlalchemy import func, select

    conds = [crm.CrmActivity.tenant_id == principal.tenant_id, crm.CrmActivity.deleted_at.is_(None)]
    if activity_type:
        conds.append(crm.CrmActivity.activity_type == activity_type)
    if activity_type_id:
        conds.append(crm.CrmActivity.activity_type_id == activity_type_id)
    total = (await session.execute(select(func.count()).select_from(crm.CrmActivity).where(*conds))).scalar_one()
    rows = (await session.execute(select(crm.CrmActivity).where(*conds).order_by(crm.CrmActivity.id.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return {
        "code": "OK", "total": total,
        "data": [{"id": a.id, "activity_type": a.activity_type, "activity_type_id": a.activity_type_id,
                  "category": a.category, "content": a.content, "time": a.gmt_create_time} for a in rows],
    }

# ---------------- 直连建档 ----------------

class CustomerCreate(BaseModel):
    customer_name: str = Field(min_length=2, max_length=255)
    social_credit_code: str | None = Field(default=None, max_length=32)
    mobile: str | None = Field(default=None, max_length=32)
    telephone: str | None = None
    email: str | None = None
    website: str | None = None
    address: str | None = None
    enterprise_category: int | None = None
    enterprise_nature: int | None = None


class OppCreate(BaseModel):
    project_name: str = Field(min_length=2, max_length=255)
    customer_id: int
    estimate_amount: float | None = None
    estimate_bid_date: str | None = None
    tender_code: str | None = None
    bidding_type: int | None = Field(default=None, ge=1, le=3)
    tender_opening_time: str | None = None


class ContactCreate(BaseModel):
    customer_id: int | None = None  # 路径参数注入；body 不再要求
    name: str = Field(min_length=1, max_length=128)
    mobile: str | None = Field(default=None, max_length=32)
    telephone: str | None = None
    email: str | None = None
    post: str | None = None
    decision_role: int | None = None
    is_primary: bool = False


@router.post("/customers", status_code=201)
async def create_customer(body: CustomerCreate, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """直接建客户（老客户建档，不经线索立项；同租户查重）。"""
    try:
        cust = await crm.create_customer(session, principal.tenant_id, actor_of(principal), body.model_dump())
        from ..trigger_bridge import dispatch_event

        await dispatch_event("crm.customer.created", principal.tenant_id,
                             {"obj_type": "crm_customer", "obj_id": int(cust.id),
                              "owner_user_id": cust.owner_user_id})  # B-R02 PRD #8
    except crm.ValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": cust.id, "customer_code": cust.customer_code, "customer_name": cust.customer_name, "mobile_mask": cust.mobile_mask}}


@router.post("/opportunities", status_code=201)
async def create_opportunity(body: OppCreate, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """客户下直接建商机（老客户新项目）。"""
    from datetime import date, datetime

    payload = body.model_dump()
    try:
        payload["estimate_bid_date"] = (
            datetime.fromisoformat(body.estimate_bid_date).replace(tzinfo=None) if body.estimate_bid_date else None
        )
        payload["tender_opening_time"] = (
            datetime.fromisoformat(body.tender_opening_time).replace(tzinfo=None) if body.tender_opening_time else None
        )
    except ValueError as exc:  # 非法时间串 → 422 可解释错误（此前裸 500）
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["时间字段格式非法"]}) from exc
    try:
        opp = await crm.create_opportunity(session, principal.tenant_id, actor_of(principal), payload)
    except crm.ValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    except crm.NotFound as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    await session.commit()
    return {"code": "OK", "data": _opp_dto(opp)}


@router.post("/customers/{customer_id}/contacts", status_code=201)
async def create_contact(customer_id: int, body: ContactCreate, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    payload = body.model_dump()
    payload["customer_id"] = customer_id
    try:
        contact = await crm.create_contact(session, principal.tenant_id, actor_of(principal), payload)
    except crm.NotFound as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": contact.id, "name": contact.name, "mobile_mask": contact.mobile_mask}}

class OppEnd(BaseModel):
    end_type: int  # 1赢单/2输单/3关闭
    close_reason_code: str | None = None
    end_reason: str | None = None


@router.post("/opportunities/{opp_id}/end")
async def end_opportunity(opp_id: int, body: OppEnd, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """商机终态置位（中标/失标/关闭）——业务闭环终点。赢单/输单须分析报告归档（闸门）。I5 起走 Plan 人确认。"""
    opp_existing = await crm.get_opportunity(session, principal.tenant_id, opp_id)
    ensure_owner_visible(principal, opp_existing.owner_user_id)
    try:
        opp = await crm.end_opportunity(session, principal.tenant_id, opp_id, actor_of(principal),
                                        body.end_type, body.close_reason_code, body.end_reason)
    except crm.ValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    except crm.StageGateError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": [str(exc)], "missing": exc.missing}) from exc
    await session.commit()
    return {"code": "OK", "data": _opp_dto(opp)}


class WinLossReportBody(BaseModel):
    """中标/失标分析报告（开标后必做环节，legacy PRD §5.10；归档后允许置终态）。"""

    type: int  # 1中标/2失标
    summary: str = Field(min_length=1, max_length=2000)
    price_review: str | None = None       # 报价水平（赢点）／价格差距（输点）
    qualification: str | None = None      # 资质匹配／资质短板
    technology: str | None = None         # 技术方案／技术不足
    competitor: str | None = None         # 客户关系（赢）／竞对情况（输）
    reason: str | None = None             # 成因小结

    @field_validator("summary")
    @classmethod
    def _summary_len(cls, v: str) -> str:
        """摘要长度校验给出中文错误（pydantic 默认英文提示对用户不可读）。"""
        v = (v or "").strip()
        if len(v) < 10:
            raise ValueError(f"分析摘要至少 10 个字（当前 {len(v)} 字）")
        if len(v) > 2000:
            raise ValueError("分析摘要过长（≤2000 字）")
        return v


@router.post("/opportunities/{opp_id}/win-loss-report", status_code=201)
async def archive_win_loss_report(opp_id: int, body: WinLossReportBody, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """录入并归档中标/失标分析报告（报告确认属人工动作，FORBIDDEN 给 AI——AI 起草走 /draft）。"""
    opp_existing = await crm.get_opportunity(session, principal.tenant_id, opp_id)
    ensure_owner_visible(principal, opp_existing.owner_user_id)
    sections = body.model_dump(exclude={"type"})
    try:
        rep = await crm.archive_win_loss_report(session, principal.tenant_id, opp_id, body.type, sections, actor_of(principal))
    except crm.ValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": str(rep.id), "type": rep.type, "status": rep.status}}


class ReportDraftBody(BaseModel):
    type: int  # 1中标/2失标


@router.post("/opportunities/{opp_id}/win-loss-report/draft", status_code=201)
async def draft_win_loss_report(opp_id: int, body: ReportDraftBody,
                                session: AsyncSession = Depends(provide_session),
                                principal: PrincipalContext = Depends(require_principal)):
    """AI 起草中标/失标分析报告（P31）：聚合报价/标书/跟进事实 → status=0 草稿 + ai_citations。

    草稿不回写 report_archived——归档必须人工确认（FORBIDDEN 给 AI，TECH §4.4）。
    """
    from ai.gateway import KillSwitchActive
    from infra.llm_gateway import LlmUnavailable, LocalPoolFull
    from modules.crm.win_loss_draft import draft_win_loss_report as _draft

    from .flags import is_flag_on

    require_serving = "local" if await is_flag_on(principal.tenant_id, "ff_local_only") else None
    opp_existing = await crm.get_opportunity(session, principal.tenant_id, opp_id)
    ensure_owner_visible(principal, opp_existing.owner_user_id)
    try:
        from ai.skill_registry import try_resolve_skill

        spec = await try_resolve_skill(session, principal.tenant_id, "win_loss.draft",
                                       agent_id="a5_bid")
        rep = await _draft(session, principal.tenant_id, opp_id, body.type, actor_of(principal),
                           caller_tokens=kb_tokens(principal),
                           skill_body=spec.body if spec else None,
                           skill_version=spec.version if spec else "unknown",
                           skill_data_class=spec.max_data_class if spec else None)
    except crm.ValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效，所有 AI 入口暂停"}) from exc
    except LocalPoolFull as exc:
        raise HTTPException(status_code=429, detail={"code": "QUEUE.FULL", "message": str(exc)},
                            headers={"Retry-After": "30"}) from exc
    except (LlmUnavailable, ValueError) as exc:
        raise HTTPException(status_code=503, detail={"code": "LLM.UNAVAILABLE", "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": str(rep.id), "type": rep.type, "status": rep.status,
                                   "sections": rep.sections, "ai_citations": rep.ai_citations}}


class ReportArchiveBody(BaseModel):
    sections: dict | None = None  # 人工修订后的维度文字（可选；summary 必须非空）


@router.post("/opportunities/{opp_id}/reports/{report_id}/archive")
async def archive_report_draft(opp_id: int, report_id: int, body: ReportArchiveBody,
                               session: AsyncSession = Depends(provide_session),
                               principal: PrincipalContext = Depends(require_principal)):
    """人工确认归档分析报告草稿（0→2；可带人工修订）。归档后允许置中标/失标终态（闸门链）。"""
    opp_existing = await crm.get_opportunity(session, principal.tenant_id, opp_id)
    ensure_owner_visible(principal, opp_existing.owner_user_id)
    try:
        rep = await crm.archive_report(session, principal.tenant_id, report_id,
                                       actor_of(principal), body.sections)
    except crm.NotFound as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    except crm.ValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": str(rep.id), "type": rep.type, "status": rep.status,
                                   "sections": rep.sections}}


OBJ_TYPE_NAME = {1: "leads", 2: "customers", 3: "tasks", 4: "opportunities"}


@router.post("/{obj_type}/{obj_id}/delete")
async def delete_obj(obj_type: str, obj_id: int, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """软删进回收站（archive_state=1，30 天可恢复）。obj_type: leads/customers/tasks/opportunities。"""
    type_id = {v: k for k, v in OBJ_TYPE_NAME.items()}.get(obj_type)
    if type_id is None:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": [f"非法对象类型 {obj_type}"]})
    try:
        await crm.soft_delete(session, principal.tenant_id, type_id, obj_id, actor_of(principal),
                              restrict_owner_user_id=principal.user_id if principal.data_scope == 1 else None)
    except crm.NotFound as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    await session.commit()
    return {"code": "OK", "data": {"deleted": True}}


@router.get("/recycle")
async def recycle_bin(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """回收站：archive_state=1 的已删数据（30 天可恢复）。"""
    from sqlalchemy import select
    from modules.crm.models import CrmLead, CrmCustomer, CrmTask, CrmOpportunity
    from datetime import datetime, timedelta, timezone as tz

    cutoff30 = datetime.now(tz.utc) - timedelta(days=30)
    out = []
    specs = [
        (CrmLead, 1, "lead", lambda r: {"title": r.project_name, "code": r.lead_unique_code}),
        (CrmCustomer, 2, "customer", lambda r: {"title": r.customer_name, "code": r.customer_code}),
        (CrmTask, 3, "task", lambda r: {"title": r.title, "code": ""}),
        (CrmOpportunity, 4, "opportunity", lambda r: {"title": r.project_name, "code": r.tender_code or ""}),
    ]
    for model, tid, tname, dto in specs:
        rows = (
            await session.execute(
                select(model).where(model.tenant_id == principal.tenant_id, model.archive_state == 1)
            )
        ).scalars().all()
        for r in rows:
            expired = r.deleted_at is not None and r.deleted_at < cutoff30
            out.append({"obj_type": tname, "obj_type_id": tid, "obj_id": r.id, **dto(r),
                        "deleted_at": r.deleted_at, "expired": expired})
    return {"code": "OK", "data": out}


@router.post("/recycle/{obj_type}/{obj_id}/restore")
async def restore_obj(obj_type: int, obj_id: int, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    try:
        await crm.restore(session, principal.tenant_id, obj_type, obj_id, actor_of(principal),
                          restrict_owner_user_id=principal.user_id if principal.data_scope == 1 else None)
    except (crm.NotFound, crm.ValidationError) as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code}) from exc
    await session.commit()
    return {"code": "OK", "data": {"restored": True}}

class VisitPlanCreate(BaseModel):
    customer_id: int | None = None
    opp_id: int | None = None
    lead_id: int | None = None
    visit_type: int = 1
    plan_time: str  # 计划拜访时间（必填）
    purpose: str | None = None


@router.post("/visits", status_code=201)
async def create_visit_plan(body: VisitPlanCreate, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """① 创建拜访计划：拜访哪个客户（的哪个项目）+ 计划时间 + 目的。"""
    from datetime import datetime

    payload = body.model_dump()
    try:
        payload["plan_time"] = datetime.fromisoformat(body.plan_time)
    except ValueError as exc:  # 非法时间串 → 422 可解释错误（此前裸 500）
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["plan_time 格式非法"]}) from exc
    try:
        visit = await crm.create_visit_plan(session, principal.tenant_id, actor_of(principal), payload)
    except crm.ValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": visit.id, "status": visit.status, "plan_time": visit.plan_time}}


class VisitSigninBody(BaseModel):
    sign_lat: float | None = None
    sign_lng: float | None = None
    location_text: str | None = None
    record_content: str | None = None


@router.post("/visits/{visit_id}/signin")
async def visit_signin(visit_id: int, body: VisitSigninBody, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """② 到场打卡：GPS + 拜访记录提交 —— 签到与跟进记录合一（时间自动、GPS 必传）。"""
    if body.sign_lat is None or body.sign_lng is None:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["未采集定位——拜访真实性验证需要 GPS"]})
    try:
        visit = await crm.visit_signin(session, principal.tenant_id, visit_id, actor_of(principal),
                                       body.sign_lat, body.sign_lng, body.record_content, body.location_text,
                                       restrict_creator_user_id=principal.user_id if principal.data_scope == 1 else None)
    except crm.NotFound as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    except crm.ValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": visit.id, "status": visit.status, "sign_time": visit.sign_time,
                                   "sign_lat": visit.sign_lat, "sign_lng": visit.sign_lng}}


@router.post("/visits/{visit_id}/cancel")
async def cancel_visit(visit_id: int, body: dict | None = None, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    try:
        await crm.cancel_visit(session, principal.tenant_id, visit_id, actor_of(principal), (body or {}).get("reason"),
                               restrict_creator_user_id=principal.user_id if principal.data_scope == 1 else None)
    except (crm.NotFound, crm.ValidationError) as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code}) from exc
    await session.commit()
    return {"code": "OK", "data": {"cancelled": True}}


@router.get("/visits")
async def list_visits(
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
    status: str | None = None,  # 空=全部；0 我的计划；1 已完成拜访
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
):
    """拜访列表（P21）：计划与已完成分开呈现。scope=1 仅看自己的拜访。"""
    status_int = None
    if status not in (None, ""):
        status_int = int(status)
    rows, total = await crm.list_visits(
        session, principal.tenant_id, status_int, page, page_size,
        only_creator_user_id=principal.user_id if principal.data_scope == 1 else None,
    )
    return {
        "code": "OK", "total": total,
        "data": [{"id": v.id, "customer_id": v.customer_id, "opp_id": v.opp_id, "lead_id": v.lead_id,
                  "visit_type": v.visit_type, "status": v.status,
                  "plan_time": v.plan_time, "purpose": v.purpose,
                  "sign_lat": v.sign_lat, "sign_lng": v.sign_lng,
                  "sign_time": v.sign_time, "location_text": v.location_text,
                  "record_content": v.record_content, "creator_name": v.creator_name} for v in rows],
    }

# ---------------- AI 录入（I1：project.capture；全部过 ai/capture 判定链） ----------------

class AiCaptureBody(BaseModel):
    raw_text: str = Field(min_length=10, max_length=20000)


@router.post("/ai/capture", status_code=201)
async def ai_capture(body: AiCaptureBody, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """AI 录入：拜访/沟通文本 → LLM 结构化抽取 → 证据回指校验 → ai_action(proposed) 提案卡。

    人确认后才写库（I1 不开 AUTO_WRITE）；全部经 llm_gateway 出口（G1-6）。
    错误契约（TECH §7 命名空间）：止血 503 KILL.RUNNING / 模型不可达 503 LLM.UNAVAILABLE，
    不可裸 500（2026-11-22 修复：G0-4 机检要求 AI 入口返回 KILL.RUNNING）。
    """
    from ai.capture import run_capture
    from ai.gateway import KillSwitchActive
    from infra.llm_gateway import LlmUnavailable
    from .flags import is_flag_on

    # I6 〔D44〕local_only 溢出断言（同 copilot 口径）
    require_serving = "local" if await is_flag_on(principal.tenant_id, "ff_local_only") else None
    try:
        result = await run_capture(
            session, tenant_id=principal.tenant_id, user_id=principal.user_id,
            membership_id=principal.membership_id, raw_text=body.raw_text,
            realname=principal.realname, require_serving=require_serving,
        )
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效，所有 AI 入口暂停；业务读写不受影响"}) from exc
    except LlmUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": "LLM.UNAVAILABLE", "message": str(exc)}) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "EFFECT.FORBIDDEN", "reason": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": [str(exc)]}) from exc
    await session.commit()
    return {"code": "OK", "data": result}


class AiConfirmBody(BaseModel):
    confirm: bool = True
    establish: bool = False  # C-R01：确认时同步立项（lead → 客户+联系人+商机 三对象）
    # 「AI 预填 + 人修正」（架构 Experience 层 C2）：确认前可改字段——merge 进提案值，
    # 人工修正字段在 diff 留痕（original_args + human_edited_fields，审计可回溯）；
    # 修正字段不再要求原文逐字回指（人工负责，回指标记保留 AI 原文出处）。
    args_override: dict | None = Field(default=None, max_length=None)


@router.post("/ai/actions/{action_id}/confirm")
async def ai_action_confirm(action_id: str, body: AiConfirmBody, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """人确认/拒绝 AI 提案（ADR-005：AI 只提案、确定性代码执行）。确认后写库（建线索）。"""
    from ai.ledger import AgentRun, AiAction

    row = (
        await session.execute(select(AiAction).where(AiAction.id == int(action_id), AiAction.tenant_id == principal.tenant_id, AiAction.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    if row.status != "proposed":
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": [f"提案已处理（{row.status}）"]})
    uid, uname = actor_of(principal)
    if not body.confirm:
        row.status = "rejected"
        row.modifier_id, row.modifier_name = uid, uname
        await session.commit()
        return {"code": "OK", "data": {"action_id": str(action_id), "status": "rejected"}}

    # I4 分支：kind=copilot → 经 Tool Registry 确定性执行（超时/幂等/rbac/拉黑契约都在 registry 内）
    if (row.kind or "") == "copilot":
        call_spec = (row.diff or {}).get("tool_call") or {}
        tool_id = call_spec.get("tool_id")
        args = dict(call_spec.get("args") or {})
        # 「AI 预填 + 人修正」copilot 同款：覆盖字段进 diff 留痕（审计口径与 capture 一致）
        if body.args_override:
            row.diff = {**(row.diff or {}),
                        "original_args": dict(args),
                        "human_edited_fields": [k for k, v in body.args_override.items() if args.get(k) != v]}
            args.update(body.args_override)
        if not tool_id:
            raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["提案缺少 tool_call，无法执行"]})
        from datetime import datetime, timezone

        from ai.tools.registry import (ToolBadArgs, ToolBlacklisted, ToolBusy, ToolError,
                                       ToolNotFound, ToolPermDenied, ToolTimeout,
                                       ToolCallContext, get_registry)
        from infra.snowflake import new_id as _nid

        ctx = ToolCallContext(
            run_id=row.run_id or _nid(), tenant_id=principal.tenant_id, user_id=uid,
            permissions=principal.permissions, caller_tokens=list(principal.caller_tokens),
            data_scope=principal.data_scope, realname=principal.realname,
        )
        # B-W01：SKILL 源生产赋值——提案所属 run 的 skill（如 project.capture@v1）的 max_effect
        # 作为执行上限；M0 编排技能（router.classify，tools_allow 为空）回落到声明该工具的子技能，
        # 否则 M0 的 READ 上限会让所有已确认写动作执行失败（2026-12-05 修复）。
        _tool_spec = None
        try:
            from ai.contracts import EFFECT_ORDER
            from ai.policy.kernel import Effect as _Eff
            from ai.plan_service import _tool_skill_constraints, effective_overlay
            from ai.skill_registry import SkillNotAvailable, resolve_skill

            _run = (await session.execute(
                select(AgentRun.skill, AgentRun.skill_version)
                .where(AgentRun.id == row.run_id))).first()
            _run_skill = _run.skill if _run else None
            overlay = await effective_overlay(session, principal.tenant_id, "m0_copilot", _run_skill)
            deny = set(((overlay.get("tighten") or {}).get("tools.deny") or []))
            if overlay.get("disable") or tool_id in deny:
                raise HTTPException(status_code=403, detail={
                    "code": "TOOL.PERM_DENIED",
                    "message": "租户/Agent overlay 已停用该动作或工具（不重试）"})
            _tool_spec = get_registry().get(tool_id)
            cap = overlay.get("max_effect")
            if cap and EFFECT_ORDER[_tool_spec.effect.value] > EFFECT_ORDER.get(str(cap), 99):
                raise HTTPException(status_code=403, detail={
                    "code": "TOOL.PERM_DENIED",
                    "message": f"overlay max_effect={cap} 低于工具 {tool_id} 的 {_tool_spec.effect.value}"})
            ctx.overlay_max = cap
            ctx.overlay_deny_tools = deny
            if _run and _run.skill:
                try:
                    _spec = await resolve_skill(session, principal.tenant_id, _run.skill,
                                                version=_run.skill_version)
                except SkillNotAvailable:
                    raise  # W3：技能已隔离/关闭 → 已确认动作也不执行（fail-closed）
                run_tools = set(_spec.tools_allow or [])
                if run_tools:
                    if tool_id not in run_tools:
                        raise HTTPException(status_code=403, detail={
                            "code": "TOOL.PERM_DENIED",
                            "message": f"skill {_run.skill} 未声明工具 {tool_id}"})
                    ctx.skill_max_effect = _Eff(_spec.max_effect)
                    ctx.skill_tools_allow = run_tools
                else:
                    constraints = _tool_skill_constraints(tool_id)
                    if constraints:
                        ctx.skill_max_effect, ctx.skill_tools_allow = constraints
            # agent cap 不在此注入：确认执行的主体 = 确认人（非 Agent 自动写）；M0 的 READ cap
            # 在 copilot.maybe_auto_apply 分支生效（agents.yaml「M0 不持写工具」的运行期落点）
        except SkillNotAvailable:
            raise
        except HTTPException:
            raise
        except Exception:
            pass  # skill 加载失败不阻塞确认执行（cap 源退化为未启用；tool 声明档仍是硬顶）
        try:
            # 人确认执行：AUTO_WRITE 工具按 CONFIRM_WRITE 请求（不再视为自动写）
            from ai.policy.kernel import Effect as _RequestedEffect

            if _tool_spec is None:
                _tool_spec = get_registry().get(tool_id)
            _requested = (_RequestedEffect.CONFIRM_WRITE
                          if _tool_spec.effect is _RequestedEffect.AUTO_WRITE else _tool_spec.effect)
            result = await get_registry().call(ctx, tool_id, args, requested_effect=_requested)
        except ToolPermDenied as exc:
            # §4.3：权限拒绝是正确行为不是故障——可读受限回执，不重试
            row.status = "failed"; row.error = str(exc); row.modifier_id, row.modifier_name = uid, uname
            await session.commit()
            raise HTTPException(status_code=403, detail={"code": "TOOL.PERM_DENIED", "message": str(exc)}) from exc
        except ToolBusy as exc:
            raise HTTPException(status_code=409, detail={"code": "TOOL.BUSY", "message": str(exc)}) from exc
        except ToolBlacklisted as exc:
            raise HTTPException(status_code=409, detail={"code": "TOOL.BLACKLISTED", "message": str(exc)}) from exc
        except ToolNotFound as exc:
            raise HTTPException(status_code=422, detail={"code": "TOOL.NOT_REGISTERED", "errors": [str(exc)]}) from exc
        except ToolBadArgs as exc:
            raise HTTPException(status_code=422, detail={"code": "TOOL.BAD_ARGS", "errors": [str(exc)]}) from exc
        except ToolTimeout as exc:
            raise HTTPException(status_code=504, detail={"code": "TOOL.TIMEOUT", "message": str(exc)}) from exc
        except ToolError as exc:
            raise HTTPException(status_code=502, detail={"code": exc.code, "message": str(exc)}) from exc
        target = result.get("task_id") or result.get("activity_id") or result.get("opp_id")
        row.status = "executed"
        row.confirmed_by = uid
        row.executed_at = datetime.now(timezone.utc)
        row.target_type = f"tool:{tool_id}"
        row.target_id = str(target) if target else None
        row.modifier_id, row.modifier_name = uid, uname
        await session.commit()
        return {"code": "OK", "data": {"action_id": str(action_id), "status": "executed",
                                       "tool_id": tool_id, "result": result}}

    payload = dict((row.diff or {}).get("create_lead", {}))
    # 「AI 预填 + 人修正」：字段级覆盖（白名单内 merge）；人工修正留痕进 diff（审计可回溯），
    # 修正后的字段不再要求原文逐字回指——验收人对自己改的值负责（〔AI4〕校验只在提案生成时）。
    human_edited: list[str] = []
    if body.args_override:
        _EDITABLE = ("project_name", "customer_name", "contact_name", "contact_mobile",
                     "intent_amount", "tender_code", "commitment", "next_step", "stage_hint", "risk")
        original_args = dict(payload)
        for k, v in (body.args_override or {}).items():
            if k in _EDITABLE and v not in (None, "") and payload.get(k) != v:
                payload[k] = v
                human_edited.append(k)
        if human_edited:
            row.diff = {**(row.diff or {}), "original_args": original_args,
                        "human_edited_fields": human_edited}
    if not payload.get("project_name"):
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["提案缺少 project_name，无法写库"]})
    if isinstance(payload.get("intent_amount"), str):
        raw_amt = str(payload["intent_amount"]).replace(",", "").replace("，", "").strip()
        payload["intent_amount"] = float(raw_amt) if raw_amt else None
    # 确定性代码执行（AI 只提案）：建线索（含手机号三列制）+ 跟进
    lead = await crm.create_lead(session, principal.tenant_id, (uid, uname), {
        "project_name": payload["project_name"],
        "source_type": 7,
        "intent_amount": payload.get("intent_amount"),
        "contact_name": payload.get("contact_name"),
        "contact_mobile": payload.get("contact_mobile"),
        "tender_code": payload.get("tender_code"),
    })
    if payload.get("commitment") or payload.get("next_step"):
        await crm.create_activity(session, principal.tenant_id, (uid, uname), {
            "activity_type": 1, "activity_type_id": lead.id,
            "content": f"[AI 抽取] 承诺：{payload.get('commitment') or '-'}；下一步：{payload.get('next_step') or '-'}",
        })
    row.status = "confirmed"
    row.confirmed_by = uid
    row.target_id = str(lead.id)
    row.modifier_id, row.modifier_name = uid, uname
    await session.commit()
    out = {"action_id": str(action_id), "status": "confirmed", "lead_id": lead.id,
           "lead_code": lead.lead_unique_code}
    # P1-02（C-R01 × D-01 断链修复）：capture 确认与手动路由同源发事件——
    # AI 主路径建档/立项后下游触发器（A1/A2/A3/A4/A8）才能响应（此前只在手动路由派发）。
    from ..trigger_bridge import dispatch_event

    await dispatch_event("crm.lead.created", principal.tenant_id,
                         {"obj_type": "crm_lead", "obj_id": int(lead.id),
                          "owner_user_id": lead.owner_user_id, "source": "capture"})  # PRD #1 → A1
    # C-R01 多对象智能建档：确认时同步立项 → 客户+联系人+商机 三对象（仍为本事务；立项人=确认人）
    if body.establish:
        try:
            customer, contact, opp = await crm.establish_lead(
                session, principal.tenant_id, lead.id, (uid, uname),
                customer_name=payload.get("customer_name"))
            await session.commit()
            out.update({"customer_id": customer.id, "contact_id": contact.id,
                        "opportunity_id": opp.id, "stage_code": opp.stage_code})
            await dispatch_event("crm.lead.established", principal.tenant_id,
                                 {"obj_type": "crm_lead", "obj_id": int(lead.id),
                                  "customer_id": int(customer.id), "opportunity_id": int(opp.id),
                                  "owner_user_id": lead.owner_user_id})  # PRD #13 → A2（D-01 立项管道）
            await dispatch_event("crm.customer.created", principal.tenant_id,
                                 {"obj_type": "crm_customer", "obj_id": int(customer.id),
                                  "owner_user_id": lead.owner_user_id})  # PRD #8 → A4
            await dispatch_event("crm.opportunity.stage_changed", principal.tenant_id,
                                 {"obj_type": "crm_opportunity", "obj_id": int(opp.id),
                                  "stage_code": opp.stage_code,
                                  "owner_user_id": lead.owner_user_id})  # PRD #3 → A3
        except crm.ValidationError as exc:
            await session.rollback()
            out["establish_error"] = str(exc.errors)[:200]  # 立项校验失败不吞线索成果
    return {"code": "OK", "data": out}


@router.get("/ai/actions")
async def ai_actions(status: str | None = None, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """AI 提案列表（P43 骨架）。"""
    from ai.ledger import AiAction

    conds = [AiAction.tenant_id == principal.tenant_id, AiAction.deleted_at.is_(None)]
    if status:
        conds.append(AiAction.status == status)
    rows = (await session.execute(select(AiAction).where(*conds).order_by(AiAction.id.desc()).limit(50))).scalars().all()
    return {"code": "OK", "data": [{"id": str(a.id), "kind": a.kind, "status": a.status,
                                    "diff": a.diff, "evidence": a.evidence,
                                    "proposed_by": a.proposed_by, "confirmed_by": a.confirmed_by,
                                    "time": a.gmt_create_time} for a in rows]}


@router.get("/ai/runs")
async def ai_runs(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """P42 Agent 运行记录（agent_runs 记账）。"""
    from ai.ledger import AgentRun

    rows = (await session.execute(select(AgentRun).where(AgentRun.tenant_id == principal.tenant_id, AgentRun.deleted_at.is_(None)).order_by(AgentRun.id.desc()).limit(50))).scalars().all()
    # I4 回放面：tool_calls/degraded/turns 等进 DTO（ITERATIONS §7「100% 工具调用可回放」）
    return {"code": "OK", "data": [{"id": str(r.id), "agent_id": r.agent_id, "skill": r.skill,
                                    "skill_version": r.skill_version, "status": r.status,
                                    "trigger": r.trigger, "queue_class": r.queue_class, "turns": r.turns,
                                    "tool_calls": r.tool_calls,
                                    "degraded": r.degraded, "degrade_reason": r.degrade_reason,
                                    "tokens_in": r.tokens_in, "tokens_out": r.tokens_out,
                                    "model": r.model, "endpoint_id": r.endpoint_id,
                                    "latency_ms": r.latency_ms, "first_token_ms": r.first_token_ms,
                                    "error": r.error,
                                    "time": r.gmt_create_time} for r in rows]}


@router.get("/ai/usage")
async def ai_usage(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """P45 AI 用量简版：llm_calls 按日聚合（token/次数）。"""
    from datetime import datetime, timedelta, timezone as tz

    from sqlalchemy import func
    from ai.ledger import LlmCall

    since = datetime.now(tz.utc) - timedelta(days=7)
    rows = (
        await session.execute(
            select(func.date(LlmCall.gmt_create_time).label("day"),
                   func.count().label("calls"),
                   func.sum(LlmCall.tokens_in).label("tin"),
                   func.sum(LlmCall.tokens_out).label("tout"))
            .where(LlmCall.tenant_id == principal.tenant_id, LlmCall.gmt_create_time >= since)
            .group_by(func.date(LlmCall.gmt_create_time))
            .order_by(func.date(LlmCall.gmt_create_time).desc())
        )
    ).all()
    return {"code": "OK", "data": [{"day": str(r.day), "calls": r.calls, "tokens_in": r.tin, "tokens_out": r.tout} for r in rows]}


@router.get("/ai/agents")
async def ai_agents(principal: PrincipalContext = Depends(require_principal)):
    """P41 数字员工名册——100% 由 `ai/config/agents.yaml` 生成（A-03，单一事实源）。

    M0 入册（此前硬编码 9 条且 M0 缺席）；active 的 endpoint 由路由表解析其首个 route_key 的
    现役端点（A-04；解析失败不阻断名册——endpoint 字段仅展示用）。"""
    from ai.agents_registry import load_agents
    from ai.routes_registry import resolve_route

    data = []
    for a in load_agents():
        if a["id"].startswith("a_eval_"):
            continue  # 评测 Agent（judge）属平台内部组件，不进租户可见的「数字员工名册」
        item = {"id": a["id"], "name": a["name"], "status": a["status"],
                "skills": a["skills"], "tools": a["tools"],
                "description": a.get("description", ""),
                "queue_class": a["queue_class"], "max_effect": a["max_effect"]}
        if a["status"] == "active" and a["route_keys"]:
            try:
                ep = resolve_route(a["route_keys"][0])
                item["endpoint"] = f"{ep['endpoint_id']}（{ep.get('provider', '')}）"
            except Exception:
                pass  # 端点不可解析（如未登记）→ 不展示，不阻塞名册
        data.append(item)
    return {"code": "OK", "data": data}


# ---------------- P06 线索导入向导（I5：上传→列映射→查重预览→导入；ITERATIONS 附录 B） ----------------

@router.post("/leads/import/preview")
async def leads_import_preview(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal),
                               file: UploadFile = File(...)):
    """导入预览：解析 CSV/XLSX → 列映射（按表头自动匹配）→ 逐行查重（项目名模糊 + 招标编号精确〔R20〕）。"""
    import csv
    import io
    import re as _re

    raw = await file.read()
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["文件过大（≤10MB）"]})
    # 统一闸门（purpose=import：仅 xlsx/csv；禁伪装/宏文件——I6 §5.1 覆盖全部上传入口）
    from fastapi.concurrency import run_in_threadpool

    from infra.upload_gate import run_gate
    gate = await run_in_threadpool(run_gate, file.filename or "file.bin", file.content_type, raw, "import")
    if gate.decision == "reject":
        raise HTTPException(status_code=422, detail={"code": "FILE.REJECTED", "errors": gate.reasons})
    if gate.decision == "quarantine":
        raise HTTPException(status_code=422, detail={"code": "FILE.QUARANTINED",
                                                     "errors": ["病毒扫描未完成（隔离待复检）——请稍后重试"]})
    rows: list[dict] = []
    name = file.filename or ""
    if name.lower().endswith(".xlsx"):  # xlsm（宏文件）已被闸门按 purpose=import 白名单拒绝
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        header = next(it, None)
        if header is None:
            raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["空表"]})
        cols = [str(h or "").strip() for h in header]
        for r in it:
            if r is None or all(v is None for v in r):
                continue
            # 逐列取当前行的值（此前误写 v：推导式里只绑定了 i，读到第一个非空行即 NameError → 500，XLSX 导入不可用）
        rows.append({cols[i]: ("" if r[i] is None else str(r[i]).strip()) for i in range(min(len(cols), len(r)))})
        if len(rows) > 2000:
            raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["单次导入 ≤2000 行"]})
    else:
        text = raw.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        rows = [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in reader]
        if len(rows) > 2000:
            raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["单次导入 ≤2000 行"]})

    def _pick(row: dict, *names: str) -> str:
        for n in names:
            for k, v in row.items():
                if k and n in k:
                    return v or ""
        return ""

    preview: list[dict] = []
    seen_tenders: set[str] = set()
    seen_projects: set[str] = set()
    for i, row in enumerate(rows, start=2):  # 首行为表头
        project = _pick(row, "项目名称", "项目")
        if not project:
            continue
        tender = _pick(row, "招标编号", "编号")
        contact = _pick(row, "联系人")
        mobile = _pick(row, "手机", "电话")
        amount = _pick(row, "金额", "意向")
        m = _re.search(r"\d+(?:\.\d+)?", amount.replace(",", ""))
        # 查重：库内（招标编号精确 / 项目名模糊）+ 文件内（本文件已出现的编号/项目名）
        dup = None
        if tender and tender in seen_tenders:
            dup = {"lead_id": "", "project_name": f"（文件内第 {sorted(seen_tenders).index(tender) + 1} 行同编号）", "reason": "招标编号文件内重复"}
        elif project[:12] in seen_projects:
            dup = {"lead_id": "", "project_name": "（文件内同名项目）", "reason": "项目名称文件内重复"}
        if tender:
            seen_tenders.add(tender)
        seen_projects.add(project[:12])
        if tender and not dup:
            q = await session.execute(sql_text(
                "SELECT id, project_name FROM crm_lead WHERE tenant_id = :t AND deleted_at IS NULL AND tender_code = :c LIMIT 1"),
                {"t": principal.tenant_id, "c": tender})
            r0 = q.first()
            if r0:
                dup = {"lead_id": str(r0[0]), "project_name": r0[1], "reason": "招标编号重复"}
        if dup is None:
            key = project[:12]
            q = await session.execute(sql_text(
                "SELECT id, project_name FROM crm_lead WHERE tenant_id = :t AND deleted_at IS NULL AND project_name LIKE :p LIMIT 1"),
                {"t": principal.tenant_id, "p": f"%{key}%"})
            r0 = q.first()
            if r0:
                dup = {"lead_id": str(r0[0]), "project_name": r0[1], "reason": "项目名称相似"}
        preview.append({"row": i, "project_name": project, "contact_name": contact,
                        "contact_mobile": mobile, "tender_code": tender,
                        "intent_amount": float(m.group()) if m else None,
                        "duplicate": dup})
    return {"code": "OK", "data": {"total": len(preview), "duplicates": sum(1 for p in preview if p["duplicate"]),
                                   "rows": preview[:500]}}


class ImportConfirmBody(BaseModel):
    rows: list[dict] = Field(max_length=2000, description="预览通过的非重复行（project_name 必填）")


@router.post("/leads/import/confirm", status_code=201)
async def leads_import_confirm(body: ImportConfirmBody, session: AsyncSession = Depends(provide_session),
                               principal: PrincipalContext = Depends(require_principal)):
    """确认导入（仅预览通过的非重复行；来源=7 导入；公告/导入来源仅项目名称必填〔R20〕）。"""
    uid, uname = actor_of(principal)
    created, skipped, created_leads = 0, [], []
    for row in body.rows[:2000]:
        project = (row.get("project_name") or "").strip()
        if len(project) < 2:
            skipped.append({"project_name": project, "reason": "项目名称缺失"})
            continue
        lead = await crm.create_lead(session, principal.tenant_id, (uid, uname), {
            "project_name": project,
            "source_type": 7,
            "intent_amount": row.get("intent_amount"),
            "contact_name": row.get("contact_name") or None,
            "contact_mobile": row.get("contact_mobile") or None,
            "tender_code": row.get("tender_code") or None,
        })
        created_leads.append(lead)
        created += 1
    await session.commit()
    # P1-02：导入入口与手动路由同源发事件（此前导入线索不触发 A1 评估卡）
    from ..trigger_bridge import dispatch_event

    for lead in created_leads:
        await dispatch_event("crm.lead.created", principal.tenant_id,
                             {"obj_type": "crm_lead", "obj_id": int(lead.id),
                              "owner_user_id": lead.owner_user_id, "source": "import"})  # PRD #1 → A1
    return {"code": "OK", "data": {"created": created, "skipped": skipped[:50]}}
