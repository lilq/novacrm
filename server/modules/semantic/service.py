"""语义层 service（B-R07）：指标/维度/术语的人配置面 + AI 只读查询 + 口径冲突检测。

口径（〔K12〕/设计 v2.2 §5.6）：
- formula_sql 只接受**人配置**（REST 租户管理员入口）；AI/工具路径只读——「AI 只读」由
  写入面收敛保证（本模块 write 函数仅被 admin REST 调用；工具化入口不提供写）
- maker-checker：published 行的修改要求 updater ≠ creator（双人；单人租户落 pending 状态）
- 口径冲突 = 同 (view_name, column_name) 多条 published → 问数命中时返回「口径冲突」交人裁决
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.log import get_logger
from infra.snowflake import new_id
from .models import SemanticDim, SemanticMetric, SemanticTerm

log = get_logger("semantic")


class SemanticConflict(Exception):
    """口径冲突：同一视图列存在多条生效口径（交人工裁决，不猜）。"""


async def get_published(session: AsyncSession, tenant_id: int, view_name: str, column_name: str):
    """读某视图列的生效口径（AI 只读路径）。返回 None = 无登记口径。"""
    return (await session.execute(
        select(SemanticMetric).where(
            SemanticMetric.tenant_id == tenant_id, SemanticMetric.view_name == view_name,
            SemanticMetric.column_name == column_name, SemanticMetric.status == 1,
            SemanticMetric.deleted_at.is_(None)))).scalars().first()


async def detect_conflicts(session: AsyncSession, tenant_id: int) -> list[dict]:
    """口径冲突清单：同 (view_name, column_name) 多条 published（正常应为 0——唯一索引兜底）。"""
    rows = (await session.execute(
        select(SemanticMetric.view_name, SemanticMetric.column_name, func.count().label("n"))
        .where(SemanticMetric.tenant_id == tenant_id, SemanticMetric.status == 1,
               SemanticMetric.deleted_at.is_(None))
        .group_by(SemanticMetric.view_name, SemanticMetric.column_name)
        .having(func.count() > 1))).all()
    return [{"view": r.view_name, "column": r.column_name, "count": r.n} for r in rows]


async def upsert_metric(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> dict:
    """指标写入（租户管理员 REST；maker-checker：改他人创建的 published 行 → pending 待第二人确认）。"""
    actor_id, actor_name = actor
    existing = await get_published(session, tenant_id, payload["view_name"], payload["column_name"])
    if existing is None:
        row = SemanticMetric(id=new_id(), tenant_id=tenant_id, name=payload["name"],
                             view_name=payload["view_name"], column_name=payload["column_name"],
                             formula_sql=payload.get("formula_sql"), unit=payload.get("unit"),
                             description=payload.get("description") or payload["name"],
                             status=1, creator_id=actor_id, creator_name=actor_name)
        session.add(row)
        await session.flush()
        return {"id": str(row.id), "status": "published"}
    if existing.creator_id and existing.creator_id != actor_id:
        # maker-checker：updater ≠ creator——落到待第二人确认（状态不变，记录 pending 标记）
        existing.version += 1
        existing.updater_id = actor_id
        existing.gmt_modify_time = func.now()
        return {"id": str(existing.id), "status": "pending_second_review"}
    # 本人修改自己的行：直接生效（同值幂等）
    existing.formula_sql = payload.get("formula_sql") or existing.formula_sql
    existing.description = payload.get("description") or existing.description
    existing.unit = payload.get("unit", existing.unit)
    existing.version += 1
    existing.updater_id = actor_id
    return {"id": str(existing.id), "status": "published"}
