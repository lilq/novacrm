"""CC2 工具结果治理单测（无网络；S3 用 monkeypatch 替换）。"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from ai.runners import result_governor as rg
from ai.runners.multi_step import (
    CLEARED_TOOL_RESULT, _clear_old_tool_results, _fill_missing_tool_results,
)
from ai.tools.registry import ToolCallContext, ToolPermDenied


def test_small_result_passthrough():
    out = rg.govern("kb.search", {"hits": [1, 2]}, tenant_id=1, run_id=2)
    assert out == {"hits": [1, 2]}


def test_large_result_spills_and_keeps_structured_summary(monkeypatch):
    calls: list[tuple] = []

    def fake_put(tenant_id, object_id, raw, purpose="", original_name=""):
        calls.append((tenant_id, object_id, len(raw), purpose, original_name))
        return f"tool-results/{tenant_id}/{object_id}", "a" * 64

    monkeypatch.setattr(rg, "put_object", fake_put)
    big = {"hits": [{"id": i, "text": "x" * 100} for i in range(100)], "next_cursor": "c1"}
    out = rg.govern("kb.search", big, tenant_id=7, run_id=9)
    assert out["truncated"] is True
    assert out["file_ref"].startswith("tool-results/7/")
    assert out["chars"] > 4000
    assert out["summary"]["next_cursor"] == "c1"
    assert len(out["summary"]["hits"]) == 5
    assert calls and calls[0][3] == "tool-results"


def test_spill_failure_is_explicit(monkeypatch):
    def boom(*_a, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr(rg, "put_object", boom)
    out = rg.govern("sql.ro_query", {"rows": ["x" * 6000]}, tenant_id=1, run_id=2)
    assert out["truncated"] is True
    assert "spill_error" in out and "disk full" in out["spill_error"]


def test_fill_missing_tool_results_and_ttl_clear():
    messages = [
        {"role": "assistant", "content": None, "tool_calls": [{"id": "c1"}]},
        {"role": "tool", "tool_call_id": "c1", "content": "{}"},
        {"role": "tool", "tool_call_id": "c2", "content": "{}"},
    ]
    _fill_missing_tool_results(messages, {"c2", "c3"})
    assert messages[-1]["tool_call_id"] == "c3"
    assert json.loads(messages[-1]["content"])["code"] == "RUN.INTERRUPTED"

    msgs = [{"role": "tool", "tool_call_id": "old", "content": "x"},
            {"role": "tool", "tool_call_id": "new", "content": "y"}]
    _clear_old_tool_results(msgs, {"old": 1, "new": 9}, current_turn=10, ttl=6)
    assert msgs[0]["content"] == CLEARED_TOOL_RESULT
    assert msgs[1]["content"] == "y"


def test_artifact_get_tenant_isolation(tmp_path, monkeypatch):
    from api.tool_handlers_meta import artifact_get

    settings = SimpleNamespace(upload_dir=str(tmp_path), large_results_dir=str(tmp_path / "large"))
    (tmp_path / "1").mkdir()
    (tmp_path / "1" / "x.json").write_text('{"ok":true}', encoding="utf-8")
    (tmp_path / "2").mkdir()
    (tmp_path / "2" / "y.json").write_text('{"secret":true}', encoding="utf-8")
    monkeypatch.setattr("infra.config.get_settings", lambda: settings)

    ctx = ToolCallContext(run_id=1, tenant_id=1, user_id=1)
    out = asyncio.run(artifact_get(ctx, {"file_ref": f"local:{tmp_path}/1/x.json"}))
    assert out["content"] == '{"ok":true}'

    with pytest.raises(ToolPermDenied):
        asyncio.run(artifact_get(ctx, {"file_ref": f"local:{tmp_path}/2/y.json"}))
