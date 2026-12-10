"""G2 成对对比报告（阶段 3.3）：按 skill 输出解析成功率 / 字段一致率 / P95 延迟 / verdict 分布。

数据源：`ai_runner_shadow_pair`（shadow 双跑逐条落库，AI_EVAL §5.2 的 G2 证据面）。

用法：
  python scripts/shadow_report.py --tenant 406135083179896832
  python scripts/shadow_report.py --tenant <id> --min-samples 200 --json

口径：
- 解析成功率：`parse_ok_legacy` / `parse_ok_shadow` 各自的比例（分母 = 该 skill 的样本数）；
- 字段一致率：verdict == "equal" 的占比（确定性判定，见 shadow_sink.judge_verdict）；
- P95 延迟：各自 `latency_ms_*` 的 95 分位；
- tokens：**当前不可得**——`shadow_sink` 未回填 `legacy_call_id`/`shadow_call_id` 指针，
  无法 join `llm_calls` 取 tokens；报告显式标注该列缺失而不是给 0（避免「看起来达标」）。

为什么单列一个脚本：转默认门禁（check_runner_default_gate.py）只判「够不够」，
本脚本给「差在哪」——按 skill 拆开才能看出是某个技能退化还是全局退化。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))


def _p95(values: list[int]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, round(0.95 * (len(ordered) - 1)))
    return ordered[idx]


async def _collect(tenant_id: int) -> list[dict]:
    from sqlalchemy import text

    from infra.db import tenant_session

    async with tenant_session(tenant_id) as s:
        rows = (await s.execute(text(
            "select skill, verdict, parse_ok_legacy, parse_ok_shadow, "
            "latency_ms_legacy, latency_ms_shadow, legacy_call_id, shadow_call_id "
            "from ai_runner_shadow_pair"))).mappings().all()
    return [dict(r) for r in rows]


def build_report(rows: list[dict]) -> dict:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        grouped[str(r["skill"])].append(r)

    per_skill = []
    for skill, items in sorted(grouped.items()):
        total = len(items)
        legacy_ok = sum(1 for i in items if i["parse_ok_legacy"])
        shadow_ok = sum(1 for i in items if i["parse_ok_shadow"])
        equal = sum(1 for i in items if i["verdict"] == "equal")
        worse = sum(1 for i in items if i["verdict"] == "worse")
        both_failed = sum(1 for i in items if i["verdict"] == "both_failed")
        per_skill.append({
            "skill": skill,
            "samples": total,
            "parse_ok_legacy_rate": round(legacy_ok / total, 4),
            "parse_ok_shadow_rate": round(shadow_ok / total, 4),
            "field_equal_rate": round(equal / total, 4),
            "worse_rate": round(worse / total, 4),
            "both_failed_rate": round(both_failed / total, 4),
            "p95_latency_ms_legacy": _p95([i["latency_ms_legacy"] for i in items if i["latency_ms_legacy"]]),
            "p95_latency_ms_shadow": _p95([i["latency_ms_shadow"] for i in items if i["latency_ms_shadow"]]),
            "verdicts": {v: sum(1 for i in items if i["verdict"] == v)
                         for v in ("equal", "better", "worse", "both_failed")},
            "call_id_pointers_filled": sum(
                1 for i in items if i["legacy_call_id"] is not None and i["shadow_call_id"] is not None),
        })

    total = len(rows)
    return {
        "total_samples": total,
        "skills": per_skill,
        "tokens_available": all(s["call_id_pointers_filled"] == s["samples"] for s in per_skill) if per_skill else False,
    }


def print_report(report: dict) -> None:
    print(f"G2 成对对比（样本 {report['total_samples']} 条）")
    if not report["skills"]:
        print("  无样本：先让 runner_backend=shadow 跑出双跑记录")
        return
    header = f"{'skill':<20}{'样本':>6}{'解析(legacy)':>14}{'解析(shadow)':>14}{'字段一致':>10}{'worse':>8}{'P95 L/S(ms)':>16}"
    print(header)
    for s in report["skills"]:
        lat = f"{s['p95_latency_ms_legacy']} / {s['p95_latency_ms_shadow']}"
        print(f"{s['skill']:<20}{s['samples']:>6}"
              f"{s['parse_ok_legacy_rate']:>14.1%}{s['parse_ok_shadow_rate']:>14.1%}"
              f"{s['field_equal_rate']:>10.1%}{s['worse_rate']:>8.1%}"
              f"{lat:>16}")
        print(f"  verdict: {s['verdicts']} · tokens 指针已填 {s['call_id_pointers_filled']}/{s['samples']}")
    if not report["tokens_available"]:
        print("\n注意：`legacy_call_id`/`shadow_call_id` 未回填 → tokens 曲线不可得（sink 缺口，非数据缺失）")


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", type=int, required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    rows = await _collect(args.tenant)
    report = build_report(rows)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_report(report)
    return 0 if report["total_samples"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
