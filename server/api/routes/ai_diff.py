"""CC11 草稿逐词 diff API：对比与 hunk 采纳（声明式、无数据库写入）。

- POST /ai/artifacts/diff       {old_text,new_text} → operations/hunks/stats
- POST /ai/artifacts/diff/apply {old_text,new_text,rejected_hunks} → 合成文本 + 采纳比

业务写入（报告/投标 revision）仍由各模块既有保存接口完成；本 API 只产出「人确认后的文本」，
不绕过任何治理。`ff_word_diff=off` 时返回 404（前端回纯文本编辑）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai.diff.word_diff import DiffError, apply_hunks, diff_texts
from infra.db import provide_session
from modules.identity.service import PrincipalContext

from ..deps import require_principal

router = APIRouter(prefix="/ai/artifacts", tags=["ai-diff"])


class DiffBody(BaseModel):
    old_text: str = Field(default="", max_length=200_000)
    new_text: str = Field(default="", max_length=200_000)


class ApplyBody(DiffBody):
    rejected_hunks: list[int] = Field(default_factory=list, max_length=200)
    obj_type: str | None = Field(default=None, max_length=64)
    obj_id: int | None = None
    field_name: str | None = Field(default=None, max_length=64)
    run_id: int | None = None
    skill_id: str | None = Field(default=None, max_length=128)


async def _enabled(tenant_id: int) -> bool:
    from modules.identity.service import is_flag_on

    return await is_flag_on(tenant_id, "ff_word_diff")


@router.post("/diff")
async def artifact_diff(body: DiffBody, principal: PrincipalContext = Depends(require_principal)):
    if not await _enabled(principal.tenant_id):
        raise HTTPException(status_code=404, detail={"code": "DIFF.DISABLED"})
    try:
        return {"code": "OK", "data": diff_texts(body.old_text, body.new_text)}
    except DiffError as exc:
        raise HTTPException(status_code=422, detail={"code": "DIFF.INVALID",
                                                     "message": str(exc)}) from exc


@router.post("/diff/apply")
async def artifact_diff_apply(body: ApplyBody, session: AsyncSession = Depends(provide_session),
                              principal: PrincipalContext = Depends(require_principal)):
    if not await _enabled(principal.tenant_id):
        raise HTTPException(status_code=404, detail={"code": "DIFF.DISABLED"})
    try:
        out = apply_hunks(body.old_text, body.new_text, body.rejected_hunks)
    except DiffError as exc:
        raise HTTPException(status_code=422, detail={"code": "DIFF.INVALID",
                                                     "message": str(exc)}) from exc
    if body.obj_type and body.obj_id and body.field_name:
        # CC11：采纳/拒绝写入 provenance（编辑距离按 hunk 统计，避免整段重写导致指标失真）
        from datetime import datetime, timezone

        from infra.snowflake import new_id
        from modules.insights.governance_models import AiContentProvenance

        session.add(AiContentProvenance(
            id=new_id(), tenant_id=principal.tenant_id, obj_type=body.obj_type,
            obj_id=body.obj_id, field_name=body.field_name, run_id=body.run_id,
            ai_generated=True, human_edited=bool(body.rejected_hunks),
            edit_distance=int(out["stats"]["edit_distance"]),
            accepted_at=datetime.now(timezone.utc), skill_id=body.skill_id,
            creator_id=principal.user_id, creator_name=principal.realname,
        ))
        await session.commit()
    return {"code": "OK", "data": out}
