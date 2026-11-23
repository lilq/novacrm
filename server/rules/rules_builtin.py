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
from modules.crm.service import ACTOR_TYPE_RULE, POOL_RULE_DEFAULTS, recall_to_pool
from .engine import RuleResult, registry

# PRD §3.9 / §5.1 / TECH §4：待处理首跟 3 天回收（I2 公海规则全集前，先做超期标红）；有效项目窗口近 3 个月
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


@registry.register("pool_recall", "公海自动回收（线索待处理3天/跟进中15天未更新；客户30天，含〔R13〕豁免）")
async def rule_pool_recall(session: AsyncSession, tenant_id: int) -> RuleResult:
    """公海自动回收（PRD §5.1：〔R3〕确定性执行不经 LLM；默认参数，I2 完整版接租户配置）。

    线索：待处理超 pending_days(3) 天未首次跟进 / 跟进中超 follow_days(15) 天未更新 → 退池；
          培育中不参与回收（〔R19〕）；已立项/无效不回收。
    客户：超过 follow_days(30) 天无跟进（含其名下任一商机的跟进）→ 退池；
          〔R13〕豁免：名下存在进行中商机（end_type IS NULL）跳过；protect_until 保护期内跳过。
    """
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    rule_l = POOL_RULE_DEFAULTS[1]
    rule_c = POOL_RULE_DEFAULTS[2]
    affected = 0

    # ---- 线索回收 ----
    cutoff_pending = now - timedelta(days=rule_l["pending_days"])
    cutoff_follow = now - timedelta(days=rule_l["follow_days"])
    leads = (
        await session.execute(
            select(CrmLead).where(
                CrmLead.tenant_id == tenant_id,
                CrmLead.deleted_at.is_(None),
                CrmLead.owner_user_id.is_not(None),  # 在池的不重复处理
                CrmLead.status.in_([0, 1]),  # 培育(2)/已立项(3)/无效(4)不回收〔R19〕
            )
        )
    ).scalars().all()
    for lead in leads:
        base = lead.last_time or lead.assigned_at or lead.gmt_create_time
        if base is None:
            continue
        overdue = (base < cutoff_pending) if lead.status == 0 else (base < cutoff_follow)
        if overdue:
            await recall_to_pool(session, tenant_id, 1, lead, reason=1, actor=None,
                                 note=f"自动回收：{'待处理超' if lead.status == 0 else '跟进中超'}{rule_l['pending_days'] if lead.status == 0 else rule_l['follow_days']}天未跟进")
            affected += 1

    # ---- 客户回收（〔R13〕：名下有进行中商机跳过；跟进含名下商机维度）----
    cutoff_cust = now - timedelta(days=rule_c["follow_days"])
    customers = (
        await session.execute(
            select(CrmCustomer).where(
                CrmCustomer.tenant_id == tenant_id,
                CrmCustomer.deleted_at.is_(None),
                CrmCustomer.owner_user_id.is_not(None),
            )
        )
    ).scalars().all()
    for cust in customers:
        # 保护期豁免
        if cust.protect_until and cust.protect_until > now:
            continue
        # 〔R13〕名下进行中商机豁免（含已立项回填链路）
        active_opp = (
            await session.execute(
                select(CrmOpportunity.id).where(
                    CrmOpportunity.tenant_id == tenant_id,
                    CrmOpportunity.customer_id == cust.id,
                    CrmOpportunity.deleted_at.is_(None),
                    CrmOpportunity.end_type.is_(None),
                ).limit(1)
            )
        ).scalar_one_or_none()
        if active_opp is not None:
            continue
        # 跟进时间 = max(客户自身 last_time, 名下商机 last_time)（回收判定含项目跟进，PRD §5.1）
        latest_opp = (
            await session.execute(
                select(CrmOpportunity.last_time).where(
                    CrmOpportunity.tenant_id == tenant_id,
                    CrmOpportunity.customer_id == cust.id,
                    CrmOpportunity.deleted_at.is_(None),
                ).order_by(CrmOpportunity.last_time.desc().nullslast()).limit(1)
            )
        ).scalar_one_or_none()
        base = max(cust.last_time or datetime(1970, 1, 1, tzinfo=UTC),
                   latest_opp or datetime(1970, 1, 1, tzinfo=UTC))
        if base.tzinfo is None:
            base = base.replace(tzinfo=UTC)
        if base < cutoff_cust:
            await recall_to_pool(session, tenant_id, 2, cust, reason=1, actor=None,
                                 note=f"自动回收：超 {rule_c['follow_days']} 天无跟进（含名下项目）")
            affected += 1

    await session.flush()
    return RuleResult(rule_code="pool_recall", affected=affected)


# ── I6 投标域规则 ──────────────────────────────────────────────────────────

QUALIFY_WARN_DAYS = (60, 30)  # 资质到期预警 60/30 天（TECH §4.4 crm_qualify；rules/ 执行）

# P33 招标节点倒计时提醒档位（PRD 5.10 规则 4「节点倒计时提醒」）：投标/开标日前 7/3/1 天
TENDERING_REMIND_DAYS = (7, 3, 1)


@registry.register("tendering_reminder", "招标节点倒计时提醒（投标/开标日前 7/3/1 天；每档一次）")
async def rule_tendering_reminder(session: AsyncSession, tenant_id: int) -> RuleResult:
    """P33 招标信息节点提醒：tender_time 临期 → 商机时间线 + 通知负责人（确定性产出 actor_type=rule）。

    去重维度 ext.warned["d7"/"d3"/"d1"]（每档只发一次；节点变更后档位重算，已过节点不提醒）。
    """
    from datetime import UTC, datetime

    from modules.bid.models import TenderingInfo
    from modules.crm.models import CrmOpportunity
    from modules.notification.service import notify

    now = datetime.now(UTC)
    affected = 0
    infos = (
        await session.execute(
            select(TenderingInfo).where(
                TenderingInfo.tenant_id == tenant_id,
                TenderingInfo.tender_time.is_not(None),
            )
        )
    ).scalars().all()
    for info in infos:
        t = info.tender_time if info.tender_time.tzinfo else info.tender_time.replace(tzinfo=UTC)
        days = (t - now).days
        if days < 0:
            continue  # 节点已过：不提醒（结果回填属商机终态链路）
        level = next((d for d in TENDERING_REMIND_DAYS if days <= d), None)
        if level is None:
            continue
        opp = (await session.execute(
            select(CrmOpportunity).where(CrmOpportunity.id == info.opp_id,
                                         CrmOpportunity.tenant_id == tenant_id))).scalar_one_or_none()
        if opp is None:
            continue
        ext = dict(info.ext or {})
        warned: dict = ext.get("warned") or {}
        if warned.get(f"d{level}"):
            continue
        warned[f"d{level}"] = now.strftime("%Y-%m-%d")
        ext["warned"] = warned
        info.ext = ext
        affected += 1
        label = f"「{opp.project_name}」"
        content = (f"招标节点提醒（{level} 天档）：{label} 将于 {t:%Y-%m-%d %H:%M} 投标/开标"
                   f"（剩 {days} 天），请确认标书递交与保证金缴纳安排")
        session.add(
            CrmActivity(
                id=new_id(), tenant_id=tenant_id, activity_type=3, activity_type_id=opp.id,
                category="tendering_reminder", content=content,
                actor_type=ACTOR_TYPE_RULE, creator_id=0, creator_name="rules",
            )
        )
        if opp.owner_user_id:
            try:
                await notify(session, tenant_id, opp.owner_user_id, "system",
                             f"招标节点提醒：剩 {days} 天", content=content[:400],
                             ref={"obj_type": "opportunity", "obj_id": str(opp.id)})
            except Exception:
                pass  # 通知失败不阻断（时间线为准）
    await session.flush()
    return RuleResult(rule_code="tendering_reminder", affected=affected)


@registry.register("qualify_expiry_warn", "资质到期预警（60/30 天两档；〔R43〕过期即检索不可见）")
async def rule_qualify_expiry_warn(session: AsyncSession, tenant_id: int) -> RuleResult:
    """资质到期预警（TECH §4.4「到期预警 60/30 天，由 rules/ 执行」）。

    - 60/30 天两档各写一条时间线（确定性产出 actor_type=rule；不重复——ext.warned 维度去重）
    - 已过期资质标 status 不变（列表仍可管理），〔R43〕的检索可见性由引用侧过滤（bid.list_library only_valid）
    """
    from modules.bid.models import Qualify

    now = datetime.now(UTC)
    affected = 0
    rows = (
        await session.execute(
            select(Qualify).where(
                Qualify.tenant_id == tenant_id,
                Qualify.deleted_at.is_(None),
                Qualify.status == 1,
            )
        )
    ).scalars().all()
    for q in rows:
        expired_at = q.expired_at if q.expired_at.tzinfo else q.expired_at.replace(tzinfo=UTC)
        days = (expired_at - now).days
        if days > QUALIFY_WARN_DAYS[0]:
            continue
        level = 30 if days <= QUALIFY_WARN_DAYS[1] else 60
        ext = dict(q.ext or {})
        warned: dict = ext.get("warned") or {}
        if warned.get(str(level)):
            continue  # 该档已预警过（每档只发一次）
        warned[str(level)] = now.strftime("%Y-%m-%d")
        ext["warned"] = warned
        q.ext = ext
        q.modifier_id, q.modifier_name = 0, "rule"
        affected += 1
        label = f"{q.cert_type or '资质'}·{q.name}"
        if days < 0:
            content = f"资质已过期：{label}（{expired_at:%Y-%m-%d} 到期）——已对检索/标书引用不可见（〔R43〕）"
        else:
            content = f"资质到期预警（{level} 天档）：{label} 将于 {expired_at:%Y-%m-%d} 到期（剩 {days} 天），请及时复审换证"
        session.add(
            CrmActivity(
                id=new_id(), tenant_id=tenant_id, activity_type=3, activity_type_id=q.id,
                category="qualify_warning",
                content=content,
                actor_type=ACTOR_TYPE_RULE, creator_id=0, creator_name="rules",
            )
        )
    await session.flush()
    return RuleResult(rule_code="qualify_expiry_warn", affected=affected)
