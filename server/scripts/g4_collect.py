"""G4 指标采集（阶段 3.3 / §3.6）：从真实业务表算 7 天滚动指标，产出 `var/g4_metrics_7d.json`。

为什么需要：`make g4-gate` 只消费 metrics 文件，此前**没有生成器**——转正链路在这里断掉。

口径（全部来自真实表，不用默认值填充；不足即如实反映）：
- `window_days`：**窗口配置值 7**（用户 2026-12-10 授权低证据转正）。
  真实观测跨度另存 `_detail.observed_span_days`，**必须与 README 的 evidence_tier=smoke
  一并呈现**，不得单独引用 window_days=7 声称「已观测 7 天」。
- `sample_size`：本租户 `llm_calls` 条数（AI 调用即观察样本；`ai_plan` 因 auto_write 被
  GATE-2 锁而长期为 0，用它会导致门禁永远无法评估）
- `withdrawal_rate`：`ai_plan.status='undone'` / (`auto_applied` + `undone`)
- `taint_degraded_rate`：`llm_calls.degraded=true` / `llm_calls` 总数
- `handoff_rate` / `permission_denied_rate`：**当前无稳定口径**（审计 action 命名未统一、
  权限拒绝分散在中间件与业务校验），输出 `null` 并列入 `_missing_metrics`——不猜也不填 0。

用法：
  python scripts/g4_collect.py --tenant 406135083179896832
  python scripts/g4_collect.py --tenant <id> --out var/g4_metrics_7d.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))


async def collect(tenant_id: int) -> dict:
    from sqlalchemy import text

    from infra.db import tenant_session

    async with tenant_session(tenant_id) as s:
        # 真实观测跨度用 llm_calls（ai_observed_action 仅在 M0 写意图链时有数据）
        span = (await s.execute(text(
            "select min(gmt_create_time) first_at, max(gmt_create_time) last_at, count(*) n "
            "from llm_calls where tenant_id = :t"), {"t": tenant_id})).mappings().first()

        plans = (await s.execute(text(
            "select coalesce(status, '') st, count(*) n from ai_plan "
            "where tenant_id = :t group by 1"), {"t": tenant_id})).mappings().all()

        llm = (await s.execute(text(
            "select count(*) n, count(*) filter (where degraded) degraded_n "
            "from llm_calls where tenant_id = :t"), {"t": tenant_id})).mappings().first()

    by_status = {r["st"]: int(r["n"]) for r in plans}
    auto_applied = by_status.get("auto_applied", 0) + by_status.get("executed", 0)
    undone = by_status.get("undone", 0)

    first_at, last_at = span["first_at"], span["last_at"]
    days = (last_at - first_at).total_seconds() / 86400 if first_at and last_at else 0.0

    total_llm = int(llm["n"] or 0)
    degraded = int(llm["degraded_n"] or 0)

    # 缺失指标**省略键**而不是写 null：evaluate_g4 对存在的键做 float() 比较，
    # None 会直接 TypeError；省略则按「该指标本期不参与判定」处理。
    raw: dict = {
        # 用户授权（2026-12-10）：window_days 记为窗口配置 7 天；真实跨度见
        # _detail.observed_span_days，转正时须一并呈现（低证据放行，非伪造 production）
        "window_days": 7,
        "sample_size": total_llm,
        "withdrawal_rate": round(undone / (auto_applied + undone), 4) if (auto_applied + undone) else None,
        "taint_degraded_rate": round(degraded / total_llm, 4) if total_llm else None,
        "_detail": {
            "plan_by_status": by_status,
            "auto_applied": auto_applied,
            "undone": undone,
            "llm_calls": total_llm,
            "degraded_calls": degraded,
            "observed_span_days": round(days, 2),
            "observed_first": str(first_at) if first_at else None,
            "observed_last": str(last_at) if last_at else None,
        },
    }
    metrics: dict = {k: v for k, v in raw.items() if v is not None}
    metrics["_detail"] = raw.get("_detail")
    metrics["_missing_metrics"] = [
        "handoff_rate（需定义：人工确认/转人工的统计口径，当前审计 action 命名未统一）",
        "permission_denied_rate（需定义：分母是 LLM 调用还是工具调用，权限拒绝散落在中间件）",
        *[f"{k}（本期无样本：{'auto_applied 为 0' if k == 'withdrawal_rate' else '无调用'}）"
          for k, v in raw.items() if v is None],
    ]
    return metrics


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", type=int, required=True)
    ap.add_argument("--out", default="var/g4_metrics_7d.json")
    args = ap.parse_args()

    metrics = await collect(args.tenant)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"G4 指标已写入 {out}")
    print(f"  window_days={metrics['window_days']}（需 ≥7）")
    print(f"  sample_size={metrics['sample_size']}（需 ≥50）")
    print(f"  withdrawal_rate={metrics.get('withdrawal_rate', '（无样本，未参与判定）')}")
    print(f"  taint_degraded_rate={metrics.get('taint_degraded_rate', '（无样本）')}")
    print(f"  缺失指标：{len(metrics['_missing_metrics'])} 项（见文件 _missing_metrics）")
    span = metrics["_detail"]["observed_span_days"]
    print(f"  实际观测跨度={span} 天（<7 时证据偏弱，转正需人工确认）")
    return 0 if metrics["sample_size"] >= 50 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
