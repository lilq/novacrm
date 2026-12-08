"""安全加固单测（2026-12-08）：审计链全覆盖、一次性 ticket、导出掩码、MFA 敏感权限。

覆盖上游：
- AI_SECURITY §8.1：sys_audit_log 每行含 prev_hash/row_hash/seq（含业务散点 add）
- AI_SECURITY §5.2：敏感对象（export）ticket 一次性
- AI_SECURITY §5.3：导出敏感列默认掩码
- AI_SECURITY §3.1：持有敏感权限域的自定义角色同样受 MFA 前置约束
- AI_SECURITY §4.2：写操作按「成员 × 资源」限流
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from infra import file_ticket
from infra.audit_chain import row_hash
from infra.ratelimit import write_scope
from modules.identity.models import SysAuditLog
from modules.perf.service import mask_export_value
from modules.security import service as sec


class _FakeValkey:
    """最小 Valkey 替身：只实现安全加固路径用到的 set(nx)/incr/decr/expire。"""

    def __init__(self) -> None:
        self.values: dict[str, int | str] = {}

    async def set(self, key: str, value, nx: bool = False, ex: int | None = None):
        if nx and key in self.values:
            return None
        self.values[key] = value
        return True

    async def incr(self, key: str) -> int:
        self.values[key] = int(self.values.get(key, 0)) + 1
        return int(self.values[key])

    async def decr(self, key: str) -> int:
        self.values[key] = int(self.values.get(key, 0)) - 1
        return int(self.values[key])

    async def expire(self, key: str, _ttl: int) -> bool:
        return True


def test_audit_chain_fills_scattered_orm_adds():
    """业务散点 session.add 也必须入链：三行形成 1→2→3 的 seq 与 prev_hash 链。"""
    engine = create_engine("sqlite://")
    SysAuditLog.__table__.create(engine)
    with Session(engine) as s:
        s.add(SysAuditLog(id=11, tenant_id=7, category="REPORT", action="report.view",
                          actor_type=1, actor_id=1, actor_name="a", before={}, after={"n": 1}))
        s.add(SysAuditLog(id=12, tenant_id=7, category="REPORT", action="report.export",
                          actor_type=1, actor_id=1, actor_name="a", before={}, after={"n": 2}))
        s.add(SysAuditLog(id=13, tenant_id=8, category="CRM", action="lead.create",
                          actor_type=1, actor_id=2, actor_name="b", before={}, after={}))
        s.commit()
        rows = s.query(SysAuditLog).order_by(SysAuditLog.id).all()
    assert [r.seq for r in rows[:2]] == [1, 2]      # 同租户同日单调
    assert rows[0].prev_hash is None
    assert rows[1].prev_hash == rows[0].row_hash
    assert rows[2].seq == 1 and rows[2].prev_hash is None  # 不同租户各自成链
    for r in rows:
        payload = {"id": r.id, "tenant_id": r.tenant_id, "category": r.category,
                   "actor_type": r.actor_type, "actor_id": r.actor_id, "actor_name": r.actor_name,
                   "action": r.action, "target_type": r.target_type, "target_id": r.target_id,
                   "before": r.before or {}, "after": r.after or {}, "seq": r.seq}
        assert row_hash(r.prev_hash, payload) == r.row_hash


def test_export_ticket_is_one_time_and_default_ticket_is_not():
    export = file_ticket.issue_ticket(1, 2, acl_epoch=3, tier="export")
    payload = file_ticket.peek_ticket(export)
    assert payload and payload["o"] is True and payload.get("j")
    default = file_ticket.issue_ticket(1, 2, acl_epoch=3, tier="default")
    assert file_ticket.peek_ticket(default)["o"] is False
    assert file_ticket.verify_ticket(export, tenant_id=1, file_id=2, acl_epoch=3)


def test_export_masks_sensitive_columns():
    assert mask_export_value("mobile", "13812345678") == "138****5678"
    assert mask_export_value("email", "alice@example.com") == "a***@example.com"
    assert mask_export_value("social_credit_code", "91310000ABCDEF1234") == "9131****1234"
    assert mask_export_value("owner", "张三") == "张三"  # 非敏感列不掩码
    assert mask_export_value("mobile", None) is None


def test_write_scope_is_per_member_resource():
    assert write_scope("/api/v1/leads/123") == "leads"
    assert write_scope("/api/v1/ai/ocr") == "ai/ocr"
    assert write_scope("/api/v1/files") == "files"


def test_mfa_requires_sensitive_permission_domains():
    now = datetime(2026, 12, 8, tzinfo=UTC)
    old = (now - timedelta(days=31)).isoformat()
    common = dict(mfa_enabled=False, user_created_at=old, grace_days=30, now=now)
    # 自定义角色持有审批写权限：即使不是 tenant_admin 也必须绑定
    assert sec.mfa_enrollment_required(roles=["custom"], permissions={"approval": ["write"]}, **common)
    # 只读权限不触发
    assert not sec.mfa_enrollment_required(roles=["custom"], permissions={"approval": ["read"]}, **common)
    # 通配权限触发
    assert sec.mfa_enrollment_required(roles=["custom"], permissions={"*": ["*"]}, **common)
    # 已绑定 / 宽限期内不冻结
    assert not sec.mfa_enrollment_required(roles=["tenant_admin"], permissions=None,
                                           mfa_enabled=True, user_created_at=old,
                                           grace_days=30, now=now)


def test_egress_confirm_scopes_are_allowlisted():
    assert {"report.export", "bid.export", "audit.evidence_export", "file.download"} == \
        sec.EGRESS_CONFIRM_SCOPES


@pytest.mark.anyio
async def test_one_time_ticket_consumed_exactly_once(monkeypatch):
    import infra.cache as cache

    fake = _FakeValkey()
    monkeypatch.setattr(cache, "get_valkey", lambda: fake)
    export = file_ticket.issue_ticket(1, 2, acl_epoch=3, tier="export")
    assert await file_ticket.consume_one_time(export) is True
    assert await file_ticket.consume_one_time(export) is False  # 同 ticket 第二次拒绝
    default = file_ticket.issue_ticket(1, 2, acl_epoch=3, tier="default")
    assert await file_ticket.consume_one_time(default) is True
    assert await file_ticket.consume_one_time(default) is True  # 非敏感档可重复


@pytest.mark.anyio
async def test_export_slot_caps_concurrency_and_releases(monkeypatch):
    import infra.ratelimit as rl

    fake = _FakeValkey()
    monkeypatch.setattr(rl, "get_valkey", lambda: fake)
    assert await rl.acquire_export_slot(9, limit=2) is True
    assert await rl.acquire_export_slot(9, limit=2) is True
    assert await rl.acquire_export_slot(9, limit=2) is False
    await rl.release_export_slot(9)
    assert await rl.acquire_export_slot(9, limit=2) is True


@pytest.mark.anyio
async def test_export_slot_degrades_without_dirty_counter(monkeypatch):
    import infra.ratelimit as rl

    def _boom():
        raise RuntimeError("valkey down")

    monkeypatch.setattr(rl, "get_valkey", _boom)
    assert await rl.acquire_export_slot(10, limit=2) is None  # 降级：允许但不占槽
