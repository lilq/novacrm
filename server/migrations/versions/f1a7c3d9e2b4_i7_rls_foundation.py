"""I7 RLS 地基：全表 ENABLE + FORCE RLS + tenant_isolation 策略 + 专用角色

Revision ID: f1a7c3d9e2b4
Revises: d5f6a7b8c9d0
Create Date: 2026-11-24

口径（TECH 〔T3〕§2 / §8；BUILD_ITERATIONS §10；CONTRACTS §3.10）：
- 所有带 tenant_id 的表：ENABLE + FORCE ROW LEVEL SECURITY；策略 tenant_isolation（USING/WITH CHECK 双向）
- 应用角色 novacrm_app 非 owner、无 BYPASSRLS；上下文缺失 → current_setting(..., true) 为 NULL →
  比较结果 NULL → 查不到任何行（fail-closed）
- 只允许事务内 set_config('app.tenant_id', ..., true)（infra.db.TenantSession 在每次 begin 时执行）
- 例外策略（均为最小化口径，不放宽 tenant_isolation）：
  * sys_feature_flag：平台级行（tenant_id IS NULL）对任何上下文**只读**——全局止血键必须对所有租户可见；
    写入仍受 WITH CHECK（租户上下文写不进平台级行）
  * sys_membership：user_id = app.user_id 的行可跨租户读——登录后的「我所属的租户」是身份域的
    合法跨租户读，只读出本人的成员关系行
- 专用角色（均 NOLOGIN、无 BYPASSRLS）：novacrm_view_owner（安全视图 owner，持基表 SELECT）/
  novacrm_group_reader（只授集团视图 SELECT）/ novacrm_cross_tenant_writer（SECURITY DEFINER 函数 owner）/
  novacrm_nl2sql_ro（NL 问数只读）。应用角色以 INHERIT FALSE + SET 方式成为前两者成员：
  平时不继承其权限，只在集团视图 / NL 问数事务内 SET LOCAL ROLE 切换。

RLS 是不变式而非功能开关（同 ff_global_forbidden）：回退路径是本迁移的 downgrade（已演练），
不提供运行期关闭位——一个可被 SET 的「关闭」GUC 等于给所有连接留了后门。
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "f1a7c3d9e2b4"
down_revision = "d5f6a7b8c9d0"
branch_labels = None
depends_on = None

ROLES = ("novacrm_view_owner", "novacrm_group_reader", "novacrm_cross_tenant_writer", "novacrm_nl2sql_ro")
# 以 SET 方式授予应用角色的只读角色（INHERIT FALSE：平时不继承）
SET_MEMBERSHIPS = ("novacrm_group_reader", "novacrm_nl2sql_ro")
# 必须套 NULLIF：连接池复用的连接上，事务级设置结束后占位参数以**空串**留在会话里，
# current_setting(..., true) 返回的是 '' 而不是 NULL——直接 ::bigint 会报「invalid input syntax」，
# NULLIF 把它归一成 NULL → 比较结果为 NULL → 查不到任何行（fail-closed）。
_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"
_USER = "NULLIF(current_setting('app.user_id', true), '')::bigint"


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _tenant_tables(conn) -> list[str]:
    rows = conn.execute(sa.text("""
        SELECT c.relname FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
          AND EXISTS (SELECT 1 FROM information_schema.columns col
                      WHERE col.table_schema = 'public' AND col.table_name = c.relname
                        AND col.column_name = 'tenant_id')
        ORDER BY c.relname"""))
    return [r[0] for r in rows]


def upgrade() -> None:
    conn = op.get_bind()
    tables = _tenant_tables(conn)
    # ── 专用角色（幂等） ───────────────────────────────────────────────
    for role in ROLES:
        conn.execute(sa.text(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN "
            f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS; END IF; END $$"))
    for role in ROLES:
        conn.execute(sa.text(f"GRANT USAGE ON SCHEMA public TO {role}"))
    for role in SET_MEMBERSHIPS:
        conn.execute(sa.text(
            f"GRANT {role} TO novacrm_app WITH INHERIT FALSE, SET TRUE"))

    # ── 全表 FORCE RLS + tenant_isolation ──────────────────────────────
    # 幂等：DROP POLICY IF EXISTS 后重建（多容器并发启动各跑一次 alembic upgrade，重复执行不报错）
    for t in tables:
        tq = _q(t)
        conn.execute(sa.text(f"ALTER TABLE {tq} ENABLE ROW LEVEL SECURITY"))
        conn.execute(sa.text(f"ALTER TABLE {tq} FORCE ROW LEVEL SECURITY"))
        conn.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation ON {tq}"))
        conn.execute(sa.text(
            f"CREATE POLICY tenant_isolation ON {tq} "
            f"USING (tenant_id = {_CTX}) WITH CHECK (tenant_id = {_CTX})"))

    # ── 例外策略（最小化，不放宽 tenant_isolation） ─────────────────────
    conn.execute(sa.text("DROP POLICY IF EXISTS flag_platform_read ON sys_feature_flag"))
    conn.execute(sa.text(
        "CREATE POLICY flag_platform_read ON sys_feature_flag FOR SELECT USING (tenant_id IS NULL)"))
    conn.execute(sa.text("DROP POLICY IF EXISTS membership_self ON sys_membership"))
    conn.execute(sa.text(
        f"CREATE POLICY membership_self ON sys_membership FOR SELECT USING (user_id = {_USER})"))


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("DROP POLICY IF EXISTS membership_self ON sys_membership"))
    conn.execute(sa.text("DROP POLICY IF EXISTS flag_platform_read ON sys_feature_flag"))
    for t in _tenant_tables(conn):
        tq = _q(t)
        conn.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation ON {tq}"))
        conn.execute(sa.text(f"ALTER TABLE {tq} NO FORCE ROW LEVEL SECURITY"))
        conn.execute(sa.text(f"ALTER TABLE {tq} DISABLE ROW LEVEL SECURITY"))
    for role in SET_MEMBERSHIPS:
        conn.execute(sa.text(f"REVOKE {role} FROM novacrm_app"))
    for role in ROLES:
        # 先释放角色持有的授权与对象：schema USAGE 等授权在 pg_shdepend 里形成对角色的依赖，
        # 直接 DROP ROLE 会 DependentObjectsStillExist（降级演练实测）。后续迁移建的对象应已由其
        # 自身 downgrade 清理；此处兜底释放其属主对象，不静默遗留。
        conn.execute(sa.text(f"DROP OWNED BY {role}"))
        conn.execute(sa.text(f"DROP ROLE IF EXISTS {role}"))


def enable_rls(table: str, *, tenant_column: str = "tenant_id") -> None:
    """供后续迁移复用：新建的带 tenant_id（或同义列）的表启用同一套策略（TECH 〔T3〕「所有业务表」）。"""
    conn = op.get_bind()
    tq = _q(table)
    col = _q(tenant_column)
    conn.execute(sa.text(f"ALTER TABLE {tq} ENABLE ROW LEVEL SECURITY"))
    conn.execute(sa.text(f"ALTER TABLE {tq} FORCE ROW LEVEL SECURITY"))
    conn.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation ON {tq}"))
    conn.execute(sa.text(
        f"CREATE POLICY tenant_isolation ON {tq} "
        f"USING ({col} = {_CTX}) WITH CHECK ({col} = {_CTX})"))
