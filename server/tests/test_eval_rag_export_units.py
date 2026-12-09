"""W3.3 RAG 三维指标接入日导出（aggregate_rag_rows 纯函数）。"""
from __future__ import annotations

from datetime import date

from scripts.export_eval_metrics import aggregate_rag_rows


def test_aggregate_rag_rows_three_dims() -> None:
    day = date(2026, 12, 9)
    rows = [
        {"recall": 1.0, "citation_correct": True, "grounded": True},
        {"recall": 0.5, "citation_correct": False, "grounded": True},
    ]
    out = {r["metric"]: r for r in aggregate_rag_rows(rows, env="prod", day=day)}
    assert out["rag.recall"]["value"] == 0.75
    assert out["rag.citation_correctness"]["value"] == 0.5
    assert out["rag.grounding"]["value"] == 1.0
    assert out["rag.recall"]["sample_count"] == 2
    assert out["rag.recall"]["source"] == "rag_eval"


def test_aggregate_rag_rows_empty_is_empty() -> None:
    assert aggregate_rag_rows([], env="prod", day=date(2026, 12, 9)) == []


def test_aggregate_rag_rows_skips_rows_without_recall() -> None:
    day = date(2026, 12, 9)
    rows = [{"recall": None, "citation_correct": True}, {"recall": 1.0, "citation_correct": True}]
    out = {r["metric"]: r for r in aggregate_rag_rows(rows, env="prod", day=day)}
    assert out["rag.recall"]["sample_count"] == 1
