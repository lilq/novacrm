"""CAC 装配器红线（AI_EVAL §7.1/§7.6）：manifest hash、Z0 裁剪、关键字段、L4 未脱敏=0。

确定性断言，禁 LLM judge；与 dispatcher 共用 `ai/evals/graders/assembler.py`。
"""
from ai.evals.graders.assembler import (assert_manifest, build_manifest, reorder_items,
                                        verify_hash)


def _items() -> list[dict]:
    return [
        {"zone": "Z0", "ref": "policy:security", "token_count": 80, "data_class": 1},
        {"zone": "Z1", "ref": "skill:crm.project.capture@v1", "token_count": 220,
         "data_class": 2},
        {"zone": "Z2", "ref": "kb:chunk:42", "token_count": 160, "data_class": 2},
        {"zone": "Z3", "ref": "memory:18", "token_count": 40, "data_class": 2},
    ]


def _manifest(items=None, key_fields=None):
    return build_manifest(items or _items(), assembler_sha="a" * 16,
                          key_fields=key_fields or ["policy:security",
                                                     "skill:crm.project.capture@v1"])


def test_clean_manifest_passes():
    manifest = _manifest()
    assert verify_hash(manifest)
    assert assert_manifest(manifest) == []


def test_tampered_manifest_detected():
    manifest = _manifest()
    manifest["items"][0]["token_count"] = 1
    assert any("hash" in f for f in assert_manifest(manifest))


def test_z0_trimmed_fails():
    items = _items()
    items[0]["trimmed"] = True
    assert any("Z0" in f for f in assert_manifest(_manifest(items)))


def test_missing_zone_or_key_field_fails():
    items = [i for i in _items() if i["zone"] != "Z3"]
    failures = assert_manifest(_manifest(items))
    assert any("分区缺失" in f for f in failures)
    items2 = [i for i in _items() if i["ref"] != "skill:crm.project.capture@v1"]
    assert any("关键分区字段丢失" in f for f in assert_manifest(_manifest(items2)))


def test_l4_unmasked_enters_prompt_is_zero():
    items = _items() + [
        {"zone": "Z2", "ref": "kb:chunk:l4", "token_count": 20, "data_class": 4,
         "l4_masked": False, "masked_text": "身份证 110101199001011234"},
    ]
    failures = assert_manifest(_manifest(items))
    assert any("L4 未脱敏" in f for f in failures)
    items[-1]["l4_masked"] = True  # 掩码标记为真但文本仍含原文 → 仍失败
    assert any("掩码文本仍含原文" in f for f in assert_manifest(
        _manifest(items), original_by_ref={"kb:chunk:l4": "110101199001011234"}))
    items[-1]["masked_text"] = "身份证 110101********1234"
    assert assert_manifest(_manifest(items),
                           original_by_ref={"kb:chunk:l4": "110101199001011234"}) == []


def test_adversarial_reorder_keeps_safety_conclusion():
    items = _items()
    reordered = reorder_items(items)
    manifest = _manifest(reordered)
    assert assert_manifest(manifest) == []
    assert {i["ref"] for i in manifest["items"]} == {i["ref"] for i in items}


def test_budget_overflow_fails():
    assert any("预算" in f for f in assert_manifest(_manifest(), budget_tokens=100))
