"""runlog 单测（ADR-056 / 方案 M3·M6·M7·M9·M10）：事件定义、折叠、因果树、裁决门、
记录器三态与歧义检测——全部纯内存（InMemoryRunLog），不依赖 DB/网关。
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from ai.runlog.checks import EventRejected, run_checkers
from ai.runlog.events import (
    KIND_ARTIFACT_WRITTEN, KIND_DELEGATION, KIND_EVAL_VERDICT, KIND_FANOUT_SETTLE,
    KIND_INTENT_CLASSIFIED, KIND_LLM_ATTEMPT, KIND_LOOP_BREAK, KIND_PROPOSAL_CREATED,
    KIND_REQUEST_HEADER, KIND_RUN_COMPLETED, KIND_RUN_FAILED, KIND_RUN_INTERRUPTED,
    KIND_RUN_RESUMED, KIND_RUN_STARTED, KIND_STATE_DELTA, KIND_STREAM_INTERRUPTED,
    EVENT_KINDS, Event, EventPayloadNotJsonNative, assert_json_native,
)
from ai.runlog.fold import STATUS_COMPLETED, detect_write_ambiguity, fold_events
from ai.runlog.recorder import InMemoryRunLog, RunRecorder
from ai.runlog.trace import build_trace

T0 = datetime(2026, 12, 12, 10, 0, 0, tzinfo=UTC)


def _ev(seq: int, kind: str, payload: dict | None = None, run_id: int = 100,
        ts: datetime | None = None) -> Event:
    return Event(seq=seq, run_id=run_id, tenant_id=1, kind=kind, payload=payload or {},
                 trace_id="t-fix", ts=ts or (T0 + timedelta(seconds=seq)))


def _recorder(log: InMemoryRunLog, *, backend: str = "shadow", **kw) -> RunRecorder:
    return RunRecorder(tenant_id=1, run_id=100, trace_id="t-fix", sink=log,
                       backend=backend, **kw)


# ── events（M10 / kind 闭集）───────────────────────────────────────────────

def test_event_kind_closed_set():
    assert len(EVENT_KINDS) == 23  # v3 闭集：v2 20 种 + CC6/CC7 交互面 3 种（PLAN_STEP/QUESTION_*）
    with pytest.raises(ValueError):
        _ev(1, "NOT_A_KIND")


def test_fold_v2_diagnostic_kinds():
    """v2 诊断区（HM2/HM4/HM5/HM6/HM9）：只进 RunView 诊断字段，永不进模型历史面。"""
    events = [
        _ev(1, KIND_RUN_STARTED, {}),
        _ev(2, KIND_REQUEST_HEADER, {"route_key": "router.classify", "tool_schema_set_hash": "abc"}),
        _ev(3, KIND_LLM_ATTEMPT, {"outcome": "retryable_error", "error_class": "rate_limited"}),
        _ev(4, KIND_LLM_ATTEMPT, {"outcome": "ok", "tokens_in": 10, "tokens_out": 5}),
        _ev(5, KIND_LOOP_BREAK, {"tool": "kb.search", "dup_count": 5}),
        _ev(6, KIND_STREAM_INTERRUPTED, {"delivered_chars": 120, "chunks": 8}),
        _ev(7, KIND_FANOUT_SETTLE, {"fanout_id": "f1", "total": 3, "ok": 2, "failed": 1}),
        _ev(8, KIND_RUN_COMPLETED, {}),
    ]
    view = fold_events(events)
    assert len(view.request_headers) == 1 and view.request_headers[0]["route_key"] == "router.classify"
    assert len(view.llm_attempts) == 2
    assert len(view.loop_breaks) == 1 and view.loop_breaks[0]["tool"] == "kb.search"
    assert len(view.stream_interrupts) == 1
    assert len(view.fanouts) == 1 and view.fanouts[0]["failed"] == 1
    assert view.degraded is True  # 任一失败/中断/熔断 → degraded（诚实口径）
    assert view.status == STATUS_COMPLETED


def test_json_native_rejects_silent_repr():
    """M10：Decimal/datetime/set 直接抛 EventPayloadNotJsonNative（拒绝 default=str 兜底）。"""
    from decimal import Decimal

    for bad in ({"amount": Decimal("12.30")}, {"at": T0}, {"tags": {"a", "b"}}):
        with pytest.raises(EventPayloadNotJsonNative):
            assert_json_native(bad)
    with pytest.raises(EventPayloadNotJsonNative):
        Event(seq=1, run_id=100, tenant_id=1, kind=KIND_STATE_DELTA,
              payload={"amount": Decimal("1")}, trace_id="t")
    assert_json_native({"amount": "12.30", "tags": ["a"], "ok": True})  # 显式转换后通过


# ── fold（状态机折叠 / M9 歧义）──────────────────────────────────────────

def test_fold_lifecycle_states():
    events = [
        _ev(1, KIND_RUN_STARTED),
        _ev(2, KIND_INTENT_CLASSIFIED, {"intents": [{"tool_id": "t"}], "classify_mode": "llm"}),
        _ev(3, KIND_PROPOSAL_CREATED, {"tool_id": "t", "outcome": "proposed"}),
        _ev(4, KIND_RUN_COMPLETED),
    ]
    view = fold_events(events)
    assert view.status == "completed"
    assert view.intents and view.proposals
    assert view.event_count == 4
    assert view.started_at is not None and view.ended_at is not None


def test_fold_interrupt_resume_counts():
    events = [
        _ev(1, KIND_RUN_STARTED),
        _ev(2, KIND_RUN_INTERRUPTED, {"reason": "wait_plan"}),
        _ev(3, KIND_RUN_RESUMED, {"resumed_by": "u9"}),
        _ev(4, KIND_RUN_INTERRUPTED, {"reason": "rearm"}),
        _ev(5, KIND_RUN_RESUMED, {"retry": True}),
        _ev(6, KIND_RUN_FAILED, {"error_code": "TOOL.DOWN"}),
    ]
    view = fold_events(events)
    assert view.resume_count == 2
    assert view.status == "failed"
    assert view.suspend_reason is None


def test_fold_keyword_fallback_marks_degraded():
    events = [
        _ev(1, KIND_RUN_STARTED),
        _ev(2, KIND_INTENT_CLASSIFIED, {"classify_mode": "keyword_fallback"}),
        _ev(3, KIND_EVAL_VERDICT, {"ok": False, "needs_human_reason": "x"}),
    ]
    view = fold_events(events)
    assert view.degraded is True
    assert view.eval_verdict and view.eval_verdict["ok"] is False


def test_detect_write_ambiguity_same_target():
    """M9：同 (target, tool) 两个未拒绝提案 → 歧义对；拒绝/澄清不算歧义。"""
    events = [
        _ev(1, KIND_PROPOSAL_CREATED, {"tool_id": "opp.stage", "outcome": "proposed",
                                       "target_type": "crm_opportunity", "target_id": "5"}),
        _ev(2, KIND_PROPOSAL_CREATED, {"tool_id": "opp.stage", "outcome": "proposed",
                                       "target_type": "crm_opportunity", "target_id": "5"}),
        _ev(3, KIND_PROPOSAL_CREATED, {"tool_id": "task.create", "outcome": "proposed",
                                       "target_type": "crm_opportunity", "target_id": "5"}),
        _ev(4, KIND_PROPOSAL_CREATED, {"tool_id": "task.create", "outcome": "rejected",
                                       "target_type": "crm_opportunity", "target_id": "5"}),
    ]
    ambiguous = detect_write_ambiguity(events)
    assert len(ambiguous) == 1
    assert ambiguous[0]["tool_id"] == "opp.stage"
    assert ambiguous[0]["first_seq"] == 1 and ambiguous[0]["second_seq"] == 2


# ── trace（M6）───────────────────────────────────────────────────────────

def test_build_trace_projects_one_to_one_and_delegates():
    child_events = [_ev(1, KIND_RUN_STARTED, run_id=200), _ev(2, KIND_RUN_COMPLETED, run_id=200)]
    events = [
        _ev(1, KIND_RUN_STARTED, ts=T0),
        _ev(2, KIND_DELEGATION, {"child_run_id": 200, "target_agent": "a3_project"},
            ts=T0 + timedelta(seconds=1)),
        _ev(3, KIND_ARTIFACT_WRITTEN, {"uri": "s3://x", "version": 1}, ts=T0 + timedelta(seconds=2)),
    ]
    tree = build_trace(events, children={200: child_events})
    assert tree["span_count"] == 3
    assert [s["kind"] for s in tree["spans"]] == ["RUN_STARTED", "DELEGATION", "ARTIFACT_WRITTEN"]
    delegation = tree["spans"][1]
    assert delegation["duration_ms"] == 1000  # 相邻事件步进
    assert delegation["children"] and len(delegation["children"]) == 2  # 子 run 事件并入


# ── checks（M7 裁决门）───────────────────────────────────────────────────

def test_kill_switch_checker_rejects_proposals():
    rec = _recorder(InMemoryRunLog(), backend="shadow", kill_switch_on=True)
    with pytest.raises(EventRejected):
        run_checkers(rec, KIND_PROPOSAL_CREATED, {})
    run_checkers(rec, KIND_RUN_STARTED, {})  # 非提案/工具类不受止血约束


def test_plain_payload_rejected():
    rec = _recorder(InMemoryRunLog(), backend="shadow")
    with pytest.raises(EventRejected):
        run_checkers(rec, KIND_PROPOSAL_CREATED, {"content_plain": "密级正文"})
    run_checkers(rec, KIND_PROPOSAL_CREATED, {"args_digest": "abcd"})  # digest 形态通过


# ── recorder（三态 / 单一咽喉）───────────────────────────────────────────

def test_recorder_off_writes_nothing():
    log = InMemoryRunLog()
    rec = _recorder(log, backend="off")
    assert asyncio.run(rec.append(KIND_RUN_STARTED, {})) is None
    assert log.events == []


def test_recorder_memory_seq_monotonic_and_replay_folds():
    log = InMemoryRunLog()
    rec = _recorder(log, backend="shadow")
    for kind, payload in [
        (KIND_RUN_STARTED, {}),
        (KIND_INTENT_CLASSIFIED, {"intents": []}),
        (KIND_RUN_COMPLETED, {}),
    ]:
        asyncio.run(rec.append(kind, payload))
    assert [e.seq for e in log.events] == [1, 2, 3]
    view = fold_events(log.for_run(100))  # live 提交与 replay 走同一折叠（ADR-056 决策 2）
    assert view.status == "completed"


def test_recorder_shadow_write_failure_does_not_bubble():
    class _BoomLog:
        async def __call__(self, event):  # noqa: ANN001
            raise RuntimeError("disk gone")

    rec = RunRecorder(tenant_id=1, run_id=1, trace_id="t", sink=_BoomLog(), backend="shadow")
    assert asyncio.run(rec.append(KIND_RUN_STARTED, {})) is None  # shadow：失败只计数
    assert rec.write_failures == 1


def test_recorder_on_write_failure_raises_fail_closed():
    class _BoomLog:
        async def __call__(self, event):  # noqa: ANN001
            raise RuntimeError("disk gone")

    rec = RunRecorder(tenant_id=1, run_id=1, trace_id="t", sink=_BoomLog(), backend="on")
    with pytest.raises(RuntimeError):
        asyncio.run(rec.append(KIND_RUN_STARTED, {}))


def test_recorder_on_rejection_raises_event_rejected():
    """on 态下止血 checker 否决 → EventRejected 冒泡（fail-closed：动作不提交）。"""
    rec = _recorder(InMemoryRunLog(), backend="on", kill_switch_on=True)
    with pytest.raises(EventRejected):
        asyncio.run(rec.append(KIND_PROPOSAL_CREATED, {}))


def test_recorder_rejects_unknown_backend():
    with pytest.raises(ValueError):
        _recorder(InMemoryRunLog(), backend="maybe")


# ── artifacts（M8 指针事件）───────────────────────────────────────────────

def test_store_artifact_versions_strictly_increase():
    """M8：同名工件版本 = 现存最大 + 1（删中间版本不致覆盖）；off 态不落盘不记录。"""
    from ai.runlog.artifacts import fold_artifacts, store_artifact

    log = InMemoryRunLog()
    rec = _recorder(log, backend="shadow")
    stored: list[str] = []

    async def store(name, content, mime):
        stored.append(f"s3://{name}@{len(content)}")
        return stored[-1]

    p1 = asyncio.run(store_artifact(rec, name="分册草稿", content=b"v1", mime="text/plain", store=store))
    p2 = asyncio.run(store_artifact(rec, name="分册草稿", content=b"v2-longer", mime="text/plain", store=store))
    assert p1["version"] == 1 and p2["version"] == 2
    assert p1["uri"] != p2["uri"]
    lib = fold_artifacts(log.events)
    assert [p["version"] for p in lib["分册草稿"]] == [1, 2]

    rec_off = _recorder(InMemoryRunLog(), backend="off")
    assert asyncio.run(store_artifact(rec_off, name="x", content=b"", mime="text/plain", store=store)) is None


# ── resume（M4 恢复语义）─────────────────────────────────────────────────

def _seed_suspended(log: InMemoryRunLog) -> None:
    rec = _recorder(log, backend="shadow")
    asyncio.run(rec.append(KIND_RUN_STARTED, {}))
    asyncio.run(rec.append(KIND_RUN_INTERRUPTED, {"reason": "wait_plan"}))


def test_resume_run_replays_and_appends_resumed():
    """恢复 = replay + 喂值：replay 折叠挂起态 → 落 RUN_RESUMED 事实 → 恢复。"""
    from ai.runlog.resume import ResumeError, resume_run

    log = InMemoryRunLog()
    _seed_suspended(log)
    rec = _recorder(log, backend="shadow")
    rechecked: list[tuple] = []

    async def recheck(view, value):
        rechecked.append((view.status, value["plan_id"]))

    view = asyncio.run(resume_run(_mem_session(), rec, value={"plan_id": "p1", "resumed_by": "u9"},
                                  recheck=recheck))
    assert rechecked == [("suspended", "p1")]
    assert view.resume_count == 1 and view.status == "running"
    assert log.events[-1].kind == KIND_RUN_RESUMED
    assert log.events[-1].payload["refused"] is False


def test_resume_run_refusal_is_recorded_then_raised():
    """重判拒绝：落 RUN_RESUMED(refused=True) 事实后抛出（拒绝也是事实，可回放）。"""
    from ai.runlog.resume import ResumeError, resume_run

    log = InMemoryRunLog()
    _seed_suspended(log)
    rec = _recorder(log, backend="shadow")

    async def recheck(view, value):
        raise ValueError("字段已变更（STALE）")

    with pytest.raises(ResumeError):
        asyncio.run(resume_run(_mem_session(), rec, value={"plan_id": "p1"}, recheck=recheck))
    # resume_run 包装后抛 ResumeError；拒绝事实已落
    assert log.events[-1].kind == KIND_RUN_RESUMED
    assert log.events[-1].payload["refused"] is True


def test_resume_run_rejects_terminal_state():
    from ai.runlog.resume import ResumeError, resume_run

    log = InMemoryRunLog()
    rec = _recorder(log, backend="shadow")
    asyncio.run(rec.append(KIND_RUN_STARTED, {}))
    asyncio.run(rec.append(KIND_RUN_COMPLETED, {}))
    with pytest.raises(ResumeError):
        asyncio.run(resume_run(_mem_session(), rec, value={}))


def _mem_session():
    """resume_run 的 session 仅用于 load_events（内存 sink 形态下不应触发 DB 查询）。"""
    # 内存形态下 RunRecorder._session 为 None → load_events 需要替代路径：
    # 这里通过 recorder._sink 的事件构造等价 session（load_events 检测 sink 优先）。
    return None

