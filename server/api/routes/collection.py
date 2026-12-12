"""采集管道三入口路由（C-R09；P68 采集源管理 / P69 抓取日志 / P70 复核队列）。

- P68 POST/GET /ai/collection/sources：登记（上限默认 5）/列表
- P69 GET /ai/collection/fetch-logs；POST /ai/collection/fetch：手动抓取（粘贴文本形态——
  外部真实抓取受 egress 白名单约束，MCP 通道随 C-W02 接）
- P70 GET /ai/collection/review-queue；POST /ai/collection/review：复核（maker-checker：
  采集人与复核人不同人的硬校验在租户管理员语义下由 tenant_admin 角色承载）
- POST /ai/collection/intel-brief：池内条目 → 竞对情报摘要卡（来源可溯；落派生层）
- POST /ai/contract/screen-clauses：合同文本 → 条款初筛标注（RAG 先例 + 词表兜底）
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from infra.llm_gateway import LlmUnavailable
from infra.snowflake import new_id
from modules.collection import service as col
from modules.collection.intel import AGENT_ID, intel_brief, screen_contract_clauses
from modules.identity.models import SysMembershipRole, SysRole
from modules.identity.service import PrincipalContext, is_flag_on
from sqlalchemy import select as _select
from sqlalchemy import text as _t

from ..deps import actor_of, require_principal

router = APIRouter(prefix="/ai/collection", tags=["collection"])


async def _tenant_admin(session: AsyncSession, principal: PrincipalContext) -> bool:
    roles = (await session.execute(
        _select(SysRole.code).join(SysMembershipRole, SysMembershipRole.role_id == SysRole.id)
        .where(SysMembershipRole.membership_id == principal.membership_id))).scalars().all()
    return "tenant_admin" in roles or "*" in roles


class SourceBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    kind: str = Field(default="manual", pattern=r"^(manual|mcp|http_import|rss_import)$")
    endpoint_url: str | None = Field(default=None, max_length=500)
    scope_key: str = Field(default="competitor", max_length=60)
    max_sources: int | None = Field(default=None, ge=1, le=10)


@router.post("/sources")
async def create_source(body: SourceBody, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """P68 采集源登记（租户管理员；上限默认 5、行业包 10——I8 验收口径）。"""
    if not await _tenant_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "采集源管理仅租户管理员"})
    uid, uname = actor_of(principal)
    try:
        out = await col.create_source(session, principal.tenant_id, (uid, uname), body.model_dump())
    except col.CollectionError as exc:
        raise HTTPException(status_code=422, detail={"code": "COLLECTION.SOURCE_LIMIT", "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.get("/sources")
async def list_sources(session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    rows = (await session.execute(_t(
        "SELECT id, name, kind, scope_key, status, max_sources, gmt_create_time FROM collection_source "
        "WHERE tenant_id = :t AND deleted_at IS NULL ORDER BY id DESC LIMIT 50"),
        {"t": principal.tenant_id})).mappings().all()
    return {"code": "OK", "data": [{"id": str(r["id"]), "name": r["name"], "kind": r["kind"],
                                    "scope_key": r["scope_key"], "status": r["status"],
                                    "max_sources": r["max_sources"], "time": str(r["gmt_create_time"])}
                                   for r in rows]}


class FetchBody(BaseModel):
    source_id: int
    items: list[dict] = Field(min_length=1, max_length=50)  # 粘贴/导入形态：[{title, content, source_url}]
    trigger: str = Field(default="manual", max_length=30)


@router.post("/fetch")
async def fetch_items(body: FetchBody, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """P69 抓取（手动/导入形态）：confidence 由代码计算；<80 进复核队列（I8 验收）。"""
    if not await is_flag_on(principal.tenant_id, "ff_ai_capture"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED"})
    uid, uname = actor_of(principal)
    log_id = await col.begin_fetch(session, principal.tenant_id, body.source_id, body.trigger)
    try:
        out = await col.ingest_items(session, principal.tenant_id, (uid, uname),
                                     body.source_id, log_id, body.items)
        await col.finish_fetch(session, principal.tenant_id, log_id, ok=True,
                               items_new=out["items_new"], items_review=out["items_review"])
        # 触发 #12 采集源抓取完成（C-R09）：确定性路由 → intel.scan（a4_intel）
        from ..trigger_bridge import dispatch_event

        await dispatch_event("collection.fetch.completed", principal.tenant_id,
                             {"source_id": body.source_id, "fetch_log_id": str(log_id),
                              "items_new": out["items_new"]})
    except col.CollectionError as exc:
        await col.finish_fetch(session, principal.tenant_id, log_id, ok=False, error=str(exc))
        await session.commit()
        raise HTTPException(status_code=422, detail={"code": "COLLECTION.ERROR", "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": {"fetch_log_id": str(log_id), **out}}


@router.get("/fetch-logs")
async def fetch_logs(session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """P69 抓取日志。"""
    return {"code": "OK", "data": await col.list_fetch_logs(session, principal.tenant_id)}


class RssFetchBody(BaseModel):
    source_id: int
    trigger: str = Field(default="manual", max_length=30)


@router.post("/fetch-rss")
async def fetch_rss(body: RssFetchBody, session: AsyncSession = Depends(provide_session),
                    principal: PrincipalContext = Depends(require_principal)):
    """P69 RSS 源抓取（rss_import 通道；租户管理员——出网拉取是平台级动作）：
    服务端拉取 → 入池（幂等/注入初筛/复核继承）→ 采集完成事件。"""
    from ..deps import ensure_ai_live

    await ensure_ai_live(principal)
    if not await is_flag_on(principal.tenant_id, "ff_ai_capture"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED"})
    if not await _tenant_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "RSS 抓取仅租户管理员"})
    from modules.collection.rss import RssError, fetch_source_rss

    uid, uname = actor_of(principal)
    try:
        out = await fetch_source_rss(principal.tenant_id, body.source_id,
                                     person=(uid, uname), trigger=body.trigger)
    except RssError as exc:
        raise HTTPException(status_code=422, detail={"code": "COLLECTION.RSS_ERROR",
                                                     "message": str(exc)}) from exc
    if out["ok"]:
        from ..trigger_bridge import dispatch_event

        await dispatch_event("collection.fetch.completed", principal.tenant_id,
                             {"source_id": body.source_id,
                              "fetch_log_id": out["fetch_log_id"],
                              "items_new": out["items_new"]})
    return {"code": "OK", "data": out}


@router.get("/review-queue")
async def review_queue(session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """P70 复核队列（低置信条目）。"""
    return {"code": "OK", "data": await col.list_review_queue(session, principal.tenant_id)}


class ReviewBody(BaseModel):
    item_id: int
    approve: bool
    reason: str | None = Field(default=None, max_length=250)


@router.post("/review")
async def review(body: ReviewBody, session: AsyncSession = Depends(provide_session),
                 principal: PrincipalContext = Depends(require_principal)):
    """P70 复核处置（租户管理员——maker-checker 的角色侧承载）。"""
    if not await _tenant_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "复核处置仅租户管理员"})
    uid, uname = actor_of(principal)
    out = await col.review_item(session, principal.tenant_id, (uid, uname),
                                body.item_id, body.approve, body.reason)
    await session.commit()
    return {"code": "OK", "data": out}


class IntelBriefBody(BaseModel):
    limit: int = Field(default=6, ge=1, le=10)


@router.post("/intel-brief")
async def intel_brief_api(body: IntelBriefBody, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """竞对情报摘要卡（A4；触发 #7 信号扫描的消费面）：池内条目 → LLM 摘要（来源可溯+污点显式）。"""
    from ..deps import ensure_ai_live

    await ensure_ai_live(principal)
    if not await is_flag_on(principal.tenant_id, "ff_ai_capture"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED"})
    from modules.collection.intel import pooled_items

    items = await pooled_items(session, principal.tenant_id, body.limit)
    if not items:
        return {"code": "OK", "data": {"brief": "", "signals": [], "sources": [],
                                       "note": "池内暂无可摘要条目——先经采集入池"}}
    from ai.skill_registry import try_resolve_skill

    _spec = await try_resolve_skill(session, principal.tenant_id, "intel.scan",
                                    agent_id="a4_intel")
    skill_body = _spec.body if _spec else None
    uid, uname = actor_of(principal)
    try:
        out = await intel_brief(session, principal.tenant_id, items, skill_body=skill_body,
                                skill_version=_spec.version if _spec else "unknown",
                                skill_data_class=_spec.max_data_class if _spec else None)
    except LlmUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": "LLM.UNAVAILABLE", "message": str(exc)}) from exc
    # 摘要落派生层（同 kind 覆盖；卡片随 Inbox 通道由前端拉取）
    await session.execute(_t(
        "DELETE FROM ai_derived WHERE tenant_id = :t AND obj_type = 'collection' AND obj_id = 0 "
        "AND kind = 'intel.brief'"), {"t": principal.tenant_id})
    await session.execute(_t(
        "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, confidence, "
        "skill_id, skill_version, agent_id, run_id, model, source_trust, actor_type, creator_id, creator_name, "
        "gmt_create_time) VALUES (:id, :t, 'collection', 0, 'intel.brief', CAST(:v AS jsonb), CAST(:ev AS jsonb), "
        "0.8, 'intel.scan', :sv, :ag, :rid, :m, 'auto_derived', 2, :c, :cn, now())"),
        {"id": new_id(), "t": principal.tenant_id,
         "v": json.dumps({"brief": out["brief"], "signals": out["signals"]}, ensure_ascii=False, default=str),
         "ev": json.dumps({"sources": out["sources"]}, ensure_ascii=False, default=str),
         "sv": _spec.version if _spec else "unknown",
         "ag": AGENT_ID, "rid": new_id(), "m": out["model"],
         "c": uid, "cn": uname})
    await session.commit()
    return {"code": "OK", "data": {"ai_generated": True, **out}}


class ScreenBody(BaseModel):
    contract_text: str = Field(min_length=20, max_length=30000)


@router.post("/contract/clauses")
async def screen_clauses(body: ScreenBody, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """合同条款初筛（§5.3；触发矩阵新增「合同附件上传」行的消费面）：条款标注（只读）。"""
    from ..deps import ensure_ai_live

    await ensure_ai_live(principal)
    if not await is_flag_on(principal.tenant_id, "ff_ai_capture"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED"})
    from ai.skill_registry import try_resolve_skill

    _spec = await try_resolve_skill(session, principal.tenant_id, "contract.clause_screen",
                                    agent_id="a4_intel")
    skill_body = _spec.body if _spec else None
    try:
        out = await screen_contract_clauses(session, principal.tenant_id, body.contract_text,
                                            skill_body=skill_body,
                                            skill_version=_spec.version if _spec else "unknown",
                                            skill_data_class=_spec.max_data_class if _spec else None)
    except LlmUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": "LLM.UNAVAILABLE", "message": str(exc)}) from exc
    return {"code": "OK", "data": {"ai_generated": True, **out}}
