"""CC15 端点治理：供应商预设、配置校验与快照（cc-switch 的产品化手法，不引入 SQLite）。

- 预设只是**模板**：选择后仍需走配置评审（YAML/Git 权威不变）；
- 导入/导出 YAML 前先过 schema/能力字段校验，失败即拒绝（旧配置不受影响）；
- 快照存 DB（ai_endpoint_config_version）用于 diff/回滚建议；应用仍走发布流程。
"""
from __future__ import annotations

import hashlib
import json

import yaml

PRESETS: dict[str, dict] = {
    "openai_compatible": {
        "name": "OpenAI 兼容云服务", "provider": "openai-compatible",
        "kind": "prod", "serving": "cloud", "capabilities": ["chat", "tools", "json"],
        "ctx_window": 128000, "out_max": 8192, "streaming": True,
        "structured_json": True, "tool_calling": True,
    },
    "vllm_local": {
        "name": "本地 vLLM", "provider": "vllm", "kind": "prod", "serving": "local",
        "capabilities": ["chat", "json"], "ctx_window": 32768, "out_max": 4096,
        "streaming": True, "structured_json": True, "tool_calling": False,
    },
    "llamacpp_local": {
        "name": "本地 llama.cpp", "provider": "llamacpp", "kind": "dev", "serving": "local",
        "capabilities": ["chat"], "ctx_window": 8192, "out_max": 2048,
        "streaming": True, "structured_json": False, "tool_calling": False,
    },
    "byok_cloud": {
        "name": "BYOK 云端点（租户自带密钥）", "provider": "byok", "kind": "prod",
        "serving": "cloud", "capabilities": ["chat", "json"], "ctx_window": 64000,
        "out_max": 4096, "streaming": True, "structured_json": True, "tool_calling": True,
        "byok": True,
    },
}

_REQUIRED = ("endpoint_id", "kind", "provider", "model", "ctx_window", "serving")


class EndpointConfigError(ValueError):
    pass


def list_presets() -> list[dict]:
    return [{"preset": key, **value} for key, value in PRESETS.items()]


def apply_preset(preset: str, endpoint_id: str) -> dict:
    base = PRESETS.get(preset)
    if base is None:
        raise EndpointConfigError(f"未知预设 {preset}（可选 {sorted(PRESETS)}）")
    return {"endpoint_id": endpoint_id, **{k: v for k, v in base.items() if k != "name"},
            "name": base["name"], "status": "candidate"}


def validate_endpoint(data: dict) -> dict:
    if not isinstance(data, dict):
        raise EndpointConfigError("端点配置必须是对象")
    missing = [k for k in _REQUIRED if not data.get(k)]
    if missing:
        raise EndpointConfigError(f"端点缺字段：{missing}")
    if data["kind"] not in ("prod", "dev"):
        raise EndpointConfigError("kind 只允许 prod/dev")
    if data["serving"] not in ("local", "cloud"):
        raise EndpointConfigError("serving 只允许 local/cloud")
    try:
        ctx = int(data["ctx_window"])
        out = int(data.get("out_max") or 0)
    except (TypeError, ValueError) as exc:
        raise EndpointConfigError("ctx_window/out_max 必须是整数") from exc
    if ctx < 512:
        raise EndpointConfigError("ctx_window 过小（<512）")
    if out and out > ctx:
        raise EndpointConfigError("out_max 不得大于 ctx_window")
    caps = data.get("capabilities") or []
    if not isinstance(caps, list) or any(not isinstance(c, str) for c in caps):
        raise EndpointConfigError("capabilities 必须是字符串列表")
    return dict(data)


def export_yaml(endpoints: list[dict]) -> str:
    for ep in endpoints:
        validate_endpoint(ep)
    return yaml.safe_dump({"endpoints": endpoints}, allow_unicode=True, sort_keys=False)


def import_yaml(text: str) -> list[dict]:
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise EndpointConfigError(f"YAML 解析失败：{str(exc)[:160]}") from exc
    rows = data.get("endpoints")
    if not isinstance(rows, list) or not rows:
        raise EndpointConfigError("YAML 必须包含非空 endpoints 列表")
    return [validate_endpoint(dict(r)) for r in rows]


def snapshot_sha(endpoints: list[dict]) -> str:
    raw = json.dumps(endpoints, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


__all__ = ["PRESETS", "EndpointConfigError", "list_presets", "apply_preset",
           "validate_endpoint", "export_yaml", "import_yaml", "snapshot_sha"]
