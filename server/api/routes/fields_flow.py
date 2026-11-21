"""P49 字段与流程（I0 最小版：阶段模板只读 + 阶段明细；字段策略 I5 补）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.crm.models import CrmOpportunityStage, CrmStageTemplate
from ..deps import require_principal
from modules.identity.service import PrincipalContext

router = APIRouter(prefix="/fields-flow", tags=["fields-flow"])


@router.get("/stages")
async def list_stages(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """阶段明细（默认模板）。"""
    template = (
        await session.execute(
            select(CrmStageTemplate).where(
                CrmStageTemplate.tenant_id == principal.tenant_id,
                CrmStageTemplate.is_default.is_(True),
                CrmStageTemplate.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if template is None:
        return {"code": "OK", "data": []}
    rows = (
        await session.execute(
            select(CrmOpportunityStage)
            .where(CrmOpportunityStage.template_id == template.id, CrmOpportunityStage.deleted_at.is_(None))
            .order_by(CrmOpportunityStage.order_num)
        )
    ).scalars().all()
    return {
        "code": "OK",
        "data": [{"id": s.id, "code": s.code, "name": s.name, "rate": s.rate, "order_num": s.order_num,
                  "is_terminal": s.is_terminal, "end_type": s.end_type} for s in rows],
    }


@router.get("/template")
async def get_template(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    template = (
        await session.execute(
            select(CrmStageTemplate).where(
                CrmStageTemplate.tenant_id == principal.tenant_id,
                CrmStageTemplate.is_default.is_(True),
                CrmStageTemplate.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    return {"code": "OK", "data": {"id": template.id, "code": template.code, "name": template.name, "source": template.source} if template else None}
