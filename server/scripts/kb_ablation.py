"""关键词路消融（W3.2）：先量化边际贡献，再谈是否引入 BM25 等扩展。

对比 `full` 与 `no_kw` / `no_vec` / `no_meta` 的 top-k 结果差异率（1 − Jaccard）。
差异越大 = 该召回路对结果影响越大。需活库 + 模型；不可用时 SKIP（不伪造结论）。

用法：
  python scripts/kb_ablation.py --tenant 0 --queries queries.txt --k 8
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules.kb.search_profile import recall_delta  # noqa: E402
from modules.kb.service import search  # noqa: E402

_PROFILES = ["no_kw", "no_vec", "no_meta"]


async def _run(tenant: int, queries: list[str], k: int) -> None:
    from infra.db import tenant_session

    deltas: dict[str, list[float]] = {p: [] for p in _PROFILES}
    async with tenant_session(tenant) as session:
        for q in queries:
            full = await search(session, tenant, 0, q, k=k, search_profile="full")
            full_ids = [h["chunk_id"] for h in full.get("hits", [])]
            for p in _PROFILES:
                variant = await search(session, tenant, 0, q, k=k, search_profile=p)
                ids = [h["chunk_id"] for h in variant.get("hits", [])]
                deltas[p].append(recall_delta(full_ids, ids))
    print(f"queries={len(queries)} tenant={tenant} k={k}")
    for p in _PROFILES:
        ds = deltas[p]
        avg = sum(ds) / len(ds) if ds else 0.0
        print(f"  remove[{p}]: 平均边际影响(1-Jaccard)={avg:.3f}  （越大=该路改变结果越多）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", type=int, default=0)
    ap.add_argument("--k", type=int, default=8)
    ap.add_argument("--queries", default=None, help="查询清单文件（每行一条）；缺省用内置样例")
    args = ap.parse_args()
    if args.queries:
        queries = [ln.strip() for ln in Path(args.queries).read_text(encoding="utf-8").splitlines() if ln.strip()]
    else:
        queries = ["报销流程", "合同审批", "客户回款"]
    try:
        asyncio.run(_run(args.tenant, queries, args.k))
    except Exception as exc:  # noqa: BLE001 —— 消融脚本需把不可用原因打全并 SKIP
        print(f"kb_ablation: SKIP —— 需要活库与模型：{type(exc).__name__}: {exc}")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
