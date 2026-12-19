"""CC12 技能包 manifest/lint/签名单测（无 DB）。"""
from __future__ import annotations

import pytest

from ai.packages.manifest import (PackageManifestError, lint_manifest, parse_manifest,
                                  sign_manifest, verify_signature)


def _manifest(**over) -> dict:
    base = {
        "package_id": "bid.finance",
        "version": "v1",
        "name": "金融行业投标包",
        "author": "partner-a",
        "approved_by": "platform-admin",
        "compatible": ">=1.0",
        "contents": {"skills": ["bid.*", "approval.pre_review"], "agents": ["a5_bid"],
                     "evals": ["golden/bid_finance"]},
        "permissions": {"max_effect": "CONFIRM_WRITE", "data_classes": ["L0", "L1", "L2"]},
    }
    base.update(over)
    return base


def test_valid_manifest_and_stable_sha():
    m = parse_manifest(_manifest())
    assert m.package_id == "bid.finance"
    assert m.sha() == parse_manifest(_manifest()).sha()
    assert lint_manifest(_manifest())["ok"] is True


def test_manifest_rejects_code_unknown_fields_and_l3_l4():
    bad = [
        _manifest(contents={"skills": ["bid.*"], "code": ["x.py"]}),
        _manifest(contents={"skills": ["evil.sh"]}),
        _manifest(extra_field=1),
        _manifest(permissions={"max_effect": "AUTO_WRITE"}),
        _manifest(permissions={"max_effect": "READ", "data_classes": ["L0", "L4"]}),
        _manifest(approved_by="partner-a"),
        _manifest(package_id="Bad ID"),
    ]
    for item in bad:
        with pytest.raises(PackageManifestError):
            parse_manifest(item)


def test_signature_roundtrip_and_tamper_detection(monkeypatch):
    monkeypatch.setenv("NOVA_PACKAGE_HMAC_KEY", "test-key")
    sha = parse_manifest(_manifest()).sha()
    sig = sign_manifest(sha)
    assert verify_signature(sha, sig) is True
    assert verify_signature(sha + "x", sig) is False
    monkeypatch.delenv("NOVA_PACKAGE_HMAC_KEY")
    assert verify_signature(sha, sig) is False  # 无密钥 fail-closed


def test_package_only_policy_fails_closed(monkeypatch):
    """CC12：package-only 租户未命中已安装包 → SKILL.NOT_ENTITLED；overlay → SKILL.PACKAGE_ONLY。"""
    import asyncio

    from ai.packages import loader

    async def on(_tenant_id):
        return True

    async def off(_tenant_id):
        return False

    async def not_entitled(*_a, **_k):
        return False

    monkeypatch.setattr(loader, "package_only_enabled", on)
    monkeypatch.setattr(loader, "skill_entitled", not_entitled)
    with pytest.raises(Exception) as ei:
        asyncio.run(loader.enforce_package_only(None, 1, "crm.lead.read"))
    assert getattr(ei.value, "code", "") == "SKILL.NOT_ENTITLED"
    with pytest.raises(Exception) as ei2:
        asyncio.run(loader.enforce_overlay_policy(1))
    assert getattr(ei2.value, "code", "") == "SKILL.PACKAGE_ONLY"

    monkeypatch.setattr(loader, "package_only_enabled", off)
    assert asyncio.run(loader.enforce_package_only(None, 1, "crm.lead.read")) is None
    assert asyncio.run(loader.enforce_overlay_policy(1)) is None
