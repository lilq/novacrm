"""轨迹评测（V3-P0-4）：从 agent_runs.tool_calls 回放最近运行，按 skill 判定过程质量。

判分维度（AI_EVAL 轨迹层）：
  - min_runs：窗口内至少有多少次运行（不足 → skip_no_data，不伪造通过）
  - min_turns：平均轮数下限（多步能力是否真的发生）
  - require_tools：期望出现的工具步骤（如 llm.evaluate / kb.search / memory.search）
  - max_degraded_rate：降级率上限
  - max_latency_p95_ms：运行延迟 P95 上限

用法：
  cd server && NOVA_DATABASE_URL=... python scripts/eval_trajectory.py --tenant 1 --days 7

设计口径：无数据 = SKIP（exit 0，显式标注），有数据但不达标 = FAIL（exit 1）。
不读 prompt / 答案原文；只读 agent_runs 的步骤摘要与计数。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from ai.ledger import AgentRun  # noqa: E402
from infra.db import bind_tenant, get_session_factory  # noqa: E402

DEFAULT_CASES = Path(__file__).resolve().parent.parent / "ai" / "evals" / "trajectory" / "cases.jsonl"


def _p95(values: list[int]) -> int | None:
    if not values:
        return None
    values = sorted(values)
    return values[math.ceil(0.95 * len(values)) - 1]


def _steps(row: AgentRun) -> list[dict]:
    return [s for s in (row.tool_calls or []) if isinstance(s, dict)]


def _judge(case: dict, rows: list[AgentRun]) -> dict:
    runs = len(rows)
    if runs == 0:
        return {"case_id": case["case_id"], "skill": case["skill"], "status": "skip_no_data",
                "runs": 0, "note": "窗口内无运行——不伪造通过（nightly 告警仅提示样本不足）"}
    turns = [int(r.turns) for r in rows if r.turns is not None]
    turns_avg = round(sum(turns) / len(turns), 2) if turns else None
    degraded_rate = round(sum(1 for r in rows if r.degraded) / runs, 4)
    tools: set[str] = set()
    for r in rows:
        tools.update(str(s.get("tool") or "") for s in _steps(r))
    latency = _p95([int(r.latency_ms) for r in rows if r.latency_ms is not None])
    required = set(case.get("require_tools") or [])
    checks = {
        "min_runs": runs >= int(case.get("min_runs") or 1),
        "min_turns": turns_avg is not None and turns_avg >= float(case.get("min_turns") or 0),
        "require_tools": required.issubset(tools),
        "max_degraded_rate": degraded_rate <= float(case.get("max_degraded_rate", 1.0)),
        "max_latency_p95_ms": latency is not None and latency <= int(case.get("max_latency_p95_ms") or 10**9),
    }
    return {
        "case_id": case["case_id"], "skill": case["skill"],
        "status": "pass" if all(checks.values()) else "fail",
        "runs": runs, "turns_avg": turns_avg, "degraded_rate": degraded_rate,
        "tools": sorted(t for t in tools if t), "latency_p95_ms": latency,
        "checks": checks,
    }


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", type=int, default=int(os.environ.get("NOVA_EVAL_TENANT", "0")))
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--cases", default=str(DEFAULT_CASES))
    args = ap.parse_args()

    cases = [json.loads(line) for line in Path(args.cases).read_text(encoding="utf-8").splitlines()
             if line.strip()]
    since = datetime.now(UTC) - timedelta(days=args.days)
    factory = get_session_factory()
    results: list[dict] = []
    async with factory() as session:
        await bind_tenant(session, args.tenant)
        for case in cases:
            rows = (await session.execute(
                select(AgentRun).where(
                    AgentRun.tenant_id == args.tenant,
                    AgentRun.skill == case["skill"],
                    AgentRun.gmt_create_time >= since,
                ).order_by(AgentRun.gmt_create_time.desc()).limit(500)
            )).scalars().all()
            results.append(_judge(case, list(rows)))

    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    failed = [r for r in results if r["status"] == "fail"]
    skipped = [r for r in results if r["status"] == "skip_no_data"]
    print(f"\n轨迹评测：pass={len(results) - len(failed) - len(skipped)} fail={len(failed)} "
          f"skip={len(skipped)}（tenant={args.tenant} days={args.days}）")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
