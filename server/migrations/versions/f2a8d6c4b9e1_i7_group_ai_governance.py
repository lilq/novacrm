"""I7 P64 集团 AI 治理：管辖范围内各子公司的 AI 用量与 AI 开关状态**汇总**视图。

Revision ID: f2a8d6c4b9e1
Revises: e7b2c4d9a1f3
Create Date: 2026-11-25

口径（ITERATIONS §10「不做：集团 AI 明细」；MEMORY §9 集团视图不读任何记忆）：
- 只出聚合数：按子公司汇总近 30 天的运行数、失败数、降级数、token 与成本；不读对话/提示词/记忆明细
- 与其它集团视图同一防护：owner-definer 安全视图（security_barrier）、视图属主 novacrm_view_owner 只拿列级
  授权、租户过滤写在视图 WHERE（app.tenant_ids 只由服务端计算）+ 纵深防御（租户须在当前集团关系表内）、
  只授 novacrm_group_reader（应用角色只能经 run_group_reader 触达）；每次访问逐次审计
"""
from alembic import op
import sqlalchemy as sa

revision = "f2a8d6c4b9e1"
down_revision = "e7b2c4d9a1f3"
branch_labels = None
depends_on = None

VIEW_OWNER = "novacrm_view_owner"
READER = "novacrm_group_reader"
_TENANT_IDS = "NULLIF(string_to_array(current_setting('app.tenant_ids', true), ','), '{}')::bigint[]"
_GROUP_ID = "NULLIF(current_setting('app.group_id', true), '')::bigint"
AI_FLAGS = ("ff_auto_write", "ff_kill_switch", "ff_memory", "ff_nl2sql", "ff_tools", "ff_local_only")


def _in_group(alias: str) -> str:
    return (f"EXISTS (SELECT 1 FROM sys_tenant_relation gr WHERE gr.group_tenant_id = {_GROUP_ID} "
            f"AND gr.biz_tenant_id = {alias}.tenant_id)")


def upgrade() -> None:
    conn = op.get_bind()
    flag_list = ", ".join(f"'{k}'" for k in AI_FLAGS)
    for tbl, cols in (
        ("agent_runs", "id, tenant_id, agent_id, status, degraded, tokens_in, tokens_out, cost, gmt_create_time, deleted_at"),
        ("sys_feature_flag", "tenant_id, flag_key, enabled"),
    ):
        conn.execute(sa.text(f"GRANT SELECT ({cols}) ON {tbl} TO {VIEW_OWNER}"))
        conn.execute(sa.text(f"DROP POLICY IF EXISTS group_view ON {tbl}"))
        conn.execute(sa.text(f"CREATE POLICY group_view ON {tbl} FOR SELECT TO {VIEW_OWNER} "
                             f"USING (tenant_id = ANY({_TENANT_IDS}))"))
    views = {
        "v_group_ai_usage": f"""
            SELECT r.tenant_id, r.agent_id,
                   count(*)::int AS runs,
                   count(*) FILTER (WHERE r.status = 2)::int AS failed,
                   count(*) FILTER (WHERE r.degraded)::int AS degraded,
                   coalesce(sum(r.tokens_in), 0)::bigint AS tokens_in,
                   coalesce(sum(r.tokens_out), 0)::bigint AS tokens_out,
                   coalesce(sum(r.cost), 0)::float8 AS cost,
                   max(r.gmt_create_time) AS last_run_at
            FROM agent_runs r
            WHERE r.tenant_id = ANY({_TENANT_IDS}) AND {_in_group('r')} AND r.deleted_at IS NULL
              AND r.gmt_create_time > now() - interval '30 days'
            GROUP BY r.tenant_id, r.agent_id""",
        "v_group_ai_flag": f"""
            SELECT f.tenant_id, f.flag_key, f.enabled
            FROM sys_feature_flag f
            WHERE f.tenant_id = ANY({_TENANT_IDS}) AND {_in_group('f')} AND f.flag_key IN ({flag_list})""",
    }
    for name, body in views.items():
        conn.execute(sa.text(f"DROP VIEW IF EXISTS {name}"))
        conn.execute(sa.text(f"CREATE VIEW {name} WITH (security_barrier = true) AS {body}"))
        conn.execute(sa.text(f"ALTER VIEW {name} OWNER TO {VIEW_OWNER}"))
        # 默认权限会把新视图授给应用角色——收回：视图只对 novacrm_group_reader 开放
        conn.execute(sa.text(f"REVOKE ALL ON {name} FROM novacrm_app, PUBLIC"))
        conn.execute(sa.text(f"GRANT SELECT ON {name} TO {READER}"))


def downgrade() -> None:
    conn = op.get_bind()
    for name in ("v_group_ai_usage", "v_group_ai_flag"):
        conn.execute(sa.text(f"DROP VIEW IF EXISTS {name}"))
    for tbl in ("agent_runs", "sys_feature_flag"):
        conn.execute(sa.text(f"DROP POLICY IF EXISTS group_view ON {tbl}"))
