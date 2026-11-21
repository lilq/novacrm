"""rule_job_log 落库（TECH §6：rules/ 执行留痕）。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from modules.ai_support.models import RuleJobLog
from .engine import RuleResult


async def record(session: AsyncSession, tenant_id: int, result: RuleResult) -> None:
    session.add(
        RuleJobLog(
            id=new_id(), tenant_id=tenant_id, rule_code=result.rule_code,
            action="run", result="ok" if result.ok else "error",
            error=result.error, actor_type=3, creator_id=0, creator_name="rules",
        )
    )
    await session.flush()
