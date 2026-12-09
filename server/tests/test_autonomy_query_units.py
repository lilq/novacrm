"""W2.4 DB 查询接线单测（fake session，无真实 DB）。"""
from __future__ import annotations

import asyncio

from ai.autonomy_review import AutonomyTarget
from ai.autonomy_query import build_metrics, query_counts


class _Mappings:
    def __init__(self, d):
        self._d = d

    def one(self):
        return self._d


class _Result:
    def __init__(self, d):
        self._d = d

    def mappings(self):
        return _Mappings(self._d)


class _FakeSession:
    def __init__(self, d):
        self._d = d

    async def execute(self, sql, params):
        return _Result(self._d)


_COUNTS = {
    "triggers": 230, "days": 8.0, "accepted": 8, "dismissed": 1, "expired": 1,
    "auto_applied": 5, "undone": 1, "observed": 230,
}


def test_query_counts_maps_fields():
    session = _FakeSession(_COUNTS)
    c = asyncio.run(query_counts(session, tenant_id=1, agent_id="a3_project", skill="project.capture"))
    assert c["triggers"] == 230 and c["undone"] == 1


def test_build_metrics_computes_rates():
    session = _FakeSession(_COUNTS)
    targets = [AutonomyTarget(agent_id="a3_project", skill_id="project.capture", level="observe")]
    metrics = asyncio.run(build_metrics(session, targets, tenant_id=1))
    m = metrics[("a3_project", "project.capture")]
    assert m.triggers == 230 and m.days == 8.0
    assert m.acceptance_rate == 0.8      # 8 / (8+1+1)
    assert m.undo_rate == 0.2            # 1 / 5
