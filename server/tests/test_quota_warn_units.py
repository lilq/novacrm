"""B-W04 预算预警单测：档位判定 / 当月幂等锁 / fail-open / accrue 接线（warn_ratio 移植自
ai-knowledge-base v3 CostGuard 的「追踪→预警」层；熔断仍由 check_budget 在调用前承担）。"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.asyncio]

import infra.quota as q


class _FakeValkey:
    """最小 Valkey 语义：incrby 返回新值；set 支持 nx（存在即拒绝）。"""

    def __init__(self) -> None:
        self.data: dict[str, int] = {}
        self.setnx_wins: list[str] = []

    async def incrby(self, key: str, amount: int) -> int:
        self.data[key] = self.data.get(key, 0) + amount
        return self.data[key]

    async def expire(self, key: str, ttl: int) -> bool:
        return True

    async def set(self, key: str, value: int, *, nx: bool = False, ex: int | None = None) -> bool:
        if nx and key in self.data:
            return False
        self.data[key] = value
        self.setnx_wins.append(key)
        return True


@pytest.fixture()
def fake_valkey(monkeypatch):
    vk = _FakeValkey()
    monkeypatch.setattr(q, "get_valkey", lambda: vk)
    return vk


@pytest.fixture()
def no_notify(monkeypatch):
    """隔离通知副作用：捕获调用参数，不触 DB。"""
    calls: list[dict] = []

    async def _spy(tenant_id, **kw):
        calls.append({"tenant_id": tenant_id, **kw})

    monkeypatch.setattr(q, "_notify_quota_admins", _spy)
    return calls


def test_warn_levels_desc_from_config():
    """档位降序（critical 先判——达 95% 只发紧急档，不再叠加常规档）。"""
    levels = q.warn_levels()
    assert levels[0] == ("critical", 0.95) and levels[1] == ("warning", 0.8)


async def test_warn_fires_at_warning_ratio(fake_valkey, no_notify, monkeypatch):
    """用量越过 80% → warning 档触发一次，锁键落 Valkey。"""
    monkeypatch.setattr(q, "quota_limit", lambda tid: 1_000)
    await q.maybe_warn(777, 800)
    assert len(no_notify) == 1
    assert no_notify[0]["level"] == "warning"
    assert no_notify[0]["ratio"] == 0.8
    assert any("quota:warn:777:" in k and k.endswith(":warning") for k in fake_valkey.setnx_wins)


async def test_warn_fires_critical_only_when_both_exceeded(fake_valkey, no_notify, monkeypatch):
    """用量直接越过 95% → 只发 critical 档（降序首中即返回）。"""
    monkeypatch.setattr(q, "quota_limit", lambda tid: 1_000)
    await q.maybe_warn(777, 960)
    assert len(no_notify) == 1
    assert no_notify[0]["level"] == "critical"


async def test_warn_idempotent_per_month(fake_valkey, no_notify, monkeypatch):
    """当月锁已存在 → 不重发（SETNX 失败即静默返回）。"""
    monkeypatch.setattr(q, "quota_limit", lambda tid: 1_000)
    await q.maybe_warn(777, 810)
    assert len(no_notify) == 1
    await q.maybe_warn(777, 850)  # 用量继续增长，但本期已发过
    assert len(no_notify) == 1


async def test_warn_below_threshold_is_silent(fake_valkey, no_notify, monkeypatch):
    """未越线 → 零通知、零锁键。"""
    monkeypatch.setattr(q, "quota_limit", lambda tid: 1_000)
    await q.maybe_warn(777, 799)
    assert no_notify == []
    assert fake_valkey.setnx_wins == []


async def test_warn_disabled_or_zero_usage(fake_valkey, no_notify, monkeypatch):
    """配额关闭（limit≤0）或零用量 → 不检查。"""
    monkeypatch.setattr(q, "quota_limit", lambda tid: 0)
    await q.maybe_warn(777, 999_999)
    monkeypatch.setattr(q, "quota_limit", lambda tid: 1_000)
    await q.maybe_warn(777, 0)
    assert no_notify == []


async def test_warn_fail_open_on_valkey_down(monkeypatch):
    """Valkey 不可达 → 只留告警日志，不抛（预警是成本告知面，非安全闸）。"""

    class _Boom:
        @staticmethod
        async def set(*a, **k):
            raise ConnectionError("valkey down")

    monkeypatch.setattr(q, "quota_limit", lambda tid: 1_000)
    monkeypatch.setattr(q, "get_valkey", lambda: _Boom())
    await q.maybe_warn(777, 900)  # 不抛


async def test_warn_notify_failure_does_not_raise(fake_valkey, monkeypatch):
    """通知通道故障 → 记账不受影响（吞异常 + 告警日志）。"""
    from pathlib import Path

    called = {"n": 0}

    async def _boom(*a, **kw):
        called["n"] += 1
        raise RuntimeError("notify down")

    monkeypatch.setattr(q, "quota_limit", lambda tid: 1_000)
    monkeypatch.setattr(q, "_notify_quota_admins", _boom)
    await q.maybe_warn(777, 900)  # 不抛
    assert called["n"] == 1


async def test_accrue_wires_maybe_warn(monkeypatch, fake_valkey, no_notify):
    """接线断言：accrue 成功路径把 INCRBY 后用量传入 maybe_warn（防回归漂移）。"""
    monkeypatch.setattr(q, "quota_limit", lambda tid: 1_000)
    await q.accrue(777, 850.0, rate_version="v1")
    assert len(no_notify) == 1 and no_notify[0]["used"] == 850


async def test_accrue_zero_cost_skips_warn(fake_valkey, no_notify):
    """cost=0（byok / decision 档）→ 直接返回，不触发预警。"""
    await q.accrue(777, 0.0, rate_version="v1")
    assert no_notify == []


def test_quota_admin_sql_targets_tenant_admin():
    """管理员定位 SQL 与 security.notify_security_admins 同源（tenant_admin 角色码）。"""
    assert "r.code = 'tenant_admin'" in q._QUOTA_ADMIN_SQL
    assert "m.status NOT IN (2, 3)" in q._QUOTA_ADMIN_SQL


def test_yaml_carries_both_thresholds():
    """quotas.yaml 必须同时承载两档阈值（本文件是预警阈值唯一事实源）。"""
    cfg = q.load_quota_config()
    assert float(cfg["warn_ratio"]) == 0.8
    assert float(cfg["critical_ratio"]) == 0.95
