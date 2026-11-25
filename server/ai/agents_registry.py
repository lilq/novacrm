"""Agent 注册表加载器（A-03）：`ai/config/agents.yaml` 是名册的唯一事实源。

为什么要这层：名册此前硬编码在 `crm_routes.py`（9 条、无 M0、与代码调用不同源——ADR-042/设计
v2.2 §0.2 记录的症状）。本加载器是「名册 = 注册表生成」的落点；「注册表 = 代码调用」的差集
由 `scripts/check_contracts.py` 机检（skill 引用未登记 agent = 发版失败，SKILLS §7.2 同口径）。
"""
from __future__ import annotations

import functools
from pathlib import Path
from typing import Any

import yaml

_CONFIG = Path(__file__).resolve().parent / "config" / "agents.yaml"

_CONTRACT_VERSION = 1
_REQUIRED_FIELDS = ("id", "name", "status", "first_avail_iteration", "queue_class",
                    "max_effect", "skills", "tools", "route_keys")
_STATUSES = ("active", "planned")
_QUEUE_CLASSES = ("interactive", "standard", "batch")
_EFFECTS = ("READ", "CONFIRM_WRITE", "AUTO_WRITE", "FORBIDDEN")
# AI_DESIGN §8.1 路由键族（13 键；`*.` 前缀是族通配，decision 三键同行算三键）
_ROUTE_KEYS = {
    "router.classify", "*.evaluate", "*.prepare", "chat.assistant", "qa.nl2sql",
    "doc.long", "extract.batch", "embed", "decision.admit", "decision.classify",
    "decision.judge", "rerank", "asr", "vision", "local.only",
}


class AgentRegistryError(RuntimeError):
    """注册表结构非法（G0-6 同口径：未登记/结构错即失败，不给运行期静默降级留口）。"""


@functools.lru_cache(maxsize=1)
def load_agents() -> tuple[dict[str, Any], ...]:
    """读取并校验注册表；返回按文件顺序的 agent 元组（只读，调用方不得修改）。"""
    raw = yaml.safe_load(_CONFIG.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("contract_version") != _CONTRACT_VERSION:
        raise AgentRegistryError(f"agents.yaml contract_version 必须为 {_CONTRACT_VERSION}")
    agents = raw.get("agents")
    if not isinstance(agents, list) or not agents:
        raise AgentRegistryError("agents.yaml: agents 必须为非空列表")

    seen: set[str] = set()
    for a in agents:
        missing = [f for f in _REQUIRED_FIELDS if f not in a]
        if missing:
            raise AgentRegistryError(f"agents.yaml: {a.get('id')} 缺字段 {missing}")
        if a["id"] in seen:
            raise AgentRegistryError(f"agents.yaml: id 重复 {a['id']}")
        seen.add(a["id"])
        if a["status"] not in _STATUSES:
            raise AgentRegistryError(f"agents.yaml: {a['id']} status 非法 {a['status']}")
        if a["queue_class"] not in _QUEUE_CLASSES:
            raise AgentRegistryError(f"agents.yaml: {a['id']} queue_class 非法 {a['queue_class']}")
        if a["max_effect"] not in _EFFECTS:
            raise AgentRegistryError(f"agents.yaml: {a['id']} max_effect 非法 {a['max_effect']}")
        for key in a["route_keys"]:
            if key not in _ROUTE_KEYS:
                raise AgentRegistryError(f"agents.yaml: {a['id']} route_key 未登记 {key}（AI_DESIGN §8.1）")
        # M0 不持写工具（PRD §5.7.7）：注册表层断言，防后续手滑登记
        if a["id"] == "m0_copilot" and a["max_effect"] not in ("READ",):
            raise AgentRegistryError("agents.yaml: m0_copilot.max_effect 必须为 READ（M0 不持写工具）")
    return tuple(agents)


def agent_ids() -> set[str]:
    return {a["id"] for a in load_agents()}


def active_agent_ids() -> set[str]:
    return {a["id"] for a in load_agents() if a["status"] == "active"}
