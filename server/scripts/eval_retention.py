"""评测数据保留与删除权作业（AI_EVAL_DESIGN §8.3/§8.4）。

- trace 明细：90 天 TTL（ClickHouse 兜底）+ 平台 DELETE API 主动删除；默认 dry-run。
- 门禁结论/基线/指标日报永久保留（不删 PG）。
- 删除权：按租户清理 `ai_eval_annotation`（评测侧副本）；golden 由 KB/MEMORY 级联清单处理。
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def _plan_traces(days: int) -> list[str]:
    from infra.langfuse_eval import LangfuseEvalClient

    client = LangfuseEvalClient.from_env()
    cutoff = datetime.now(UTC) - timedelta(days=days)
    trace_ids: list[str] = []
    page = 1
    while True:
        data = await client.list_traces(from_ts=datetime(2000, 1, 1, tzinfo=UTC),
                                       to_ts=cutoff, page=page, limit=100)
        rows = data.get("data") or []
        trace_ids.extend(str(r.get("id")) for r in rows if r.get("id"))
        total = int((data.get("meta") or {}).get("totalItems") or 0)
        if not rows or len(trace_ids) >= total:
            break
        page += 1
    return trace_ids


async def _purge_annotations(tenants: list[int]) -> int:
    from sqlalchemy import text

    from infra.db import tenant_session

    # 表已 FORCE RLS：逐租户绑定事务，tenant 0 会话看不到/删不掉其它租户的行。
    total = 0
    for tenant_id in tenants:
        async with tenant_session(tenant_id) as session:
            result = await session.execute(text(
                "DELETE FROM ai_eval_annotation WHERE tenant_id = :tid"), {"tid": tenant_id})
            await session.commit()
            total += int(result.rowcount or 0)
    return total


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--apply", action="store_true", help="实际执行删除（默认只出计划）")
    ap.add_argument("--purge-tenant", default="",
                    help="删除权工单：逗号分隔租户 id（清理评测侧标注副本）")
    args = ap.parse_args()

    trace_ids = await _plan_traces(args.days)
    print(f"traces older than {args.days}d: {len(trace_ids)}")
    if args.apply and trace_ids:
        from infra.langfuse_eval import LangfuseEvalClient

        client = LangfuseEvalClient.from_env()
        for start in range(0, len(trace_ids), 1000):
            await client.delete_traces(trace_ids[start:start + 1000])
            print(f"deleted batch {start}..{min(start + 1000, len(trace_ids))}")
    if not args.apply:
        print("dry-run：加 --apply 执行删除")

    tenants = [int(x) for x in args.purge_tenant.split(",") if x.strip()]
    if tenants:
        if args.apply:
            n = await _purge_annotations(tenants)
            print(f"ai_eval_annotation purged: {n} rows（tenants={tenants}）")
        else:
            print(f"dry-run：将清理 ai_eval_annotation tenants={tenants}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
