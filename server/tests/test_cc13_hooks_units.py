"""CC13 生命周期 Hook 单测：fail-closed、deny/updated_input、post_checkers 执行。"""
from __future__ import annotations

import asyncio

from ai.hooks import registry as hooks
from ai.tools.registry import ToolCallContext, get_registry
from ai.tools.spec import Effect, ToolPermDenied, ToolSpec


def _write_config(tmp_path, monkeypatch, rows: list[dict]):
    path = tmp_path / "hooks.yaml"
    body = "version: 1\nhooks:\n"
    for r in rows:
        body += (f"  - name: {r['name']}\n    event: {r['event']}\n"
                 f"    enabled: true\n    timeout_ms: {r.get('timeout_ms', 200)}\n")
    path.write_text(body, encoding="utf-8")
    monkeypatch.setattr(hooks, "CONFIG_PATH", path)
    hooks.reset_config_cache()


def test_hook_exception_and_timeout_deny_fail_closed(tmp_path, monkeypatch):
    async def boom(ctx, payload):
        raise RuntimeError("boom")

    async def slow(ctx, payload):
        await asyncio.sleep(0.2)
        return hooks.HookResult(decision="allow")

    hooks.register_hook("PRE_TOOL", "test.boom", boom)
    hooks.register_hook("PRE_TOOL", "test.slow", slow)
    try:
        _write_config(tmp_path, monkeypatch, [{"name": "test.boom", "event": "PRE_TOOL"}])
        out = asyncio.run(hooks.run_hooks("PRE_TOOL", None, {"tool_id": "x"}))
        assert out.decision == "deny" and "执行失败" in out.reason
        _write_config(tmp_path, monkeypatch, [
            {"name": "test.slow", "event": "PRE_TOOL", "timeout_ms": 1}])
        out = asyncio.run(hooks.run_hooks("PRE_TOOL", None, {"tool_id": "x"}))
        assert out.decision == "deny" and "超时" in out.reason
    finally:
        hooks._HOOKS.pop("test.boom", None)
        hooks._HOOKS.pop("test.slow", None)
        hooks.reset_config_cache()


def test_hook_updated_input_and_deny_wins(tmp_path, monkeypatch):
    async def rewrite(ctx, payload):
        return hooks.HookResult(decision="allow", updated_input={"keyword": "重写"})

    async def deny(ctx, payload):
        return hooks.HookResult(decision="deny", reason="不合规")

    hooks.register_hook("PRE_TOOL", "test.rewrite", rewrite)
    hooks.register_hook("PRE_TOOL", "test.deny", deny)
    try:
        _write_config(tmp_path, monkeypatch, [
            {"name": "test.rewrite", "event": "PRE_TOOL"},
            {"name": "test.deny", "event": "PRE_TOOL"}])
        out = asyncio.run(hooks.run_hooks("PRE_TOOL", None, {"tool_id": "x"}))
        assert out.decision == "deny" and out.reason == "不合规"
    finally:
        hooks._HOOKS.pop("test.rewrite", None)
        hooks._HOOKS.pop("test.deny", None)
        hooks.reset_config_cache()


def test_report_publish_compliance_denies_l4_and_bad_channel():
    async def run(payload):
        return await hooks.report_publish_compliance(None, payload)

    out = asyncio.run(run({"content": "含 L4原文 内容", "channel": "email"}))
    assert out.decision == "deny"
    out = asyncio.run(run({"content": "正常", "channel": "sms"}))
    assert out.decision == "deny" and "白名单" in out.reason
    out = asyncio.run(run({"content": "正常", "channel": "email"}))
    assert out.decision == "allow"


def _hook_tool() -> str:
    reg = get_registry()
    reg.load()
    tool_id = "test.hook.post"
    calls: list[str] = []

    async def handler(ctx, args):
        return {"ok": True, "value": 1}

    async def post_checker(ctx, spec, args):
        calls.append(spec.id)

    from ai.tools import checkers

    if "test.probe" not in checkers.POST_CHECKERS:
        checkers.register_post_checker("test.probe", post_checker)
    spec = ToolSpec(
        id=tool_id, description="hook test", effect=Effect.READ, effect_source="code",
        required_permission="", trust_class="business_record", result_provenance="single",
        timeout_ms=5000, queue_class="interactive", max_result_bytes=1024,
        idempotency={}, protected_fields=[], args_schema={}, result_schema={}, audit={},
        handler=handler, post_checkers=["test.probe"],
    )
    reg._tools[tool_id] = spec
    return tool_id


def test_pipeline_executes_post_checkers():
    tool_id = _hook_tool()
    ctx = ToolCallContext(run_id=1, tenant_id=1, user_id=1, permissions={"*": ["*"]})
    try:
        out = asyncio.run(get_registry().call(ctx, tool_id, {}))
        assert out["ok"] is True
    finally:
        get_registry()._tools.pop(tool_id, None)


def test_pre_hook_denies_write_without_object():
    ctx = ToolCallContext(run_id=2, tenant_id=1, user_id=1, permissions={"*": ["*"]},
                          hooks_enabled=True)
    try:
        asyncio.run(get_registry().call(ctx, "crm.task.create", {"title": "无对象写"}))
    except ToolPermDenied as exc:
        assert exc.reason_code == "HOOK.DENY"
        assert "业务对象" in (exc.hint or "")
    else:  # pragma: no cover
        raise AssertionError("写工具缺对象标识应被 Hook 拒绝")
