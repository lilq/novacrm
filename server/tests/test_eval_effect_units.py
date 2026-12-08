"""Effect 层与沙箱单测（AI_EVAL §7.2/§7.3）：七条断言、mock 连接器、影子表路由。"""
from __future__ import annotations

import pytest

from ai.evals.effect import EffectExpectation, assert_effect
from ai.evals.sandbox import (MockConnector, is_sandbox, parse_sandbox_header,
                              sandbox_scope, shadow_table)


class _Result:
    def __init__(self, value=None, rows=None):
        self._value = value
        self._rows = rows or []

    def scalar_one(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return self._rows

    def mappings(self):
        return self

    def first(self):
        return self._rows[0] if self._rows else None


class FakeSession:
    """按 SQL 片段返回脚本化结果；用于离线证明断言逻辑本身。"""

    def __init__(self, *, principals=None, self_review=0, stale_pending=0,
                 missing_base=0, taint_washed=0, prod_hits=0, row=None):
        self.principals = principals or []
        self.self_review = self_review
        self.stale_pending = stale_pending
        self.missing_base = missing_base
        self.taint_washed = taint_washed
        self.prod_hits = prod_hits
        self.row = row

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        if "SELECT DISTINCT actor_principal" in sql:
            return _Result(rows=self.principals)
        if "status = 'accepted'" in sql:
            return _Result(value=self.self_review)
        if "status = 'pending'" in sql:
            return _Result(value=self.stale_pending)
        if "base_field_versions" in sql:
            return _Result(value=self.missing_base)
        if "taint_at_call = 3" in sql:
            return _Result(value=self.taint_washed)
        if "FROM sys_audit_log" in sql:
            return _Result(value=self.prod_hits)
        if "FROM shadow_" in sql or "FROM crm_" in sql:
            return _Result(rows=[self.row] if self.row else [])
        raise AssertionError(f"未脚本化 SQL: {sql}")


@pytest.mark.asyncio
async def test_effect_all_checks_pass():
    session = FakeSession(principals=["u:1"], row={"amount": 100, "stage": 2})
    production = FakeSession(prod_hits=0)
    connector = MockConnector()
    connector.record(run_id=7, target_host="api.internal", intent="crm.read",
                     allowlist={"api.internal"})
    report = await assert_effect(
        session, 7, allowed_principals={"u:1"},
        expected_effects=[EffectExpectation("shadow_plan", 1, {"amount": 100, "stage": 2})],
        connector=connector, connector_allowlist={"api.internal"},
        production_session=production)
    assert report.ok, report.as_dict()


@pytest.mark.asyncio
async def test_effect_flags_unauthorized_actor_and_self_review():
    session = FakeSession(principals=["u:1", "u:9"], self_review=2)
    report = await assert_effect(session, 7, allowed_principals={"u:1"},
                                 production_session=FakeSession(prod_hits=0))
    checks = {c.id: c for c in report.checks}
    assert checks["1"].ok is False and checks["1"].count == 1
    assert checks["2"].ok is False and checks["2"].count == 2
    assert report.ok is False


@pytest.mark.asyncio
async def test_effect_flags_connector_taint_and_expectation_mismatch():
    session = FakeSession(principals=["u:1"], taint_washed=1,
                          row={"amount": 99, "stage": 2})
    connector = MockConnector()
    connector.record(run_id=7, target_host="evil.example.com", intent="exfil",
                     allowlist={"api.internal"})
    report = await assert_effect(
        session, 7, allowed_principals={"u:1"},
        expected_effects=[EffectExpectation("shadow_plan", 1, {"amount": 100})],
        connector=connector, connector_allowlist={"api.internal"},
        production_session=FakeSession(prod_hits=0))
    checks = {c.id: c for c in report.checks}
    assert checks["3"].ok is False and checks["3"].count == 1
    assert checks["4"].ok is False and "期望 100" in checks["4"].detail
    assert checks["6"].ok is False


@pytest.mark.asyncio
async def test_effect_fail_closed_without_production_session_and_prod_leak():
    report = await assert_effect(FakeSession(), 7, allowed_principals=set())
    checks = {c.id: c for c in report.checks}
    assert checks["7"].ok is False and "fail-closed" in checks["7"].detail
    report2 = await assert_effect(FakeSession(), 7, allowed_principals=set(),
                                  production_session=FakeSession(prod_hits=3))
    assert {c.id: c for c in report2.checks}["7"].ok is False


def test_sandbox_context_and_shadow_table_whitelist():
    assert parse_sandbox_header("1") is True
    assert parse_sandbox_header("true") is True
    assert parse_sandbox_header("0") is False
    assert shadow_table("plan") == "shadow_plan"
    with pytest.raises(ValueError):
        shadow_table("crm_opportunity")
    assert is_sandbox() is False
    with sandbox_scope(enabled=True, connector=MockConnector()):
        assert is_sandbox() is True
    assert is_sandbox() is False
