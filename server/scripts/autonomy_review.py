"""W2.4 自治评审 CLI：离线（metrics JSON）或直连 DB（--db --tenant）生成晋级建议。

离线：
  python scripts/autonomy_review.py --metrics-file var/autonomy_metrics.json
直连（需 PG）：
  python scripts/autonomy_review.py --db --tenant 399428938440380416

输出每个目标的 {decision, reason, metrics}（建议，供平台审批；不自动改配置）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.autonomy import rates_from_counts
from ai.autonomy_review import load_targets, recommend


def _from_file(path: str):
    raw = json.loads(open(path, encoding="utf-8").read())
    metrics = {}
    for key, c in raw.items():
        agent, _, skill = key.partition("|")
        metrics[(agent, skill)] = rates_from_counts(
            triggers=int(c.get("triggers", 0)), days=float(c.get("days", 0)),
            accepted=int(c.get("accepted", 0)), dismissed=int(c.get("dismissed", 0)),
            expired=int(c.get("expired", 0)), auto_applied=int(c.get("auto_applied", 0)),
            undone=int(c.get("undone", 0)))
    return metrics


async def _from_db(tenant_id: int):
    from ai.autonomy_query import build_metrics
    from infra.db import tenant_session

    targets = load_targets()
    async with tenant_session(tenant_id) as session:
        return await build_metrics(session, targets, tenant_id=tenant_id)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--metrics-file", default=None)
    ap.add_argument("--db", action="store_true")
    ap.add_argument("--tenant", type=int, default=None)
    args = ap.parse_args()

    targets = load_targets()
    if args.db:
        if args.tenant is None:
            print("--db 需要 --tenant")
            return 2
        metrics = asyncio.run(_from_db(args.tenant))
    elif args.metrics_file:
        metrics = _from_file(args.metrics_file)
    else:
        print("需提供 --metrics-file 或 --db --tenant")
        return 2

    print(json.dumps(recommend(targets, metrics), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
