"""I6 批次 4（投标域细化）：tender_doc 解析状态列 + 金额列对齐 Numeric(18,2)

- crm_tender_doc + parse_status（0待解析/1解析中/2已解析/3低置信待人工/4失败）+ parse_detail jsonb
  —— 单文件抽取快照（OCR 置信/citations/报错），一个申请挂多份招标文件时互不覆盖
- crm_quote.amount / crm_bid_ledger.bid_amount / crm_tendering_info.earnest_money：
  Float → Numeric(18,2)（与 crm_opportunity.estimate_amount 等 CRM 金额列同口径；
  二进制浮点累计会漂移，审定报价回写商机后两列精度不一致）
- alembic downgrade 已演练（ downgrade 一遍 + upgrade 回来 + 行数对账，见 ADR-039）

Revision ID: d5f6a7b8c9d0
Revises: c7d81e92f446
Create Date: 2026-11-23
"""
from alembic import op
import sqlalchemy as sa

revision = "d5f6a7b8c9d0"
down_revision = "c7d81e92f446"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("crm_tender_doc", sa.Column("parse_status", sa.SmallInteger(), nullable=False, server_default="0"))
    op.add_column("crm_tender_doc", sa.Column("parse_detail", sa.JSON(), nullable=True))
    for table, col in (("crm_quote", "amount"), ("crm_bid_ledger", "bid_amount"),
                       ("crm_tendering_info", "earnest_money")):
        op.alter_column(table, col,
                        type_=sa.Numeric(18, 2),
                        postgresql_using=f"{col}::numeric(18,2)",
                        existing_nullable=True)


def downgrade() -> None:
    for table, col in (("crm_quote", "amount"), ("crm_bid_ledger", "bid_amount"),
                       ("crm_tendering_info", "earnest_money")):
        op.alter_column(table, col,
                        type_=sa.Float(),
                        postgresql_using=f"{col}::double precision",
                        existing_nullable=True)
    op.drop_column("crm_tender_doc", "parse_detail")
    op.drop_column("crm_tender_doc", "parse_status")
