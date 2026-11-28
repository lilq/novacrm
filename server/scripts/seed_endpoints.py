"""P52：ai_model_endpoint 表同步（YAML 注册表 → 表，幂等 UPSERT）+ 对账函数。

- sync_endpoints(session)：从 ai.contracts.load_endpoints()（生产+dev 合并）UPSERT 全量；
  YAML 中已删的端点在表中标记 status=retired（不物理删——登记历史）。
- diff_endpoints(rows, yaml_list)：对账差集（check_endpoint_sync.py 机检用）。
- 表化口径（ADR-023）：YAML 为机检权威；运行期读取仍在 contracts（YAML）——本表为治理
  快照与展示面，运行期切表需独立 ADR（异步调用链改造）。
"""
from __future__ import annotations

import time

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from ai.contracts import load_endpoints
from ai.endpoint_models import AiModelEndpoint
from infra.snowflake import new_id

# YAML 契约字段 ↔ 表列映射（未知键已被 contracts._reject_unknown_keys 拦截）
_FIELDS = (
    "endpoint_id", "kind", "provider", "model", "ctx_window", "out_max", "capabilities",
    "serving", "data_policy_fit", "status", "max_concurrency", "first_token_p95_ms",
    "data_class_max", "streaming", "structured_json", "tool_calling", "tier", "byok",
    "weight_revision", "sha256", "base_url",
)


async def sync_endpoints(session: AsyncSession) -> dict:
    """全量同步（幂等）：字段级 diff 后仅更新有变化的行；YAML 已删的标记 retired。"""
    yaml_eps = load_endpoints()
    by_id = {e["endpoint_id"]: e for e in yaml_eps}
    existing = (await session.execute(select(AiModelEndpoint))).scalars().all()
    existing_map = {r.endpoint_id: r for r in existing}

    created = updated = 0
    for eid, ep in by_id.items():
        row = existing_map.get(eid)
        changed = False
        if row is None:
            row = AiModelEndpoint(id=new_id(), endpoint_id=eid)
            session.add(row)
            created += 1
            changed = True
        for f in _FIELDS:
            # 显式 False 是有效值（tool_calling/byok）——只对 None 补默认，禁用 or 链
            new_val = ep.get(f)
            if new_val is None and f == "capabilities":
                new_val = []
            if getattr(row, f, None) != new_val:
                setattr(row, f, new_val)
                changed = True
        row.evidence_tier = "smoke" if ep.get("kind") == "dev" else row.evidence_tier
        row.gmt_modify_time = row.gmt_modify_time if not changed else row.gmt_modify_time
        if changed:
            updated += 1
    for eid, row in existing_map.items():
        if eid not in by_id and row.status != "retired":
            row.status = "retired"  # YAML 已删 → 登记历史保留（不物理删）
            updated += 1
    await session.commit()
    return {"yaml_count": len(yaml_eps), "table_count": len(existing) + created, "created": created, "updated": updated}


def diff_endpoints(rows: list, yaml_eps: list[dict]) -> list[str]:
    """对账差集（机检）：字段级比对，返回不一致清单（空 = 一致）。"""
    problems: list[str] = []
    by_id = {e["endpoint_id"]: e for e in yaml_eps}
    row_map = {r.endpoint_id: r for r in rows}
    for eid, ep in by_id.items():
        row = row_map.get(eid)
        if row is None:
            problems.append(f"{eid}: 表缺失")
            continue
        for f in _FIELDS:
            yaml_val = ep.get(f)
            if yaml_val is None and f == "capabilities":
                yaml_val = []
            row_val = getattr(row, f, None)
            if f == "capabilities":
                row_val = row_val or []
            if row_val != yaml_val:
                problems.append(f"{eid}.{f}: 表={row_val!r} YAML={yaml_val!r}")
    for eid, row in row_map.items():
        if eid not in by_id and row.status != "retired":
            problems.append(f"{eid}: YAML 已删但表 status={row.status}（应 retired）")
    return problems
