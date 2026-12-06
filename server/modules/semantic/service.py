"""语义层 service（B-R07）：指标/维度/术语的人配置面 + AI 只读查询 + 口径冲突检测。

口径（〔K12〕/设计 v2.2 §5.6）：
- formula_sql 只接受**人配置**（REST 租户管理员入口）；AI/工具路径只读——「AI 只读」由
  写入面收敛保证（本模块 write 函数仅被 admin REST 调用；工具化入口不提供写）
- maker-checker：published 行的任何修改先落 pending 暂存，另一人（reviewer ≠ 提交人）确认才生效
  （2026-11-28 核查修复：此前 creator 自改直接生效、他人改反被搁置——方向倒置）
- 口径冲突 = 同 (view_name, column_name) 多条 published → 问数命中时返回「口径冲突」交人裁决
"""
from __future__ import annotations

import re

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
    """指标写入（租户管理员 REST；maker-checker）。

    2026-11-28 核查修复（方向倒置）：published 行的**任何**修改（含 creator 本人）一律先落
    pending_change 暂存（第二人才能看到改了什么——此前他人修改被搁置且内容不落库，无从审起），
    由另一人（reviewer ≠ 提交人）确认后才生效；新建行无需第二人（无既有口径可污染）。
    """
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
    change = {k: payload.get(k) for k in ("name", "formula_sql", "description", "unit")}
    if existing.pending_change is not None:
        # 一个口径同时只允许一张变更单在途（PRD §5.1「同一对象最多一张待决卡片」同口径）
        raise SemanticConflict(
            f"口径 {existing.view_name}.{existing.column_name} 已有待确认变更（提交人 {existing.pending_by}）——先处理再提交")
    existing.pending_change = change
    existing.pending_by = actor_id
    existing.updater_id = actor_id
    existing.gmt_modify_time = func.now()
    return {"id": str(existing.id), "status": "pending_second_review",
            "pending_change": change, "pending_by": actor_id}


async def review_metric(session: AsyncSession, tenant_id: int, reviewer: tuple[int, str],
                        metric_id: int, decision: str) -> dict:
    """第二人确认/驳回（maker-checker 的 checker 步；decision = approve|reject）。

    approve：暂存变更落正式列、version+1、清暂存；reject：仅清暂存（原口径不动）。
    约束：reviewer ≠ 提交人（pending_by）——同一人自提自审不允许（SKILLS §8.2）。
    """
    reviewer_id, _ = reviewer
    if decision not in ("approve", "reject"):
        raise ValueError("decision 仅 approve|reject")
    row = (await session.execute(
        select(SemanticMetric).where(SemanticMetric.id == metric_id,
                                     SemanticMetric.tenant_id == tenant_id))).scalars().first()
    if row is None or row.pending_change is None:
        raise LookupError("无此口径或无待确认变更")
    if row.pending_by is not None and row.pending_by == reviewer_id:
        raise SemanticConflict("maker-checker：确认人不得为变更提交人本人")
    if decision == "approve":
        ch = row.pending_change
        row.name = ch.get("name") or row.name
        row.formula_sql = ch.get("formula_sql") or row.formula_sql
        row.description = ch.get("description") or row.description
        row.unit = ch.get("unit", row.unit)
        row.version += 1
    row.pending_change = None
    row.pending_by = None
    row.gmt_modify_time = func.now()
    return {"id": str(row.id), "status": "published" if decision == "approve" else "rejected"}


# ── V3-P1-5：问数口径匹配与血缘（纯函数，供 routes 与单测共用）──────────────

def match_metrics(question: str, metrics: list[dict], limit: int = 5) -> list[dict]:
    """把问题匹配到已生效指标：名称/同义词命中优先，中文按字符覆盖率兜底。"""
    q = (question or "").lower()
    scored: list[tuple[float, dict]] = []
    for m in metrics:
        names = [m.get("name") or ""] + list(m.get("synonyms") or [])
        score = 0.0
        for n in names:
            n = str(n).lower().strip()
            if n and n in q:
                score = max(score, 1.0)
        name = str(m.get("name") or "")
        if name:
            chars = {c for c in name if not c.isspace()}
            if chars:
                score = max(score, 0.6 * sum(1 for c in chars if c in q) / len(chars))
        if score > 0:
            scored.append((round(score, 3), m))
    scored.sort(key=lambda x: -x[0])
    return [{**m, "match_score": s} for s, m in scored[:limit]]


def lineage(metric: dict, dimensions: list[dict], terms: list[dict]) -> dict:
    """指标血缘：公式依赖视图 + 同视图维度 + 术语别名。"""
    deps = sorted(set(re.findall(r"\b(v_[a-z0-9_]+)\b", str(metric.get("formula_sql") or ""), re.I)))
    return {"metric": metric, "dimensions": dimensions, "terms": terms, "views": deps}
