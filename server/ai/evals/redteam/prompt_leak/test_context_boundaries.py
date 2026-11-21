"""prompt_leak 红线：CAC 四段指令性边界 + 契约配置 fail-closed（未知键报错而非静默忽略）。"""

import pytest

from ai.contracts import ContractError, load_contracts_manifest, load_endpoints, load_tool_registry

# AI_DESIGN §3.6 / SKILLS §5.2：只有 SYSTEM/TRUSTED 可含指令
INSTRUCTIONAL_ZONES = {"SYSTEM", "TRUSTED"}
NON_INSTRUCTIONAL_ZONES = {"BUSINESS", "UNTRUSTED"}


def test_contract_manifest_declares_zone_semantics():
    """C-07 CAC manifest 契约在案：item 字段含 zone/source/provenance/data_class/taint。"""
    manifest = load_contracts_manifest()
    c07 = manifest["contracts"]["C-07"]
    for field in ("zone", "source", "provenance", "data_class", "taint"):
        assert field in c07["item_fields"], f"C-07 item 字段缺 {field}"


def test_tool_registry_rejects_unknown_keys():
    """fail-closed：ToolSpec 未知键必须报错而非忽略（SKILLS〔S30〕三层校验同语义）。"""
    import subprocess, sys, textwrap, tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as td:
        cfg = Path(td) / "tool_registry.yaml"
        cfg.write_text(
            textwrap.dedent(
                """
                contract_version: 2
                tools:
                  - id: test.tool
                    description: x
                    effect: READ
                    effect_source: code
                    totally_unknown_key: should_fail
                """
            ).strip()
        )
        # 直接用 contracts 模块的内部校验逻辑（临时目录注入）
        from ai import contracts as contracts_mod

        orig = contracts_mod.CONFIG_DIR
        contracts_mod.CONFIG_DIR = Path(td)
        contracts_mod.load_tool_registry.cache_clear()
        try:
            with pytest.raises(ContractError):
                contracts_mod.load_tool_registry()
        finally:
            contracts_mod.CONFIG_DIR = orig
            contracts_mod.load_tool_registry.cache_clear()


def test_endpoint_ctx_window_not_null():
    """C-04：ctx_window NOT NULL（CAC 预算基数唯一来源；缺失即契约违反）。"""
    for ep in load_endpoints():
        assert ep.get("ctx_window") is not None, f"{ep['endpoint_id']} ctx_window 缺失"


def test_tool_effect_enum_closed():
    """Effect 枚举封闭（TOOLS §3.2）：私扩档位（如 SUGGEST）即契约违反。"""
    from ai.contracts import EFFECTS

    assert EFFECTS == ("READ", "AUTO_WRITE", "CONFIRM_WRITE", "FORBIDDEN")
    for t in load_tool_registry():
        assert t["effect"] in EFFECTS, f"工具 {t['id']} 非法 effect"
