"""Annotation Queue 回灌（AI_EVAL_DESIGN §5.4/§8.2〔E5〕）：只提议、不直写 golden。

- 只拉取已授权租户的条目；`tenant_authorized=false` 或不在 `--authorized-tenants` → 跳过并计数。
- 标注动作写 `ai_eval_annotation`（PG 留痕）；候选 case 导出到 `var/eval_harvest_<queue>.jsonl`，
  由人评审后走 PR 合并（脚本不修改任何 golden 文件）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SERVER = Path(__file__).resolve().parent.parent


def filter_items(items: list[dict], authorized_tenants: set[int]) -> tuple[list[dict], int]:
    """未授权租户条目不进队列/数据集（PRD 8.1 C11）；返回 (保留, 跳过数)。"""
    kept: list[dict] = []
    skipped = 0
    for item in items:
        meta = item.get("metadata") or {}
        tenant = meta.get("tenant_id")
        authorized = meta.get("tenant_authorized")
        if authorized is False:
            skipped += 1
            continue
        if tenant is not None and authorized_tenants:
            try:
                if int(tenant) not in authorized_tenants:
                    skipped += 1
                    continue
            except (TypeError, ValueError):
                skipped += 1
                continue
        kept.append(item)
    return kept, skipped


def _item_tenant(item: dict) -> int:
    """条目所属租户；平台/未标注统一落 tenant_id=0（与 eval_* 平台作业口径一致）。"""
    try:
        return int((item.get("metadata") or {}).get("tenant_id") or 0)
    except (TypeError, ValueError):
        return 0


async def _write_annotations(items: list[dict], *, env: str, queue_id: str) -> int:
    from sqlalchemy import text

    from infra.db import tenant_session
    from infra.snowflake import new_id

    # 表已 FORCE RLS：事务必须按行所属租户绑定，不能再用 tenant 0 会话跨租户写入。
    grouped: dict[int, list[dict]] = {}
    for item in items:
        grouped.setdefault(_item_tenant(item), []).append(item)
    for tenant_id, rows in grouped.items():
        async with tenant_session(tenant_id) as session:
            for item in rows:
                meta = item.get("metadata") or {}
                await session.execute(text(
                    "INSERT INTO ai_eval_annotation (id, tenant_id, env, queue_id, trace_id, "
                    "case_id, action, score, annotator, work_order, note, gmt_create_time) "
                    "VALUES (:id, :t, :env, :q, :trace, :case, :action, CAST(:score AS jsonb), "
                    ":by, :wo, :note, now())"),
                    {"id": new_id(), "t": tenant_id, "env": env, "q": queue_id,
                     "trace": item.get("trace_id") or item.get("traceId"),
                     "case": meta.get("case_id"), "action": str(item.get("action") or "harvest"),
                     "score": json.dumps(item.get("scores") or item.get("score") or {},
                                         ensure_ascii=False),
                     "by": item.get("annotator") or item.get("user_id"),
                     "wo": item.get("work_order"), "note": str(item.get("comment") or "")[:500]})
            await session.commit()
    return len(items)


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--queue-id", required=True)
    ap.add_argument("--env", default="prod")
    ap.add_argument("--authorized-tenants", default="",
                    help="逗号分隔的已授权租户 id（空 = 仅按 tenant_authorized 标记过滤）")
    ap.add_argument("--write-db", action="store_true")
    args = ap.parse_args()
    authorized = {int(x) for x in args.authorized_tenants.split(",") if x.strip()}

    from infra.langfuse_eval import LangfuseEvalClient, LangfuseEvalError

    try:
        client = LangfuseEvalClient.from_env()
        items = await client.list_annotation_queue_items(args.queue_id)
    except LangfuseEvalError as exc:
        print(f"FAIL: {exc}")
        return 1
    kept, skipped = filter_items(items, authorized)
    print(f"queue={args.queue_id} fetched={len(items)} kept={len(kept)} skipped={skipped}")
    candidates = []
    for item in kept:
        meta = item.get("metadata") or {}
        candidates.append({"case_id": meta.get("case_id"), "input": item.get("input"),
                           "expected": item.get("expected_output") or meta.get("correction"),
                           "source": f"langfuse-annotation:{args.queue_id}",
                           "trace_id": item.get("trace_id") or item.get("traceId")})
    target = SERVER / "var" / f"eval_harvest_{args.queue_id.replace('/', '_')}.jsonl"
    target.parent.mkdir(exist_ok=True)
    target.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in candidates),
                      encoding="utf-8")
    print(f"candidates: {target.relative_to(SERVER)}（人工评审后走 PR，不自动合并）")
    if args.write_db:
        n = await _write_annotations(kept, env=args.env, queue_id=args.queue_id)
        print(f"ai_eval_annotation: {n} 行")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
