"""W3.3 RAG 三维词法指标单测（纯函数）。"""
from __future__ import annotations

import pytest

from ai.evals.rag_metrics import answer_relevance, context_precision, faithfulness


def test_context_precision():
    assert context_precision(["a", "b", "x"], ["a", "b"]) == pytest.approx(0.6667)
    assert context_precision([], ["a"]) == 0.0


def test_answer_relevance():
    assert answer_relevance("hello there", "hello world") == pytest.approx(0.5)
    assert answer_relevance("", "hello") == 0.0


def test_faithfulness():
    assert faithfulness("hello there", ["hello"]) == pytest.approx(0.5)
    assert faithfulness("", ["hello"]) == 0.0
