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

from sqlalchemy import BigInteger, DateTime, Index, JSON, SmallInteger, String, Text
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
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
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
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tokens_in: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    first_token_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    call_data_class: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True, default=utcnow)
