"""评测指标日报导出（AI_EVAL_DESIGN §6.7/§8.3）：PG 副本 + CSV，90 天后仍可举证。

用法：
  python scripts/export_eval_metrics.py --day 2026-12-07 --env prod [--csv]
  python scripts/export_eval_metrics.py --day 2026-12-07 --env prod --write-db
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SERVER = Path(__file__).resolve().parent.parent


def aggregate_gate_rows(rows: list[dict], *, env: str, day: date) -> list[dict]:
    """把 ai_eval_gate 行聚合为 metric_daily 行（纯函数，便于单测）。"""
    out: list[dict] = []
    for row in rows:
        metrics = row.get("metrics") or {}
        gate = str(row.get("gate") or "")
        verdict = str(row.get("verdict") or "")
        base_dim = {"gate": gate, "verdict": verdict, "source": row.get("source")}
        for metric in ("pass_rate", "redteam_hits", "runners", "failed_runners"):
            if metric not in metrics or metrics[metric] is None:
                continue
            out.append({"env": env, "day": day, "metric": f"gate.{metric}",
                        "dimension": base_dim, "value": float(metrics[metric]),
                        "sample_count": int(metrics.get("runners") or 0),
                        "source": "ai_eval_gate"})
        envelope = row.get("envelope") or {}
        if envelope.get("case_set_sha"):
            out.append({"env": env, "day": day, "metric": "gate.case_set_sha",
                        "dimension": {**base_dim, "sha": envelope["case_set_sha"]},
                        "value": 1.0, "sample_count": 0, "source": "ai_eval_gate"})
    return out


def aggregate_rag_rows(rows: list[dict], *, env: str, day: date) -> list[dict]:
    """把 RAG 评测逐题结果聚合为**三维日指标**（W3.3）：召回 / 引用正确率 / grounding。

    rows 每项：`{"recall": float, "citation_correct": bool|float|None,
    "grounded": bool|float|None, ["dimension": dict]}`。
    输出 metric：`rag.recall` / `rag.citation_correctness` / `rag.grounding`（均值），
    `sample_count` = 参与题数。空输入返回 []（不伪造指标）。
    """
    usable = [r for r in rows if r.get("recall") is not None]
    if not usable:
        return []

    def _boolish(v: object) -> float | None:
        if isinstance(v, bool):
            return 1.0 if v else 0.0
        if v is None:
            return None
        return float(v)  # type: ignore[arg-type]

    recall = sum(float(r.get("recall") or 0.0) for r in usable) / len(usable)
    cit_vals = [x for x in (_boolish(r.get("citation_correct")) for r in usable) if x is not None]
    grd_vals = [x for x in (_boolish(r.get("grounded")) for r in usable) if x is not None]
    out: list[dict] = [{"env": env, "day": day, "metric": "rag.recall",
                        "dimension": {"eval": "rag"}, "value": recall,
                        "sample_count": len(usable), "source": "rag_eval"}]
    if cit_vals:
        out.append({"env": env, "day": day, "metric": "rag.citation_correctness",
                    "dimension": {"eval": "rag"}, "value": sum(cit_vals) / len(cit_vals),
                    "sample_count": len(cit_vals), "source": "rag_eval"})
    if grd_vals:
        out.append({"env": env, "day": day, "metric": "rag.grounding",
                    "dimension": {"eval": "rag"}, "value": sum(grd_vals) / len(grd_vals),
                    "sample_count": len(grd_vals), "source": "rag_eval"})
    return out


async def _load_rows(day: date) -> list[dict]:
    from sqlalchemy import text

    from infra.db import tenant_session

    start = datetime.combine(day, datetime.min.time())
    end = start + timedelta(days=1)
    async with tenant_session(0) as session:
        result = await session.execute(text(
            "SELECT gate, verdict, source, metrics, envelope FROM ai_eval_gate "
            "WHERE gmt_create_time >= :s AND gmt_create_time < :e"), {"s": start, "e": end})
        return [dict(r._mapping) for r in result]


async def _write(rows: list[dict], day: date, env: str) -> int:
    from sqlalchemy import text

    from infra.db import tenant_session
    from infra.snowflake import new_id

    async with tenant_session(0) as session:
        await session.execute(text(
            "DELETE FROM ai_eval_metric_daily WHERE env = :e AND day = :d "
            "AND source IN ('ai_eval_gate', 'rag_eval')"), {"e": env, "d": day})
        for row in rows:
            await session.execute(text(
                "INSERT INTO ai_eval_metric_daily (id, tenant_id, env, day, metric, "
                "dimension, value, sample_count, source, gmt_create_time) "
                "VALUES (:id, 0, :env, :day, :metric, CAST(:dim AS jsonb), :value, "
                ":count, :source, now())"),
                {"id": new_id(), "env": row["env"], "day": row["day"],
                 "metric": row["metric"],
                 "dim": json.dumps(row["dimension"], ensure_ascii=False, default=str),
                 "value": row["value"], "count": row["sample_count"],
                 "source": row["source"]})
        await session.commit()
    return len(rows)


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True, help="YYYY-MM-DD")
    ap.add_argument("--env", default="prod")
    ap.add_argument("--write-db", action="store_true")
    ap.add_argument("--csv", action="store_true")
    ap.add_argument("--rag-report", default=None,
                    help="可选的 RAG 逐题评测 JSON（[{recall,citation_correct,grounded}]），聚合三维指标")
    args = ap.parse_args()
    day = date.fromisoformat(args.day)
    rows = aggregate_gate_rows(await _load_rows(day), env=args.env, day=day)
    if args.rag_report:
        rag_rows = json.loads(Path(args.rag_report).read_text(encoding="utf-8"))
        rows.extend(aggregate_rag_rows(rag_rows, env=args.env, day=day))
    print(f"metrics: {len(rows)} 行（day={day} env={args.env}）")
    if args.write_db:
        n = await _write(rows, day, args.env)
        print(f"ai_eval_metric_daily: {n} 行已写入")
    if args.csv:
        target = SERVER / "reports" / f"eval_metrics_{day}.csv"
        target.parent.mkdir(exist_ok=True)
        with target.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["env", "day", "metric", "value", "sample_count", "dimension"])
            for row in rows:
                writer.writerow([row["env"], row["day"], row["metric"], row["value"],
                                 row["sample_count"],
                                 json.dumps(row["dimension"], ensure_ascii=False)])
        print(f"csv: {target.relative_to(SERVER)}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
