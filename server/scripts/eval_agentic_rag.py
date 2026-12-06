"""Agentic RAG golden 评测（V3-P0-1）。

指标（与 AI_KB_DESIGN §8.2 对齐并新增多跳项）：
  - Recall：正向用例的命中片段是否包含期望关键词（expect_any 任一）
  - Citation：引用是否逐字校验通过（citations[].verified 全为 true 且有引用）
  - Refusal：负向用例是否正确拒答
  - Sufficiency：多跳充分性判定通过率（agentic.sufficiency.passed）
  - Space：期望空间是否被实际使用

用法（需活库 + 真模型，与 rag_gate 同前置）：
  cd server && NOVA_DATABASE_URL=... NOVA_LLM_LOCAL_URL=... python scripts/eval_agentic_rag.py --tenant 0
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infra.db import bind_tenant, get_session_factory  # noqa: E402
from modules.kb.agentic import answer_agentic  # noqa: E402

CASES = Path(__file__).resolve().parent.parent / "ai" / "evals" / "golden" / "agentic_rag" / "cases.jsonl"


def _hits_text(hits: list[dict]) -> str:
    return " ".join(f"{h.get('title') or ''} {h.get('quote') or ''}" for h in hits)


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", type=int, default=0)
    ap.add_argument("--user", type=int, default=0)
    ap.add_argument("--cases", default=str(CASES))
    args = ap.parse_args()
    cases = [json.loads(line) for line in Path(args.cases).read_text(encoding="utf-8").splitlines()
             if line.strip()]
    factory = get_session_factory()
    results: list[dict] = []
    async with factory() as session:
        await bind_tenant(session, args.tenant)
        for case in cases:
            try:
                out = await answer_agentic(
                    session, tenant_id=args.tenant, user_id=args.user,
                    query=case["query"], space_key=case.get("space_key"))
                await session.commit()
            except Exception as exc:
                await session.rollback()
                results.append({"case_id": case["case_id"], "error": str(exc)[:200]})
                continue
            hits = out["search"].get("hits") or []
            ans, trace = out["answer"], out["agentic"]
            if case.get("expect_refused"):
                results.append({"case_id": case["case_id"], "kind": "negative",
                                "refused": bool(ans.get("refused")),
                                "pass": bool(ans.get("refused"))})
                continue
            text = _hits_text(hits)
            hit = any(k in text for k in case.get("expect_any") or [])
            citations = ans.get("citations") or []
            citation_ok = bool(citations) and all(bool(c.get("verified")) for c in citations)
            used_spaces = {h.get("space_key") for h in hits if h.get("space_key")}
            used_spaces |= set(trace.get("spaces") or [])
            expect_spaces = set(case.get("expect_spaces") or [])
            space_ok = not expect_spaces or bool(used_spaces & expect_spaces)
            results.append({
                "case_id": case["case_id"], "kind": "positive",
                "hit": hit, "citation_ok": citation_ok,
                "space_ok": space_ok,
                "sufficiency": bool((trace.get("sufficiency") or {}).get("passed")),
                "degraded": bool(trace.get("degraded")),
                "rounds": trace.get("rounds"),
                "pass": bool(hit and citation_ok and space_ok),
            })
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    pos = [r for r in results if r.get("kind") == "positive"]
    neg = [r for r in results if r.get("kind") == "negative"]
    err = [r for r in results if "error" in r]
    recall = sum(1 for r in pos if r["hit"]) / len(pos) if pos else 0.0
    citation = sum(1 for r in pos if r["citation_ok"]) / len(pos) if pos else 0.0
    space = sum(1 for r in pos if r["space_ok"]) / len(pos) if pos else 0.0
    suff = sum(1 for r in pos if r["sufficiency"]) / len(pos) if pos else 0.0
    refusal = sum(1 for r in neg if r["refused"]) / len(neg) if neg else 1.0
    print(f"\nRecall={recall:.3f} Citation={citation:.3f} Space={space:.3f} "
          f"Sufficiency={suff:.3f} Refusal={refusal:.3f} errors={len(err)}")
    ok = recall >= 0.85 and citation >= 0.95 and refusal >= 0.90 and space >= 0.80 and not err
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
