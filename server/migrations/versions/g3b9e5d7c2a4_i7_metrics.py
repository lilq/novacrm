"""I7 观测：平台级指标快照函数 fn_metrics_snapshot()（告警规则的数据源，OPS §4.2）。

Revision ID: g3b9e5d7c2a4
Revises: f2a8d6c4b9e1
Create Date: 2026-11-25

口径（TECH §8 跨租户只有受控通道；本函数是其中之一）：
- 只返回**聚合数**（计数、token 合计、积压量、秒数），不返回任何租户/成员/单据的行或标识——
  不含提示词、对话、记忆正文（ITERATIONS §10「不做：集团 AI 明细」同理适用于平台观测）
- 专用 NOLOGIN 角色 novacrm_metrics_reader 持有函数并独享只读策略 metrics_read；应用角色不是其成员、
  对基表没有任何新增授权，只能经本函数取数（与集团安全视图 / 跨租户写函数同一模式）
- 个人记忆（scope_type=4）受限制性策略保护、不在快照内计数：记忆相关指标均为对象级（scope<>4）口径
"""

from alembic import op
import sqlalchemy as sa

revision = "g3b9e5d7c2a4"
down_revision = "f2a8d6c4b9e1"
branch_labels = None
depends_on = None

ROLE = "novacrm_metrics_reader"

# 表 → 本函数用到的列（列级授权：只给函数体实际读取的列）
COLUMNS = {
    "agent_runs": "id, tenant_id, agent_id, status, gmt_create_time, deleted_at",
    "ai_action": "id, run_id, status, gmt_create_time, deleted_at",
    "llm_calls": "tenant_id, tokens_in, tokens_out, state_truncated, gmt_create_time",
    "domain_events": "id, tenant_id, occurred_at, dispatched_at",
    "rule_job_log": "id, tenant_id, rule_code, result, gmt_create_time, deleted_at",
    "agent_memory": "id, tenant_id, scope_type, status",
    "sys_file": "id, tenant_id, quarantined, deleted_at",
    "sys_feature_flag": "tenant_id, flag_key, enabled",
}

FUNCTION = r"""
CREATE OR REPLACE FUNCTION fn_metrics_snapshot() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
  RETURN (
    SELECT jsonb_build_object(
      -- 各 Agent：近 24 小时运行数 / 失败数；截至最近一次成功之前的连续失败次数
      'agents', coalesce((
        SELECT jsonb_agg(jsonb_build_object('agent_id', x.agent_id, 'runs_24h', x.runs_24h,
                                            'failed_24h', x.failed_24h,
                                            'consecutive_failures', x.consecutive_failures) ORDER BY x.agent_id)
        FROM (
          SELECT r.agent_id,
                 count(*) FILTER (WHERE r.gmt_create_time > now() - interval '24 hours')::int AS runs_24h,
                 count(*) FILTER (WHERE r.gmt_create_time > now() - interval '24 hours' AND r.status = 2)::int AS failed_24h,
                 coalesce(min(r.rn) FILTER (WHERE r.status <> 2) - 1, count(*))::int AS consecutive_failures
          FROM (
            SELECT a.agent_id, a.status, a.gmt_create_time,
                   row_number() OVER (PARTITION BY a.agent_id ORDER BY a.id DESC) AS rn
            FROM agent_runs a
            WHERE a.deleted_at IS NULL AND a.agent_id IS NOT NULL
              AND a.gmt_create_time > now() - interval '7 days'
          ) r
          GROUP BY r.agent_id
        ) x), '[]'::jsonb),
      -- 自动写入与撤销（近 7 天，按 Agent）：撤销率 > 15% 告警的数据源
      'undo', coalesce((
        SELECT jsonb_agg(jsonb_build_object('agent_id', y.agent_id, 'auto_7d', y.auto_7d,
                                            'undone_7d', y.undone_7d) ORDER BY y.agent_id)
        FROM (
          SELECT ar.agent_id, count(*)::int AS auto_7d,
                 count(*) FILTER (WHERE ac.status = 'undone')::int AS undone_7d
          FROM ai_action ac JOIN agent_runs ar ON ar.id = ac.run_id
          WHERE ac.status IN ('auto_applied', 'undone') AND ac.deleted_at IS NULL
            AND ac.gmt_create_time > now() - interval '7 days'
          GROUP BY ar.agent_id
        ) y), '[]'::jsonb),
      -- token 用量：今日 vs 昨日（成本日环比的口径；本地模型金额成本为 0，按 token 计）
      'tokens', jsonb_build_object(
        'today_in', (SELECT coalesce(sum(tokens_in), 0)::bigint FROM llm_calls
                     WHERE gmt_create_time >= date_trunc('day', now())),
        'today_out', (SELECT coalesce(sum(tokens_out), 0)::bigint FROM llm_calls
                      WHERE gmt_create_time >= date_trunc('day', now())),
        'yesterday_in', (SELECT coalesce(sum(tokens_in), 0)::bigint FROM llm_calls
                         WHERE gmt_create_time >= date_trunc('day', now()) - interval '1 day'
                           AND gmt_create_time < date_trunc('day', now())),
        'yesterday_out', (SELECT coalesce(sum(tokens_out), 0)::bigint FROM llm_calls
                          WHERE gmt_create_time >= date_trunc('day', now()) - interval '1 day'
                            AND gmt_create_time < date_trunc('day', now()))),
      -- 状态装配截断占比（〔MM45〕/ OPS〔O68〕）：只统计申报了截断与否的调用
      'truncated', jsonb_build_object(
        'judged_7d', (SELECT count(*)::int FROM llm_calls
                      WHERE state_truncated IS NOT NULL AND gmt_create_time > now() - interval '7 days'),
        'truncated_7d', (SELECT count(*)::int FROM llm_calls
                         WHERE state_truncated AND gmt_create_time > now() - interval '7 days')),
      -- 发件箱积压与最老未派发事件年龄（〔O9〕）
      'outbox', jsonb_build_object(
        'backlog', (SELECT count(*)::int FROM domain_events WHERE dispatched_at IS NULL),
        'oldest_age_s', (SELECT coalesce(extract(epoch FROM now() - min(occurred_at))::bigint, 0)
                         FROM domain_events WHERE dispatched_at IS NULL)),
      -- rules/ 作业：截至最近一次成功之前的连续失败次数（〔O9〕）
      'rules', coalesce((
        SELECT jsonb_agg(jsonb_build_object('rule_code', z.rule_code,
                                            'consecutive_failures', z.consecutive_failures) ORDER BY z.rule_code)
        FROM (
          SELECT j.rule_code,
                 coalesce(min(j.rn) FILTER (WHERE j.result = 'ok') - 1, count(*))::int AS consecutive_failures
          FROM (
            SELECT rule_code, result, row_number() OVER (PARTITION BY rule_code ORDER BY id DESC) AS rn
            FROM rule_job_log
            WHERE gmt_create_time > now() - interval '2 days' AND deleted_at IS NULL
          ) j
          GROUP BY j.rule_code
          HAVING count(*) FILTER (WHERE j.result <> 'ok') > 0
        ) z), '[]'::jsonb),
      -- 记忆存量（对象级口径；个人记忆受限制性策略保护、不在此计数）
      'memory', jsonb_build_object(
        'active', (SELECT count(*)::int FROM agent_memory WHERE scope_type <> 4 AND status = 1),
        'proposed', (SELECT count(*)::int FROM agent_memory WHERE scope_type <> 4 AND status = 0)),
      -- 治理：隔离文件存量 / 处于止血状态的开关数。
      -- 不含「overlay 未经双人复核」：设计允许单管理员租户冷却后自确认（confirmed_by = proposed_by），
      -- 仅凭数据行无法区分它与真正的绕过——该条规则须待 overlay 审计可判别后接入
      'governance', jsonb_build_object(
        'files_quarantined', (SELECT count(*)::int FROM sys_file WHERE quarantined = 1 AND deleted_at IS NULL),
        'kill_switch_on', (SELECT count(*)::int FROM sys_feature_flag
                           WHERE flag_key = 'ff_kill_switch' AND enabled))
    )
  );
END $$;
"""


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN "
        f"CREATE ROLE {ROLE} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS; END IF; END $$"))
    for tbl, cols in COLUMNS.items():
        conn.execute(sa.text(f"GRANT SELECT ({cols}) ON {tbl} TO {ROLE}"))
        # 基表均为 FORCE RLS：函数属主也受行级安全约束，须有属于本角色的只读策略（该角色 NOLOGIN，
        # 未授予应用角色——只能经 fn_metrics_snapshot 触达）
        conn.execute(sa.text(f"DROP POLICY IF EXISTS metrics_read ON {tbl}"))
        conn.execute(sa.text(f"CREATE POLICY metrics_read ON {tbl} FOR SELECT TO {ROLE} USING (true)"))
    conn.execute(sa.text(FUNCTION))
    conn.execute(sa.text(f"ALTER FUNCTION fn_metrics_snapshot() OWNER TO {ROLE}"))
    conn.execute(sa.text("REVOKE ALL ON FUNCTION fn_metrics_snapshot() FROM PUBLIC"))
    conn.execute(sa.text("GRANT EXECUTE ON FUNCTION fn_metrics_snapshot() TO novacrm_app"))


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("DROP FUNCTION IF EXISTS fn_metrics_snapshot()"))
    for tbl in COLUMNS:
        conn.execute(sa.text(f"DROP POLICY IF EXISTS metrics_read ON {tbl}"))
    # 先释放该角色持有的对象与授权（否则 DROP ROLE 因依赖失败），再删角色
    conn.execute(sa.text(f"DROP OWNED BY {ROLE}"))
    conn.execute(sa.text(f"DROP ROLE IF EXISTS {ROLE}"))
