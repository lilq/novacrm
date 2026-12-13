"""AI 域记账表 ORM（Evidence Kernel 落点，BUILD_ARCHITECTURE §5.3）。

归属说明（check_architecture G0-2 边界）：agent_runs / ai_action / ai_eval_gate / llm_calls
是 AI 内核自己的记账/评测账本，不是业务表——AI 写自己的账本不违反
「ai/ 不直接写业务表（只经 Tool → modules）」（§4）；此前放在 modules/ai_support
导致 ai/ 反向 import modules，被 AST 机检正确拦下（2026-11-22 迁回 ai/ 域）。

- agent_runs：一次 AI 运行（TECH §6 权威名；v1 暂合并 llm_calls 的记账列之外字段）
- ai_action：v1 AI 动作账本（ADR-006/019）；kind=plan 在 I5 迁入 ai_plan
- ai_eval_gate：评测门禁结论（run_envelope 钉扎 + 证据等级/基线/豁免；AI_EVAL §5.3/§9.3）
- ai_eval_baseline：已批准基线摘要（权威工件在 Git `ai/evals/baselines/*.json`）
- llm_calls：LLM 调用记账（TECH §6：计费/配额事实源；llm_gateway 每次调用一行）
"""

from datetime import datetime

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, Float, Index, Integer, JSON,
                        SmallInteger, String, Text)
from sqlalchemy.dialects.postgresql import TSVECTOR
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


class AiRunEvent(Base, TenantMixin, AuditMixin):
    """AI run 过程事件（ADR-056 / C-10 契约）：append-only，执行重建的唯一事实源。

    四载体分工（ADR-056）：本表管「run 为什么走到这一步」（replay/恢复/回放/归因）；
    合规取证仍由 sys_audit_log 哈希链独占——本表不建第二套哈希链，靠
    UNIQUE(run_id, seq) + 应用角色仅 INSERT/SELECT 保证完整性与不可篡改。
    payload 只存 digest 与小体量结构化字段（密级正文不进事件，M10 JSON-native 断言在写入入口）。
    """

    __tablename__ = "ai_run_events"
    __table_args__ = (
        # 序列完整性：seq run 内单调递增，并发写兜底
        Index("uq_ai_run_events_run_seq", "run_id", "seq", unique=True),
        Index("ix_ai_run_events_tenant_run", "tenant_id", "run_id", "seq"),
        Index("ix_ai_run_events_trace", "trace_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    run_id: Mapped[int] = mapped_column(BigInteger, nullable=False)  # → agent_runs.id
    parent_run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # D-06 委派链同源
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # v1 闭集见 runlog/events.py
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)  # B-G03 第四处同值


class AiSessionEvent(Base, TenantMixin, AuditMixin):
    """AI 会话事件（HM1，AI_HARNESS_MIGRATION_DESIGN §3.1）：copilot 会话交互史的
    append-only 唯一事实源——LLM 历史从本表纯函数派生（session_fold.derive_messages），
    压缩 = surface replace 遮蔽不删除，fork = 前缀继承。

    与 ai_run_events 分工：run 管执行重建，session 管对话连续性/可回放/可审计。
    会话正文属业务数据允许入库（截断口径 user 4000 / assistant 8000 字符），
    行级 data_class 标记 + RLS；应用角色仅 INSERT/SELECT（权限级 append-only，
    与 ai_run_events 同款）。写入单一咽喉 SessionEventRecorder（check_contracts 断言无旁路）。
    """

    __tablename__ = "ai_session_events"
    __table_args__ = (
        # 唯一键必须含 tenant_id：session_id 是调用方给的短标识，跨租户可同名（2026-12-13 修复）
        Index("uq_ai_session_events_session_seq", "tenant_id", "session_id", "seq", unique=True),
        Index("ix_ai_session_events_tenant_session",
              "tenant_id", "membership_id", "session_id", "seq"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    membership_id: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 会话归属成员
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)  # 会话标识（路由层口径 ≤64）
    seq: Mapped[int] = mapped_column(Integer, nullable=False)  # 会话内单调递增（fork 前缀寻址键）
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # 闭集见 runlog/session_recorder.py
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    data_class: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)  # 行级密级（留存策略输入）
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)


class AiSessionIndex(Base, TenantMixin, AuditMixin):
    """CC9 会话索引（`ai_session_events` 的只读投影，不是第二套账本）。

    - 列表/搜索/标题只读本表；事件表仍是唯一事实源，可随时全量重建；
    - 写入由 SessionEventRecorder 在 append 后 best-effort 投影（失败只告警）；
    - 租户/成员双键 + RLS：会话默认只对本人可见，管理员审计面另走事件表。
    """

    __tablename__ = "ai_session_index"
    __table_args__ = (
        Index("uq_ai_session_index_member_session", "tenant_id", "membership_id", "session_id",
              unique=True),
        Index("ix_ai_session_index_list", "tenant_id", "membership_id", "last_message_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    membership_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tsv: Mapped[str | None] = mapped_column(TSVECTOR, nullable=True)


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
    """评测门禁结论（TECH §6；AI_EVAL §5.3 的落库面，结论永久保留）。

    可索引列冗余 envelope 的关键钉扎值（case_set_sha/grader_sha/baseline_ref/waiver_id/
    evidence_tier），完整 run_envelope 存 `envelope`。证据等级 smoke 只允许 G1（E58）。
    """

    __tablename__ = "ai_eval_gate"
    __table_args__ = (
        Index("ix_ai_eval_gate_gate_time", "gate", "gmt_create_time"),
        Index("ix_ai_eval_gate_case_set", "case_set_sha"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    env: Mapped[str] = mapped_column(String(16), nullable=False)  # dev/staging/prod
    gate: Mapped[str] = mapped_column(String(8), nullable=False)  # G1..G4
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)  # pass/fail/waived/insufficient_evidence
    cases: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    metrics: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    failures: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    envelope: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    case_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    redteam_hits: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # ── 可复现钉扎（AI_EVAL §5.3〔E8〕/〔E22〕）────────────────────────────
    case_set_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    grader_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    baseline_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    waiver_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    evidence_tier: Mapped[str] = mapped_column(String(16), nullable=False, default="production")
    source: Mapped[str | None] = mapped_column(String(128), nullable=True)  # runner/脚本标识
    gate_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AiEvalBaseline(Base):
    """已批准基线（结论摘要；权威工件仍是 Git `ai/evals/baselines/*.json`）。

    G3/G4 必须引用 active 基线；`approved_by ≠ created_by` 的双人签署由 CLI 与审计另行约束。
    """

    __tablename__ = "ai_eval_baseline"
    __table_args__ = (
        Index("ix_ai_eval_baseline_lookup", "env", "gate", "name", "version"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    env: Mapped[str] = mapped_column(String(16), nullable=False)
    gate: Mapped[str] = mapped_column(String(8), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    metrics: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    cases: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    envelope: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    approved_by: Mapped[str] = mapped_column(String(128), nullable=False)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                      default=utcnow)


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
    # HM9（AI_HARNESS_MIGRATION_DESIGN §2.4）流式中断定格：True=客户端断开/已交付中断，
    # 已交付前缀诚实记账；delivered_chars=已交付字符数（成本告知面与真实交付一致）
    interrupted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    delivered_chars: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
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


class AiEvalWaiver(Base):
    """门禁豁免（AI_EVAL §5.2〔E7〕）：双人签署 + 失效期 + 周报计数；红线不可豁免。"""

    __tablename__ = "ai_eval_waiver"
    __table_args__ = (
        Index("uq_ai_eval_waiver_id", "waiver_id", unique=True),
        Index("ix_ai_eval_waiver_lookup", "env", "gate", "active"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    env: Mapped[str] = mapped_column(String(16), nullable=False)
    gate: Mapped[str] = mapped_column(String(8), nullable=False)
    waiver_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    requested_by: Mapped[str] = mapped_column(String(128), nullable=False)
    approved_by: Mapped[str] = mapped_column(String(128), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    scope: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                      default=utcnow)


class AiEvalMetricDaily(Base):
    """评测指标日报（AI_EVAL §6.7/§8.3）：平台 score 的 PG 副本，90 天后仍可举证。"""

    __tablename__ = "ai_eval_metric_daily"
    __table_args__ = (Index("ix_ai_eval_metric_day", "env", "day", "metric"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    env: Mapped[str] = mapped_column(String(16), nullable=False)
    day: Mapped[datetime] = mapped_column(Date, nullable=False)
    metric: Mapped[str] = mapped_column(String(64), nullable=False)
    dimension: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    sample_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                      default=utcnow)


class AiEvalCaseRef(Base):
    """用例映射（AI_EVAL §5.3/§6.4）：case_id ↔ Git blob sha ↔ 平台 dataset item。"""

    __tablename__ = "ai_eval_case_ref"
    __table_args__ = (Index("ix_ai_eval_case_ref_lookup", "env", "case_id", "source"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    env: Mapped[str] = mapped_column(String(16), nullable=False)
    case_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tag: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    git_blob_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    langfuse_dataset: Mapped[str | None] = mapped_column(String(128), nullable=True)
    data_class_max: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    shadow_tenant: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                      default=utcnow)


class AiEvalAnnotation(Base):
    """人工标注动作（AI_EVAL §5.1）：平台队列动作的 PG 留痕；feedback 仍是业务反馈。"""

    __tablename__ = "ai_eval_annotation"
    __table_args__ = (Index("ix_ai_eval_annotation_trace", "trace_id", "gmt_create_time"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    env: Mapped[str] = mapped_column(String(16), nullable=False)
    queue_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    case_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    score: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    annotator: Mapped[str | None] = mapped_column(String(128), nullable=True)
    work_order: Mapped[str | None] = mapped_column(String(64), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                      default=utcnow)


class AiRunnerShadowPair(Base):
    """runner 影子对比（阶段 3.2 / 实施计划 13.1）：legacy 与 pydantic-ai 双跑的一对结果差异。

    **不存 tokens**：两边的 tokens/成本/延时都在 `llm_calls`（`kind='shadow'` 归 platform 池），
    本表只存指针（`legacy_call_id`/`shadow_call_id`）与差异，避免出现第二套成本事实源。
    写入方：`ai/runners/shadow_sink.py`；读取方：G2 成对对比报告与 AI 质量看板。
    """

    __tablename__ = "ai_runner_shadow_pair"
    __table_args__ = (
        Index("ix_shadow_pair_agent", "tenant_id", "agent_id", "gmt_create_time"),
        Index("ix_shadow_pair_verdict", "verdict", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    skill: Mapped[str] = mapped_column(String(64), nullable=False)
    skill_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    legacy_call_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    shadow_call_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    parse_ok_legacy: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    parse_ok_shadow: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    field_diff: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    latency_ms_legacy: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms_shadow: Mapped[int | None] = mapped_column(Integer, nullable=True)
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)  # equal/better/worse/both_failed
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                     default=utcnow)

# CC6 任务计划表在独立模块定义（控制本文件体积棘轮）；此处 re-export 保证 Alembic
# `import ai.ledger` 时元数据完成注册，且既有 `from ai.ledger import AiTaskPlan` 仍可用。
from ai.task_plan_models import AiTaskPlan, AiTaskPlanStep  # noqa: E402,F401
from ai.hooks.models import AiHookConfig  # noqa: E402,F401  （CC13：租户 Hook 配置表注册）
from ai.packages.models import AiPackage, AiPackageInstall, AiPackageVersion  # noqa: E402,F401
from ai.team.models import AiAgentTask, AiAgentTaskEvent  # noqa: E402,F401  （CC16 任务板）
