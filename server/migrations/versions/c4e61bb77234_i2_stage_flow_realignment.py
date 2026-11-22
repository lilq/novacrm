"""i2_stage_flow_realignment

阶段流程对齐业务定案（用户 2026-11-22；legacy PRD §5.3 + TECH §4.4 权威口径）：
  有效项目 → 投标中 → 已开标 → 中标（终态）/ 失标（终态）
- 重塑 core_default 默认模板（原基线式 init/research/proposal/bid/negotiation 与业务不符）
- 存量商机 stage_code 映射：init|research|proposal→valid；bid→bidding；negotiation→opened
- 提前落 crm_win_loss_report（TECH §4.4 权威表；I2 最小字段版，报告归档后才允许置赢单/输单终态）

Revision ID: c4e61bb77234
Revises: b7d92aa44561
Create Date: 2026-11-22 15:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4e61bb77234'
down_revision: Union[str, None] = 'b7d92aa44561'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_TO_NEW = {"init": "valid", "research": "valid", "proposal": "valid", "bid": "bidding", "negotiation": "opened"}

NEW_STAGES = [
    # code, name, rate, order, is_terminal, end_type, system_driven
    ("valid", "有效项目", 20, 1, False, None, False),
    ("bidding", "投标中", 50, 2, False, None, True),   # 投标申请受理后自动推进（TECH 〔T26〕；投标中心 I6 前
    # 以投标三要素准入闸过渡：预计投标时间/招标方式/开标时间）
    ("opened", "已开标", 70, 3, False, None, False),   # 此阶段待填写中标/失标分析报告（legacy PRD §5.3）
    ("won", "中标", 100, 4, True, 1, False),           # 终态：中标分析报告归档后方可置位
    ("lost", "失标", 0, 5, True, 2, False),            # 终态：失标分析报告归档 + 输单原因必填
    ("closed", "关闭", 0, 6, True, 3, False),
]


def upgrade() -> None:
    # ---- 1. crm_win_loss_report（TECH §4.4 权威表；I2 提前落最小字段版） ----
    op.create_table('crm_win_loss_report',
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('archive_state', sa.SmallInteger(), nullable=False),
    sa.Column('data_class', sa.SmallInteger(), nullable=False),
    sa.Column('obj_principals', sa.ARRAY(sa.Text()), nullable=False),
    sa.Column('acl_epoch', sa.BigInteger(), nullable=False),
    sa.Column('taint', sa.SmallInteger(), nullable=False),
    sa.Column('field_taint', sa.JSON(), nullable=False),
    sa.Column('creator_id', sa.BigInteger(), nullable=True),
    sa.Column('creator_name', sa.String(length=128), nullable=True),
    sa.Column('modifier_id', sa.BigInteger(), nullable=True),
    sa.Column('modifier_name', sa.String(length=128), nullable=True),
    sa.Column('gmt_create_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('gmt_modify_time', sa.DateTime(timezone=True), nullable=True),
    sa.Column('actor_type', sa.SmallInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('opp_id', sa.BigInteger(), nullable=False),
    sa.Column('type', sa.SmallInteger(), nullable=False),          # 1中标/2失标
    sa.Column('sections', sa.JSON(), nullable=False),              # 报价水平/资质匹配/技术方案/客户关系|竞对情况/原因…
    sa.Column('status', sa.SmallInteger(), nullable=False),        # 0草稿(AI起草)/1已确认/2已归档
    sa.Column('ai_citations', sa.JSON(), nullable=True),           # I6 AI 起草引用
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_wlr_opp', 'crm_win_loss_report', ['tenant_id', 'opp_id'], unique=False)

    # ---- 2. 存量商机 stage_code 映射（基线式阶段 → 业务阶段） ----
    for old, new in OLD_TO_NEW.items():
        op.execute(sa.text(
            "UPDATE crm_opportunity SET stage_code = :new WHERE stage_code = :old"
        ).bindparams(new=new, old=old))

    # ---- 3. 重塑 core_default 模板明细（幂等：已重塑过则跳过） ----
    conn = op.get_bind()
    exists = conn.execute(sa.text(
        "SELECT count(*) FROM crm_opportunity_stage WHERE code = 'valid'"
    )).scalar_one()
    if not exists:
        op.execute(sa.text(
            "DELETE FROM crm_opportunity_stage WHERE template_id IN "
            "(SELECT id FROM crm_stage_template WHERE code = 'core_default') "
            "AND code IN ('init','research','proposal','bid','negotiation')"
        ))
        for code, name, rate, order_num, is_term, end_t, sys_driven in NEW_STAGES:
            op.execute(sa.text(
                "INSERT INTO crm_opportunity_stage "
                "(id, tenant_id, template_id, code, name, rate, order_num, is_terminal, end_type, system_driven, "
                "version, archive_state, data_class, obj_principals, acl_epoch, taint, field_taint, "
                "creator_id, creator_name, gmt_create_time, actor_type) "
                "SELECT "
                " (floor(random() * 900000000000000000) + 100000000000000000)::bigint, "
                " t.tenant_id, t.id, :code, :name, :rate, :order_num, :is_term, :end_t, :sys_driven, "
                " 1, 0, 2, ARRAY[]::text[], 0, 0, '{}'::jsonb, 0, 'system', now(), 4 "
                "FROM crm_stage_template t WHERE t.code = 'core_default' AND t.deleted_at IS NULL "
                "ON CONFLICT (template_id, code) DO NOTHING"
            ).bindparams(code=code, name=name, rate=rate, order_num=order_num,
                         is_term=is_term, end_t=end_t, sys_driven=sys_driven))
        # won/lost/closed 终态行的 order/终态对齐（新插入时已含；老租户保留行对齐 order）
        for code, _, _, order_num, is_term, end_t, _sd in NEW_STAGES:
            if code in ("won", "lost", "closed"):
                op.execute(sa.text(
                    "UPDATE crm_opportunity_stage SET order_num = :order_num, is_terminal = :is_term, end_type = :end_t "
                    "WHERE code = :code AND template_id IN (SELECT id FROM crm_stage_template WHERE code = 'core_default')"
                ).bindparams(order_num=order_num, is_term=is_term, end_t=end_t, code=code))


def downgrade() -> None:
    op.drop_index('ix_wlr_opp', table_name='crm_win_loss_report')
    op.drop_table('crm_win_loss_report')
