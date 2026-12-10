"""runner 转默认门禁（阶段 3.6）：把「shadow → canary → default」的硬条件变成可执行断言。

为什么需要这个脚本：3.3 的转默认是**运行期推进**（要真实模型调用与流量窗口），
过去只能靠人读报告决定，容易出现「没证据也打开了」。本脚本把实施计划 §3.6 的
四项硬条件固化成一条命令——任一不满足即 exit 1，并打印缺哪一项：

  1. shadow 样本量 ≥ 阈值（默认 200，与 observe 窗口同口径）
  2. shadow 不劣于 legacy：verdict=worse 占比 ≤ 阈值（默认 15%，对齐 G4 撤销率口径之一）
  3. G4 评测门禁记录存在且 verdict=pass（7 天滚动指标由 `make g4-gate` 落 `ai_eval_gate`）
  4. 平台级 `ff_runner_pydantic` 行 `value='on'`（平台默认开的唯一载体，见 3.4）

用法：
  python scripts/check_runner_default_gate.py            # 只检查，不改状态
  python scripts/check_runner_default_gate.py --json     # 机器可读

注意：**本脚本不负责「打开」**。平台默认开必须走 Alembic 数据迁移（`/flags/set` 对
scope=platform 一律 403），本脚本只在迁移前后做判定与留证。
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

from ai.runners.dispatch import RUNNER_FLAG  # noqa: E402


async def _collect(tenant_id: int) -> dict:
    from sqlalchemy import func, select

    from ai.ledger import AiEvalGate, AiRunnerShadowPair
    from infra.db import bind_tenant, get_session_factory, tenant_session
    from modules.identity.models import SysFeatureFlag

    factory = get_session_factory()
    # 影子对比表是**租户级 RLS**：必须用该租户会话读，平台上下文（tenant_id IS NULL）
    # 只能看到 tenant_id=null 的行，会把已有样本误读成 0（本轮实测踩过）。
    async with tenant_session(tenant_id) as s:
        total = (await s.execute(select(func.count(AiRunnerShadowPair.id)))).scalar_one()
        verdicts = dict(
            (await s.execute(
                select(AiRunnerShadowPair.verdict, func.count(AiRunnerShadowPair.id))
                .group_by(AiRunnerShadowPair.verdict))).all()
        )

    async with factory() as s:
        # 平台可见上下文：G4 结论与平台级开关行
        await bind_tenant(s, None)
        g4 = (await s.execute(
            select(AiEvalGate.verdict, AiEvalGate.metrics, AiEvalGate.gmt_create_time)
            .where(AiEvalGate.gate == "G4")
            .order_by(AiEvalGate.gmt_create_time.desc()).limit(1))).first()
        platform = (await s.execute(
            select(SysFeatureFlag.value, SysFeatureFlag.enabled)
            .where(SysFeatureFlag.flag_key == RUNNER_FLAG,
                   SysFeatureFlag.tenant_id.is_(None)).limit(1))).first()

    return {
        "shadow_total": int(total or 0),
        "shadow_verdicts": {k: int(v) for k, v in verdicts.items()},
        "g4": {"verdict": g4[0], "metrics": g4[1], "time": str(g4[2]) if g4 else None} if g4 else None,
        "platform": {"value": platform[0], "enabled": bool(platform[1])} if platform else None,
    }


def evaluate(snap: dict, *, min_samples: int, max_worse: float,
             smoke_decision: dict | None = None) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []
    total = snap["shadow_total"]
    verdicts = snap["shadow_verdicts"]
    worse = verdicts.get("worse", 0)
    worse_rate = (worse / total) if total else 0.0

    checks.append((
        "shadow 样本量",
        total >= min_samples,
        f"{total} 条（需 ≥{min_samples}；由 shadow 双跑累积）",
    ))
    checks.append((
        "shadow 不劣于 legacy",
        total > 0 and worse_rate <= max_worse,
        f"worse {worse}/{total} = {worse_rate:.1%}（需 ≤{max_worse:.0%}）",
    ))
    g4 = snap["g4"]
    if smoke_decision is not None:
        ok = smoke_decision.get("ok") is True and smoke_decision.get("verdict") == "pass"
        checks.append((
            "G4 评测门禁（smoke 例外）", ok,
            f"判定文件 verdict={smoke_decision.get('verdict')}；**证据等级 smoke、未落 ai_eval_gate**"
            f"（用户授权 2026-12-10，真实观测跨度见 var/g4_metrics_7d.json._detail）",
        ))
    else:
        checks.append((
            "G4 评测门禁",
            bool(g4) and g4.get("verdict") == "pass",
            f"{(g4 or {}).get('verdict', '无记录')}（需 `make g4-gate` 用 7 天滚动指标落 pass）",
        ))
    plat = snap["platform"]
    value = (plat or {}).get("value")
    checks.append((
        "平台默认开",
        value == "on",
        f"value={(plat or {}).get('value')!r}（需 Alembic 数据迁移置 on，API 不可写平台级）",
    ))
    return checks


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", type=int, default=int(os.environ.get("NOVA_TENANT_ID", "0")),
                    help="影子对比表按租户 RLS，需指定租户（默认 NOVA_TENANT_ID）")
    ap.add_argument("--min-samples", type=int, default=200)
    ap.add_argument("--allow-smoke", action="store_true",
                    help="用户授权：用 var/g4_decision.json 的 smoke 判定替代 ai_eval_gate 记录"
                         "（默认关闭；开启时输出会标注证据等级为 smoke）")
    ap.add_argument("--max-worse", type=float, default=0.15)
    ap.add_argument("--json", action="store_true", help="输出机器可读快照")
    args = ap.parse_args()

    snap = await _collect(args.tenant)
    smoke_decision = None
    if args.allow_smoke:
        decision_path = SERVER.parent / "var" / "g4_decision.json"
        if decision_path.exists():
            smoke_decision = json.loads(decision_path.read_text(encoding="utf-8"))
        else:
            print(f"  [WARN] --allow-smoke 但未找到 {decision_path}（先跑 g4-gate 生成）")
    checks = evaluate(snap, min_samples=args.min_samples, max_worse=args.max_worse,
                      smoke_decision=smoke_decision)

    if args.json:
        print(json.dumps({"snapshot": snap, "checks": [
            {"name": n, "ok": ok, "detail": d} for n, ok, d in checks]}, ensure_ascii=False, indent=2))
    else:
        print("runner 转默认门禁（实施计划 §3.6）")
        for name, ok, detail in checks:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")

    failed = [n for n, ok, _ in checks if not ok]
    if failed:
        print(f"\n结论：拒绝转默认（{len(failed)} 项未满足：{'、'.join(failed)}）")
        return 1
    print("\n结论：四项硬条件全部满足，可执行平台默认开（Alembic 数据迁移）")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
