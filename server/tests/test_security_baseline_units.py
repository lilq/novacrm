"""安全基线补齐单测：下载 ticket、MFA 宽限、恢复码哈希、出域阈值。

覆盖 AI_SECURITY：
- §5.2 ticket 绑定 tenant+file+acl_epoch，权限纪元变化即失效
- §3.1 管理员 MFA 宽限期判定
- §3.1 恢复码只存哈希（不可逆、按用户域分离）
- §5.3 出域批量阈值
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from infra import file_ticket
from modules.security import service as sec


def test_file_ticket_roundtrip_and_binding():
    token = file_ticket.issue_ticket(1001, 2002, acl_epoch=7, tier="default")
    assert file_ticket.verify_ticket(token, tenant_id=1001, file_id=2002, acl_epoch=7)
    # 跨租户/换文件/权限纪元变化一律失效
    assert not file_ticket.verify_ticket(token, tenant_id=9999, file_id=2002, acl_epoch=7)
    assert not file_ticket.verify_ticket(token, tenant_id=1001, file_id=9999, acl_epoch=7)
    assert not file_ticket.verify_ticket(token, tenant_id=1001, file_id=2002, acl_epoch=8)


def test_file_ticket_tamper_and_expiry(monkeypatch):
    monkeypatch.setattr(file_ticket.time, "time", lambda: 1_000_000)
    token = file_ticket.issue_ticket(1, 2, acl_epoch=1)
    body, sig = token.split(".", 1)
    assert not file_ticket.verify_ticket(body + "." + ("A" * len(sig)), tenant_id=1, file_id=2, acl_epoch=1)
    # 默认 300s：跨过 TTL 即失效
    monkeypatch.setattr(file_ticket.time, "time", lambda: 1_000_301)
    assert not file_ticket.verify_ticket(token, tenant_id=1, file_id=2, acl_epoch=1)


def test_file_ticket_peek_requires_valid_signature():
    token = file_ticket.issue_ticket(11, 22, acl_epoch=3, tier="export")
    payload = file_ticket.peek_ticket(token)
    assert payload and payload["t"] == 11 and payload["f"] == 22 and payload["e"] == 3
    assert file_ticket.peek_ticket("bad.token") is None


def test_audit_anchor_signature_detects_tamper():
    from infra.audit_chain import _sign_anchor, verify_anchor

    anchor = {"day": "2026-12-08", "final_hash": "abc", "tenant": 1}
    anchor["signature"] = _sign_anchor(anchor)
    assert verify_anchor(anchor)
    anchor["final_hash"] = "tampered"
    assert not verify_anchor(anchor)


def test_mfa_grace_period():
    now = datetime(2026, 12, 8, tzinfo=UTC)
    old = (now - timedelta(days=31)).isoformat()
    fresh = (now - timedelta(days=1)).isoformat()
    # 管理员 + 未绑定 + 超过 30 天 → 冻结
    assert sec.mfa_enrollment_required(roles=["tenant_admin"], mfa_enabled=False,
                                       user_created_at=old, grace_days=30, now=now)
    # 宽限期内 / 已绑定 / 非管理员 → 不冻结
    assert not sec.mfa_enrollment_required(roles=["tenant_admin"], mfa_enabled=False,
                                           user_created_at=fresh, grace_days=30, now=now)
    assert not sec.mfa_enrollment_required(roles=["tenant_admin"], mfa_enabled=True,
                                           user_created_at=old, grace_days=30, now=now)
    assert not sec.mfa_enrollment_required(roles=["sales_rep"], mfa_enabled=False,
                                           user_created_at=old, grace_days=30, now=now)
    # 无法解析创建时间 → fail-closed
    assert sec.mfa_enrollment_required(roles=["tenant_admin"], mfa_enabled=False,
                                       user_created_at="not-a-date", grace_days=30, now=now)


def test_recovery_hash_is_user_bound_and_case_insensitive():
    a = sec._recovery_hash(101, "abcde12345")
    b = sec._recovery_hash(101, " ABCDE12345 ")
    c = sec._recovery_hash(102, "ABCDE12345")
    assert a == b
    assert a != c
    assert len(a) == 64


def test_egress_thresholds_declared():
    assert sec.EGRESS_OBJECT_THRESHOLD == 50
    assert sec.EGRESS_ROW_THRESHOLD == 5000


@pytest.mark.anyio
async def test_security_event_invalid_severity_rejected():
    class _S:
        def add(self, _row):
            raise AssertionError("非法分级不应落库")

    with pytest.raises(ValueError):
        await sec.record_security_event(_S(), 1, severity="P0", category="x", title="y")
