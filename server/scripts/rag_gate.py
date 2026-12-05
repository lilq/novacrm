"""RAG 质量门禁（AI_KB_DESIGN §8.2：Recall@8 ≥0.85、引用正确率 ≥0.95）。

与 rag_experiment.py 的区别：实验轨道只出对照报告、不阻断；本脚本是 **fail-closed 门禁**——
指标不达标退出码 1，接 `make rag-gate`（gate-full）与夜间流水线。

口径：
- Recall@8：目标文档标题出现在检索 top8 即命中（16 问合成标书/制度语料，方向性但真实）；
- 引用正确率：答案层 citations[].verified（逐字回指 chunk）为真 / 全部引用；
  被拒答（无引用）不计入分母，但答出率过低（<50%）直接判失败——防止「全拒答」刷高正确率；
- rerank_degraded / answer_degraded 计数进报告：本地 reranker 或模型不可用时**不得伪造成通过**。

用法（宿主，需本地模型 8088/8090 与 PG/Valkey 可达）：
  NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
  NOVA_EMBED_MODEL_PATH=/home/lileiqiang/models/Qwen/Qwen3-Embedding-0.6B \
  NOVA_LLM_LOCAL_URL=http://172.30.0.1:8088/v1 NOVA_LLM_LOCAL_KEY=nova-dev-local-key \
  NOVA_RERANK_URL=http://172.30.0.1:8090 NOVA_RERANK_KEY=nova-dev-rerank-key \
  python scripts/rag_gate.py
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag_experiment import DOCS  # noqa: E402  同一合成语料（16 问）

TENANT_ID = int(os.environ.get("RAG_GATE_TENANT") or 399426470214111232)
_USER_SEQ = iter(range(3001, 3300))


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-recall", type=float, default=0.85)
    ap.add_argument("--min-citation", type=float, default=0.95)
    ap.add_argument("--min-answered", type=float, default=0.5, help="答出率下限（防全拒答刷分）")
    args = ap.parse_args()

    from infra.db import bind_tenant, get_session_factory
    from modules.kb import answer as kb_answer
    from modules.kb import service as kb

    factory = get_session_factory()
    async with factory() as session:
        await bind_tenant(session, TENANT_ID)
        for d in DOCS:
            await kb.ingest_document(session, TENANT_ID, (0, "rag-gate"),
                                     space_key=d["space"], title=d["title"], content=d["body"])
        await session.commit()

        cases = [(d["title"], q) for d in DOCS for q in d["questions"]]
        recall_hits = 0
        rr_sum = 0.0
        answered = refused = degraded = 0
        cited = verified = 0
        rerank_degraded = 0
        details = []
        for want_title, q in cases:
            uid = next(_USER_SEQ)
            out = await kb.search(session, TENANT_ID, uid, q, k=8)
            hits = out.get("hits") or []
            titles = [h.get("title") for h in hits]
            hit = want_title in titles
            if hit:
                recall_hits += 1
                rank = titles.index(want_title) + 1
                rr_sum += 1.0 / rank
            if out.get("rerank_degraded"):
                rerank_degraded += 1
            ans = await kb_answer.answer(session, TENANT_ID, 0, q, hits)
            if ans.get("refused"):
                refused += 1
            else:
                answered += 1
            if ans.get("degraded"):
                degraded += 1
            for c in ans.get("citations") or []:
                cited += 1
                if c.get("verified"):
                    verified += 1
            details.append({
                "q": q, "want": want_title, "recall@8": hit,
                "rerank_degraded": bool(out.get("rerank_degraded")),
                "refused": bool(ans.get("refused")),
                "degraded": bool(ans.get("degraded")),
                "citations": len(ans.get("citations") or []),
                "verified": sum(1 for c in (ans.get("citations") or []) if c.get("verified")),
            })

        n = len(cases)
        recall = recall_hits / n if n else 0.0
        citation_acc = (verified / cited) if cited else 0.0
        answer_rate = answered / n if n else 0.0
        report = {
            "date": time.strftime("%Y-%m-%d %H:%M"),
            "tenant": TENANT_ID,
            "corpus": {"docs": len(DOCS), "questions": n},
            "metrics": {
                "recall@8": round(recall, 4),
                "mrr": round(rr_sum / n, 4) if n else 0.0,
                "citation_accuracy": round(citation_acc, 4),
                "answer_rate": round(answer_rate, 4),
                "citations": cited, "citations_verified": verified,
                "refused": refused, "answered": answered, "degraded": degraded,
                "rerank_degraded": rerank_degraded,
            },
            "thresholds": {"recall@8": args.min_recall, "citation_accuracy": args.min_citation,
                           "answer_rate": args.min_answered},
            "pass": False,
            "details": details,
        }
        failures = []
        if recall < args.min_recall:
            failures.append(f"Recall@8 {recall:.3f} < {args.min_recall}")
        if cited == 0:
            failures.append("答案层未产出任何引用（模型不可用或全部拒答）——引用正确率无法达标")
        elif citation_acc < args.min_citation:
            failures.append(f"引用正确率 {citation_acc:.3f} < {args.min_citation}")
        if answer_rate < args.min_answered:
            failures.append(f"答出率 {answer_rate:.3f} < {args.min_answered}（拒答过多）")
        if rerank_degraded:
            failures.append(f"rerank 降级 {rerank_degraded}/{n}（本地 reranker 未生效，检索质量门禁不可信）")
        report["failures"] = failures
        report["pass"] = not failures

        out_dir = Path("var")
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"rag_gate_{time.strftime('%Y%m%d_%H%M%S')}.json"
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({k: report[k] for k in ("metrics", "thresholds", "pass", "failures")},
                         ensure_ascii=False, indent=1))
        print("report:", out_path)
        return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
