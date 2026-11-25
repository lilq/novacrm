"""模型路由注册表（A-04）：`ai/config/model_routes.yaml` 是端点选择的唯一入口。

为什么要这层：此前 9 处模块级端点常量直连端点——无按子任务选档、无成本归因维度、
无降级链（设计 v2.2 P0-5）。本加载器把「路由键 → 能力需求 → 候选端点」变成可机检的登记：
- requires ⊆ capabilities（CI 静态断言 + 运行期解析双检，〔AI78〕约束 1）；
- kind=dev 端点在 prod 环境解析即拒（ADR-011：开发档证据 ≠ 生产证据，〔O72〕同口径）；
- ctx_window 经解析结果暴露给装配层（capture/copilot 的硬编码 32768 废除，〔AI78〕约束 3）。
"""
from __future__ import annotations

import functools
import os
from pathlib import Path
from typing import Any

import yaml

from .contracts import ContractError, load_endpoints

_CONFIG = Path(__file__).resolve().parent / "config" / "model_routes.yaml"

_CONTRACT_VERSION = 1
# AI_DESIGN §8.1 路由键族（闭集；运行期禁止临场发明）
ROUTE_KEYS = frozenset({
    "router.classify", "*.evaluate", "*.prepare", "chat.assistant", "qa.nl2sql",
    "doc.long", "extract.batch", "embed", "decision.admit", "decision.classify",
    "decision.judge", "rerank", "asr", "vision", "local.only",
})
# 能力词表（端点登记与路由 requires 共用）
CAPABILITIES = frozenset({
    "chat", "streaming", "structured_json", "tool_calling", "long_ctx",
    "embed", "rerank", "vision", "asr", "decision",
})


class RouteError(ContractError):
    """路由解析失败（未登记键 / 无可用端点 / 能力不满足 / dev 进 prod）。"""


@functools.lru_cache(maxsize=1)
def load_routes() -> tuple[dict[str, Any], ...]:
    """读取并校验路由表；返回按文件顺序的 route 元组（只读）。"""
    raw = yaml.safe_load(_CONFIG.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("contract_version") != _CONTRACT_VERSION:
        raise RouteError(f"model_routes.yaml contract_version 必须为 {_CONTRACT_VERSION}")
    routes = raw.get("routes")
    if not isinstance(routes, list) or not routes:
        raise RouteError("model_routes.yaml: routes 必须为非空列表")
    seen: set[str] = set()
    for r in routes:
        key = r.get("route_key")
        if key not in ROUTE_KEYS:
            raise RouteError(f"model_routes.yaml: route_key 未登记 {key}（AI_DESIGN §8.1 闭集）")
        if key in seen:
            raise RouteError(f"model_routes.yaml: route_key 重复 {key}")
        seen.add(key)
        bad_req = set(r.get("requires") or []) - CAPABILITIES
        if bad_req:
            raise RouteError(f"model_routes.yaml: {key} requires 含未知能力 {sorted(bad_req)}")
        if not isinstance(r.get("candidates"), list):
            raise RouteError(f"model_routes.yaml: {key} candidates 必须为列表（可为空）")
    return tuple(routes)


def resolve_route(route_key: str, *, serving: str | None = None) -> dict[str, Any]:
    """路由键 → 端点登记项（选择器：已登记 ∧ status=active ∧ serving ∧ 能力满足，按序取首个）。

    serving：调用方的 serving 要求（如 local_only 租户的 local）——候选逐一匹配，
    无匹配即 RouteError（fail-closed，不静默换档）。
    """
    route = next((r for r in load_routes() if r["route_key"] == route_key), None)
    if route is None:
        raise RouteError(f"未登记的路由键 {route_key}（运行期禁止临场发明，AI_DESIGN §8.1）")

    endpoints = {e["endpoint_id"]: e for e in load_endpoints()}
    allow_dev = os.environ.get("NOVA_ENV", "dev") != "prod"
    for cid in route["candidates"]:
        ep = endpoints.get(cid)
        if ep is None:
            continue  # 未登记端点：跳过该候选（登记表与路由表不同步时降级到下一候选）
        if ep.get("kind") == "dev" and not allow_dev:
            raise RouteError(f"路由 {route_key}：候选 {cid} 为 kind=dev，prod 环境禁入路由（ADR-011）")
        if ep.get("status") and ep["status"] != "active":
            continue
        if serving is not None and ep.get("serving") != serving:
            continue
        missing = set(route.get("requires") or []) - set(ep.get("capabilities") or [])
        if missing:
            continue  # 能力不足：不伪造满足（〔AI78〕约束 1），交给下一候选
        return ep
    raise RouteError(
        f"路由 {route_key} 无可用端点（候选 {route['candidates']}；"
        f"serving={serving}；当前登记 {sorted(endpoints)}）")


def ctx_window_for(route_key: str) -> int:
    """路由端点的上下文窗口——CAC 装配预算基数的唯一来源（〔AI78〕约束 3：换端点即重算预算）。"""
    return int(resolve_route(route_key)["ctx_window"])
