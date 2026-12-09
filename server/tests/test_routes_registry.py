"""模型路由注册表单测（A-04）：路由键闭集 / requires⊆capabilities / dev 不进 prod / ctx_window 参与预算。"""
from __future__ import annotations

import pytest

from ai.routes_registry import (
    CAPABILITIES,
    ROUTE_KEYS,
    RouteError,
    ctx_window_for,
    load_routes,
    resolve_route,
)


def test_route_keys_closed_vocabulary():
    """路由表必须覆盖 AI_DESIGN §8.1 的 13 键族（15 个键名），且不发明新键。"""
    routes = load_routes()
    keys = {r["route_key"] for r in routes}
    assert keys == set(ROUTE_KEYS), f"路由表与键族闭集不一致：{keys ^ set(ROUTE_KEYS)}"


def test_resolve_route_returns_active_endpoint_with_capabilities():
    """dev 环境：*.evaluate 解析到开发档端点；能力满足 requires。"""
    ep = resolve_route("*.evaluate")
    assert ep["endpoint_id"] == "ep_qwen4_a3b_local_dev"  # 2026-12-09 开发档切 Qwen4-35B-A3B（选型方案 §7.4）
    assert set(["chat", "structured_json"]) <= set(ep["capabilities"])
    assert int(ep["ctx_window"]) == 262144   # 256K（选型方案 §5.3）


def test_resolve_route_unknown_key_rejected():
    """运行期临场发明路由键 = 拒（〔AI54〕注①）。"""
    with pytest.raises(RouteError):
        resolve_route("chat.super")


def test_resolve_route_no_available_endpoint(monkeypatch):
    """候选全灭（serving 不匹配）→ RouteError fail-closed，不静默换档。"""
    with pytest.raises(RouteError):
        resolve_route("qa.nl2sql", serving="cloud")  # 当前唯一候选 serving=local


def test_dev_endpoint_rejected_in_prod(monkeypatch):
    """NOVA_ENV=prod：dev 候选解析即拒（ADR-011：开发档证据 ≠ 生产证据）。"""
    monkeypatch.setenv("NOVA_ENV", "prod")
    with pytest.raises(RouteError):
        resolve_route("*.evaluate")


def test_ctx_window_from_route_not_hardcoded():
    """装配预算基数来自路由端点 ctx_window（〔AI78〕约束 3；capture/copilot 硬编码已废除）。"""
    assert ctx_window_for("*.evaluate") == 262144
    assert ctx_window_for("doc.long") == 262144


def test_capabilities_vocabulary_shared():
    """能力词表闭集：路由 requires 与端点登记共用一套（无同义词漂移）。"""
    assert CAPABILITIES == frozenset({
        "chat", "streaming", "structured_json", "tool_calling", "long_ctx",
        "embed", "rerank", "vision", "asr", "decision",
    })


def test_gateway_requires_route_key_or_endpoint_id():
    """网关契约：route_key 与 endpoint_id 二选一——业务代码不得再传端点常量。"""
    import asyncio

    import pytest as _pytest
    from infra.llm_gateway import chat_completion
    from ai.contracts import ContractError

    async def _call():
        await chat_completion(tenant_id=0, system="s", user_content="u")

    with _pytest.raises(ContractError):
        asyncio.run(_call())
