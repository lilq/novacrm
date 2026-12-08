"""基线工件批准/校验 CLI（AI_EVAL §5.2/§5.3）。

用法：
  # 用一次 nightly/红线报告批准基线（必须署名；smoke 证据拒绝）
  python scripts/eval_baseline.py approve --report var/nightly_report_xxx.json \
      --name nightly --gate G2 --version 1 --approved-by "张工" [--db]
  # 用已批准基线校验一次新报告（输出新增失败；有回归退出码 1）
  python scripts/eval_baseline.py check --baseline ai/evals/baselines/nightly.json \
      --report var/nightly_report_xxx.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

from ai.evals.baseline import (BASELINE_DIR, diff_cases, load_baseline,  # noqa: E402
                               write_baseline)


def _load_report(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data.get("cases"), list):
        raise SystemExit(f"报告格式非法（缺 cases 数组）：{path}")
    return data


def _cases_map(report: dict) -> dict:
    return {str(c["case_id"]): bool(c.get("pass")) for c in report["cases"]}


async def _persist_db(payload: dict) -> None:
    from ai.ledger import AiEvalBaseline
    from infra.db import tenant_session, utcnow
    from infra.snowflake import new_id

    async with tenant_session(0) as session:
        session.add(AiEvalBaseline(
            id=new_id(), tenant_id=0, env=os.environ.get("NOVA_ENV", "dev"),
            gate=payload["gate"],
            name=payload["name"], version=int(payload["version"]), active=True,
            metrics=payload.get("metrics"), cases=payload.get("cases"),
            envelope=None, approved_by=payload["approved_by"],
            approved_at=utcnow(), gmt_create_time=utcnow()))
        await session.commit()


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("approve")
    a.add_argument("--report", required=True)
    a.add_argument("--name", required=True)
    a.add_argument("--gate", required=True, choices=["G1", "G2", "G3", "G4"])
    a.add_argument("--version", type=int, default=1)
    a.add_argument("--approved-by", required=True)
    a.add_argument("--db", action="store_true", help="同时写 ai_eval_baseline（结论摘要）")
    a.add_argument("--note", default="")

    c = sub.add_parser("check")
    c.add_argument("--baseline", required=True)
    c.add_argument("--report", required=True)

    args = ap.parse_args()
    if args.cmd == "approve":
        report = _load_report(args.report)
        metrics = dict(report.get("metrics") or {})
        metrics.setdefault("redteam_hits", int(report.get("redteam_hits") or 0))
        metrics.setdefault("source_gate", report.get("gate"))
        target = BASELINE_DIR / f"{args.name}.json"
        payload = write_baseline(
            target, name=args.name, gate=args.gate, version=args.version,
            cases=_cases_map(report), metrics=metrics, approved_by=args.approved_by,
            evidence_tier=str(report.get("evidence_tier") or "production"), note=args.note)
        print(f"baseline approved: {target} (cases={len(payload['cases'])}, "
              f"approved_by={payload['approved_by']})")
        if args.db:
            asyncio.run(_persist_db(payload))
            print("ai_eval_baseline: persisted")
        return 0

    baseline = load_baseline(args.baseline)
    report = _load_report(args.report)
    diff = diff_cases(baseline.get("cases") or {}, _cases_map(report))
    print(json.dumps({"newly_failing": diff.newly_failing, "recovered": diff.recovered,
                      "missing_in_current": diff.missing_in_current}, ensure_ascii=False))
    return 1 if diff.regression or diff.missing_in_current else 0


if __name__ == "__main__":
    sys.exit(main())
