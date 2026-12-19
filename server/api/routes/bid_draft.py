"""投标分册 AI 起草路由（从 bid.py 拆出：AI 起草与工作区隔离独立成面）。

保留原路径 `POST /bid/requests/{request_id}/sections/draft`；人审核编辑后经
`POST /bid/requests/{id}/sections` 保存才成正式版本（审定权在人）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.identity.service import PrincipalContext, is_flag_on, kb_tokens

from ..deps import require_principal
from ..bid_workspace import stash_draft
from .bid import _ff_bid_on, _load_request, _require_maker

router = APIRouter(prefix="/bid", tags=["bid"])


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
    # CC20：AI 分册草稿落 run 级工作区（人保存/审定前只在草稿区；审定保存时提升）
    if await is_flag_on(principal.tenant_id, "ff_draft_workspace"):
        workspace = await stash_draft(
            session, tenant_id=principal.tenant_id, request_id=int(req.id),
            section_type=body.section_type, content=str(out.get("content") or ""),
            skill_version=_spec.version if _spec else "unknown",
            endpoint_id=out.get("endpoint"), degraded=bool(out.get("degraded")),
            tokens_in=(out.get("usage") or {}).get("tokens_in"),
            tokens_out=(out.get("usage") or {}).get("tokens_out"),
            user_id=principal.user_id, realname=principal.realname)
        if workspace is not None:
            out["workspace"] = workspace
    return {"code": "OK", "data": out}


__all__ = ["router", "DraftSectionBody"]
