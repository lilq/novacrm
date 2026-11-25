"""触发器引擎（B-R02，PRD §5.7.5 / 设计 v2.2 §6.14）——纯规则层。

架构边界（BUILD §4 方向禁令）：本模块只做「事件 → 规则匹配 → TaskCard」，不 import ai/
（推理在 worker 组装层的执行体）；业务路由/worker/scheduler 都可以调用它。

口径：
- 确定性路由：事件按 trigger_rules.yaml 直接下发 TaskCard，不过 LLM（〔AI1〕）
- strength=inferred（规则/定时触发）：只允许 READ、派生层写入与建议卡，**永不自动写业务数据**
  ——硬闸在 worker 执行体（engine 在 TaskCard 上标记，执行体断言）
- 每租户每日上限（daily_cap）：Valkey 计数 trigger:daily:{rule}:{tenant}:{yyyymmdd}
- 增量巡检（〔R31〕）：trigger_cursor 表记录上次处理点，只扫增量
"""
from __future__ import annotations

import functools
from datetime import datetime, timezone
from pathlib import Path

import yaml
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.cache import get_valkey
from infra.log import get_logger

log = get_logger("trigger")

_CONFIG = Path(__file__).resolve().parent.parent.parent / "ai" / "config" / "trigger_rules.yaml"


class TriggerRuleError(RuntimeError):
    pass


@functools.lru_cache(maxsize=1)
def load_rules() -> list[dict]:
    raw = yaml.safe_load(_CONFIG.read_text(encoding="utf-8")) or {}
    rules = raw.get("rules") or []
    if not isinstance(rules, list) or not rules:
        raise TriggerRuleError("trigger_rules.yaml: rules 必须为非空列表")
    ids = set()
    for r in rules:
        for k in ("id", "event", "agent_id", "skill_id", "strength", "daily_cap"):
            if k not in r:
                raise TriggerRuleError(f"trigger_rules.yaml: 规则缺 {k}（{r.get('id')}）")
        if r["id"] in ids:
            raise TriggerRuleError(f"trigger_rules.yaml: 规则 id 重复 {r['id']}")
        ids.add(r["id"])
        if r["strength"] not in ("inferred", "explicit"):
            raise TriggerRuleError(f"trigger_rules.yaml: {r['id']} strength 非法（inferred|explicit）")
    return rules


def match(event_type: str, payload: dict | None = None) -> list[dict]:
    """事件 → 命中规则列表（TaskCard 骨架；确定性路由，不过 LLM）。"""
    cards = []
    for r in load_rules():
        if r["event"] != event_type:
            continue
        cards.append({
            "rule_id": r["id"], "agent_id": r["agent_id"], "skill_id": r["skill_id"],
            "queue_class": r.get("queue_class", "standard"), "strength": r["strength"],
            "daily_cap": int(r.get("daily_cap") or 200),
            "payload": dict(payload or {}), "filter": r.get("filter") or {},
        })
    return cards


async def check_daily_cap(tenant_id: int, rule_id: str, cap: int) -> bool:
    """每租户每日上限（Valkey 计数；不可达 = 不拦——成本闸 fail-open，与配额同口径）。"""
    if cap <= 0:
        return False
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    key = f"trigger:daily:{rule_id}:{tenant_id}:{today}"
    try:
        return int(await get_valkey().get(key) or 0) >= cap
    except Exception as exc:
        log.awarning("trigger daily_cap check degraded (fail-open)", error=str(exc))
        return False


async def incr_daily(tenant_id: int, rule_id: str) -> None:
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    key = f"trigger:daily:{rule_id}:{tenant_id}:{today}"
    try:
        await get_valkey().incrby(key, 1)
        await get_valkey().expire(key, 2 * 86400)
    except Exception as exc:
        log.awarning("trigger daily incr failed", error=str(exc))


async def cursor_last_obj_id(session: AsyncSession, tenant_id: int, cursor_key: str) -> int:
    """增量游标读（〔R31〕）；无记录 = 0（首扫全量一次，此后增量）。"""
    row = (await session.execute(text(
        "SELECT last_obj_id FROM trigger_cursor WHERE id = :k AND tenant_id = :t"),
        {"k": cursor_key, "t": tenant_id})).first()
    return int(row.last_obj_id) if row and row.last_obj_id else 0


async def cursor_advance(session: AsyncSession, tenant_id: int, cursor_key: str,
                         last_obj_id: int, count: int) -> None:
    await session.execute(text(
        "INSERT INTO trigger_cursor (id, tenant_id, last_obj_id, last_count, last_run_at) "
        "VALUES (:k, :t, :oid, :c, now()) "
        "ON CONFLICT (id, tenant_id) DO UPDATE SET last_obj_id = :oid, last_count = :c, "
        "last_run_at = now()"), {"k": cursor_key, "t": tenant_id, "oid": last_obj_id, "c": count})
