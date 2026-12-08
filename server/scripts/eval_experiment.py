"""Langfuse Experiments 接入（AI_EVAL_DESIGN §5.4/§6.4）：把 runner 结果挂到 dataset item。

输入 results JSONL：`{"case_id": "...", "trace_id": "...", "pass": true, "score": 0.9}`。
- 每个 case 找到平台 dataset item，POST dataset-run-items（run_name + trace_id）。
- 同 run 的确定性结论用 Scores API 写回（`eval.case_pass`）。
- 平台不可用 → exit 1（fail-closed）；G3 可用该 experiment 结论作证据。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--results", required=True)
    ap.add_argument("--score-name", default="eval.case_pass")
    args = ap.parse_args()

    from infra.langfuse_eval import LangfuseEvalClient, LangfuseEvalError

    rows = [json.loads(line) for line in Path(args.results).read_text(encoding="utf-8").splitlines()
            if line.strip()]
    try:
        client = LangfuseEvalClient.from_env()
        items = await client.list_dataset_items(args.dataset)
        by_case = {str((it.get("metadata") or {}).get("case_id")): it for it in items}
        linked = scored = missing = 0
        for row in rows:
            case_id = str(row.get("case_id") or "")
            trace_id = row.get("trace_id")
            item = by_case.get(case_id)
            if item is None:
                missing += 1
                continue
            if trace_id:
                await client.link_dataset_run_item(
                    run_name=args.run_name, dataset_item_id=str(item.get("id")),
                    trace_id=str(trace_id),
                    metadata={"case_id": case_id, "run_name": args.run_name})
                linked += 1
                await client.create_score(trace_id=str(trace_id), name=args.score_name,
                                          value=1.0 if row.get("pass") else 0.0,
                                          comment=f"run={args.run_name} case={case_id}")
                scored += 1
    except LangfuseEvalError as exc:
        print(f"FAIL: {exc}")
        return 1
    print(f"experiment: run={args.run_name} linked={linked} scored={scored} "
          f"missing={missing} total={len(rows)}")
    return 0 if missing == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
