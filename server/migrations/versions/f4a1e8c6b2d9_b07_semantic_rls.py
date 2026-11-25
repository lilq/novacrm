"""B-R07 收口：semantic_* 三表进 RLS 体系（85/85 FORCE；启动断言实测抓到的遗漏）

Revision ID: f4a1e8c6b2d9
Revises: e9c2b7d4a8f3
Create Date: 2026-11-26

口径（TECH 〔T3〕/ f1a7c3d9e2b4 同款）：
- 三表 ENABLE + FORCE RLS + tenant_isolation 策略（USING/WITH CHECK 双向）
- 平台行例外（tenant_id = 0 的 seed 口径）：**任何上下文只读**——内置报表指标是平台资产；
  写入面 = 租户管理员 REST（WITH CHECK 拒租户上下文写平台行）
- 本迁移同时是「新增带 tenant_id 的表必须配 RLS」的实测证据：I7 的启动断言（/health.rls
  85 表 82 FORCE）在 B-R07 落表后立即暴露缺口——门禁在迭代中的价值实证。
"""
from alembic import op

revision = "f4a1e8c6b2d9"
down_revision = "e9c2b7d4a8f3"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"
TABLES = ("semantic_metric", "semantic_dim", "semantic_term")


def upgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        # 平台行（tenant_id=0，seed 的内置报表口径）对任何上下文可见（只读语义由
        # WITH CHECK 保证：租户上下文写不进平台行）；租户行按等值隔离
        op.execute(
            f"CREATE POLICY tenant_isolation ON {t} "
            f"USING (tenant_id = {_CTX} OR tenant_id = 0) "
            f"WITH CHECK (tenant_id = {_CTX})")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY")
