"""EV5：请求级分桶灰度列 ai_skill.gray_policy + 守卫 flag 登记）

`gray_policy` JSON：`{bps, expand_steps, guards}`——bps 为当前灰度权重（0-10000），
`expand_steps` 为扩量档位，`guards` 为守卫阈值覆盖。NULL = 未灰度（现行为不变）。
守卫状态机（paused/stopped/expanded）由评估任务回写该列，全程走 audit_write 通道。

Revision ID: z3a4b5c6d7e8
Revises: y2z3a4b5c6d7
Create Date: 2026-12-12
"""
from alembic import op

revision = "z3a4b5c6d7e8"
down_revision = "y2z3a4b5c6d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE ai_skill ADD COLUMN IF NOT EXISTS gray_policy JSON NULL"
    )
    # flag 登记默认关闭（BUILD_ITERATIONS DoD 第 10 条：新能力有 flag 且默认关）
    op.execute("""
        INSERT INTO sys_feature_flag (id, tenant_id, flag_key, enabled, value, updated_at)
        VALUES (406500000000000002, NULL, 'ff_skill_rollout_bps', false, '"off"'::json, now())
        ON CONFLICT (flag_key) WHERE tenant_id IS NULL DO NOTHING
    """)
    op.execute("""
        INSERT INTO sys_feature_flag (id, tenant_id, flag_key, enabled, value, updated_at)
        VALUES (406500000000000003, NULL, 'ff_eval_paired_replay', false, '"off"'::json, now())
        ON CONFLICT (flag_key) WHERE tenant_id IS NULL DO NOTHING
    """)
    op.execute("""
        INSERT INTO sys_feature_flag (id, tenant_id, flag_key, enabled, value, updated_at)
        VALUES (406500000000000004, NULL, 'ff_skill_evolution', false, '"off"'::json, now())
        ON CONFLICT (flag_key) WHERE tenant_id IS NULL DO NOTHING
    """)
    op.execute("""
        INSERT INTO sys_feature_flag (id, tenant_id, flag_key, enabled, value, updated_at)
        VALUES (406500000000000005, NULL, 'ff_stepup_grant', false, '"off"'::json, now())
        ON CONFLICT (flag_key) WHERE tenant_id IS NULL DO NOTHING
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE ai_skill DROP COLUMN IF EXISTS gray_policy")
    for fid, key in ((406500000000000002, "ff_skill_rollout_bps"),
                     (406500000000000003, "ff_eval_paired_replay"),
                     (406500000000000004, "ff_skill_evolution"),
                     (406500000000000005, "ff_stepup_grant")):
        op.execute(f"DELETE FROM sys_feature_flag WHERE id = {fid} AND flag_key = '{key}' AND tenant_id IS NULL")
