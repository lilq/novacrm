"""阶段 3.3：平台默认开 ff_runner_pydantic=on

**证据等级：smoke（用户授权 2026-12-10）**。转正时：
- G2：200 条真实双跑，解析 100%/100%、字段一致 100%、worse 0%
- G4：`var/g4_decision.json` 判定 pass，但观测跨度仅 0.05 天、无 auto_applied 样本，
  且 E58 禁止 G4 落 smoke 记录 → **未写入 ai_eval_gate**
- 因此本条迁移是「用户授权的低证据转正」：平台默认开，但保留租户级显式回退
  （`ff_runner_pydantic` 租户行 `value='off'` 即回退到 legacy）。

7 天真实流量后应：重签 production 基线 → `make g4-gate`（落库）→ 复跑
`make runner-default-gate`（去掉 `--allow-smoke`）→ 若 4/4 则保留本迁移，否则回滚。

Revision ID: x1y2z3a4b5c6
Revises: w4e5f6a7b8c9
"""
from alembic import op

revision = "x1y2z3a4b5c6"
down_revision = "w4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 平台行（tenant_id IS NULL）承载「平台默认开」；API 对 scope=platform 一律 403，
    # 只能走迁移（实施计划 §3.4）。
    op.execute("""
        INSERT INTO sys_feature_flag (id, tenant_id, flag_key, enabled, value, updated_at)
        VALUES (406500000000000001, NULL, 'ff_runner_pydantic', true, '"on"'::json, now())
        ON CONFLICT (flag_key) WHERE tenant_id IS NULL
        DO UPDATE SET enabled = true, value = '"on"'::json, updated_at = now()
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM sys_feature_flag
        WHERE flag_key = 'ff_runner_pydantic' AND tenant_id IS NULL
    """)
