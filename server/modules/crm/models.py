"""CRM 主线域 ORM（TECH §4：线索/客户/联系人/商机/阶段模板/跟进/任务/线索流转日志）。"""

from datetime import datetime

from sqlalchemy import ARRAY, BigInteger, Boolean, DateTime, Index, Integer, JSON, Numeric, SmallInteger, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class CrmLead(Base, TenantMixin, AuditMixin):
    """项目线索（系统主线起点，TECH §4.1 合并三套线索模型）。"""

    __tablename__ = "crm_lead"
    __table_args__ = (
        # lead_unique_code 部分唯一索引（I0-M 对账验收依赖，BUILD_ITERATIONS §3.5）
        Index("uq_lead_unique_code", "tenant_id", "lead_unique_code", unique=True, postgresql_where=text("deleted_at IS NULL")),
        Index("ix_lead_status", "tenant_id", "status"),
        Index("ix_lead_owner", "tenant_id", "owner_user_id"),
        Index("ix_lead_tender_code", "tenant_id", "tender_code"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    lead_unique_code: Mapped[str] = mapped_column(String(64), nullable=False)
    project_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=7)  # 1公告采集/2招标平台/3官网/4广告/5转介绍/6导入/7手工
    channel_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    intent_amount: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    owner_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    region: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {province_code,province,city_code,city,district_code,district}
    intl_continent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    intl_country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 业主，立项后回填
    contact_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    contact_mobile_cipher: Mapped[bytes | None] = mapped_column(nullable=True)
    contact_mobile_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    contact_mobile_mask: Mapped[str | None] = mapped_column(String(32), nullable=True)
    telephone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    wechat: Mapped[str | None] = mapped_column(String(64), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(128), nullable=True)
    project_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tender_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    estimate_bid_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 〔R20〕0待处理/1跟进中/2培育中/3已立项/4无效
    invalid_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    nurture_next_review_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_content: Mapped[str | None] = mapped_column(String(512), nullable=True)
    pool_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pre_owner_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    receive_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    project_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 立项后回填（保留链路）
    ext: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # 〔T12〕自定义字段 ext jsonb


class CrmLeadLog(Base, TenantMixin, AuditMixin):
    """线索流转日志（TECH §4.1）：分配/领取/退回/立项/作废/培育/回收；actor_type 区分人工/规则/AI。"""

    __tablename__ = "crm_lead_log"
    __table_args__ = (Index("ix_lead_log_lead", "tenant_id", "lead_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    lead_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    oper_type: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1分配/2领取/3退回/4立项/5作废/6培育/7回收
    origin: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    target: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    hold_seconds: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    note: Mapped[str | None] = mapped_column(String(512), nullable=True)


class CrmCustomer(Base, TenantMixin, AuditMixin):
    """客户（TECH §4.2 合并双客户模型）。"""

    __tablename__ = "crm_customer"
    __table_args__ = (
        Index("uq_customer_code", "tenant_id", "customer_code", unique=True, postgresql_where=text("deleted_at IS NULL")),
        Index("uq_customer_scc", "tenant_id", "social_credit_code", unique=True, postgresql_where=text("deleted_at IS NULL AND social_credit_code IS NOT NULL")),
        Index("ix_customer_name", "tenant_id", "customer_name"),
        Index("ix_customer_owner", "tenant_id", "owner_user_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    customer_code: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    social_credit_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    enterprise_category: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # 需方 1房产/2制造/3政采…；供方 11部品/…
    enterprise_nature: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # 1国有/2民营/3外资/4合资
    owner_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    deal_status: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    deal_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    primary_contact_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mobile_cipher: Mapped[bytes | None] = mapped_column(nullable=True)
    mobile_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    mobile_mask: Mapped[str | None] = mapped_column(String(32), nullable=True)
    telephone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    region: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    address: Mapped[str | None] = mapped_column(String(512), nullable=True)
    lng: Mapped[float | None] = mapped_column(nullable=True)
    lat: Mapped[float | None] = mapped_column(nullable=True)
    pool_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    pool_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    protect_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # 保护期（I2 公海规则用）
    last_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_content: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ext: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class CrmCustomerCollaborator(Base, TenantMixin, AuditMixin):
    """客户协作者（替代基线开源 CRM ro/rw longtext，TECH §4.2）：perm 1只读/2读写。"""

    __tablename__ = "crm_customer_collaborator"
    __table_args__ = (
        UniqueConstraint("customer_id", "user_id", name="uq_customer_collaborator"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    perm: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1只读/2读写


class CrmContact(Base, TenantMixin, AuditMixin):
    """联系人（TECH §4.2）。"""

    __tablename__ = "crm_contact"
    __table_args__ = (Index("ix_contact_customer", "tenant_id", "customer_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    mobile_cipher: Mapped[bytes | None] = mapped_column(nullable=True)
    mobile_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    mobile_mask: Mapped[str | None] = mapped_column(String(32), nullable=True)
    telephone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    post: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decision_role: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # 1决策者/2影响者/3使用者/4把关者
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class CrmStageTemplate(Base, TenantMixin, AuditMixin):
    """阶段模板（〔T23〕〔R1〕）：核心通用 + 行业包并存。"""

    __tablename__ = "crm_stage_template"
    __table_args__ = (Index("uq_stage_template_code", "tenant_id", "code", unique=True, postgresql_where=text("deleted_at IS NULL")),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="core")  # core / pack:construction
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class CrmOpportunityStage(Base, TenantMixin, AuditMixin):
    """阶段模板明细（〔T26〕auto_from 由 rules/ 执行）。"""

    __tablename__ = "crm_opportunity_stage"
    __table_args__ = (
        UniqueConstraint("template_id", "code", name="uq_opp_stage_template_code"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    template_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    rate: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 赢单率 %
    order_num: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    is_terminal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    end_type: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # 终态关联 1赢单/2输单/3关闭
    system_driven: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # true=只能规则联动进入
    auto_from: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class CrmOpportunity(Base, TenantMixin, AuditMixin):
    """项目/商机（主线中枢，TECH §4.3 融合三表）。"""

    __tablename__ = "crm_opportunity"
    __table_args__ = (
        Index("ix_opp_customer", "tenant_id", "customer_id"),
        Index("ix_opp_owner", "tenant_id", "owner_user_id"),
        Index("ix_opp_tender_code", "tenant_id", "tender_code"),
        Index("ix_opp_stage", "tenant_id", "stage_code"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    project_name: Mapped[str] = mapped_column(String(255), nullable=False)
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    tender_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    information_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    owner_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    stage_template_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    stage_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    win_rate: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    estimate_amount: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    estimate_bid_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bidding_type: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # 1公开/2邀请/3定向议标
    project_sort: Mapped[str | None] = mapped_column(String(8), nullable=True)  # A~F
    structure_type: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # 1高层~7特殊
    contracting_type: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    steel_quantity_t: Mapped[float | None] = mapped_column(nullable=True)
    contracting_mode: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # 1自主/2联营
    tender_opening_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_type: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # 〔T10〕NULL进行中/1赢单/2输单/3关闭
    close_reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    end_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    report_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    collision_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0无/1待仲裁/2已裁决
    collision_request_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    lead_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 立项来源线索（保留链路）
    last_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ext: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class CrmActivity(Base, TenantMixin, AuditMixin):
    """时间线（基线开源方案单表多态，TECH §4.8）：跟进/沟通/卡片。"""

    __tablename__ = "crm_activity"
    __table_args__ = (
        Index("ix_activity_obj", "tenant_id", "activity_type", "activity_type_id"),
        Index("ix_activity_time", "tenant_id", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    activity_type: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1线索/2客户/3商机/…（TECH §4.8 1~12）
    activity_type_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)  # follow/visit/call/card…
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    related_ids: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    next_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lng: Mapped[float | None] = mapped_column(nullable=True)   # 跟进定位（TECH §4.8；GPS 采集）
    lat: Mapped[float | None] = mapped_column(nullable=True)
    location_text: Mapped[str | None] = mapped_column(String(255), nullable=True)  # 地点文字（GPS 反解前的手填/坐标描述）
    card_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # AI 卡片（I1 起使用）
    ext: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class CrmTask(Base, TenantMixin, AuditMixin):
    """任务/提醒（TECH §4.6）。"""

    __tablename__ = "crm_task"
    __table_args__ = (
        Index("ix_task_owner", "tenant_id", "owner_user_id", "status"),
        Index("ix_task_deadline", "tenant_id", "deadline"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    related: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {obj_type, obj_id}
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0待办/1完成/2逾期
    complete_note: Mapped[str | None] = mapped_column(String(512), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    card_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # AI 自动创建时关联卡片（I1 起使用）
    ext: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

class CrmVisit(Base, TenantMixin, AuditMixin):
    """拜访/签到（TECH §4.6，沿 wk_crm_clock_in+wj_visit_plan）。

    I0-M 提前落地基础版（用户拍板：出差找项目场景，打卡是跟进真实性验证的核心）：
    签到 GPS（lat/lng）+ 关联客户/商机 + 记录；拍照（sign_photo_file）/轨迹/计划管理完整版仍在 I2。
    """

    __tablename__ = "crm_visit"
    __table_args__ = (
        Index("ix_visit_customer", "tenant_id", "customer_id"),
        Index("ix_visit_time", "tenant_id", "sign_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    opp_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    lead_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 拜访对象可以是线索（出差初访）
    plan_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    purpose: Mapped[str | None] = mapped_column(String(255), nullable=True)  # 拜访目的（计划内容）
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, index=True)  # 0计划中/1已完成(已签到)/2已取消
    visit_type: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1初访/2例行/3技术交流/4商务谈判
    sign_lat: Mapped[float | None] = mapped_column(nullable=True)   # 签到 GPS 纬度
    sign_lng: Mapped[float | None] = mapped_column(nullable=True)   # 签到 GPS 经度
    sign_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    location_text: Mapped[str | None] = mapped_column(String(255), nullable=True)  # 地点描述
    record_content: Mapped[str | None] = mapped_column(Text, nullable=True)  # 拜访记录
    sign_photo_file: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 签到照片（I2）
    score: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    ext: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class CrmPool(Base, TenantMixin, AuditMixin):
    """公海池（TECH §4.2 多公海模型；I2 基础版：规则参数内嵌 rule jsonb）。

    rule 参数（PRD §5.1 默认模板，〔R3〕全部由规则引擎确定性执行）：
      pending_days   待处理超 N 天未首次跟进回收（线索，默认 3）
      follow_days    跟进中超 N 天未更新回收（线索 15 / 客户 30）
      cooldown_days  退池后原负责人冷却期天数（默认 7，沿用 hxss 语义）
      protect_days   客户保护期天数（默认 30；线索无保护期）
      limit_hold     单人在手上限（默认 50，BUILD_ITERATIONS I2「在手 50 条」）
    crm_pool_rule / crm_pool_setting 独立表随 I2 完整版拆出。
    """

    __tablename__ = "crm_pool"
    __table_args__ = (
        Index("uq_pool_name", "tenant_id", "obj_type", "name", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    obj_type: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1线索公海/2客户公海
    rule: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class CrmPoolRelation(Base, TenantMixin, AuditMixin):
    """公海进出记录（TECH §4.2）：退池/入池留痕 + 原负责人冷却期。

    一条 = 一次「进入公海」事件；领取时不删本行（历史可追溯），领取改写主表 owner。
    """

    __tablename__ = "crm_pool_relation"
    __table_args__ = (
        Index("ix_pool_rel_obj", "tenant_id", "obj_type", "obj_id"),
        Index("ix_pool_rel_pool", "tenant_id", "pool_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    pool_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    obj_type: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1线索/2客户
    obj_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    entry_reason: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1自动回收/2手动退回/3无主入池
    last_owner_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 退池前负责人
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # 原负责人冷却截止
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)


class CrmWinLossReport(Base, TenantMixin, AuditMixin):
    """中标/失标分析报告（TECH §4.4 权威表；I2 提前落最小字段版，用户拍板：报告归档后才允许置赢单/输单终态）。

    - type：1 中标（赢点：报价水平/资质匹配/技术方案/客户关系）/ 2 失标（输点：价格差距/资质短板/竞对情况/信息时机）
    - sections jsonb：报告维度（legacy PRD §5.10），v1 以 {"summary": ..., 各维度: ...} 承载
    - status：0 草稿(AI 起草，I6)/1 已确认/2 已归档；**报告确认归档属于人工动作（FORBIDDEN 给 AI）**，
      归档后 rules/ 回写 opp.report_archived=true 并允许置 end_type
    - ai_citations：AI 辅助起草引用（I6 投标中心接入）
    """

    __tablename__ = "crm_win_loss_report"
    __table_args__ = (
        Index("ix_wlr_opp", "tenant_id", "opp_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    opp_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    type: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1中标/2失标
    sections: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)  # 0草稿/1已确认/2已归档
    ai_citations: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class CrmContract(Base, TenantMixin, AuditMixin):
    """合同（TECH §4.5，沿基线开源 CRM project 必填；I5 商务基础版）。

    〔T9〕状态拆双维度：lifecycle_status（0草稿/1生效/2执行中/3已完成/4终止/5作废）
    与 check_status（0未提交/1审批中/2通过/3拒绝/4撤回）分离——替代基线开源 CRM 0–8 混装。
    建合同前置：行业包 opp.end_type=1（中标）；核心模板 opp 已赢单（路由层判）。
    """

    __tablename__ = "crm_contract"
    __table_args__ = (
        Index("ix_contract_opp", "tenant_id", "opp_id"),
        Index("ix_contract_check", "tenant_id", "check_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    opp_id: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 必填（TECH §4.5）
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 必填
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    contract_num: Mapped[str | None] = mapped_column(String(64), nullable=True)  # 编号规则平移 wk_crm_number_setting（v1 服务端生成）
    money: Mapped[float | None] = mapped_column(nullable=True)
    sign_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payment_type: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # 1一次性/2分期（沿基线开源 CRM语义）
    received_money: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False, default=0.0)  # 冗余回款（TECH §4.5）
    unreceived_money: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    lifecycle_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0草稿/1生效/2执行中/3已完成/4终止/5作废
    check_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0未提交/1审批中/2通过/3拒绝/4撤回
    approval_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class CrmReceivablesPlan(Base, TenantMixin, AuditMixin):
    """回款计划（TECH §4.5）：合同下的分期计划，回款台账（P16）的计划侧。"""

    __tablename__ = "crm_receivables_plan"
    __table_args__ = (Index("ix_recv_plan_contract", "tenant_id", "contract_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    contract_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    period_no: Mapped[int] = mapped_column(Integer, nullable=False)  # 期次
    money: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)
    return_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    remind_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0待回/1已回/2逾期


class CrmReceivables(Base, TenantMixin, AuditMixin):
    """回款记录（TECH §4.5）：台账（P16）的实际回款侧；审批通过后回写合同 received_money。"""

    __tablename__ = "crm_receivables"
    __table_args__ = (Index("ix_recv_contract", "tenant_id", "contract_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    contract_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    plan_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 对应回款计划期次
    money: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)
    return_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    return_type: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # 沿基线开源 CRM回款方式
    check_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0未提交/1审批中/2通过/3拒绝/4撤回
    approval_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class CrmInvoice(Base, TenantMixin, AuditMixin):
    """发票（TECH §4.5）：发票申请列表（P17）。"""

    __tablename__ = "crm_invoice"
    __table_args__ = (Index("ix_invoice_contract", "tenant_id", "contract_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    contract_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    invoice_apply_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    money: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)  # 发票抬头
    tax_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0待开/1已开/2作废
