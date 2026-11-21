"""首批规则（BUILD_ITERATIONS §3 I0：逾期标红 / 任务到期 / 超窗检测基础）。

全部为确定性代码（TECH 〔T26〕），写入 actor_type=rule；AI 关闭时照常运行（PRD 原则 12）。
窗口参数取 PRD §3.9 业务窗口默认值；I2 落 crm_lead_rule / crm_pool_rule 后由租户配置接管。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from modules.crm.models import CrmActivity, CrmCustomer, CrmLead, CrmOpportunity, CrmTask
from modules.crm.service import ACTOR_TYPE_RULE
from .engine import RuleResult, registry

# PRD §3.9 / TECH §4：待处理首跟 3 天回收（I2 公海规则全集前，先做超期标红）；有效项目窗口近 3 个月
LEAD_FIRST_FOLLOW_DAYS = 3
FOLLOW_STALE_DAYS = 14          # 跟进中线索 14 天无跟进 → 标红（超窗检测基础）
BID_WINDOW_DAYS = 90            # 有效项目窗口近 3 个月（超窗预警）


@registry.register("task_overdue", "任务到期未完成 → 逾期（status=2）")
async def rule_task_overdue(session: AsyncSession, tenant_id: int) -> RuleResult:
    now = datetime.now(UTC)
    rows = (
        await session.execute(
            update(CrmTask)
            .where(
                CrmTask.tenant_id == tenant_id,
                CrmTask.status == 0,
                CrmTask.deadline.is_not(None),
                CrmTask.deadline < now,
                CrmTask.deleted_at.is_(None),
            )
            .values(status=2, actor_type=ACTOR_TYPE_RULE, modifier_id=0, modifier_name="rule")
        )
    )
    return RuleResult(rule_code="task_overdue", affected=rows.rowcount or 0)


@registry.register("lead_stale_mark", "线索长期未跟进 → 逾期标红（ext.stale=true）")
async def rule_lead_stale_mark(session: AsyncSession, tenant_id: int) -> RuleResult:
    """待处理超 3 天 / 跟进中超 14 天未跟进 → ext.stale=true（I2 公海回收规则全集落库前的标红基础）。"""
    now = datetime.now(UTC)
    cutoff_pending = now - timedelta(days=LEAD_FIRST_FOLLOW_DAYS)
    cutoff_stale = now - timedelta(days=FOLLOW_STALE_DAYS)
    leads = (
        await session.execute(
            select(CrmLead).where(
                CrmLead.tenant_id == tenant_id,
                CrmLead.deleted_at.is_(None),
                CrmLead.status.in_([0, 1]),
            )
        )
    ).scalars().all()
    affected = 0
    for lead in leads:
        base = lead.last_time or lead.assigned_at or lead.gmt_create_time
        if base is None:
            continue
        stale = (base < cutoff_pending) if lead.status == 0 else (base < cutoff_stale)
        ext = dict(lead.ext or {})
        if stale and not ext.get("stale"):
            ext["stale"] = True
            ext["stale_at"] = now.isoformat()
            lead.ext = ext
            lead.actor_type = ACTOR_TYPE_RULE
            lead.modifier_id, lead.modifier_name = 0, "rule"
            affected += 1
        elif not stale and ext.get("stale"):
            ext["stale"] = False
            lead.ext = ext
            lead.actor_type = ACTOR_TYPE_RULE
            affected += 1
    await session.flush()
    return RuleResult(rule_code="lead_stale_mark", affected=affected)


@registry.register("bid_window_check", "商机投标窗口检测（estimate_bid_date 超近 3 个月 → 预警标记）")
async def rule_bid_window_check(session: AsyncSession, tenant_id: int) -> RuleResult:
    """超过有效项目窗口（近 3 个月）且未结束的商机 → ext.window_expired=true（超窗检测基础）。"""
    now = datetime.now(UTC)
    window_start = now - timedelta(days=BID_WINDOW_DAYS)
    opps = (
        await session.execute(
            select(CrmOpportunity).where(
                CrmOpportunity.tenant_id == tenant_id,
                CrmOpportunity.deleted_at.is_(None),
                CrmOpportunity.end_type.is_(None),
                CrmOpportunity.estimate_bid_date.is_not(None),
            )
        )
    ).scalars().all()
    affected = 0
    for opp in opps:
        expired = opp.estimate_bid_date < window_start
        ext = dict(opp.ext or {})
        if expired and not ext.get("window_expired"):
            ext["window_expired"] = True
            opp.ext = ext
            opp.actor_type = ACTOR_TYPE_RULE
            opp.modifier_id, opp.modifier_name = 0, "rule"
            affected += 1
            # 时间线写一条超窗预警（确定性规则产出，非 AI）
            session.add(
                CrmActivity(
                    id=new_id(), tenant_id=tenant_id, activity_type=3, activity_type_id=opp.id,
                    category="window_warning",
                    content=f"投标窗口预警：预计投标时间 {opp.estimate_bid_date:%Y-%m-%d} 超出近 3 个月有效窗口",
                    actor_type=ACTOR_TYPE_RULE, creator_id=0, creator_name="rules",
                )
            )
        elif not expired and ext.get("window_expired"):
            ext["window_expired"] = False
            opp.ext = ext
            opp.actor_type = ACTOR_TYPE_RULE
            affected += 1
    await session.flush()
    return RuleResult(rule_code="bid_window_check", affected=affected)
