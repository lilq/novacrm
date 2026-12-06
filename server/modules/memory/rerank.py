"""记忆重排（P2-1）：复用 KB 的 Qwen3-Reranker 端点做交叉编码，超时/不可达显式降级。

与 KB 的区别：记忆候选通常只有个位数，预算更紧（问答首字前）；默认 0.8s，失败按原分透传。
"""
from __future__ import annotations

import os

import httpx

from infra.log import get_logger

log = get_logger("memory.rerank")

RERANK_TIMEOUT_S = float(os.environ.get("NOVA_MEMORY_RERANK_TIMEOUT_S") or 0.8)
_ENABLED = (os.environ.get("NOVA_MEMORY_RERANK") or "1") not in ("0", "false", "False")


async def rerank(items: list[dict], query: str) -> tuple[list[dict], bool]:
    """返回 (重排后的 items, degraded)。items 需含 value_text/score；失败时原序透传。"""
    if not _ENABLED or not query.strip() or len(items) < 2:
        return items, False
    base_url = (os.environ.get("NOVA_RERANK_URL") or "http://172.30.0.1:8090").rstrip("/")
    key = os.environ.get("NOVA_RERANK_KEY") or ""
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        async with httpx.AsyncClient(timeout=RERANK_TIMEOUT_S) as client:
            resp = await client.post(f"{base_url}/v1/rerank", headers=headers, json={
                "model": "qwen3-reranker-0.6b",
                "query": query[:500],
                "documents": [str(i.get("value_text") or "")[:1200] for i in items],
            })
        if resp.status_code != 200:
            return items, True
        results = resp.json().get("results") or []
        if len(results) != len(items):
            return items, True
        by_index = {int(r.get("index", i)): float(r.get("relevance_score", 0.0))
                    for i, r in enumerate(results)}
        for idx, item in enumerate(items):
            rel = by_index.get(idx, 0.0)
            item["rerank_score"] = round(rel, 4)
            # 交叉编码分优先，保留原综合分作为辅助（信任/时效/置顶仍通过原分与 pinned 排序体现）
            item["score"] = round(0.6 * rel + 0.4 * float(item.get("score") or 0), 4)
        return sorted(items, key=lambda x: -float(x.get("score") or 0)), False
    except (httpx.TimeoutException, httpx.HTTPError, ValueError) as exc:
        await log.awarning("memory rerank degraded", error=str(exc))
        return items, True


__all__ = ["rerank"]
