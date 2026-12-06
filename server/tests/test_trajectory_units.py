"""V3-P0-4 轨迹聚合纯函数单测（不依赖 DB / 模型）。"""
from types import SimpleNamespace

from api.routes.ai_gov import _aggregate_trajectory, _step_ok


def _run(**kw):
    base = dict(id=1, turns=1, latency_ms=100, tool_calls=[], degraded=False, status=1,
                skill="lead.evaluate", agent_id="a1_lead", error=None,
                degrade_reason=None, trace_id="t1", gmt_create_time="2026-12-06T00:00:00Z")
    base.update(kw)
    return SimpleNamespace(**base)


def test_step_ok_defaults_true_for_legacy_rows():
    assert _step_ok({}) is True
    assert _step_ok({"ok": True}) is True
    assert _step_ok({"ok": False}) is False


def test_aggregate_mixed_runs():
    rows = [
        _run(id=1, turns=2, latency_ms=200, trace_id="t1", tool_calls=[
            {"tool": "llm.evaluate", "ok": True},
            {"tool": "kb.search", "ok": False, "error": "timeout"},
        ]),
        _run(id=2, turns=1, latency_ms=400, trace_id=None, degraded=True,
             status=2, error="LLM unavailable", tool_calls=[]),
    ]
    out = _aggregate_trajectory(rows, days=7)
    assert out["runs"] == 2
    assert out["turns_avg"] == 1.5
    assert out["tool_calls"] == {"total": 2, "ok": 1, "failed": 1, "success_rate": 0.5}
    assert out["degraded_rate"] == 0.5
    assert out["evidence_coverage"] == 0.5
    assert out["trace_consistency"] == 0.5
    assert out["latency_p95_ms"] == 400
    # 失败聚合：kb.search timeout 与整次降级各一条
    assert {f["error"] for f in out["top_failures"]} == {"timeout", "LLM unavailable"}
    assert len(out["recent_failures"]) == 1
    assert out["recent_failures"][0]["run_id"] == "2"


def test_aggregate_empty_window_is_explicit():
    out = _aggregate_trajectory([], days=7)
    assert out["runs"] == 0
    assert out["tool_calls"]["success_rate"] is None
    assert out["degraded_rate"] is None
    assert out["latency_p95_ms"] is None
