"""CC12 技能包加载/准入（loader）：安装包内容模式 → 租户技能准入。"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from ai.packages.service import installed_patterns, skill_matches


async def skill_entitled(session: AsyncSession, tenant_id: int, skill_id: str) -> bool:
    """租户有已安装包时，技能需命中包内容模式；无安装 = 不启用包准入（保持内置技能）。"""
    patterns = await installed_patterns(session, tenant_id)
    if not patterns:
        return True
    return skill_matches(patterns, skill_id)


__all__ = ["skill_entitled"]
