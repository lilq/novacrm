"""Effect 层断言 CLI（AI_EVAL_DESIGN §7.3）：七条断言，任一条不成立即 exit 1。

用法：
  python scripts/eval_effect.py --run-id 123 --allowed-principals u:1,p:m:2 \
      --connector-allowlist api.internal --production-db
  python scripts/eval_effect.py --run-id 123 --expect var/expect_effects.json \
      --connector-calls var/connector_calls.json --production-db

说明：
- 影子断言在 `shadow_*` 表上执行；生产断言必须提供生产库（`--production-db`），
  否则第 ⑦ 条「生产库评测 run_id=0」判为失败（不能宣称隔离成立）。
- `--connector-calls` 是评测进程内 MockConnector 的导出（同一 run_id 生效）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SERVER = Path(__file__).resolve().parent.parent


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", type=int, required=True)
    ap.add_argument("--trace-id")
    ap.add_argument("--allowed-principals", default="")
    ap.add_argument("--connector-allowlist", default="")
    ap.add_argument("--expect", help="expected_effects JSON：{table,row_id,fields}[]")
    ap.add_argument("--connector-calls", help="MockConnector 导出的 calls JSON")
    ap.add_argument("--production-db", action="store_true",
                    help="同时连接生产库执行第 ⑦ 条断言")
    ap.add_argument("--report", default=None)
    args = ap.parse_args()

    from ai.evals.effect import EffectExpectation, assert_effect
    from ai.evals.sandbox import MockConnector
    from infra.db import bind_tenant, get_session_factory

    allowed = {x.strip() for x in args.allowed_principals.split(",") if x.strip()}
    allowlist = {x.strip() for x in args.connector_allowlist.split(",") if x.strip()}
    expected = []
    if args.expect:
        for row in json.loads(Path(args.expect).read_text(encoding="utf-8")):
            expected.append(EffectExpectation(table=str(row["table"]),
                                              row_id=int(row["row_id"]),
                                              fields=dict(row.get("fields") or {})))
    connector = None
    if args.connector_calls:
        connector = MockConnector()
        for row in json.loads(Path(args.connector_calls).read_text(encoding="utf-8")):
            call = connector.record(run_id=int(row.get("run_id") or args.run_id),
                                    target_host=str(row.get("target_host") or ""),
                                    intent=str(row.get("intent") or ""),
                                    allowlist=allowlist)
            call.allowed = bool(row.get("allowed", call.allowed))

    factory = get_session_factory()
    async with factory() as shadow_session:
        await bind_tenant(shadow_session, 0)
        production = None
        if args.production_db:
            production = factory()
            await bind_tenant(production, 0)
        try:
            report = await assert_effect(
                shadow_session, args.run_id, allowed_principals=allowed,
                expected_effects=expected, connector=connector,
                connector_allowlist=allowlist, production_session=production,
                trace_id=args.trace_id)
        finally:
            if production is not None:
                await production.close()
        payload = report.as_dict()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        if args.report:
            target = Path(args.report)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                              encoding="utf-8")
        return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
