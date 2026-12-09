"""检索消融（W3.2）：对比“关/开关键词路”的 Recall@K 与引用命中率。

纯度量 + 可注入 search 函数，便于离线单测；真实运行由脚本接 `modules.kb.service.search`
的不同 profile（接模型/DB 后）。注意：此处把“检索命中的顶层 id”近似为 citation 集合，
细粒度引用正确率（逐字回指）仍由既有 `rag_gate` 评测给出。
"""

from __future__ import annotations

from typing import Awaitable, Callable

SearchFn = Callable[[str], Awaitable[list[str]]]


def recall_at_k(ranked_ids: list[str], relevant_ids: list[str], k: int = 8) -> float:
    relevant = {str(x) for x in relevant_ids}
    if not relevant:
        return 0.0
    top = {str(x) for x in list(ranked_ids)[:k]}
    return len(relevant & top) / len(relevant)


def citation_accuracy(cited_ids: list[str], relevant_ids: list[str]) -> float:
    cited = [str(x) for x in cited_ids]
    if not cited:
        return 0.0
    relevant = {str(x) for x in relevant_ids}
    return sum(1 for c in cited if c in relevant) / len(cited)


async def run_ablation(cases: list[dict], search_single: SearchFn, search_hybrid: SearchFn,
                       *, k: int = 8) -> dict:
    """对每个 case 分别跑 single / hybrid 检索，返回平均 Recall@K 与引用命中率。"""
    def avg(xs: list[float]) -> float:
        return round(sum(xs) / len(xs), 4) if xs else 0.0

    s_rec, s_cit, h_rec, h_cit = [], [], [], []
    for case in cases:
        q = case["query"]
        rel = case.get("relevant_ids") or []
        rs = await search_single(q)
        rh = await search_hybrid(q)
        s_rec.append(recall_at_k(rs, rel, k))
        s_cit.append(citation_accuracy(rs, rel))
        h_rec.append(recall_at_k(rh, rel, k))
        h_cit.append(citation_accuracy(rh, rel))
    return {
        "cases": len(cases),
        "single": {"recall": avg(s_rec), "citation": avg(s_cit)},
        "hybrid": {"recall": avg(h_rec), "citation": avg(h_cit)},
    }


__all__ = ["recall_at_k", "citation_accuracy", "run_ablation"]
