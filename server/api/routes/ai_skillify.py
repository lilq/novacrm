"""CC17 技能自创建 API：从一次成功 run 生成技能草案并落库（status=draft，待人工审核）。

发布仍走「人工审核 → 导出标准 PR → CI G1 lint → EV1 paired replay → gray → active」，
本接口不写 Git、不改 ai_skill 状态。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.ledger import AgentRun
from ai.skillify.miner import SkillifyError, merge_advice, mine_from_run
from ai.skillify.service import persist_mined_draft
from infra.db import provide_session
from modules.identity.service import PrincipalContext

from ..deps import require_principal

router = APIRouter(prefix="/ai/skills", tags=["ai-skillify"])


class MineBody(BaseModel):
    run_id: int = Field(gt=0)
    domain: str = Field(default="custom", max_length=32)
    max_effect: str = Field(default="READ", max_length=32)
    data_classes: list[str] = Field(default_factory=lambda: ["L0", "L1", "L2"], max_length=4)


class ReviewBody(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    note: str | None = Field(default=None, max_length=400)


def _require_admin(principal: PrincipalContext) -> None:
    if principal.data_scope < 3 and "tenant_admin" not in (principal.roles or []):
        raise HTTPException(status_code=403, detail={
            "code": "PERM.DENIED", "message": "技能草案审核仅租户管理员可见"})


@router.get("/drafts")
async def list_drafts(status: str | None = Query(default=None, max_length=16),
                      limit: int = Query(default=20, ge=1, le=100),
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """CC17 草案列表（审核入口；只读投影，发布仍走 Git PR）。"""
    from ai.evolution.drafts import AiSkillDraft

    _require_admin(principal)
    conds = [AiSkillDraft.tenant_id == principal.tenant_id, AiSkillDraft.deleted_at.is_(None)]
    if status:
        conds.append(AiSkillDraft.status == status)
    rows = (await session.execute(select(AiSkillDraft).where(*conds)
                                  .order_by(AiSkillDraft.id.desc()).limit(limit))).scalars().all()
    return {"code": "OK", "data": {"drafts": [{
        "draft_id": str(r.id), "skill_id": r.skill_id, "intent": r.intent,
        "source_kind": r.source_kind, "trace_run_id": str(r.trace_run_id) if r.trace_run_id else None,
        "status": r.status, "rationale": (r.rationale or "")[:500],
        "golden_cases": len((r.evidence_summary or {}).get("golden_cases") or []),
        "improvement_run_id": str(r.improvement_run_id) if r.improvement_run_id else None,
        "time": r.gmt_create_time.isoformat() if r.gmt_create_time else None,
    } for r in rows]}}


@router.post("/drafts/{draft_id}/review")
async def review(draft_id: int, body: ReviewBody,
                 session: AsyncSession = Depends(provide_session),
                 principal: PrincipalContext = Depends(require_principal)):
    from ai.evolution.drafts import review_draft

    _require_admin(principal)
    try:
        out = await review_draft(session, draft_id=draft_id, decision=body.decision,
                                 reviewed_by=principal.realname or str(principal.user_id),
                                 note=body.note)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": "DRAFT.STATE_CONFLICT",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.get("/drafts/{draft_id}/export")
async def export_draft(draft_id: int, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """批准后导出 PR 工件（人把工件提交进 Git；服务不写仓库）。"""
    from ai.evolution.drafts import AiSkillDraft, export_pr_payload

    _require_admin(principal)
    draft = (await session.execute(select(AiSkillDraft).where(
        AiSkillDraft.id == draft_id, AiSkillDraft.tenant_id == principal.tenant_id,
        AiSkillDraft.deleted_at.is_(None)))).scalars().first()
    if draft is None:
        raise HTTPException(status_code=404, detail={"code": "DRAFT.NOT_FOUND"})
    if draft.status != "approved":
        raise HTTPException(status_code=409, detail={
            "code": "DRAFT.NOT_APPROVED", "message": "草案需先人工批准才可导出 PR 工件"})
    return {"code": "OK", "data": export_pr_payload(draft)}


@router.post("/mine")
async def mine_skill(body: MineBody, session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    from modules.identity.service import is_flag_on

    if not await is_flag_on(principal.tenant_id, "ff_skillify"):
        raise HTTPException(status_code=403, detail={"code": "SKILLIFY.DISABLED"})
    row = (await session.execute(select(AgentRun).where(
        AgentRun.tenant_id == principal.tenant_id, AgentRun.id == body.run_id,
        AgentRun.deleted_at.is_(None)))).scalars().first()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "RUN.NOT_FOUND"})
    is_admin = principal.data_scope >= 3 or "tenant_admin" in (principal.roles or [])
    if row.creator_id not in (None, principal.user_id) and not is_admin:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED"})
    trace = list(row.tool_calls or [])
    goal = str((row.context or {}).get("goal") or row.skill or "沉淀流程")
    try:
        draft = mine_from_run(
            goal=goal, tool_trace=trace, run_id=int(row.id), domain=body.domain,
            max_effect=body.max_effect, data_classes=body.data_classes,
            source_refs={"run_ids": [int(row.id)], "eval_gate_ids": []})
    except SkillifyError as exc:
        raise HTTPException(status_code=422, detail={"code": "SKILLIFY.INVALID",
                                                     "message": str(exc)}) from exc
    from ai.skill_loader import load_catalog

    existing = {x["skill_id"]: str(x.get("one_line") or "") for x in load_catalog()}
    advice = merge_advice(draft["body"], existing)
    try:
        saved = await persist_mined_draft(
            session, tenant_id=principal.tenant_id, user_id=principal.user_id,
            realname=principal.realname, mined=draft,
            rationale=f"从成功 run {row.id} 的轨迹沉淀（工具 {len(trace)} 次）",
            merge_advice=advice)
    except SkillifyError as exc:
        raise HTTPException(status_code=422, detail={"code": "SKILLIFY.INVALID",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": {**draft, "merge_advice": advice, **saved,
                                   "next_steps": ["人工补全 golden 期望值", "审核正文与治理字段",
                                                  "导出标准 PR 进 Git", "CI G1 → EV1 → gray → active"]}}
