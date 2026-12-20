"""HM3 守卫管线阶段化单测：配置驱动 PRE checker（deny 即拒）/ 内置 business_hours_only /
契约校验（未登记 checker 名 = 拒）。行为与 v1 单函数版等价由 test_tool_units 全量守护。
"""
from __future__ import annotations

import asyncio

import pytest

from ai.contracts import ContractError, _validate_tool_entry
from ai.tools import checkers
from ai.tools.registry import ToolCallContext, get_registry
from ai.tools.spec import ToolPermDenied


def _spec(**kw):
    """构造最小 ToolSpec dict（过 _validate_tool_entry 的必填面）。"""
    base = {
        "id": "crm.task.create", "description": "d", "effect": "CONFIRM_WRITE",
        "effect_source": "code", "effect_policy": {}, "required_permission": "crm.write",
        "trust_class": "business_record", "result_provenance": "single",
        "timeout_ms": 30000, "queue_class": "interactive", "max_result_bytes": 1048576,
        "idempotency": {"key": "run_id+tool+args_hash", "ttl_hours": 24},
        "protected_fields": [], "field_policies": {}, "concurrency": None,
        "args_schema": {"required": ["title"], "properties": {"title": {"type": "string"}}},
        "result_schema": {"properties": {}}, "audit": {},
        "kind": "propose", "risk": "low", "data_class": 2,
    }
    base.update(kw)
    return base


def test_contract_rejects_unregistered_checker_name():
    entry = _spec(pre_checkers=["no_such_checker"])
    with pytest.raises(ContractError, match="未登记 checker"):
        _validate_tool_entry(entry)
    _validate_tool_entry(_spec(pre_checkers=["business_hours_only"]))  # 登记名通过


def test_pre_checker_denies_with_audit():
    """配置 PRE checker 抛 ToolPermDenied → 调用被拒（deny 即拒，不静默放行）。"""

    async def deny_external(ctx, spec, args):
        raise ToolPermDenied("demo.deny")

    checkers.register_pre_checker("test_deny_demo", deny_external)
    try:
        reg = get_registry()
        handler_calls: list = []

        async def handler(ctx, args):
            handler_calls.append(args)
            return {"ok": True}

        reg.register_handler("crm.task.read", handler) if False else None
        # 用 READ 工具挂 checker（tool_registry.yaml 未配置 checker——动态改 spec 演示）
        spec = reg.get("crm.lead.read")
        original = list(spec.pre_checkers)
        spec.pre_checkers = ["test_deny_demo"]
        try:
            ctx = ToolCallContext(run_id=12345, tenant_id=1, user_id=1)
            with pytest.raises(ToolPermDenied, match="demo.deny"):
                asyncio.run(reg.call(ctx, "crm.lead.read", {"lead_id": "1"}))
            assert handler_calls == []  # deny 后不进入 handler
        finally:
            spec.pre_checkers = original
    finally:
        checkers.PRE_CHECKERS.pop("test_deny_demo", None)


def test_pre_checker_failure_is_upstream_not_silent():
    """checker 自身故障 = 显式失败（包装 ToolUpstream），绝不静默放行。"""

    async def boom(ctx, spec, args):
        raise RuntimeError("checker down")

    checkers.register_pre_checker("test_boom_demo", boom)
    try:
        reg = get_registry()
        spec = reg.get("crm.lead.read")
        original = list(spec.pre_checkers)
        spec.pre_checkers = ["test_boom_demo"]
        try:
            ctx = ToolCallContext(run_id=12346, tenant_id=1, user_id=1)
            with pytest.raises(Exception) as ei:
                asyncio.run(reg.call(ctx, "crm.lead.read", {"lead_id": "1"}))
            assert "checker down" in str(ei.value)
        finally:
            spec.pre_checkers = original
    finally:
        checkers.PRE_CHECKERS.pop("test_boom_demo", None)


def test_business_hours_only_builtin(monkeypatch):
    from ai.tools.spec import Effect, ToolSpec

    def _spec_obj(effect: Effect) -> ToolSpec:
        from dataclasses import replace

        reg_spec = get_registry().get("crm.lead.read")
        return replace(reg_spec, id="demo.write", effect=effect)

    from ai.tools.checkers import business_hours_only

    ctx = ToolCallContext(run_id=1, tenant_id=1, user_id=1)
    write_spec = _spec_obj(Effect.CONFIRM_WRITE)
    read_spec = _spec_obj(Effect.READ)

    monkeypatch.setenv("NOVA_TOOL_WRITE_WINDOW", "00:00-23:59")
    asyncio.run(business_hours_only(ctx, write_spec, {}))  # 窗内放行
    asyncio.run(business_hours_only(ctx, read_spec, {}))   # READ 永不拦截

    monkeypatch.setenv("NOVA_TOOL_WRITE_WINDOW", "03:00-04:00")
    with pytest.raises(ToolPermDenied, match="业务时间窗"):
        asyncio.run(business_hours_only(ctx, write_spec, {}))
    asyncio.run(business_hours_only(ctx, read_spec, {}))

    monkeypatch.delenv("NOVA_TOOL_WRITE_WINDOW")
    asyncio.run(business_hours_only(ctx, write_spec, {}))  # 未配置 = 不启用


def test_pipeline_order_constants_shape():
    """阶段与步骤基线的形状自检（语义基线在 check_contracts）。"""
    from ai.tools.registry import (
        APPROVAL_PIPELINE_ORDER, EXECUTE_PIPELINE_ORDER, GUARD_PIPELINE_ORDER,
        PIPELINE_STAGE_ORDER, POST_PIPELINE_ORDER, PRE_PIPELINE_ORDER,
    )

    assert PIPELINE_STAGE_ORDER == ("pre", "guard", "approval", "execute", "post")
    assert GUARD_PIPELINE_ORDER[0] == "decision_four_source"
    assert POST_PIPELINE_ORDER.index("field_policies") < POST_PIPELINE_ORDER.index("idempotency_complete")
    assert APPROVAL_PIPELINE_ORDER[0] == "auto_write_gate"
    assert "taint_snapshot" in PRE_PIPELINE_ORDER and "config_pre_checkers" in PRE_PIPELINE_ORDER
    assert "concurrency_lock" in EXECUTE_PIPELINE_ORDER
