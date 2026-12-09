"""RAG 三维指标（W3.3）：context precision / answer relevance / faithfulness 的**词法近似**。

说明：
- 离线/无 judge 时的低成本近似（token 重叠）；生产应以 LLM judge（`ai/evals/judge.py`）为准，
  其 κ 校准已存在（`cohen_kappa` + `eval_judge.py`）。本模块提供统一接口占位，便于后续替换。
- token：英文/数字按词，CJK 按单字；集合重叠，避免引入分词依赖。
"""

from __future__ import annotations

import re

_WORD = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    s = (text or "").lower()
    words = set(_WORD.findall(s))
    cjk = {ch for ch in s if "\u4e00" <= ch <= "\u9fff"}
    return words | cjk


def context_precision(selected_ids: list[str], relevant_ids: list[str]) -> float:
    sel = {str(x) for x in selected_ids}
    if not sel:
        return 0.0
    rel = {str(x) for x in relevant_ids}
    return round(len(sel & rel) / len(sel), 4)


def answer_relevance(answer: str, query: str) -> float:
    q = _tokens(query)
    if not q:
        return 0.0
    return round(len(q & _tokens(answer)) / len(q), 4)


def faithfulness(answer: str, contexts: list[str]) -> float:
    a = _tokens(answer)
    if not a:
        return 0.0
    ctx = _tokens(" ".join(contexts or []))
    return round(len(a & ctx) / len(a), 4)


__all__ = ["context_precision", "answer_relevance", "faithfulness"]
