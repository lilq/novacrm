"""AI 域与协作域骨架（TECH §6）：I0 只落空骨架表 + 契约列口径，不承载任何 AI 逻辑。

- agent_runs / ai_action / ai_eval_gate 为 BUILD_ARCHITECTURE §6 v1 核心 19 表成员
- domain_events 事务性 outbox（TECH 〔T20〕）：业务写入与事件同事务落库，rules/ 与 AI 触发器消费
- rule_job_log：rules/ 执行留痕（TECH §6）
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, JSON, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin, utcnow


class AgentRun(Base, TenantMixin, AuditMixin):
    """一次 AI 运行（TECH §6 权威名；I0 空骨架，I1 起按 run_envelope 契约写入）。"""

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


class DomainEvent(Base):
    """事务性 outbox（TECH 〔T20〕）：业务写入与事件同事务落库；dispatcher 轮询投递，消费方按 id 幂等。"""

    __tablename__ = "domain_events"
    __table_args__ = (Index("ix_domain_events_dispatch", "dispatched_at", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    actor: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_type: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    payload_ref: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class RuleJobLog(Base, TenantMixin, AuditMixin):
    """rules/ 执行留痕（TECH §6）：供「为什么被回收/为什么自动推进」追溯。"""

    __tablename__ = "rule_job_log"
    __table_args__ = (Index("ix_rule_job_time", "tenant_id", "rule_code", "gmt_create_time"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    rule_code: Mapped[str] = mapped_column(String(128), nullable=False)
    target_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=True)
    result: Mapped[str] = mapped_column(String(32), nullable=False, default="ok")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

class LlmCall(Base):
    """LLM 调用记账（TECH §6：计费/配额事实源；每次经 llm_gateway 的调用一行）。"""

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
