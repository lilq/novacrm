"""每日简报（P01 增强项，I2；PRD §5.2：原因 + 建议下一步 + 一键记录）。

确定性聚合（PRD 原则 12：不依赖 LLM、AI 关闭照常出数；A1/A3 的 LLM 摘要为增值层）。
口径（当前用户视角，≤10 条，PRD 验收「每天 3–5 个有理由的跟进项」）：
  overdue_task    我的逾期任务（status=2 或 deadline 已过未完成）
  lead_due        我的线索超 3 天未跟进（待处理首跟 3 天口径）
  commitment_due  我的跟进承诺到期（时间线 next_time ≤ 现在）
  customer_stale  我的客户超 30 天未联系
  pool_hint       公海有在池线索且我未达在手上限（引导领取）
ff_daily_brief 门控（附录 D：I2；默认关闭）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.crm.models import CrmActivity, CrmCustomer, CrmLead, CrmTask
from modules.insights.scoring import apply_brief_scores
from ..deps import require_principal
from .flags import is_flag_on
from modules.identity.service import PrincipalContext, is_flag_value

router = APIRouter(prefix="/brief", tags=["brief"])

LEAD_DUE_DAYS = 3       # PRD §3.9：待处理首跟 3 天（与公海回收口径一致）
CUSTOMER_STALE_DAYS = 30
MAX_ITEMS = 10


@router.get("")
async def daily_brief(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_daily_brief"):
        raise HTTPException(status_code=403, detail={"code": "BRIEF.DISABLED",
                                                     "message": "每日简报未开启（ff_daily_brief），请管理员在设置页开启"})
    uid = principal.user_id
    tid = principal.tenant_id
    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    items: list[dict] = []

    def _days(delta: timedelta) -> int:
        return max(1, delta.days)

    # 1. 逾期任务
    tasks = (
        await session.execute(
            select(CrmTask).where(
                CrmTask.tenant_id == tid, CrmTask.owner_user_id == uid,
                CrmTask.status.in_([0, 2]), CrmTask.deleted_at.is_(None),
                CrmTask.deadline.is_not(None), CrmTask.deadline < now,
            ).order_by(CrmTask.deadline).limit(5)
        )
    ).scalars().all()
    for t in tasks:
        items.append({
            "type": "overdue_task", "obj_type": "task", "obj_id": t.id,
            "title": t.title, "reason": f"任务已逾期 {_days(now - t.deadline)} 天（期限 {t.deadline:%m-%d}）",
            "suggestion": "今天完成或改期，避免持续红牌",
            "_features": {"days_overdue": _days(now - t.deadline)},
        })

    # 2. 线索超 3 天未跟进（待处理/跟进中）
    leads = (
        await session.execute(
            select(CrmLead).where(
                CrmLead.tenant_id == tid, CrmLead.owner_user_id == uid,
                CrmLead.status.in_([0, 1]), CrmLead.deleted_at.is_(None),
            ).order_by(CrmLead.last_time.nulls_first(), CrmLead.assigned_at.nulls_last()).limit(20)
        )
    ).scalars().all()
    for l in leads:
        base = l.last_time or l.assigned_at or l.gmt_create_time
        if base is None or base.tzinfo is None:
            base = base.replace(tzinfo=UTC) if base else None
        if base is None or base >= today_start or (now - base) < timedelta(days=LEAD_DUE_DAYS):
            continue
        status_name = "待处理" if l.status == 0 else "跟进中"
        items.append({
            "type": "lead_due", "obj_type": "lead", "obj_id": l.id,
            "title": l.project_name, "reason": f"{status_name}线索已 {_days(now - base)} 天未跟进",
            "suggestion": "电话回访并记录跟进（跟进后自动刷新跟进时间）",
            "_features": {"days_since_touch": _days(now - base)},
        })
        if len(items) >= MAX_ITEMS:
            break

    # 3. 跟进承诺到期（我记录的、next_time 已到，且对象仍归我）
    acts = (
        await session.execute(
            select(CrmActivity).where(
                CrmActivity.tenant_id == tid, CrmActivity.creator_id == uid,
                CrmActivity.next_time.is_not(None), CrmActivity.next_time <= now,
                CrmActivity.deleted_at.is_(None),
            ).order_by(CrmActivity.next_time).limit(5)
        )
    ).scalars().all()
    obj_name_map: dict[int, str] = {}
    for a in acts:
        key = (a.activity_type, a.activity_type_id)
        if key not in obj_name_map:
            model = {1: CrmLead, 2: CrmCustomer, 3: None}.get(a.activity_type)
            if model is None:  # 商机维度回指线索页可查，直接查商机名
                from modules.crm.models import CrmOpportunity

                row = (await session.execute(select(CrmOpportunity.project_name).where(CrmOpportunity.id == a.activity_type_id))).scalar_one_or_none()
                name = row or f"#{a.activity_type_id}"
            else:
                col = getattr(model, "project_name", None) or getattr(model, "customer_name", None)
                if col is not None:
                    name = (await session.execute(select(col).where(model.id == a.activity_type_id))).scalar_one_or_none() or f"#{a.activity_type_id}"
                else:
                    name = f"#{a.activity_type_id}"
            obj_name_map[key] = str(name)
        items.append({
            "type": "commitment_due",
            "obj_type": {1: "lead", 2: "customer", 3: "opportunity"}.get(a.activity_type, "lead"),
            "obj_id": a.activity_type_id,
            "title": obj_name_map[key],
            "reason": f"跟进承诺已到期（约定 {a.next_time:%m-%d %H:%M}）：{(a.content or '')[:40]}",
            "suggestion": "兑现或改期承诺，并记录本次沟通",
            "_features": {"days_overdue": _days(now - a.next_time)},
        })

    # 4. 客户 30 天未联系
    custs = (
        await session.execute(
            select(CrmCustomer).where(
                CrmCustomer.tenant_id == tid, CrmCustomer.owner_user_id == uid,
                CrmCustomer.deleted_at.is_(None), CrmCustomer.last_time.is_not(None),
                CrmCustomer.last_time < now - timedelta(days=CUSTOMER_STALE_DAYS),
            ).order_by(CrmCustomer.last_time).limit(3)
        )
    ).scalars().all()
    for c in custs:
        items.append({
            "type": "customer_stale", "obj_type": "customer", "obj_id": c.id,
            "title": c.customer_name, "reason": f"客户已 {max(1, _days(now - c.last_time))} 天未联系",
            "suggestion": "例行回访维护客情（公海规则 30 天无跟进入池，先跟进保持有）",
            "_features": {"days_since_touch": max(1, _days(now - c.last_time))},
        })

    # 5. 公海领取提示（在池 >0 且未达在手 50 上限）
    pool_count = (
        await session.execute(
            select(func.count()).select_from(CrmLead).where(
                CrmLead.tenant_id == tid, CrmLead.deleted_at.is_(None), CrmLead.owner_user_id.is_(None),
            )
        )
    ).scalar_one()
    my_holds = (
        await session.execute(
            select(func.count()).select_from(CrmLead).where(
                CrmLead.tenant_id == tid, CrmLead.owner_user_id == uid, CrmLead.deleted_at.is_(None),
            )
        )
    ).scalar_one()
    if pool_count > 0 and my_holds < 50:
        items.append({
            "type": "pool_hint", "obj_type": "pool", "obj_id": 0,
            "title": f"公海有 {pool_count} 条线索可领取",
            "reason": f"您当前在手 {my_holds}/50 条，低于上限",
            "suggestion": "到公海（P05）领取，保持线索储备",
        })

    ranking = await is_flag_value(tid, "ff_ranking_v2")
    if ranking in ("on", "shadow"):
        items = apply_brief_scores(items, now=now, sort=(ranking == "on"))
    return {"code": "OK", "data": items[:MAX_ITEMS], "generated_at": now,
            "ranking": ranking if ranking in ("on", "shadow") else "off",
            "note": "确定性规则聚合（原则 12），LLM 建议随 A3 简报技能叠加"}
