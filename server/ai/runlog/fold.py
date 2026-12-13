"""折叠：`fold_events(events) -> RunView`——纯函数，无网关、无业务 import（AST 机检）。

这是 prodagent「状态 = 事件折叠」机制的移植（ADR-056）：live 摘要与 replay 重建
走同一折叠，两边永不漂移。shadow 期对账作业用同一函数核对 `agent_runs` 摘要行。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ai.runlog.events import (
    KIND_ARTIFACT_WRITTEN, KIND_DELEGATION, KIND_EVAL_VERDICT, KIND_FANOUT_SETTLE,
    KIND_INTENT_CLASSIFIED, KIND_INTENT_VERIFIED, KIND_LLM_ATTEMPT, KIND_LOOP_BREAK,
    KIND_PLAN_LIFECYCLE, KIND_PROPOSAL_CREATED, KIND_QUESTION_ASKED, KIND_REQUEST_HEADER,
    KIND_RUN_COMPLETED, KIND_RUN_FAILED, KIND_RUN_INTERRUPTED, KIND_RUN_RESUMED,
    KIND_RUN_STARTED, KIND_STATE_DELTA, KIND_STREAM_INTERRUPTED, KIND_TOOL_CALLED,
    KIND_TOOL_RESULT, Event,
)

# 折叠态（RunView.status）——与 agent_runs.status(0-5) 的映射在 reconcile 侧做
STATUS_RUNNING = "running"
STATUS_SUSPENDED = "suspended"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_RETRYING = "retrying"
STATUS_UNKNOWN = "unknown"


@dataclass
class RunView:
    """从事件序列折叠出的 run 全貌（C-10 契约的载体）。"""

    run_id: int
    tenant_id: int
    trace_id: str = ""
    status: str = STATUS_UNKNOWN
    suspend_reason: str | None = None
    resume_count: int = 0
    intents: list[dict] = field(default_factory=list)
    verified: list[dict] = field(default_factory=list)   # 每意图裁决（含 rejected/clarify）
    proposals: list[dict] = field(default_factory=list)  # PROPOSAL_CREATED
    tool_calls: list[dict] = field(default_factory=list)
    tool_results: list[dict] = field(default_factory=list)
    plans: list[dict] = field(default_factory=list)      # PLAN_LIFECYCLE (from→to)
    delegations: list[dict] = field(default_factory=list)
    artifacts: list[dict] = field(default_factory=list)
    eval_verdict: dict | None = None
    deltas: list[dict] = field(default_factory=list)
    # —— v2 诊断区（HM2/HM4/HM5/HM6/HM9）：只进诊断面，永不进派生模型历史 ——
    llm_attempts: list[dict] = field(default_factory=list)   # LLM_ATTEMPT（含失败/重试）
    request_headers: list[dict] = field(default_factory=list)  # REQUEST_HEADER 装配指纹
    stream_interrupts: list[dict] = field(default_factory=list)  # STREAM_INTERRUPTED
    loop_breaks: list[dict] = field(default_factory=list)    # LOOP_BREAK
    fanouts: list[dict] = field(default_factory=list)        # FANOUT_SETTLE
    degraded: bool = False
    started_at: object | None = None
    ended_at: object | None = None
    event_count: int = 0

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id, "tenant_id": self.tenant_id, "trace_id": self.trace_id,
            "status": self.status, "suspend_reason": self.suspend_reason,
            "resume_count": self.resume_count, "intents": self.intents,
            "verified": self.verified, "proposals": self.proposals,
            "tool_calls": self.tool_calls, "tool_results": self.tool_results,
            "plans": self.plans, "delegations": self.delegations,
            "artifacts": self.artifacts, "eval_verdict": self.eval_verdict,
            "deltas": self.deltas,
            "llm_attempts": self.llm_attempts, "request_headers": self.request_headers,
            "stream_interrupts": self.stream_interrupts,
            "loop_breaks": self.loop_breaks, "fanouts": self.fanouts,
            "degraded": self.degraded,
            "started_at": self.started_at, "ended_at": self.ended_at,
            "event_count": self.event_count,
        }


def fold_events(events: list[Event]) -> RunView:
    """事件序列 → RunView。顺序折叠、无副作用；空序列 = unknown。"""
    if not events:
        return RunView(run_id=0, tenant_id=0, status=STATUS_UNKNOWN)

    first = events[0]
    view = RunView(run_id=first.run_id, tenant_id=first.tenant_id,
                   trace_id=first.trace_id, started_at=first.ts)
    view.event_count = len(events)
    last = events[-1]
    view.ended_at = last.ts

    for ev in events:
        p = ev.payload or {}
        if ev.kind == KIND_RUN_STARTED:
            view.status = STATUS_RUNNING
        elif ev.kind == KIND_RUN_INTERRUPTED:
            view.status = STATUS_SUSPENDED
            view.suspend_reason = p.get("reason")
        elif ev.kind == KIND_RUN_RESUMED:
            view.status = STATUS_RUNNING
            view.resume_count += 1
            view.suspend_reason = None
            if p.get("retry"):
                view.status = STATUS_RETRYING
        elif ev.kind == KIND_QUESTION_ASKED:
            # CC7：run 内提问 = 挂起（事件是事实源；回答后由 RUN_RESUMED 回到 running）
            view.status = STATUS_SUSPENDED
            view.suspend_reason = "question"
        elif ev.kind == KIND_RUN_COMPLETED:
            view.status = STATUS_COMPLETED
        elif ev.kind == KIND_RUN_FAILED:
            view.status = STATUS_FAILED
        elif ev.kind == KIND_STATE_DELTA:
            view.deltas.append(p)
            if p.get("status"):
                view.status = str(p["status"])
            if p.get("degraded"):
                view.degraded = True
        elif ev.kind == KIND_INTENT_CLASSIFIED:
            view.intents = list(p.get("intents") or [])
            if p.get("classify_mode") == "keyword_fallback":
                view.degraded = True
        elif ev.kind == KIND_INTENT_VERIFIED:
            view.verified.append(p)
            if p.get("verdict") in ("rejected", "clarify"):
                view.degraded = view.degraded or bool(p.get("fallback"))
        elif ev.kind == KIND_PROPOSAL_CREATED:
            view.proposals.append(p)
        elif ev.kind == KIND_TOOL_CALLED:
            view.tool_calls.append(p)
        elif ev.kind == KIND_TOOL_RESULT:
            view.tool_results.append(p)
        elif ev.kind == KIND_PLAN_LIFECYCLE:
            view.plans.append(p)
        elif ev.kind == KIND_DELEGATION:
            view.delegations.append(p)
        elif ev.kind == KIND_ARTIFACT_WRITTEN:
            view.artifacts.append(p)
        elif ev.kind == KIND_EVAL_VERDICT:
            view.eval_verdict = p
        elif ev.kind == KIND_LLM_ATTEMPT:
            view.llm_attempts.append(p)
            if p.get("outcome") != "ok":
                view.degraded = True
        elif ev.kind == KIND_REQUEST_HEADER:
            view.request_headers.append(p)
        elif ev.kind == KIND_STREAM_INTERRUPTED:
            view.stream_interrupts.append(p)
            view.degraded = True
        elif ev.kind == KIND_LOOP_BREAK:
            view.loop_breaks.append(p)
            view.degraded = True
        elif ev.kind == KIND_FANOUT_SETTLE:
            view.fanouts.append(p)
            if p.get("failed") or p.get("interrupted"):
                view.degraded = True

    return view


def detect_write_ambiguity(events: list[Event]) -> list[dict]:
    """同 run 内并发写歧义检测（方案 M9）：结算期显式失败而非隐式 last-write-wins。

    对齐 prodagent `channels.py:122` AmbiguousWrite 语义：两个 PROPOSAL_CREATED
    指向同一 (target_type, target_id, tool_id) 且均未被打回/拒绝 → 返回歧义对
    （调用方标 degraded + 告警，不静默）。
    """
    seen: dict[tuple, int] = {}
    ambiguous: list[dict] = []
    for ev in events:
        if ev.kind != KIND_PROPOSAL_CREATED:
            continue
        p = ev.payload or {}
        if p.get("outcome") in ("rejected", "clarify", "superseded"):
            continue
        key = (str(p.get("target_type") or ""), str(p.get("target_id") or ""),
               str(p.get("tool_id") or ""))
        if not any(key):
            continue
        if key in seen:
            ambiguous.append({"first_seq": seen[key], "second_seq": ev.seq,
                              "target_type": key[0], "target_id": key[1], "tool_id": key[2]})
        else:
            seen[key] = ev.seq
    return ambiguous


__all__ = ["RunView", "fold_events", "detect_write_ambiguity", "STATUS_COMPLETED", "STATUS_FAILED", "STATUS_RUNNING",
           "STATUS_RETRYING", "STATUS_SUSPENDED", "STATUS_UNKNOWN"]
