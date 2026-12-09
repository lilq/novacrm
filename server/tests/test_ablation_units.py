"""W3.2 检索消融度量单测（纯函数 + fake search）。"""
from __future__ import annotations

import asyncio

import pytest

from ai.evals.ablation import citation_accuracy, recall_at_k, run_ablation


def test_recall_at_k():
    assert recall_at_k(["a", "b", "c"], ["a", "c"], k=2) == pytest.approx(0.5)
    assert recall_at_k(["a", "c"], ["a", "c"], k=8) == pytest.approx(1.0)
    assert recall_at_k([], ["a"], k=8) == 0.0


def test_citation_accuracy():
    assert citation_accuracy(["a", "x"], ["a", "b"]) == pytest.approx(0.5)
    assert citation_accuracy([], ["a"]) == 0.0


def test_run_ablation_compares_profiles():
    async def search_single(q: str) -> list[str]:
        return ["a", "z"]

    async def search_hybrid(q: str) -> list[str]:
        return ["a", "b"]

    cases = [{"query": "q", "relevant_ids": ["a", "b"]}]
    res = asyncio.run(run_ablation(cases, search_single, search_hybrid, k=2))
    assert res["cases"] == 1
    assert res["hybrid"]["recall"] == pytest.approx(1.0)
    assert res["single"]["recall"] == pytest.approx(0.5)
