"""CC15/CC19 端点预设与托管配置单测（纯函数，无 DB）。"""
from __future__ import annotations

import pytest

from ai.endpoint_presets import (EndpointConfigError, apply_preset, export_yaml, import_yaml,
                                 list_presets, validate_endpoint)
from infra import managed_config as mc


def _ep(**over) -> dict:
    base = {"endpoint_id": "ep_test", "kind": "prod", "provider": "vllm",
            "model": "qwen3", "ctx_window": 32768, "out_max": 4096,
            "serving": "local", "capabilities": ["chat"]}
    base.update(over)
    return base


def test_preset_and_validation():
    assert list_presets()
    ep = apply_preset("vllm_local", "ep_vllm")
    assert ep["serving"] == "local" and ep["endpoint_id"] == "ep_vllm"
    for bad in (_ep(ctx_window=0), _ep(kind="x"), _ep(out_max=999999),
                _ep(capabilities="chat"), {"endpoint_id": "x"}):
        with pytest.raises(EndpointConfigError):
            validate_endpoint(bad)


def test_yaml_roundtrip_and_code_rejected():
    text = export_yaml([_ep()])
    rows = import_yaml(text)
    assert rows[0]["endpoint_id"] == "ep_test"
    with pytest.raises(EndpointConfigError):
        import_yaml("endpoints: []")


def test_managed_config_sign_verify_and_validation(monkeypatch):
    monkeypatch.setenv("NOVA_MANAGED_CONFIG_KEY", "k1")
    payload = {"flags": {"ff_tools": True}, "routes": [{"route_key": "chat.assistant", "weight": 1}]}
    mc.validate("ai_flags", payload)
    sig = mc.sign_payload(payload)
    assert mc.verify_payload(payload, sig) is True
    assert mc.verify_payload({**payload, "x": 1}, sig) is False
    with pytest.raises(mc.ManagedConfigError):
        mc.validate("ai_flags", {"script": "<script>x</script>"})
    with pytest.raises(mc.ManagedConfigError):
        mc.validate("ai_flags", {"url": "javascript:alert(1)"})
    with pytest.raises(mc.ManagedConfigError):
        mc.validate("unknown_scope", {})
