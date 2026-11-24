"""I7 批 4b：记忆地基 + 读写链路载体——agent_memory（AI_MEMORY_DESIGN §4 全量列）

Revision ID: d5f9b3c7a1e2
Revises: c4e8a1f6d2b7
Create Date: 2026-11-24

口径（MEMORY §4 / §3.2 / §8；CONTRACTS §3.6）：
- 一表 + 状态位，只追加 + 失效（〔MM4〕）：新值写新行、旧行置 superseded，禁原地 UPDATE value_text；
  历史 = 本表 status ∈ (superseded, invalidated) 的行（视图 v_agent_memory_history）
- scope_type：1 customer / 2 project / 3 contact / 4 user / 5 tenant（tenant v1 禁 AI 写）
- RLS：tenant_isolation（ENABLE + FORCE，USING/WITH CHECK 双向）
      + **RESTRICTIVE** user scope 策略：scope_type=4 的行仅 owner_mid = app.membership_id 可读
        （「仅本人可见」在数据库层强制；注意是 membership 级而非 user 级——〔MM3〕同一人在 A、B 两家
        子公司各有一条成员关系，以 user_id 为键会开出跨租户通道）
- 向量 vector(1024) + HNSW cosine，依赖数据库级 hnsw.iterative_scan = relaxed_order（过滤条件多，〔MM28〕/N98）
- 约束：uq_mem_multi（同锚点同键同值哈希在 status ∈ (proposed, active) 内唯一）
"""
from alembic import op
import sqlalchemy as sa

revision = "d5f9b3c7a1e2"
down_revision = "c4e8a1f6d2b7"
branch_labels = None
depends_on = None

_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"
_MID = "NULLIF(current_setting('app.membership_id', true), '')::bigint"


def upgrade() -> None:
    conn = op.get_bind()
    op.execute(sa.text("""
        CREATE TABLE agent_memory (
          id                bigint PRIMARY KEY,
          tenant_id         bigint NOT NULL,
          scope_type        smallint NOT NULL,
          anchor_refs       jsonb NOT NULL,
          owner_mid         bigint NULL,
          mem_key           text NOT NULL,
          value_text        text NOT NULL,
          value_hash        char(64) NOT NULL,
          embedding         vector(1024),
          trust_level       smallint NOT NULL,
          confidence        numeric(4,3),
          evidence          jsonb NOT NULL DEFAULT '[]'::jsonb,
          author_agent_id   text NOT NULL,
          on_behalf         text NOT NULL,
          data_class        smallint NOT NULL DEFAULT 2,
          status            smallint NOT NULL,
          pinned            boolean NOT NULL DEFAULT false,
          valid_from        timestamptz NULL,
          valid_to          timestamptz NULL,
          recorded_at       timestamptz NOT NULL,
          superseded_by     bigint NULL,
          expires_at        timestamptz NULL,
          last_used_at      timestamptz NULL,
          use_count         integer NOT NULL DEFAULT 0,
          extractor         jsonb NULL,
          reviewed_by       bigint NULL,
          reviewed_at       timestamptz NULL,
          acl_epoch         bigint NOT NULL DEFAULT 0,
          source_taint      smallint NOT NULL DEFAULT 0,
          obj_principals    text[] NOT NULL DEFAULT '{}',
          rejected_reason  text NULL,
          gmt_create_time   timestamptz NOT NULL DEFAULT now(),
          gmt_modify_time   timestamptz NULL
        )"""))
    op.execute(sa.text(
        "CREATE UNIQUE INDEX uq_mem_multi ON agent_memory (tenant_id, scope_type, (anchor_refs->0), mem_key, value_hash) "
        "WHERE status IN (0, 1)"))
    op.execute(sa.text("CREATE INDEX ix_mem_anchor ON agent_memory USING gin (anchor_refs jsonb_path_ops)"))
    op.execute(sa.text("CREATE INDEX ix_mem_principals ON agent_memory USING gin (obj_principals)"))
    op.execute(sa.text(
        "CREATE INDEX ix_mem_vec ON agent_memory USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 128)"))
    # iterative_scan 为数据库级设置（hnsw.iterative_scan = relaxed_order，知识库已开）：
    # 本机 pgvector 0.8.7 不支持索引级同名参数（实测 unrecognized parameter），与 kb_chunk 同口径
    op.execute(sa.text("CREATE INDEX ix_mem_tenant_key ON agent_memory (tenant_id, mem_key, status)"))

    # RLS：租户隔离 + user scope 限制性策略（两者同时满足才可见）
    op.execute(sa.text("ALTER TABLE agent_memory ENABLE ROW LEVEL SECURITY"))
    op.execute(sa.text("ALTER TABLE agent_memory FORCE ROW LEVEL SECURITY"))
    op.execute(sa.text(f"CREATE POLICY tenant_isolation ON agent_memory USING (tenant_id = {_CTX}) "
                      f"WITH CHECK (tenant_id = {_CTX})"))
    # app.system_job：仅调度器的维护会话（TTL 清理 / 离职清除）显式设置——作业需要更新**其他成员**的
    # 个人记忆行；业务请求会话永不设置该标记
    op.execute(sa.text(
        f"CREATE POLICY memory_user_scope ON agent_memory AS RESTRICTIVE FOR SELECT "
        f"USING (scope_type <> 4 OR owner_mid = {_MID} "
        f"OR NULLIF(current_setting('app.system_job', true), '') = '1')"))

    # 历史视图（只读；替代已废止的 agent_memory_history 表，〔MM4〕）
    op.execute(sa.text(
        "CREATE VIEW v_agent_memory_history AS "
        "SELECT * FROM agent_memory WHERE status IN (2, 3)"))
    op.execute(sa.text("REVOKE ALL ON v_agent_memory_history FROM PUBLIC"))
    op.execute(sa.text("GRANT SELECT ON v_agent_memory_history TO novacrm_app"))

    # 〔MM45〕状态装配截断标记：抽取/判定类调用经网关如实申报（NULL = 不裁决事实的调用，如生成类起草）。
    # 统计口径落在 llm_calls 而非 agent_runs.context：标书抽取等真实会截断状态的路径不产生 agent_runs 行，
    # 按 run 表统计会漏掉唯一真实发生截断的地方（守卫与记忆激活门共用本列，见 infra.llm_gateway）
    op.execute(sa.text("ALTER TABLE llm_calls ADD COLUMN state_truncated boolean NULL"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE llm_calls DROP COLUMN IF EXISTS state_truncated"))
    op.execute(sa.text("DROP VIEW IF EXISTS v_agent_memory_history"))
    op.execute(sa.text("DROP TABLE IF EXISTS agent_memory"))
