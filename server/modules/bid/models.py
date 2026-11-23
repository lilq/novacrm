"""投标域 ORM（I6；TECH §4.3/§4.4 权威名单；迁移 c7d81e92f446）。"""
from sqlalchemy import BigInteger, DateTime, Float, Integer, JSON, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin
from infra.snowflake import new_id


class BidRequest(Base, TenantMixin, AuditMixin):
    """投标申请/项目（〔T22〕状态机：0待受理/1制作中/2已提交审定/3已同步CRM/4已递交/20已拒绝/21已撤回）。"""

    __tablename__ = "crm_bid_request"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False, default=new_id)
    opp_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    tender_name: Mapped[str] = mapped_column(String(255), nullable=False)
    tender_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    requester_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    requester_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tender_dept_head_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    assignees: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [{user_id, lead, name}]
    required_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    reject_reason: Mapped[str | None] = mapped_column(String(400), nullable=True)
    revision_no: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    tender_extract: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    parse_low_confidence: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    ext: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # 〔T22〕/PRD〔R22〕合法迁移表：撤回仅受理前（0→21）；打回（2→1）必填理由
    TRANSITIONS: dict[int, set[int]] = {
        0: {1, 20, 21},      # 待受理 → 制作中 / 拒绝受理 / 撤回（受理前）
        1: {2},              # 制作中 → 提交审定
        2: {1, 3},           # 审定中 → 打回制作 / 同步 CRM
        3: {4},              # 已同步 → 递交
        4: set(), 20: set(), 21: set(),
    }

    def can(self, target: int) -> bool:
        return target in self.TRANSITIONS.get(self.status, set())


class BidDocSection(Base):
    """三分册（1商务/2资信/3技术；独立版本，每次保存 version+1 快照，P29 对比读历史）。"""

    __tablename__ = "crm_bid_doc_section"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False, default=new_id)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    request_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    section_type: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1商务/2资信/3技术
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0草稿/1已审
    citations: Mapped[list | None] = mapped_column(JSON, nullable=True)
    creator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    creator_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gmt_create_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gmt_modified_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Quote(Base):
    """报价（〔T54〕UNIQUE(tenant,opp,version)；审定通过（status=2）才对销售可见——数据层谓词强制）。"""

    __tablename__ = "crm_quote"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False, default=new_id)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    opp_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    request_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0草稿/1待审定/2已审定/3已同步
    reviewer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reviewer_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reviewed_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str | None] = mapped_column(String(400), nullable=True)
    creator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    creator_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gmt_create_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gmt_modified_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BidMember(Base):
    """投标成员（1牵头/2成员；分配人岗映射 PRD §3.2）。"""

    __tablename__ = "crm_bid_member"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False, default=new_id)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    request_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    role: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)
    gmt_create_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TenderDoc(Base):
    """招标文件/标书版本/证明材料（file_id → sys_file）。"""

    __tablename__ = "crm_tender_doc"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False, default=new_id)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    request_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    file_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    type: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1招标文件/2标书版本/3证明材料
    # 解析状态（P26/P33：0待解析/1解析中/2已解析/3低置信待人工/4失败；汇总抽取在 BidRequest.tender_extract，
    # 单文件快照（OCR 置信/citations/报错）在本列——一个申请挂多份招标文件时互不覆盖）
    parse_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    parse_detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    creator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    creator_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gmt_create_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Qualify(Base, TenantMixin, AuditMixin):
    """资质库（到期预警 60/30 天 rules/ 执行；〔R43〕已过期对 AI 检索与标书引用不可见）。"""

    __tablename__ = "crm_qualify"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False, default=new_id)
    qtype: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1公司/2人员
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    position: Mapped[str | None] = mapped_column(String(128), nullable=True)
    cert_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    cert_level: Mapped[str | None] = mapped_column(String(64), nullable=True)
    issuer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cert_no: Mapped[str | None] = mapped_column(String(128), nullable=True)
    expired_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    file_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1有效/2冻结
    ext: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Performance(Base, TenantMixin, AuditMixin):
    """业绩库。"""

    __tablename__ = "crm_performance"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False, default=new_id)
    project_name: Mapped[str] = mapped_column(String(255), nullable=False)
    customer_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contract_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    area: Mapped[float | None] = mapped_column(Float, nullable=True)
    height: Mapped[float | None] = mapped_column(Float, nullable=True)
    span: Mapped[float | None] = mapped_column(Float, nullable=True)
    sign_date: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    complete_date: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    role: Mapped[str | None] = mapped_column(String(32), nullable=True)  # 总包/分包
    proof_file_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    awards: Mapped[list | None] = mapped_column(JSON, nullable=True)
    ext: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class TechDoc(Base, TenantMixin, AuditMixin):
    """技术库。"""

    __tablename__ = "crm_tech_doc"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False, default=new_id)
    category_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    file_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    ext: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class TenderingInfo(Base):
    """投标信息 1:1 商机（§4.3 平移）。"""

    __tablename__ = "crm_tendering_info"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False, default=new_id)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    opp_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    tender_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tech_finish_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    commercial_finish_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    earnest_money: Mapped[float | None] = mapped_column(Float, nullable=True)
    floor_area: Mapped[float | None] = mapped_column(Float, nullable=True)
    steel_quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    evaluate: Mapped[str | None] = mapped_column(String(8), nullable=True)
    competitor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_policymaker: Mapped[str | None] = mapped_column(String(128), nullable=True)
    second_policymaker: Mapped[str | None] = mapped_column(String(128), nullable=True)
    site_survey: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    ext: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    creator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    creator_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gmt_create_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gmt_modified_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BidLedger(Base):
    """投标台账（§4.3 平移 bid_ledger；中标/失标回填）。"""

    __tablename__ = "crm_bid_ledger"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False, default=new_id)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    opp_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    bid_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    bid_date: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_bid_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_bid_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    quote_situation: Mapped[str | None] = mapped_column(String(400), nullable=True)
    ext: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    creator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    creator_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gmt_create_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gmt_modified_time: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BidTemplate(Base, TenantMixin, AuditMixin):
    """模板库（三分册模板；file_id → sys_file）。"""

    __tablename__ = "crm_bid_template"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False, default=new_id)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    section_type: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    file_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    latest_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    ext: Mapped[dict | None] = mapped_column(JSON, nullable=True)
