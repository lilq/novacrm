"""AI 域记账表 ORM（Evidence Kernel 落点，BUILD_ARCHITECTURE §5.3）。

归属说明（check_architecture G0-2 边界）：agent_runs / ai_action / ai_eval_gate / llm_calls
是 AI 内核自己的记账/评测账本，不是业务表——AI 写自己的账本不违反
「ai/ 不直接写业务表（只经 Tool → modules）」（§4）；此前放在 modules/ai_support
导致 ai/ 反向 import modules，被 AST 机检正确拦下（2026-11-22 迁回 ai/ 域）。

- agent_runs：一次 AI 运行（TECH §6 权威名；v1 暂合并 llm_calls 的记账列之外字段）
- ai_action：v1 AI 动作账本（ADR-006/019）；kind=plan 在 I5 迁入 ai_plan
- ai_eval_gate：轻量评测落库（TECH §6 ai_eval_gate 字段子集）
- llm_calls：LLM 调用记账（TECH §6：计费/配额事实源；llm_gateway 每次调用一行）
"""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Index, JSON, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin, utcnow


class AgentRun(Base, TenantMixin, AuditMixin):
    """一次 AI 运行（TECH §6 权威名；I1 起按 run_envelope 契约写入）。"""

    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("ix_agent_runs_agent_skill", "tenant_id", "agent_id", "skill_version"),
        Index("ix_agent_runs_time", "tenant_id", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    skill: Mapped[str | None] = mapped_column(String(128), nullable=True)
    skill_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    trigger: Mapped[str | None] = mapped_column(String(64), nullable=True)
    on_behalf: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # membership_id 或 system_proxy
    as_agent: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    taint: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    queue_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)  # 0运行/1成功/2失败/3打回/4挂起/5已隔离中止
    turns: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    tool_calls: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)  # B-G03 三处同值
    parent_run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)  # D-06 委派链
    origin: Mapped[str] = mapped_column(String(16), nullable=False, default="user")  # user / agent（深度≤1）
    tokens_in: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cost: Mapped[float | None] = mapped_column(nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    endpoint_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    degraded: Mapped[bool] = mapped_column(nullable=False, default=False)
    degrade_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    first_token_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    context: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # v1 合并 ai_run_context（I8 拆独立表）


class AiAction(Base, TenantMixin, AuditMixin):
    """v1 AI 动作账本（ADR-006/019）：I0 空骨架；kind=plan 在 I5 迁入 ai_plan。

    base_field_versions 从 I0 起预留（TECH 〔T21〕字段级 stale，ARCHITECTURE §5.3）。
    """

    __tablename__ = "ai_action"
    __table_args__ = (Index("ix_ai_action_status", "tenant_id", "status"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # capture/plan/draft/task/query
    target_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    diff: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="proposed")  # proposed/confirmed/rejected/expired/executed/failed
    proposed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    confirmed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    base_field_versions: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    undo_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AiEvalGate(Base):
    """轻量评测落库（TECH §6 ai_eval_gate 字段子集；I8 补 case_set_sha/baseline_ref/waiver_id 等）。"""

    __tablename__ = "ai_eval_gate"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    env: Mapped[str] = mapped_column(String(16), nullable=False)  # dev/staging/prod
    gate: Mapped[str] = mapped_column(String(8), nullable=False)  # G1..G4
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)  # pass/fail/waived
    cases: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    metrics: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    failures: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    envelope: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    case_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    redteam_hits: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LlmCall(Base):
    """LLM 调用记账（TECH §6：计费/配额事实源；每次经 llm_gateway 的调用一行）。

    run_id 与 agent_runs.id 同值（一次 run 的每次模型调用可归因到 run——2026-11-22 修复：
    此前 gateway 与 capture 各自 new_id，两表永远 join 不上，对账口径断裂）。
    """

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="business")  # business/eval/ingest/judge
    cost_pool: Mapped[str] = mapped_column(String(16), nullable=False, default="tenant")  # tenant/platform
    endpoint_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    route_key: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)  # A-04 路由键（子任务成本归因维度）
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)  # B-G03 三处同值
    parent_run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)  # D-06 委派链
    origin: Mapped[str] = mapped_column(String(16), nullable=False, default="user")  # user / agent（深度≤1）
    # B-W04〔O29〕折算快照：tokens×当期系数 与 rate_version 逐调用落列——系数调整不影响历史对账
    cost_num: Mapped[float | None] = mapped_column(nullable=True)
    rate_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tokens_in: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    first_token_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    call_data_class: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)
    # 〔MM45〕抽取/判定类调用的状态是否被静默裁过：True 裁过 / False 完整 / NULL 不裁决事实（生成类起草）
    state_truncated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # AI_DESIGN §8.3：降级不是异常路径，必须单独度量——fallback 生效的调用落 degraded 与原因
    degraded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    degraded_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True, default=utcnow)


class AiPlan(Base, TenantMixin, AuditMixin):
    """AI Plan 账本（I5；TECH §6 `plan` 施工别名，ADR-012/019；kind=plan 单轨迁入不双写）。

    v1 落 8 态：pending/accepted/modified/rejected/expired/stale/executed/execution_failed
    （blocked/superseded 随 I8 治理台）。expires_at=24h；base_field_versions 承载字段级 stale
    〔T21〕；confirmed_by ≠ creator_id（maker-checker，单管理员租户走 24h 冷却）。
    op 权威清单 = AI_DESIGN §3.5 16 项（tools§7 记 14 项，以 16 为准）。
    """

    __tablename__ = "ai_plan"
    __table_args__ = (
        Index("ix_ai_plan_status", "tenant_id", "status"),
        Index("ix_ai_plan_target", "tenant_id", "target_type", "target_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    on_behalf: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    op: Mapped[str] = mapped_column(String(64), nullable=False)  # AI_DESIGN §3.5 16 项
    target_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    diff: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    base_field_versions: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    taint: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    skill_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content_manifest_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    confirmed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    undo_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AiObservedAction(Base):
    """observe 影子档（GATE-2 G2-1）：判定链全跑、写只落此表零副作用。

    机检证据源：按 (tenant, agent, skill) 聚合 first/last/count 判窗口达成
    （默认 7 天或 ≥200 次触发）；未跑满窗口的档位在配置 L1 时被拒并留痕。
    """

    __tablename__ = "ai_observed_action"
    __table_args__ = (Index("ix_observed_skill", "tenant_id", "agent_id", "skill"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    skill: Mapped[str | None] = mapped_column(String(128), nullable=True)
    skill_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    op: Mapped[str] = mapped_column(String(64), nullable=False)
    intended_effect: Mapped[str] = mapped_column(String(32), nullable=False)
    effect_decided: Mapped[str | None] = mapped_column(String(32), nullable=True)
    intended_tool: Mapped[str | None] = mapped_column(String(64), nullable=True)
    args_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    args_sample: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    would_require_plan: Mapped[bool] = mapped_column(nullable=False, default=True)
    denied_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    overlay_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AiAgentOverlay(Base):
    """自治 overlay（GATE-2 G2-2）：(tenant, agent, skill) 三键粒度，六键白名单只降不升。

    六键 = {disable, max_effect, autonomy, tighten, context_vars, locale}；租户只可下调。
    state=pending_confirm 时需第二位管理员确认（confirmed_by ≠ proposed_by，〔R46〕）；
    单管理员租户 cooling_until=now+24h（冷静期/公示简化版）。
    """

    __tablename__ = "ai_agent_overlay"
    __table_args__ = (Index("ix_overlay_agent_skill", "tenant_id", "agent_id", "skill"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    skill: Mapped[str | None] = mapped_column(String(128), nullable=True)  # NULL=agent 级
    overlay: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_confirm")
    proposed_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    confirmed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cooling_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    gmt_modify_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
