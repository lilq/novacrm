"""契约冻结加载与校验（GATE-0；BUILD_CONTRACTS §1，ADR-023）。

- 8 项契约以 YAML + 代码 schema 定死字段名与语义；未知键报错（fail-closed）
- contract_version 变更必须有递增与兼容说明（TECH §1.4 判据；CI 断言见 scripts/check_contracts.py）
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).resolve().parent / "config"

# Effect 权威枚举（TOOLS §3.2）：禁止私扩，无 SUGGEST
EFFECTS = ("READ", "AUTO_WRITE", "CONFIRM_WRITE", "FORBIDDEN")
EFFECT_ORDER = {"READ": 0, "AUTO_WRITE": 1, "CONFIRM_WRITE": 2, "FORBIDDEN": 3}
STRENGTHS = ("explicit", "inferred", "not_admitted")


class ContractError(Exception):
    """契约违反（未知键/缺字段/枚举非法）一律抛错，不做静默降级。"""


@dataclass
class GlobalForbidden:
    contract_version: int
    ops: list[str] = field(default_factory=list)
    forbid_effects: list[str] = field(default_factory=list)
    config_overridable: bool = False


def _load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ContractError(f"{path.name}: 顶层必须是映射")
    return data


def _reject_unknown_keys(data: dict, allowed: set[str], name: str) -> None:
    unknown = set(data.keys()) - allowed
    if unknown:
        raise ContractError(f"{name}: 未知键 {sorted(unknown)}（fail-closed，禁静默忽略）")


@lru_cache
def load_global_forbidden() -> GlobalForbidden:
    """G0-3：人工把关清单。先于任何工具注册生效（I0）。"""
    data = _load_yaml(CONFIG_DIR / "global_forbidden.yaml")
    _reject_unknown_keys(
        data,
        {"contract_version", "ops", "forbid_effects", "config_overridable"},
        "global_forbidden.yaml",
    )
    if not data["ops"]:
        raise ContractError("global_forbidden.yaml: ops 不可为空（G0-3 要求 10 项）")
    return GlobalForbidden(
        contract_version=int(data["contract_version"]),
        ops=list(data["ops"]),
        forbid_effects=list(data.get("forbid_effects", ["AUTO_WRITE", "CONFIRM_WRITE"])),
        config_overridable=bool(data.get("config_overridable", False)),
    )


@lru_cache
def load_endpoints() -> list[dict]:
    """G0-6：模型端点登记表。请求未登记 endpoint_id 即拒；kind=dev 不进路由与 fallback。

    生产配置 = model_endpoints.yaml（禁 kind=dev，〔O72〕发布扫描对象）；
    NOVA_ENV != prod 时合并 model_endpoints.dev.yaml（开发档，ADR-011：dev 结果只作 smoke 级）。
    """
    data = _load_yaml(CONFIG_DIR / "model_endpoints.yaml")
    _reject_unknown_keys(data, {"contract_version", "endpoints"}, "model_endpoints.yaml")
    allowed = {
        "endpoint_id", "kind", "provider", "ctx_window", "out_max", "capabilities",
        "serving", "data_policy_fit", "status", "weight_revision", "sha256", "max_concurrency",
        "model", "base_url",  # 开发档：GGUF 权重路径 / OpenAI 兼容 base_url（I8 落 ai_model_endpoint 表）
        "api_key_env",  # 多云端点：各端点独立密钥环境变量名（缺省回退 NOVA_LLM_CLOUD_KEY/LOCAL_KEY）
        # A-04〔AI78〕能力面：streaming/structured_json/tool_calling/first_token_p95_ms/
        # data_class_max/tier/byok——capabilities 消费者（路由解析）落地后不再是死字段
        "streaming", "structured_json", "tool_calling", "first_token_p95_ms",
        "data_class_max", "tier", "byok",
    }
    out = []
    for ep in data.get("endpoints", []):
        _reject_unknown_keys(ep, allowed, "model_endpoints.yaml")
        if not ep.get("endpoint_id"):
            raise ContractError("model_endpoints.yaml: endpoint_id 必填")
        if ep.get("ctx_window") is None:  # NOT NULL（C-04）
            raise ContractError(f"model_endpoints.yaml: {ep['endpoint_id']} ctx_window NOT NULL")
        if ep.get("kind") == "dev":  # 生产路由配置禁 dev 端点（双保险，扫描另见 check_manifest）
            raise ContractError(f"model_endpoints.yaml: {ep['endpoint_id']} kind=dev 禁入生产配置（〔O72〕）")
        out.append(ep)

    # 开发档合并加载（仅非 prod 环境；dev 文件缺失不报错——生产 CI 无此文件也合法）
    if os.environ.get("NOVA_ENV", "dev") != "prod":
        dev_path = CONFIG_DIR / "model_endpoints.dev.yaml"
        if dev_path.exists():
            dev = _load_yaml(dev_path)
            _reject_unknown_keys(dev, {"contract_version", "endpoints"}, "model_endpoints.dev.yaml")
            for ep in dev.get("endpoints", []):
                _reject_unknown_keys(ep, allowed, "model_endpoints.dev.yaml")
                if not ep.get("endpoint_id") or ep.get("ctx_window") is None:
                    raise ContractError("model_endpoints.dev.yaml: endpoint_id / ctx_window 必填")
                if ep.get("kind") != "dev":
                    raise ContractError(f"model_endpoints.dev.yaml: {ep['endpoint_id']} 必须是 kind=dev（prod 端点请登记主文件）")
                out.append(ep)
    return out


def get_endpoint(endpoint_id: str) -> dict:
    for ep in load_endpoints():
        if ep["endpoint_id"] == endpoint_id:
            return ep
    raise ContractError(f"未登记的 endpoint_id: {endpoint_id}（G0-6 拒绝未登记调用）")


@lru_cache
def load_admission() -> list[dict]:
    """C-05：触发强度准入表。inferred 永不升级为 explicit（TOOLS〔D37〕）。"""
    data = _load_yaml(CONFIG_DIR / "admission.yaml")
    _reject_unknown_keys(data, {"contract_version", "channels", "version"}, "admission.yaml")
    allowed = {"channel", "scope", "mode", "strength", "accepts"}
    out = []
    for ch in data.get("channels", []):
        _reject_unknown_keys(ch, allowed, "admission.yaml channel")
        if ch["strength"] not in STRENGTHS:
            raise ContractError(f"admission.yaml: 非法 strength {ch['strength']}")
        out.append(ch)
    return out


def resolve_strength(channel: str) -> tuple[str, list[str]]:
    """B-W01 admission 运行期判定（TOOLS 判定第五元〔D37〕——「这句话算不算一次请求」）。

    返回 (strength, accepts)。fail-closed：渠道不在表内 → ("not_admitted", [])——
    未登记渠道不因「没写」而放行（机器人/CI/系统代理若能直接产副作用，群聊 @ 就是绕 Plan 的通道）。
    """
    for ch in load_admission():
        if ch["channel"] == channel:
            return ch["strength"], list(ch.get("accepts") or [])
    return "not_admitted", []


@lru_cache
def load_tool_registry() -> list[dict]:
    """C-01：ToolSpec v2 注册表。effect 必须在权威枚举内。"""
    data = _load_yaml(CONFIG_DIR / "tool_registry.yaml")
    _reject_unknown_keys(data, {"contract_version", "tools"}, "tool_registry.yaml")
    allowed = {
        "id", "description", "effect", "effect_source", "effect_policy", "required_permission",
        "trust_class", "result_provenance", "max_effect_cap", "protected_fields", "field_policies",
        "idempotency", "concurrency", "timeout_ms", "queue_class", "max_result_bytes",
        "args_schema", "result_schema", "audit",
    }
    out = []
    for t in data.get("tools", []):
        _reject_unknown_keys(t, allowed, "tool_registry.yaml")
        if t["effect"] not in EFFECTS:
            raise ContractError(f"tool_registry.yaml: {t['id']} 非法 effect {t['effect']}")
        out.append(t)
    return out


@lru_cache
def load_contracts_manifest() -> dict:
    """C-02/03/06/07/08 登记表。"""
    data = _load_yaml(CONFIG_DIR / "contracts.yaml")
    _reject_unknown_keys(data, {"contract_version", "contracts"}, "contracts.yaml")
    return data


def global_forbidden_version() -> int:
    return load_global_forbidden().contract_version


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
