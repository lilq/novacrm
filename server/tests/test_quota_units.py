"""B-W04 配额与折算单测：系数映射 / 硬上限拒新 / fail-open / 对账偏差收敛 / cost 快照。"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.asyncio]

from infra.quota import (
    QuotaExceeded,
    accrue,
    check_budget,
    load_quota_config,
    quota_limit,
    rate_for,
)


def test_rate_mapping_by_tier():
    """端点档位 → 系数（OPS §3.2 表）：local=0.2、云端点默认 fast=1.0。"""
    assert rate_for({"tier": "local", "serving": "local"}) == 0.2
    assert rate_for({"tier": "cloud", "serving": "cloud"}) == 1.0
    assert rate_for({"serving": "local"}) == 0.2  # 无 tier 时按 serving 推断
    cfg = load_quota_config()
    assert cfg["rates"]["decision"] == 0.05 and cfg["rates"]["flagship"] == 3.0


def test_quota_limit_from_config():
    assert quota_limit(1) == int(load_quota_config()["tenant_monthly_quota"])


async def test_budget_rejects_when_exhausted(monkeypatch):
    """硬上限：已用 ≥ 上限 → QuotaExceeded（拒新；〔R42〕检查点②）。"""
    import infra.quota as q

    monkeypatch.setattr(q, "period_used", lambda tid: q.quota_limit(tid))
    with pytest.raises(QuotaExceeded):
        await check_budget(777)


async def test_budget_fails_when_incoming_overflows(monkeypatch):
    """已用 + 本次预估 ≥ 上限 → 拒（允许的透支上限 = 在途单次 max_tokens，超出即拒）。"""
    import infra.quota as q

    limit = q.quota_limit(777)
    monkeypatch.setattr(q, "period_used", lambda tid: limit - 10)
    with pytest.raises(QuotaExceeded):
        await check_budget(777, incoming_tokens=100)
    # 余量充足 → 通过
    monkeypatch.setattr(q, "period_used", lambda tid: limit - 10_000)
    await check_budget(777, incoming_tokens=100)


async def test_budget_fail_open_on_valkey_down(monkeypatch):
    """Valkey 不可达 → fail-open（period_used 内部捕获返回 0；配额是成本闸不是安全闸）。"""
    import infra.quota as q

    class _Boom:
        @staticmethod
        async def get(*a, **k):
            raise ConnectionError("valkey down")

    monkeypatch.setattr(q, "get_valkey", lambda: _Boom())
    # period_used 读失败返回 0 → check_budget 通过（不抛 QuotaExceeded）
    assert q.period_used(777) == 0
    await check_budget(777)


async def test_accrue_swallows_valkey_errors(monkeypatch):
    """累计失败不影响记账事实源（llm_calls 已落列）——对账补齐。"""
    import infra.quota as q

    async def _boom(*a, **k):
        raise ConnectionError("valkey down")

    monkeypatch.setattr(q, "get_valkey", lambda: type("V", (), {"incrby": staticmethod(_boom)})())
    await accrue(777, 123.0, rate_version="v1")  # 不抛


def test_cost_snapshot_columns_in_model():
    """〔O29〕快照列：llm_calls 必须有 cost_num/rate_version（历史月度对账不随系数漂移）。"""
    from ai.ledger import LlmCall

    assert "cost_num" in LlmCall.__table__.columns
    assert "rate_version" in LlmCall.__table__.columns


def test_agent_runs_cost_written_by_callers():
    """agent_runs.cost 写入方存在（v_group_ai_usage 的数据源——此前有列无写入方）。"""
    import inspect
    from pathlib import Path

    hits = 0
    for f in (Path("ai/copilot.py"), Path("ai/capture.py"), Path("api/routes/nl2sql.py"),
              Path("api/routes/crm_routes.py")):
        if "cost=" in f.read_text(encoding="utf-8"):
            hits += 1
    assert hits >= 3, f"run 记账 cost 写入点不足（{hits}/4 文件）"
