"""I6：sys_file 统一闸门扩列 + 投标域 11 表（TECH §4.3/§4.4 权威名单）

- sys_file 加列：storage_key / purpose / scan_status / scan_time / scan_detail /
  quarantined（统一七步闸门 AI_SECURITY §5.1；存量行回填 storage_key=local:storage_path）
- 投标域：crm_bid_request / crm_bid_doc_section / crm_quote（〔T54〕UNIQUE(tenant,opp,version)）
  / crm_bid_member / crm_tender_doc / crm_qualify（到期预警 60/30 天）
  / crm_performance / crm_tech_doc / crm_tendering_info（§4.3 平移）
  / crm_bid_ledger（§4.3 台账平移）/ crm_bid_template
- 部分唯一索引 uq_bid_request_active（〔T22〕同商机唯一进行中申请）

Revision ID: c7d81e92f446
Revises: b8f42d1c9a55
Create Date: 2026-11-22
"""
from alembic import op
import sqlalchemy as sa

revision = "c7d81e92f446"
down_revision = "b8f42d1c9a55"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── sys_file 统一闸门扩列 ──
    op.add_column("sys_file", sa.Column("storage_key", sa.String(length=512), nullable=True))
    op.add_column("sys_file", sa.Column("purpose", sa.String(length=32), nullable=False, server_default="kb"))
    op.add_column("sys_file", sa.Column("scan_status", sa.String(length=16), nullable=False, server_default="clean"))
    op.add_column("sys_file", sa.Column("scan_time", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sys_file", sa.Column("scan_detail", sa.JSON(), nullable=True))
    op.add_column("sys_file", sa.Column("quarantined", sa.SmallInteger(), nullable=False, server_default="0"))
    op.execute("UPDATE sys_file SET storage_key = 'local:' || storage_path WHERE storage_key IS NULL")
    op.create_index("ix_sys_file_tenant_purpose", "sys_file", ["tenant_id", "purpose"])

    # ── 投标申请（〔T22〕八态状态机；同商机唯一进行中） ──
    op.create_table(
        "crm_bid_request",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("opp_id", sa.BigInteger(), nullable=True, index=True),
        sa.Column("tender_name", sa.String(255), nullable=False),
        sa.Column("tender_code", sa.String(128), nullable=True),
        sa.Column("requester_id", sa.BigInteger(), nullable=False),
        sa.Column("requester_name", sa.String(128), nullable=True),
        sa.Column("tender_dept_head_id", sa.BigInteger(), nullable=True),
        sa.Column("assignees", sa.JSON(), nullable=True),          # [{user_id, lead}]
        sa.Column("required_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("reject_reason", sa.String(400), nullable=True),
        sa.Column("revision_no", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("tender_extract", sa.JSON(), nullable=True),      # 招标抽取（项目/截止/资质/评分点/保证金）
        sa.Column("parse_low_confidence", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("ext", sa.JSON(), nullable=True),
        # TenantMixin 治理列（infra.db）——GATE-0「先加列带默认值」
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),
    )
    op.create_index("uq_bid_request_active", "crm_bid_request",
                    ["tenant_id", "opp_id"], unique=True,
                    postgresql_where=sa.text("status IN (0,1,2,3) AND deleted_at IS NULL AND opp_id IS NOT NULL"))

    # ── 三分册（1商务/2资信/3技术；独立版本快照） ──
    op.create_table(
        "crm_bid_doc_section",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("request_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("section_type", sa.SmallInteger(), nullable=False),   # 1商务/2资信/3技术
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="0"),  # 0草稿/1已审
        sa.Column("citations", sa.JSON(), nullable=True),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gmt_modified_time", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_bid_section_req", "crm_bid_doc_section", ["tenant_id", "request_id", "section_type"])

    # ── 报价（〔T54〕UNIQUE(tenant,opp,version)；审定通过才对销售可见） ──
    op.create_table(
        "crm_quote",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("opp_id", sa.BigInteger(), nullable=False),
        sa.Column("request_id", sa.BigInteger(), nullable=True),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="0"),  # 0草稿/1待审定/2已审定/3已同步
        sa.Column("reviewer_id", sa.BigInteger(), nullable=True),
        sa.Column("reviewer_name", sa.String(128), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(400), nullable=True),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gmt_modified_time", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "opp_id", "version", name="uq_quote_opp_version"),
    )

    # ── 投标成员（1牵头/2成员） ──
    op.create_table(
        "crm_bid_member",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("request_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("user_name", sa.String(128), nullable=True),
        sa.Column("role", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=True),
    )

    # ── 招标文件/标书版本/证明材料 ──
    op.create_table(
        "crm_tender_doc",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("request_id", sa.BigInteger(), nullable=True, index=True),
        sa.Column("file_id", sa.BigInteger(), nullable=False),
        sa.Column("type", sa.SmallInteger(), nullable=False, server_default="1"),  # 1招标文件/2标书版本/3证明材料
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=True),
    )

    # ── 资质库（到期预警 60/30 天 rules/ 执行；〔R43〕过期检索不可见） ──
    op.create_table(
        "crm_qualify",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("qtype", sa.SmallInteger(), nullable=False, server_default="1"),  # 1公司/2人员
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("position", sa.String(128), nullable=True),
        sa.Column("cert_type", sa.String(128), nullable=True),
        sa.Column("cert_level", sa.String(64), nullable=True),
        sa.Column("issuer", sa.String(255), nullable=True),
        sa.Column("cert_no", sa.String(128), nullable=True),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("file_id", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="1"),  # 1有效/2冻结
        sa.Column("ext", sa.JSON(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),
    )
    op.create_index("ix_qualify_expiry", "crm_qualify", ["tenant_id", "expired_at"])

    # ── 业绩库 ──
    op.create_table(
        "crm_performance",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("project_name", sa.String(255), nullable=False),
        sa.Column("customer_name", sa.String(255), nullable=True),
        sa.Column("contract_amount", sa.Float(), nullable=True),
        sa.Column("area", sa.Float(), nullable=True),
        sa.Column("height", sa.Float(), nullable=True),
        sa.Column("span", sa.Float(), nullable=True),
        sa.Column("sign_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("complete_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("role", sa.String(32), nullable=True),              # 总包/分包
        sa.Column("proof_file_ids", sa.JSON(), nullable=True),
        sa.Column("awards", sa.JSON(), nullable=True),
        sa.Column("ext", sa.JSON(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),
    )

    # ── 技术库 ──
    op.create_table(
        "crm_tech_doc",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("category_path", sa.String(255), nullable=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("file_id", sa.BigInteger(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("ext", sa.JSON(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),
    )

    # ── 投标信息 1:1 商机（§4.3 平移） ──
    op.create_table(
        "crm_tendering_info",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("opp_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("tender_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tech_finish_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("commercial_finish_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("earnest_money", sa.Float(), nullable=True),
        sa.Column("floor_area", sa.Float(), nullable=True),
        sa.Column("steel_quantity", sa.Float(), nullable=True),
        sa.Column("evaluate", sa.String(8), nullable=True),           # A/B/C
        sa.Column("competitor", sa.String(255), nullable=True),
        sa.Column("first_policymaker", sa.String(128), nullable=True),
        sa.Column("second_policymaker", sa.String(128), nullable=True),
        sa.Column("site_survey", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("ext", sa.JSON(), nullable=True),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gmt_modified_time", sa.DateTime(timezone=True), nullable=True),
    )

    # ── 投标台账（§4.3 平移 bid_ledger） ──
    op.create_table(
        "crm_bid_ledger",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("opp_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("bid_amount", sa.Float(), nullable=True),
        sa.Column("bid_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_bid_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_bid_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("quote_situation", sa.String(400), nullable=True),
        sa.Column("ext", sa.JSON(), nullable=True),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gmt_modified_time", sa.DateTime(timezone=True), nullable=True),
    )

    # ── 模板库 ──
    op.create_table(
        "crm_bid_template",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("section_type", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("file_id", sa.BigInteger(), nullable=True),
        sa.Column("latest_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("ext", sa.JSON(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archive_state", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("data_class", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("obj_principals", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("taint", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("field_taint", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("creator_id", sa.BigInteger(), nullable=True),
        sa.Column("creator_name", sa.String(128), nullable=True),
        sa.Column("modifier_id", sa.BigInteger(), nullable=True),
        sa.Column("modifier_name", sa.String(128), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"),
    )


def downgrade() -> None:
    for t in ("crm_bid_template", "crm_bid_ledger", "crm_tendering_info", "crm_tech_doc",
              "crm_performance", "crm_qualify", "crm_tender_doc", "crm_bid_member",
              "crm_quote", "crm_bid_doc_section", "crm_bid_request"):
        op.drop_table(t)
    op.drop_index("ix_sys_file_tenant_purpose", table_name="sys_file")
    for c in ("quarantined", "scan_detail", "scan_time", "scan_status", "purpose", "storage_key"):
        op.drop_column("sys_file", c)
