"""CRM 主线服务（TECH §4）：线索 / 客户 / 联系人 / 商机 / 跟进 / 任务 + 立项事务。

立项事务（BUILD_ITERATIONS §3 I0；PRD §5.1 立项规则 5；TECH 〔R27〕）：
  确认后**一个事务**生成 客户+联系人+商机，crm_lead 回填 project_id/customer_id、status=3，
  保留链路（lead_id / lead 侧 project_id）；I0 手动确认，I5 起 A2 经 crm.lead.establish Plan 提案。

写入审计口径：actor_type 1人/3规则（rules/ 写入），AI 写入 2（I1 起经 ai_action）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from infra.security import blind_index, encrypt_field, mask_mobile
from modules.identity.models import SysAuditLog
from .models import (
    CrmActivity,
    CrmContact,
    CrmCustomer,
    CrmLead,
    CrmLeadLog,
    CrmOpportunity,
    CrmPool,
    CrmPoolRelation,
    CrmWinLossReport,
    CrmStageTemplate,
    CrmTask,
    CrmOpportunityStage,
    CrmVisit,
)


async def _audit(
    session: AsyncSession, tenant_id: int, actor: tuple[int, str], action: str,
    target_type: str, target_id: int | None, before: dict | None = None, after: dict | None = None,
) -> None:
    """业务写审计（P54 口径：append-only；I8 加哈希链）。before/after 做 JSON 安全化（datetime 等）。"""
    import json

    uid, uname = actor
    session.add(
        SysAuditLog(
            id=new_id(), tenant_id=tenant_id, category="CRM", actor_type=1,
            actor_id=uid, actor_name=uname, action=action,
            target_type=target_type, target_id=str(target_id) if target_id else None,
            before=json.loads(json.dumps(before, default=str, ensure_ascii=False)) if before else None,
            after=json.loads(json.dumps(after, default=str, ensure_ascii=False)) if after else None,
        )
    )

ACTOR_TYPE_RULE = 3  # rules/ 写入标记（TECH §2〔T20〕：人/AI/规则/系统代理/集成）

DEFAULT_STAGE_TEMPLATE = {
    "code": "core_default",
    "name": "通用项目阶段",
    # 阶段集对齐业务流程（legacy PRD §5.3 + 用户 2026-11-22 定案），见 seed_default_stage_template 注释
    "stages": [
        {"code": "valid", "name": "有效项目", "rate": 20, "order": 1},
        {"code": "bidding", "name": "投标中", "rate": 50, "order": 2, "system_driven": True},
        {"code": "opened", "name": "已开标", "rate": 70, "order": 3},
        {"code": "won", "name": "中标", "rate": 100, "order": 4, "terminal": True, "end_type": 1},
        {"code": "lost", "name": "失标", "rate": 0, "order": 5, "terminal": True, "end_type": 2},
        {"code": "closed", "name": "合同签订", "rate": 100, "order": 6, "terminal": True, "end_type": 3},
    ],
}


class NotFound(Exception):
    code = "COMMON.NOT_FOUND"


class ValidationError(Exception):
    code = "COMMON.INVALID"

    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.errors = [msg]


# ---------------- 线索 ----------------

async def create_lead(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmLead:
    uid, uname = actor
    code = payload.get("lead_unique_code") or f"L{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}{new_id() % 1000:03d}"
    # 联系手机号三列制（TECH 〔T11〕）：明文不落库，cipher/hash/mask 三列
    mobile = payload.get("contact_mobile")
    m_cipher = encrypt_field(tenant_id, mobile) if mobile else None
    m_hash = blind_index(tenant_id, mobile) if mobile else None
    m_mask = mask_mobile(mobile) if mobile else None
    # 线索模型无 customer_name/memo 列（立项前仅暂存）：进 ext，立项时由 establish_lead 读取
    ext = dict(payload.get("ext") or {})
    if payload.get("customer_name"):
        ext["customer_name"] = str(payload["customer_name"])[:255]
    if payload.get("memo"):
        ext["memo"] = str(payload["memo"])[:1000]
    lead = CrmLead(
        id=new_id(), tenant_id=tenant_id,
        lead_unique_code=code, project_name=payload["project_name"],
        source_type=payload.get("source_type", 7), channel_code=payload.get("channel_code"),
        intent_amount=payload.get("intent_amount"),
        owner_user_id=payload.get("owner_user_id") or uid,
        assigned_at=datetime.now(UTC),
        region=payload.get("region"), contact_name=payload.get("contact_name"),
        contact_mobile_cipher=m_cipher, contact_mobile_hash=m_hash, contact_mobile_mask=m_mask,
        telephone=payload.get("telephone"), email=payload.get("email"), wechat=payload.get("wechat"),
        industry=payload.get("industry"), project_type=payload.get("project_type"),
        tender_code=payload.get("tender_code"), estimate_bid_date=payload.get("estimate_bid_date"),
        status=0, ext=ext, creator_id=uid, creator_name=uname,
    )
    session.add(lead)
    await session.flush()
    session.add(CrmLeadLog(id=new_id(), tenant_id=tenant_id, lead_id=lead.id, oper_type=1, origin=None, target={"user_id": lead.owner_user_id}, note="创建线索", creator_id=uid, creator_name=uname))
    await _audit(session, tenant_id, actor, "lead.create", "crm_lead", lead.id, after={"project_name": lead.project_name})
    return lead


async def get_lead(session: AsyncSession, tenant_id: int, lead_id: int) -> CrmLead:
    lead = (
        await session.execute(
            select(CrmLead).where(CrmLead.id == lead_id, CrmLead.tenant_id == tenant_id, CrmLead.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if lead is None:
        raise NotFound("线索不存在")
    return lead


async def update_lead_status(session: AsyncSession, tenant_id: int, lead_id: int, status: int, actor: tuple[int, str] | None = None, note: str = "") -> CrmLead:
    lead = await get_lead(session, tenant_id, lead_id)
    uid, uname = actor or (0, "rule")
    lead.status = status
    if actor:
        lead.modifier_id, lead.modifier_name = uid, uname
        lead.actor_type = 1
    else:  # rules/ 写入：actor_type=rule（PRD 原则 12 审计区分）
        lead.actor_type = ACTOR_TYPE_RULE
        lead.modifier_id, lead.modifier_name = 0, "rule"
    await session.flush()
    session.add(CrmLeadLog(id=new_id(), tenant_id=tenant_id, lead_id=lead.id, oper_type=1, target={"status": status}, note=note or f"状态→{status}", actor_type=lead.actor_type, creator_id=uid, creator_name=uname))
    return lead


# ---------------- 立项事务 ----------------

async def establish_lead(
    session: AsyncSession,
    tenant_id: int,
    lead_id: int,
    actor: tuple[int, str],
    customer_name: str | None = None,
    social_credit_code: str | None = None,
    estimate_bid_date: datetime | None = None,
) -> tuple[CrmCustomer, CrmContact, CrmOpportunity]:
    """立项事务：一个事务生成 客户+联系人+商机，回填链路（TECH §4.1〔R27〕）。I0 手动确认。"""
    uid, uname = actor
    lead = await get_lead(session, tenant_id, lead_id)
    if lead.status == 3:
        raise ValidationError("线索已立项")
    if lead.status == 4:
        raise ValidationError("无效线索不可立项")

    # 建线索时 customer_name 暂存于 lead.ext（模型无该列）；立项时优先用显式值
    customer_name = customer_name or (lead.ext or {}).get("customer_name") or lead.project_name
    # 查重：同租户同名客户（部分唯一索引 deleted_at IS NULL；I7 接集团查重）
    dup = (
        await session.execute(
            select(CrmCustomer).where(
                CrmCustomer.tenant_id == tenant_id,
                CrmCustomer.customer_name == customer_name,
                CrmCustomer.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ValidationError(f"客户已存在（撞单校验）：{customer_name}")

    customer = CrmCustomer(
        id=new_id(), tenant_id=tenant_id,
        customer_code=f"C{new_id() % 100000000:08d}", customer_name=customer_name,
        social_credit_code=social_credit_code,
        owner_user_id=lead.owner_user_id or uid,
        mobile_hash=lead.contact_mobile_hash, mobile_mask=lead.contact_mobile_mask,
        creator_id=uid, creator_name=uname,
    )
    contact = CrmContact(
        id=new_id(), tenant_id=tenant_id,
        customer_id=customer.id, name=lead.contact_name or customer_name,
        mobile_cipher=lead.contact_mobile_cipher, mobile_hash=lead.contact_mobile_hash,
        mobile_mask=lead.contact_mobile_mask, telephone=lead.telephone, email=lead.email,
        is_primary=True, creator_id=uid, creator_name=uname,
    )
    customer.primary_contact_id = contact.id

    template = (
        await session.execute(
            select(CrmStageTemplate).where(CrmStageTemplate.tenant_id == tenant_id, CrmStageTemplate.is_default.is_(True), CrmStageTemplate.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    stage_code = None
    if template:
        first = (
            await session.execute(
                select(CrmOpportunityStage)
                .where(CrmOpportunityStage.template_id == template.id, CrmOpportunityStage.deleted_at.is_(None))
                .order_by(CrmOpportunityStage.order_num)
                .limit(1)
            )
        ).scalar_one_or_none()
        stage_code = first.code if first else None

    opportunity = CrmOpportunity(
        id=new_id(), tenant_id=tenant_id,
        project_name=lead.project_name, customer_id=customer.id,
        tender_code=lead.tender_code, owner_user_id=lead.owner_user_id or uid,
        stage_template_id=template.id if template else None, stage_code=stage_code,
        estimate_amount=lead.intent_amount,
        estimate_bid_date=estimate_bid_date or lead.estimate_bid_date,
        lead_id=lead.id, creator_id=uid, creator_name=uname,
    )

    # 回填链路（同一事务）
    lead.customer_id = customer.id
    lead.project_id = opportunity.id
    lead.status = 3

    session.add_all([customer, contact, opportunity])
    await session.flush()
    session.add(
        CrmLeadLog(id=new_id(), tenant_id=tenant_id, lead_id=lead.id, oper_type=4,
                   target={"customer_id": customer.id, "opportunity_id": opportunity.id},
                   note="立项（一个事务生成客户+联系人+商机）",
                   creator_id=uid, creator_name=uname)
    )
    await _audit(session, tenant_id, actor, "lead.establish", "crm_lead", lead.id,
                 after={"customer_id": customer.id, "opportunity_id": opportunity.id, "lead_status": lead.status})
    return customer, contact, opportunity


# ---------------- 客户 / 联系人 ----------------

async def get_customer(session: AsyncSession, tenant_id: int, customer_id: int) -> CrmCustomer:
    row = (
        await session.execute(
            select(CrmCustomer).where(CrmCustomer.id == customer_id, CrmCustomer.tenant_id == tenant_id, CrmCustomer.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("客户不存在")
    return row


async def list_customers(session: AsyncSession, tenant_id: int, keyword: str | None = None, page: int = 1, page_size: int = 50,
                         only_owner_user_id: int | None = None) -> tuple[list[CrmCustomer], int]:
    """列表：P95 <500ms 基线口径；分页默认 50 硬上限 500（TOOLS §4，I4 起全局生效，先落约定）。

    only_owner_user_id：数据范围=本人（scope=1）时传 user_id（2026-11-22 补——此前客户列表
    全租户可见，与线索/商机/任务的口径不一致）。
    """
    from sqlalchemy import func

    page_size = min(page_size, 500)
    conds = [CrmCustomer.tenant_id == tenant_id, CrmCustomer.deleted_at.is_(None)]
    if only_owner_user_id is not None:
        conds.append(CrmCustomer.owner_user_id == only_owner_user_id)
    if keyword:
        conds.append(CrmCustomer.customer_name.ilike(f"%{keyword}%"))
    total = (await session.execute(select(func.count()).select_from(CrmCustomer).where(*conds))).scalar_one()
    rows = (
        await session.execute(
            select(CrmCustomer).where(*conds).order_by(CrmCustomer.id.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()
    return rows, total


# ---------------- 商机 ----------------

async def get_opportunity(session: AsyncSession, tenant_id: int, opp_id: int) -> CrmOpportunity:
    row = (
        await session.execute(
            select(CrmOpportunity).where(CrmOpportunity.id == opp_id, CrmOpportunity.tenant_id == tenant_id, CrmOpportunity.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("商机不存在")
    return row


async def update_opportunity_stage(session: AsyncSession, tenant_id: int, opp_id: int, stage_code: str, actor: tuple[int, str]) -> CrmOpportunity:
    """阶段推进（I0 人工拖拽/编辑；I5 起走 Plan 人确认）。stage_code 必须属于该商机的阶段模板。

    阶段准入闸门（2026-11-22 用户业务定案：推进必须业务要素齐备，不是裸改状态）：
      - bid（投标中）：投标三要素必填（预计投标时间/招标方式/开标时间）——标书与报价的
        完整承载在投标中心（I6，届时升级为投标申请受理自动推进 system_driven）
      - negotiation（合同谈判）：必须已走过「投标中」（ext.stage_history 轨迹）——
        未投标不谈合同
    不满足 → StageGateError（含缺失清单，前端当场补全后重推进）。
    I6（ADR-030 落地）：bidding 升级为 **system_driven**——由投标申请受理自动推进
    （bid.service._auto_advance_bidding），人工拖入被拒（跳过字段闸的系统路径不经过本函数）。
    """
    opp = await get_opportunity(session, tenant_id, opp_id)
    uid, uname = actor
    if opp.stage_code and opp.stage_code == stage_code:
        return opp
    # 模板校验（2026-11-22 补：此前任意字符串可写入，看板/统计口径会被脏 stage 打穿）
    if opp.stage_template_id:
        stages = (
            await session.execute(
                select(CrmOpportunityStage).where(
                    CrmOpportunityStage.template_id == opp.stage_template_id,
                    CrmOpportunityStage.deleted_at.is_(None),
                )
            )
        ).scalars().all()
        valid = {s.code for s in stages}
        if valid and stage_code not in valid:
            raise ValidationError(f"非法阶段 {stage_code}（模板可用：{valid}）")
        # system_driven：只能规则/业务联动进入，人工不可拖入（TECH §4.3；ADR-030 I6 落地）
        target = next((s for s in stages if s.code == stage_code), None)
        if target is not None and target.system_driven:
            raise ValidationError(
                f"「{STAGE_GATE_LABELS.get(stage_code, stage_code)}」为系统驱动阶段——"
                f"由投标申请受理自动推进（投标中心受理后生效），人工不可直接拖入")
        # 人工离开 system_driven 阶段同样受限：投标中 → 回退须先撤回/拒绝投标申请（防绕过受理链）
        if opp.stage_code == "bidding" and stage_code in ("valid",):
            # 文案须与状态机一致：撤回/拒绝只存在于受理前，受理后的申请没有回退路径——
            # 原文案引导用户去「撤回/拒绝申请」是做不到的操作
            raise ValidationError(
                "商机处于「投标中」（系统驱动：投标申请受理后自动进入），人工不可拖回；"
                "如项目取消/放弃/流标，请走商机终态流程（关闭）")

    # ---- 阶段准入闸门 ----
    missing = check_stage_gate(session, opp, stage_code)
    if missing:
        raise StageGateError(f"进入「{STAGE_GATE_LABELS.get(stage_code, stage_code)}」还缺 {len(missing)} 项业务要素", missing)

    opp.stage_code = stage_code
    opp.modifier_id, opp.modifier_name = uid, uname
    # 阶段轨迹（合同谈判等前置校验依据；stage_history [{code, at}]）
    ext = dict(opp.ext or {})
    history = list(ext.get("stage_history") or [])
    history.append({"code": stage_code, "at": datetime.now(UTC).isoformat(timespec="seconds")})
    ext["stage_history"] = history
    opp.ext = ext
    await session.flush()
    await _audit(session, tenant_id, actor, "opportunity.stage", "crm_opportunity", opp.id,
                 after={"stage_code": stage_code, "gate_passed": True})
    session.add(
        CrmActivity(id=new_id(), tenant_id=tenant_id, activity_type=3, activity_type_id=opp.id,
                    category="stage_change", content=f"阶段推进至 {stage_code}", creator_id=uid, creator_name=uname)
    )
    return opp


class StageGateError(Exception):
    """阶段准入闸门不满足（路由层转 422 + 缺失清单）。"""

    code = "STAGE.GATE_NOT_PASSED"

    def __init__(self, msg: str, missing: list[dict]) -> None:
        super().__init__(msg)
        self.missing = missing


# 阶段准入配置（legacy PRD §5.3 + TECH §4.4 权威流程：有效项目→投标中→已开标→中标/失标终态；
# 用户业务定案 2026-11-22：推进必须业务要素齐备，不是裸改状态）
STAGE_GATE_LABELS = {"valid": "有效项目", "bidding": "投标中", "opened": "已开标",
                     "won": "中标", "lost": "失标", "closed": "合同签订"}
# 非终态阶段顺序（顺序推进/回退一格，防跳阶段——legacy PRD §5.3 规则 3）
NON_TERMINAL_ORDER = {"valid": 1, "bidding": 2, "opened": 3}
STAGE_GATE_FIELDS: dict[str, list[dict]] = {
    "bidding": [
        {"field": "estimate_bid_date", "label": "预计投标时间", "type": "date"},
        {"field": "bidding_type", "label": "招标方式", "type": "select", "options": [1, 2, 3]},
        {"field": "tender_opening_time", "label": "开标时间", "type": "datetime"},
    ],
    "opened": [
        # 开标日期到达或人工标记（legacy PRD §5.3）：v1 以开标时间字段承载人工标记
        {"field": "tender_opening_time", "label": "开标时间（人工标记开标）", "type": "datetime"},
    ],
}
# 招标方式中文（PC/APP 补全表单渲染）
BIDDING_TYPE_LABELS = {1: "公开招标", 2: "邀请招标", 3: "定向议标"}


def check_stage_gate(session: AsyncSession, opp: CrmOpportunity, target_stage: str) -> list[dict]:
    """返回进入目标阶段缺失的业务要素清单（空 = 通过）。确定性校验，不经 LLM。"""
    missing: list[dict] = []
    # 顺序闸：阶段只能顺序推进或回退一格（防跳阶段，legacy PRD §5.3 规则 3；「可配置关闭」留 I5 流程配置）
    cur_order = NON_TERMINAL_ORDER.get(opp.stage_code or "")
    tgt_order = NON_TERMINAL_ORDER.get(target_stage)
    if cur_order is not None and tgt_order is not None and abs(tgt_order - cur_order) > 1:
        missing.append({"field": "_order", "label": f"阶段只能顺序推进或回退一格（{opp.stage_code} → {target_stage} 跳阶段）",
                        "type": "prerequisite"})
        return missing
    # 字段闸
    for spec in STAGE_GATE_FIELDS.get(target_stage, []):
        val = getattr(opp, spec["field"], None)
        if val is None or val == "":
            missing.append({"field": spec["field"], "label": spec["label"], "type": spec["type"],
                            "options": spec.get("options")})
    # 前置阶段闸：已开标必须走过投标中（轨迹，回退不抹）
    if target_stage == "opened":
        history_codes = {h.get("code") for h in (opp.ext or {}).get("stage_history", [])}
        if opp.stage_code:
            history_codes.add(opp.stage_code)
        if "bidding" not in history_codes:
            missing.append({"field": "_prerequisite_bidding", "label": "须先经过「投标中」阶段（投标后才开标）",
                            "type": "prerequisite"})
    return missing


async def archive_win_loss_report(session: AsyncSession, tenant_id: int, opp_id: int, rtype: int,
                                  sections: dict, actor: tuple[int, str]) -> CrmWinLossReport:
    """录入并归档中标/失标分析报告（legacy PRD §5.10：开标后必做环节；归档后允许置终态）。

    报告确认归档属人工动作（TECH：报告确认 FORBIDDEN 给 AI；AI 起草 I6 接入 status 0→1→2 流程）。
    """
    if rtype not in (1, 2):
        raise ValidationError("报告类型非法（1 中标 / 2 失标）")
    summary = (sections or {}).get("summary", "").strip()
    if not summary:
        raise ValidationError("分析报告摘要必填（各维度：报价水平/资质匹配/技术方案/客户关系 或 输点维度）")
    opp = await get_opportunity(session, tenant_id, opp_id)
    if opp.end_type is not None:
        raise ValidationError("商机已处于终态，不可再补录报告")
    uid, uname = actor
    rep = CrmWinLossReport(
        id=new_id(), tenant_id=tenant_id, opp_id=opp_id, type=rtype,
        sections=sections, status=2,  # 人工填写即归档（AI 起草 0→1→2 流程 I6 接入）
        creator_id=uid, creator_name=uname,
    )
    session.add(rep)
    # 归档回写（TECH §4.4：归档后回写 report_archived=true 并允许置 end_type；rules/ 消费 I6 自动化，v1 事务内直写）
    opp.report_archived = True
    opp.modifier_id, opp.modifier_name = uid, uname
    await session.flush()
    await _audit(session, tenant_id, actor, "opportunity.win_loss_report", "crm_win_loss_report", rep.id,
                 after={"type": rtype, "opp_id": opp_id, "archived": True})
    label = "中标" if rtype == 1 else "失标"
    session.add(
        CrmActivity(id=new_id(), tenant_id=tenant_id, activity_type=3, activity_type_id=opp_id,
                    category="win_loss_report", content=f"{label}分析报告已归档：{summary[:80]}",
                    creator_id=uid, creator_name=uname)
    )
    return rep


async def archive_report(session: AsyncSession, tenant_id: int, report_id: int,
                         actor: tuple[int, str], sections_patch: dict | None = None) -> CrmWinLossReport:
    """人工确认归档分析报告草稿（AI 起草 0 → 人工确认 2；FORBIDDEN 给 AI 的那一步）。

    可顺带 patch 各维度文字（人工修订后归档）；归档回写 opp.report_archived=true + 时间线，
    允许置终态（与 archive_win_loss_report 同一套回写语义）。
    """
    rep = (await session.execute(
        select(CrmWinLossReport).where(CrmWinLossReport.id == report_id,
                                       CrmWinLossReport.tenant_id == tenant_id,
                                       CrmWinLossReport.deleted_at.is_(None)))).scalar_one_or_none()
    if rep is None:
        raise NotFound()
    if rep.status == 2:
        raise ValidationError("报告已归档，不可重复归档")
    opp = await get_opportunity(session, tenant_id, rep.opp_id)
    if opp.end_type is not None:
        raise ValidationError("商机已处于终态，不可再归档报告")
    if sections_patch:
        merged = dict(rep.sections or {})
        for k, v in sections_patch.items():
            if isinstance(v, str) and v.strip():
                merged[k] = v.strip()[:2000]
        if not (merged.get("summary") or "").strip():
            raise ValidationError("分析报告摘要必填（人工修订后摘要不可为空）")
        rep.sections = merged
    uid, uname = actor
    rep.status = 2
    rep.modifier_id, rep.modifier_name = uid, uname
    opp.report_archived = True
    opp.modifier_id, opp.modifier_name = uid, uname
    await session.flush()
    await _audit(session, tenant_id, actor, "opportunity.win_loss_report_archive",
                 "crm_win_loss_report", rep.id,
                 after={"report_id": rep.id, "type": rep.type, "archived": True})
    label = "中标" if rep.type == 1 else "失标"
    summary = (rep.sections or {}).get("summary", "")
    session.add(
        CrmActivity(id=new_id(), tenant_id=tenant_id, activity_type=3, activity_type_id=rep.opp_id,
                    category="win_loss_report", content=f"{label}分析报告已归档：{summary[:80]}",
                    creator_id=uid, creator_name=uname)
    )
    return rep


async def update_opportunity(session: AsyncSession, tenant_id: int, opp_id: int, actor: tuple[int, str],
                             payload: dict) -> CrmOpportunity:
    """编辑商机投标关键信息（进阶补全的落点；仅负责人/全租户权限者，路由层已做数据范围）。"""
    opp = await get_opportunity(session, tenant_id, opp_id)
    uid, uname = actor
    editable = {"estimate_bid_date", "bidding_type", "tender_opening_time", "estimate_amount", "tender_code"}
    before = {k: getattr(opp, k) for k in editable}
    changed = {}
    for k, v in (payload or {}).items():
        if k not in editable:
            continue
        if getattr(opp, k) != v:
            setattr(opp, k, v)
            changed[k] = v
    if changed:
        opp.modifier_id, opp.modifier_name = uid, uname
        await session.flush()
        await _audit(session, tenant_id, actor, "opportunity.update", "crm_opportunity", opp.id,
                     before={k: str(v) for k, v in before.items() if k in changed}, after=changed)
    return opp


# ---------------- 跟进 ----------------

async def create_activity(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmActivity:
    """跟进记录：activity_type 1线索/2客户/3商机；同步刷新主表 last_time/last_content。"""
    uid, uname = actor
    act = CrmActivity(
        id=new_id(), tenant_id=tenant_id,
        activity_type=payload["activity_type"], activity_type_id=payload["activity_type_id"],
        category=payload.get("category", "follow"), content=payload.get("content"),
        related_ids=payload.get("related_ids"), next_time=payload.get("next_time"),
        lng=payload.get("lng"), lat=payload.get("lat"), location_text=payload.get("location_text"),
        creator_id=uid, creator_name=uname,
    )
    session.add(act)

    # 冗余最后跟进（TECH §4.1/§4.2 last_time/last_content）
    at, aid = payload["activity_type"], payload["activity_type_id"]
    now = datetime.now(UTC)
    if at == 1:
        lead = await get_lead(session, tenant_id, aid)
        if lead.status == 0:
            lead.status = 1  # 首次跟进：待处理→跟进中
        lead.last_time, lead.last_content = now, (payload.get("content") or "")[:500]
        lead.modifier_id, lead.modifier_name = uid, uname
    elif at == 2:
        cust = await get_customer(session, tenant_id, aid)
        cust.last_time, cust.last_content = now, (payload.get("content") or "")[:500]
        cust.modifier_id, cust.modifier_name = uid, uname
    elif at == 3:
        opp = await get_opportunity(session, tenant_id, aid)
        opp.last_time = now
        opp.modifier_id, opp.modifier_name = uid, uname
    await session.flush()
    return act


# ---------------- 任务 ----------------

async def create_task(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmTask:
    uid, uname = actor
    task = CrmTask(
        id=new_id(), tenant_id=tenant_id, title=payload["title"],
        description=payload.get("description"), owner_user_id=payload.get("owner_user_id") or uid,
        deadline=payload.get("deadline"), related=payload.get("related"),
        status=0, creator_id=uid, creator_name=uname,
    )
    session.add(task)
    await session.flush()
    await _audit(session, tenant_id, actor, "task.create", "crm_task", task.id, after={"title": task.title})
    # 派给他人 → 站内信通知负责人（I2 通知中心；本人创建不通知）
    if task.owner_user_id != uid:
        from modules.notification.service import notify

        await notify(session, tenant_id, task.owner_user_id, "task_assigned",
                     f"新任务：{task.title}", content=task.description, ref={"obj_type": "task", "obj_id": task.id}, actor=actor)
    return task


async def complete_task(session: AsyncSession, tenant_id: int, task_id: int, actor: tuple[int, str], note: str = "",
                        restrict_owner_user_id: int | None = None) -> CrmTask:
    task = (
        await session.execute(
            select(CrmTask).where(CrmTask.id == task_id, CrmTask.tenant_id == tenant_id, CrmTask.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if task is None or (restrict_owner_user_id is not None and task.owner_user_id != restrict_owner_user_id):
        raise NotFound("任务不存在")  # 越权与不存在不可区分（G1-1 口径）
    uid, uname = actor
    task.status = 1
    task.completed_at = datetime.now(UTC)
    task.complete_note = note or None
    task.modifier_id, task.modifier_name = uid, uname
    await session.flush()
    # 完成通知创建人（非本人完成时，I2 通知中心）
    if task.creator_id and task.creator_id != uid:
        from modules.notification.service import notify

        await notify(session, tenant_id, task.creator_id, "task_completed",
                     f"任务已完成：{task.title}", ref={"obj_type": "task", "obj_id": task.id}, actor=actor)
    return task


def ensure_default_stage_template_sync() -> dict:
    return DEFAULT_STAGE_TEMPLATE


# ---------------- 直连建档（老客户直接建/老客户新项目） ----------------

async def create_customer(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmCustomer:
    """直接建客户（不经线索立项）：老客户建档场景。查重：同租户同名客户。"""
    uid, uname = actor
    name = payload["customer_name"]
    dup = (
        await session.execute(
            select(CrmCustomer).where(CrmCustomer.tenant_id == tenant_id, CrmCustomer.customer_name == name, CrmCustomer.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ValidationError(f"客户已存在（撞单校验）：{name}")
    mobile = payload.get("mobile")
    cust = CrmCustomer(
        id=new_id(), tenant_id=tenant_id,
        customer_code=f"C{new_id() % 100000000:08d}", customer_name=name,
        social_credit_code=payload.get("social_credit_code"),
        enterprise_category=payload.get("enterprise_category"), enterprise_nature=payload.get("enterprise_nature"),
        owner_user_id=payload.get("owner_user_id") or uid,
        mobile_cipher=encrypt_field(tenant_id, mobile) if mobile else None,
        mobile_hash=blind_index(tenant_id, mobile) if mobile else None,
        mobile_mask=mask_mobile(mobile) if mobile else None,
        telephone=payload.get("telephone"), email=payload.get("email"), website=payload.get("website"),
        region=payload.get("region"), address=payload.get("address"),
        creator_id=uid, creator_name=uname,
    )
    session.add(cust)
    await session.flush()
    await _audit(session, tenant_id, actor, "customer.create", "crm_customer", cust.id, after={"customer_name": name})
    return cust


async def create_opportunity(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmOpportunity:
    """客户下直接建商机（老客户新项目场景）；customer_id 必填（TECH §4.3 商机必挂客户）。

    estimate_bid_date 必填（legacy PRD §5.3：有效项目立项时必填「预计投标时间」，近 3 个月有效窗口）。
    """
    uid, uname = actor
    await get_customer(session, tenant_id, payload["customer_id"])
    if not payload.get("estimate_bid_date"):
        raise ValidationError("预计投标时间必填（有效项目 = 近 3 个月内计划投标）")
    template = (
        await session.execute(
            select(CrmStageTemplate).where(CrmStageTemplate.tenant_id == tenant_id, CrmStageTemplate.is_default.is_(True), CrmStageTemplate.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    stage_code = None
    if template:
        first = (
            await session.execute(
                select(CrmOpportunityStage)
                .where(CrmOpportunityStage.template_id == template.id, CrmOpportunityStage.deleted_at.is_(None))
                .order_by(CrmOpportunityStage.order_num)
                .limit(1)
            )
        ).scalar_one_or_none()
        stage_code = first.code if first else None
    opp = CrmOpportunity(
        id=new_id(), tenant_id=tenant_id,
        project_name=payload["project_name"], customer_id=payload["customer_id"],
        tender_code=payload.get("tender_code"),
        owner_user_id=payload.get("owner_user_id") or uid,
        stage_template_id=template.id if template else None, stage_code=stage_code,
        estimate_amount=payload.get("estimate_amount"), estimate_bid_date=payload.get("estimate_bid_date"),
        bidding_type=payload.get("bidding_type"), tender_opening_time=payload.get("tender_opening_time"),
        creator_id=uid, creator_name=uname,
    )
    session.add(opp)
    await session.flush()
    await _audit(session, tenant_id, actor, "opportunity.create", "crm_opportunity", opp.id,
                 after={"customer_id": opp.customer_id, "project_name": opp.project_name})
    return opp


async def create_contact(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmContact:
    """客户下新增联系人（手机号三列制）。"""
    uid, uname = actor
    await get_customer(session, tenant_id, payload["customer_id"])
    mobile = payload.get("mobile")
    contact = CrmContact(
        id=new_id(), tenant_id=tenant_id,
        customer_id=payload["customer_id"], name=payload["name"],
        mobile_cipher=encrypt_field(tenant_id, mobile) if mobile else None,
        mobile_hash=blind_index(tenant_id, mobile) if mobile else None,
        mobile_mask=mask_mobile(mobile) if mobile else None,
        telephone=payload.get("telephone"), email=payload.get("email"),
        post=payload.get("post"), decision_role=payload.get("decision_role"),
        is_primary=bool(payload.get("is_primary", False)),
        creator_id=uid, creator_name=uname,
    )
    session.add(contact)
    await session.flush()
    await _audit(session, tenant_id, actor, "contact.create", "crm_contact", contact.id, after={"name": contact.name, "customer_id": contact.customer_id})
    return contact

# ---------------- 商机终态与软删/回收站（业务闭环补齐） ----------------

async def end_opportunity(session: AsyncSession, tenant_id: int, opp_id: int, actor: tuple[int, str],
                          end_type: int, close_reason_code: str | None = None, end_reason: str | None = None) -> CrmOpportunity:
    """商机终态置位（TECH §4.3 〔T10〕）：1中标/2失标/3关闭。

    终态闸（legacy PRD §5.3/§5.10 + 用户 2026-11-22 定案）：
      - 中标（1）/失标（2）：对应分析报告必须已归档（crm_win_loss_report status=2），
        归档后 report_archived=true 才允许置位；置位时 stage_code 同步 won/lost
      - 失标必填输单原因（close_reason_code 枚举 + end_reason 备注，供归因统计）
      - 合同签订（3，用户定案：终实为中标后签订合同、对应合同管理）：前置 = 中标报告已归档；
        关联合同的强制校验随 I5 合同模块落（「中标后引导签合同」，legacy PRD §5.4）
    """
    opp = await get_opportunity(session, tenant_id, opp_id)
    # 中标（1）后允许补置合同签订（3）——中标→签合同两段流程（用户 2026-11-22 定案）；
    # 其余重复置位拒绝
    if opp.end_type is not None and not (opp.end_type == 1 and end_type == 3):
        raise ValidationError(f"商机已处于终态（{opp.end_type}），不可重复置位")
    if end_type not in (1, 2, 3):
        raise ValidationError("非法终态")
    missing: list[dict] = []
    if end_type in (1, 2):
        archived = (
            await session.execute(
                select(CrmWinLossReport.id).where(
                    CrmWinLossReport.tenant_id == tenant_id, CrmWinLossReport.opp_id == opp_id,
                    CrmWinLossReport.type == end_type, CrmWinLossReport.status == 2,
                    CrmWinLossReport.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if archived is None:
            label = "中标" if end_type == 1 else "失标"
            missing.append({"field": "_win_loss_report", "type": "report",
                            "label": f"须先录入并归档「{label}分析报告」（报告录入后才能置终态）"})
        if end_type == 2 and not close_reason_code:
            missing.append({"field": "close_reason_code", "type": "select",
                            "label": "输单原因（枚举：price/qualification/technology/competitor/give_up/other）",
                            "options": ["price", "qualification", "technology", "competitor", "give_up", "other"]})
    if end_type == 3:
        # 合同签订（用户 2026-11-22 定案：关闭列实为中标后签订合同，对应合同管理）：
        # 前置 = 中标分析报告已归档（走过中标）；关联合同的强制校验随 I5 合同模块落
        won_archived = (
            await session.execute(
                select(CrmWinLossReport.id).where(
                    CrmWinLossReport.tenant_id == tenant_id, CrmWinLossReport.opp_id == opp_id,
                    CrmWinLossReport.type == 1, CrmWinLossReport.status == 2,
                    CrmWinLossReport.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if won_archived is None:
            missing.append({"field": "_prerequisite_won", "type": "prerequisite",
                            "label": "合同签订须先中标并归档中标分析报告（合同管理模块上线后将强制关联合同）"})
    if missing:
        label_key = {1: "won", 2: "lost", 3: "closed"}[end_type]
        raise StageGateError(f"置「{STAGE_GATE_LABELS.get(label_key)}」还缺 {len(missing)} 项", missing)
    uid, uname = actor
    opp.end_type = end_type
    opp.close_reason_code = close_reason_code
    opp.end_reason = end_reason
    opp.stage_code = {1: "won", 2: "lost", 3: "closed"}[end_type]  # 阶段与终态同义（closed=合同签订，看板统计口径一致）
    opp.report_archived = True if end_type in (1, 2) else opp.report_archived
    opp.modifier_id, opp.modifier_name = uid, uname
    await session.flush()
    await _audit(session, tenant_id, actor, "opportunity.end", "crm_opportunity", opp.id,
                 before={"end_type": None}, after={"end_type": end_type, "close_reason_code": close_reason_code,
                                                   "stage_code": opp.stage_code})
    session.add(
        CrmActivity(id=new_id(), tenant_id=tenant_id, activity_type=3, activity_type_id=opp.id,
                    category="end", content=f"商机终态：{['', '中标', '失标', '合同签订'][end_type]}",
                    creator_id=uid, creator_name=uname)
    )
    return opp


async def soft_delete(session: AsyncSession, tenant_id: int, obj_type: str, obj_id: int,
                      actor: tuple[int, str], restrict_owner_user_id: int | None = None) -> None:
    """软删两态（TECH 〔T1〕）：deleted_at 置位 + archive_state=1（回收站，30 天可恢复）。

    只对 I0 已交付的对象开放：lead(1) / customer(2) / task(3) / opportunity(4)。
    restrict_owner_user_id：scope=1 仅可删自己的数据（2026-11-22 补 IDOR 缺口）。
    """
    uid, uname = actor
    model = {1: CrmLead, 2: CrmCustomer, 3: CrmTask, 4: CrmOpportunity}.get(obj_type)
    if model is None:
        raise ValidationError("非法对象类型")
    row = (
        await session.execute(
            select(model).where(model.id == obj_id, model.tenant_id == tenant_id, model.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if row is None or (restrict_owner_user_id is not None and row.owner_user_id != restrict_owner_user_id):
        raise NotFound("对象不存在或已删除")
    row.deleted_at = datetime.now(UTC)
    row.archive_state = 1  # 回收站（可恢复 30 天）
    row.modifier_id, row.modifier_name = uid, uname
    await session.flush()
    await _audit(session, tenant_id, actor, f"{obj_type}.delete", "soft_delete", obj_id,
                 after={"archive_state": 1})


async def restore(session: AsyncSession, tenant_id: int, obj_type: int, obj_id: int, actor: tuple[int, str],
                  restrict_owner_user_id: int | None = None) -> None:
    """回收站恢复：deleted_at 清空 + archive_state 归 0。"""
    uid, uname = actor
    model = {1: CrmLead, 2: CrmCustomer, 3: CrmTask, 4: CrmOpportunity}.get(obj_type)
    if model is None:
        raise ValidationError("非法对象类型")
    row = (
        await session.execute(
            select(model).where(
                model.id == obj_id, model.tenant_id == tenant_id,
                model.deleted_at.is_not(None), model.archive_state == 1,
            )
        )
    ).scalar_one_or_none()
    if row is None or (restrict_owner_user_id is not None and row.owner_user_id != restrict_owner_user_id):
        raise NotFound("回收站中不存在该记录（可能已封存）")
    row.deleted_at = None
    row.archive_state = 0
    row.modifier_id, row.modifier_name = uid, uname
    await session.flush()
    await _audit(session, tenant_id, actor, f"{obj_type}.restore", "recycle", obj_id, after={"archive_state": 0})

# ---------------- 拜访/签到（TECH §4.6；I0-M 提前基础版） ----------------

async def create_visit_plan(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> CrmVisit:
    """① 创建拜访计划：拜访哪个客户（的哪个项目）+ 计划时间 + 目的。状态=计划中。

    业务流（用户定案 2026-11-21）：先有计划 → 按计划到场打卡 → 打卡即跟进+签到合一。
    """
    uid, uname = actor
    if not any(payload.get(k) for k in ("customer_id", "opp_id", "lead_id")):
        raise ValidationError("拜访计划必须关联客户/商机/线索至少其一")
    if not payload.get("plan_time"):
        raise ValidationError("计划拜访时间必填")
    # 关联自由组合：客户+商机可同时关联（商机挂客户下）；选商机未选客户 → 自动带出所属客户
    customer_id = payload.get("customer_id")
    opp_id = payload.get("opp_id")
    if opp_id and not customer_id:
        opp = (
            await session.execute(
                select(CrmOpportunity).where(CrmOpportunity.id == opp_id, CrmOpportunity.tenant_id == tenant_id, CrmOpportunity.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if opp is None:
            raise NotFound("关联的商机不存在")
        customer_id = opp.customer_id
    visit = CrmVisit(
        id=new_id(), tenant_id=tenant_id,
        customer_id=customer_id, opp_id=opp_id, lead_id=payload.get("lead_id"),
        plan_time=payload.get("plan_time"), visit_type=payload.get("visit_type", 1),
        purpose=payload.get("purpose"),
        status=0,  # 计划中
        creator_id=uid, creator_name=uname,
    )
    session.add(visit)
    await session.flush()
    await _audit(session, tenant_id, actor, "visit.plan", "crm_visit", visit.id,
                 after={"plan_time": str(payload.get("plan_time")), "purpose": payload.get("purpose")})
    return visit


async def visit_signin(session: AsyncSession, tenant_id: int, visit_id: int, actor: tuple[int, str],
                       sign_lat: float | None, sign_lng: float | None,
                       record_content: str | None, location_text: str | None,
                       restrict_creator_user_id: int | None = None) -> CrmVisit:
    """② 到场打卡：GPS 自动采集 + 拜访记录提交 —— 签到与跟进记录**合一存储**。

    打卡即跟进：时间线生成带定位的拜访记录（category=visit）。
    时间线归属（2026-11-22 修复）：关联商机时落商机维度（activity_type=3）、客户维度
    补一条（客户 360 与商机详情两条时间线都完整可见）；此前一律落客户且商机分支为死代码。
    """
    uid, uname = actor
    visit = (
        await session.execute(
            select(CrmVisit).where(CrmVisit.id == visit_id, CrmVisit.tenant_id == tenant_id, CrmVisit.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if visit is None or (restrict_creator_user_id is not None and visit.creator_id != restrict_creator_user_id):
        raise NotFound("拜访计划不存在")
    if visit.status != 0:
        raise ValidationError(f"该计划状态为 {visit.status}（0计划中），已打卡或取消不可重复操作")

    visit.sign_lat = sign_lat
    visit.sign_lng = sign_lng
    visit.sign_time = datetime.now(UTC)
    visit.location_text = location_text
    visit.record_content = record_content
    visit.status = 1  # 已完成（已签到）
    visit.modifier_id, visit.modifier_name = uid, uname
    await session.flush()

    # 打卡即跟进：时间线生成带定位的拜访记录（这是"提交跟进"的本体）
    loc = location_text or (f"{sign_lat:.5f}, {sign_lng:.5f}" if sign_lat is not None else None)
    content = f"[拜访签到] {visit.purpose or ''}{'：' if visit.purpose else ''}{record_content or ''}（位置：{loc}）"
    if visit.opp_id:
        # 商机维度（主）+ 客户维度（客户 360 同步可见）
        session.add(
            CrmActivity(id=new_id(), tenant_id=tenant_id, activity_type=3, activity_type_id=visit.opp_id,
                        category="visit", content=content, related_ids={"visit_id": visit.id, "customer_id": visit.customer_id},
                        lng=sign_lng, lat=sign_lat, location_text=loc,
                        creator_id=uid, creator_name=uname)
        )
        if visit.customer_id:
            session.add(
                CrmActivity(id=new_id(), tenant_id=tenant_id, activity_type=2, activity_type_id=visit.customer_id,
                            category="visit", content=content, related_ids={"visit_id": visit.id, "opp_id": visit.opp_id},
                            lng=sign_lng, lat=sign_lat, location_text=loc,
                            creator_id=uid, creator_name=uname)
            )
    else:
        target_type = 2 if visit.customer_id else 1
        target_id = visit.customer_id or visit.lead_id
        session.add(
            CrmActivity(id=new_id(), tenant_id=tenant_id, activity_type=target_type, activity_type_id=target_id,
                        category="visit", content=content, related_ids={"visit_id": visit.id},
                        lng=sign_lng, lat=sign_lat, location_text=loc,
                        creator_id=uid, creator_name=uname)
        )
    await _audit(session, tenant_id, actor, "visit.signin", "crm_visit", visit.id,
                 after={"status": 1, "sign_lat": sign_lat, "sign_lng": sign_lng, "has_content": bool(record_content)})
    return visit


async def cancel_visit(session: AsyncSession, tenant_id: int, visit_id: int, actor: tuple[int, str], reason: str | None = None,
                       restrict_creator_user_id: int | None = None) -> CrmVisit:
    """取消拜访计划。"""
    uid, uname = actor
    visit = (
        await session.execute(
            select(CrmVisit).where(CrmVisit.id == visit_id, CrmVisit.tenant_id == tenant_id, CrmVisit.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if visit is None or (restrict_creator_user_id is not None and visit.creator_id != restrict_creator_user_id):
        raise NotFound("拜访计划不存在")
    if visit.status != 0:
        raise ValidationError("仅计划中的拜访可取消")
    visit.status = 2
    visit.modifier_id, visit.modifier_name = uid, uname
    if reason:
        visit.purpose = f"{visit.purpose or ''}（取消原因：{reason}）"
    await session.flush()
    await _audit(session, tenant_id, actor, "visit.cancel", "crm_visit", visit.id, after={"status": 2})
    return visit


async def list_visits(session: AsyncSession, tenant_id: int, status: int | None = None,
                      page: int = 1, page_size: int = 50, only_creator_user_id: int | None = None):
    """拜访列表：按状态过滤（0我的计划 / 1已完成拜访）。

    only_creator_user_id：scope=1 仅看自己的拜访（2026-11-22 补——此前「我的计划」页签
    实际返回全租户所有人的计划，标签与行为不符）。
    """
    from sqlalchemy import func

    page_size = min(page_size, 500)
    conds = [CrmVisit.tenant_id == tenant_id, CrmVisit.deleted_at.is_(None)]
    if status is not None:
        conds.append(CrmVisit.status == status)
    if only_creator_user_id is not None:
        conds.append(CrmVisit.creator_id == only_creator_user_id)
    total = (await session.execute(select(func.count()).select_from(CrmVisit).where(*conds))).scalar_one()
    rows = (
        await session.execute(
            select(CrmVisit).where(*conds).order_by(CrmVisit.id.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()
    return rows, total


# ---------------- 公海（TECH §4.2 多公海；PRD §5.1 规则；I2 基础版） ----------------

POOL_RULE_DEFAULTS = {
    1: {"pending_days": 3, "follow_days": 15, "cooldown_days": 7, "protect_days": 0, "limit_hold": 50},
    2: {"pending_days": 0, "follow_days": 30, "cooldown_days": 7, "protect_days": 30, "limit_hold": 50},
}


class PoolError(Exception):
    code = "POOL.INVALID"

    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.errors = [msg]


async def ensure_default_pool(session: AsyncSession, tenant_id: int, obj_type: int) -> CrmPool:
    """懒创建默认公海（TECH §10〔T55〕：公海池配置从默认模板初始化，不搬旧值）。"""
    pool = (
        await session.execute(
            select(CrmPool).where(
                CrmPool.tenant_id == tenant_id, CrmPool.obj_type == obj_type,
                CrmPool.is_default.is_(True), CrmPool.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if pool is not None:
        return pool
    pool = CrmPool(
        id=new_id(), tenant_id=tenant_id,
        name="默认公海" if obj_type == 1 else "默认客户公海",
        obj_type=obj_type, rule=dict(POOL_RULE_DEFAULTS[obj_type]), is_default=True,
        creator_id=0, creator_name="system",
    )
    session.add(pool)
    await session.flush()
    return pool


async def recall_to_pool(session: AsyncSession, tenant_id: int, obj_type: int, obj, reason: int,
                         actor: tuple[int, str] | None, note: str = "") -> None:
    """退池（通用）：owner 清空 + pool_time 置位 + relation 冷却记录 + 日志/审计。

    actor=None 表示规则引擎写入（actor_type=rule，〔R3〕确定性执行）。
    """
    uid, uname = actor or (0, "rule")
    pool = await ensure_default_pool(session, tenant_id, obj_type)
    now = datetime.now(UTC)
    cooldown = int((pool.rule or {}).get("cooldown_days", POOL_RULE_DEFAULTS[obj_type]["cooldown_days"]))
    last_owner = obj.owner_user_id

    obj.owner_user_id = None
    obj.pool_time = now
    obj.pre_owner_user_id = last_owner
    obj.protect_until = None
    obj.modifier_id, obj.modifier_name = uid, uname
    obj.actor_type = ACTOR_TYPE_RULE if actor is None else 1
    await session.flush()

    session.add(CrmPoolRelation(
        id=new_id(), tenant_id=tenant_id, pool_id=pool.id, obj_type=obj_type, obj_id=obj.id,
        entry_reason=reason, last_owner_user_id=last_owner,
        cooldown_until=now + timedelta(days=cooldown) if last_owner else None,
        note=note, actor_type=obj.actor_type, creator_id=uid, creator_name=uname,
    ))
    # 原负责人通知（自动回收/手动退回均告知，I2 通知中心；规则写入 actor=None）
    if last_owner:
        from modules.notification.service import notify

        obj_name = getattr(obj, "project_name", None) or getattr(obj, "customer_name", "")
        kind = "线索" if obj_type == 1 else "客户"
        title = f"您的{kind}「{obj_name}」已退回公海" if reason != 1 else f"您的{kind}「{obj_name}」超期未跟进，已自动回收进公海"
        await notify(session, tenant_id, last_owner, "pool_recalled", title, content=note or None,
                     ref={"obj_type": "lead" if obj_type == 1 else "customer", "obj_id": obj.id},
                     actor=actor or (0, "rules"))
    if obj_type == 1:
        session.add(CrmLeadLog(
            id=new_id(), tenant_id=tenant_id, lead_id=obj.id, oper_type=7,
            origin={"owner_user_id": last_owner}, target={"pool_id": pool.id},
            note=note or "退回公海", actor_type=obj.actor_type, creator_id=uid, creator_name=uname,
        ))


async def claim_from_pool(session: AsyncSession, tenant_id: int, obj_type: int, obj_id: int,
                          actor: tuple[int, str]) -> None:
    """领取：在池校验 + 冷却期（原负责人 M 天内不可再领，PRD §5.1）+ 在手上限。"""
    uid, uname = actor
    model = CrmLead if obj_type == 1 else CrmCustomer
    obj = (
        await session.execute(
            select(model).where(model.id == obj_id, model.tenant_id == tenant_id, model.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if obj is None:
        raise NotFound("公海中不存在该记录")
    if obj.owner_user_id is not None:
        raise PoolError("该记录已被他人领取")
    pool = await ensure_default_pool(session, tenant_id, obj_type)
    rule = pool.rule or POOL_RULE_DEFAULTS[obj_type]

    # 该对象的全部退池记录（倒序）：冷却判定 + 领取通知的「上一手负责人」
    rel_rows = (
        await session.execute(
            select(CrmPoolRelation).where(
                CrmPoolRelation.tenant_id == tenant_id, CrmPoolRelation.obj_type == obj_type,
                CrmPoolRelation.obj_id == obj_id, CrmPoolRelation.deleted_at.is_(None),
            ).order_by(CrmPoolRelation.id.desc())
        )
    ).scalars().all()
    now_ts = datetime.now(UTC)
    # 冷却期：任意一条退池记录中，本人为原负责人且冷却未到期 → 不可领
    # （2026-11-22 修复：此前只查最近一条，多轮退池后旧负责人可绕过冷却）
    active_cooldown = [r for r in rel_rows if r.last_owner_user_id == uid and r.cooldown_until and r.cooldown_until > now_ts]
    if active_cooldown:
        until = max(r.cooldown_until for r in active_cooldown)
        raise PoolError(f"冷却期内不可再领取（{until:%Y-%m-%d %H:%M} 前您不可领取该记录）")
    rel = rel_rows[0] if rel_rows else None  # 最新一条 = 本次领取的上一手

    # 在手上限（BUILD_ITERATIONS I2：在手 50 条）
    hold = (
        await session.execute(
            select(func.count()).select_from(model).where(
                model.tenant_id == tenant_id, model.owner_user_id == uid, model.deleted_at.is_(None),
            )
        )
    ).scalar_one()
    if hold >= int(rule.get("limit_hold", 50)):
        raise PoolError(f"已达在手上限（{rule.get('limit_hold', 50)} 条），请先跟进存量或联系管理员")

    obj.owner_user_id = uid
    obj.pool_time = None
    obj.assigned_at = datetime.now(UTC)
    obj.pre_owner_user_id = None
    obj.modifier_id, obj.modifier_name = uid, uname
    if obj_type == 2:
        obj.protect_until = datetime.now(UTC) + timedelta(days=int(rule.get("protect_days", 30)))
    obj.actor_type = 1
    await session.flush()

    # 领取通知原负责人（I2 通知中心）
    if rel is not None and rel.last_owner_user_id and rel.last_owner_user_id != uid:
        from modules.notification.service import notify

        obj_name = getattr(obj, "project_name", None) or getattr(obj, "customer_name", "")
        kind = "线索" if obj_type == 1 else "客户"
        await notify(session, tenant_id, rel.last_owner_user_id, "pool_claimed",
                     f"您退回的{kind}「{obj_name}」已被成员{uid}领取",
                     ref={"obj_type": "lead" if obj_type == 1 else "customer", "obj_id": obj.id}, actor=(uid, uname))
    if obj_type == 1:
        session.add(CrmLeadLog(
            id=new_id(), tenant_id=tenant_id, lead_id=obj.id, oper_type=2,
            origin={"pool_id": pool.id}, target={"user_id": uid},
            note="从公海领取", actor_type=1, creator_id=uid, creator_name=uname,
        ))


async def return_to_pool(session: AsyncSession, tenant_id: int, obj_type: int, obj_id: int,
                         actor: tuple[int, str]) -> None:
    """手动退回公海（负责人本人；scope=1 他人记录不可退）。"""
    uid, uname = actor
    model = CrmLead if obj_type == 1 else CrmCustomer
    obj = (
        await session.execute(
            select(model).where(model.id == obj_id, model.tenant_id == tenant_id, model.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if obj is None or obj.owner_user_id is None:
        raise NotFound("记录不存在或已在公海")
    if obj.owner_user_id != uid:
        raise NotFound("仅负责人可退回公海")
    await recall_to_pool(session, tenant_id, obj_type, obj, reason=2, actor=actor, note="手动退回公海")


async def list_pool(session: AsyncSession, tenant_id: int, obj_type: int, viewer_user_id: int | None,
                    page: int = 1, page_size: int = 50):
    """公海列表：在池对象 + 当前用户领取资格（冷却/无主）。"""
    from sqlalchemy import func

    page_size = min(page_size, 500)
    model = CrmLead if obj_type == 1 else CrmCustomer
    conds = [model.tenant_id == tenant_id, model.deleted_at.is_(None), model.owner_user_id.is_(None)]
    total = (await session.execute(select(func.count()).select_from(model).where(*conds))).scalar_one()
    rows = (
        await session.execute(
            select(model).where(*conds).order_by(model.pool_time.desc().nullslast(), model.id.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()

    # 批量取最近退池记录（冷却判定）
    ids = [r.id for r in rows]
    rel_map: dict[int, CrmPoolRelation] = {}
    if ids:
        rels = (
            await session.execute(
                select(CrmPoolRelation).where(
                    CrmPoolRelation.tenant_id == tenant_id, CrmPoolRelation.obj_type == obj_type,
                    CrmPoolRelation.obj_id.in_(ids), CrmPoolRelation.deleted_at.is_(None),
                ).order_by(CrmPoolRelation.id.desc())
            )
        ).scalars().all()
        for rel in rels:
            rel_map.setdefault(rel.obj_id, rel)  # 首个 = 最新（id 倒序）
    return rows, total, rel_map


# ---------------- 商务（I5：合同/回款/发票，TECH §4.5；审批联动见 modules/approval） ----------------

async def create_contract(session: AsyncSession, tenant_id: int, actor: tuple[int, str], payload: dict) -> "CrmContract":
    """新建合同（草稿）。前置：opp 已赢单（核心模板，路由层校验〔T9〕）。"""
    from .models import CrmContract, CrmOpportunity

    opp = await get_opportunity(session, tenant_id, payload["opp_id"])
    _ = opp  # 已由 get_opportunity 校验存在性与租户
    uid, uname = actor
    c = CrmContract(
        id=new_id(), tenant_id=tenant_id,
        opp_id=payload["opp_id"], customer_id=payload["customer_id"],
        name=payload["name"], money=payload.get("money"),
        sign_date=payload.get("sign_date"), start_time=payload.get("start_time"),
        end_time=payload.get("end_time"), payment_type=payload.get("payment_type"),
        lifecycle_status=0, check_status=0,
        unreceived_money=payload.get("money"),
        creator_id=uid, creator_name=uname,
    )
    session.add(c)
    await session.flush()
    await _audit(session, tenant_id, actor, "contract.create", "crm_contract", c.id,
                 after={"name": c.name, "money": str(c.money)})
    return c


async def create_receivables(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                             payload: dict) -> "CrmReceivables":
    """登记回款（提交审批后核销；通过时回写合同 received_money——回调在 approval 路由）。"""
    from .models import CrmContract, CrmReceivables

    contract = (
        await session.execute(
            select(CrmContract).where(CrmContract.id == payload["contract_id"],
                                      CrmContract.tenant_id == tenant_id, CrmContract.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if contract is None:
        raise NotFound("合同不存在")
    uid, uname = actor
    r = CrmReceivables(
        id=new_id(), tenant_id=tenant_id, contract_id=payload["contract_id"],
        plan_id=payload.get("plan_id"), money=payload["money"],
        return_time=payload.get("return_time"), return_type=payload.get("return_type"),
        check_status=0, creator_id=uid, creator_name=uname,
    )
    session.add(r)
    await session.flush()
    await _audit(session, tenant_id, actor, "receivables.create", "crm_receivables", r.id,
                 after={"money": str(r.money)})
    return r


async def create_invoice(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                         payload: dict) -> "CrmInvoice":
    """发票申请（P17；审批联动随商务迭代完整版）。"""
    from .models import CrmContract, CrmInvoice

    contract = (
        await session.execute(
            select(CrmContract).where(CrmContract.id == payload["contract_id"],
                                      CrmContract.tenant_id == tenant_id, CrmContract.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if contract is None:
        raise NotFound("合同不存在")
    uid, uname = actor
    inv = CrmInvoice(
        id=new_id(), tenant_id=tenant_id, contract_id=payload["contract_id"],
        money=payload["money"], title=payload.get("title"), tax_number=payload.get("tax_number"),
        status=0, creator_id=uid, creator_name=uname,
    )
    session.add(inv)
    await session.flush()
    await _audit(session, tenant_id, actor, "invoice.create", "crm_invoice", inv.id,
                 after={"money": str(inv.money)})
    return inv


async def contract_approval_done(session: AsyncSession, tenant_id: int, contract_id: int,
                                 status: int) -> None:
    """合同审批结果回调：通过 → lifecycle 0→1、check_status=2；拒绝 → check_status=3。"""
    from .models import CrmContract

    c = (
        await session.execute(
            select(CrmContract).where(CrmContract.id == contract_id, CrmContract.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if c is None:
        return
    c.check_status = 2 if status == 1 else 3
    if status == 1 and c.lifecycle_status == 0:
        c.lifecycle_status = 1
    await session.flush()


async def receivables_approval_done(session: AsyncSession, tenant_id: int, receivables_id: int,
                                    status: int) -> None:
    """回款审批结果回调：通过 → check_status=2 + 合同 received_money 累加（首笔生效转执行中）。"""
    from .models import CrmContract, CrmReceivables

    r = (
        await session.execute(
            select(CrmReceivables).where(CrmReceivables.id == receivables_id,
                                         CrmReceivables.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if r is None:
        return
    r.check_status = 2 if status == 1 else 3
    if status == 1:
        if r.return_time is None:
            r.return_time = datetime.now(UTC)  # 核销即回款时间（登记时未填则补审批通过时刻）
        c = (
            await session.execute(
                select(CrmContract).where(CrmContract.id == r.contract_id, CrmContract.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if c is not None:
            c.received_money = float(c.received_money or 0) + float(r.money)
            if c.unreceived_money is not None:
                c.unreceived_money = max(float(c.unreceived_money) - float(r.money), 0.0)
            if c.lifecycle_status == 1:
                c.lifecycle_status = 2  # 首笔回款核销 → 执行中（TECH §4.5 规则）
    await session.flush()
