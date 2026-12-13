"""周报事实包构建（AI_INSIGHT_GOVERNANCE_DESIGN §4.2）。

口径：
- 指标、环比、Top 对象、证据索引全部由代码/ SQL 产出；LLM 不参与；
- 每个指标查询独立捕获失败，写入 data_quality.missing_sources，不把失败伪装成 0；
- 输出 payload + payload_sha + data_quality，供 ai_fact_bundle 落库与渲染。
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.log import get_logger
from modules.insights.scoring import score_brief_item

log = get_logger("report.facts")

WEEK_DAYS = 7


def sha256_json(payload: dict) -> str:
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def resolve_period(period: str | None = None, now: datetime | None = None) -> tuple[date, date]:
    """支持 `YYYY-MM-DD~YYYY-MM-DD` / `last_week` / 空（最近 7 天）。"""
    today = (now or datetime.now(UTC)).date()
    if period and "~" in period:
        start_s, end_s = period.split("~", 1)
        return date.fromisoformat(start_s.strip()), date.fromisoformat(end_s.strip())
    if period in (None, "", "last_week", "last7"):
        return today - timedelta(days=WEEK_DAYS), today
    raise ValueError(f"非法 period：{period}（期望 YYYY-MM-DD~YYYY-MM-DD 或 last_week）")


def _change(this_v: int | None, last_v: int | None) -> float | None:
    if this_v is None or last_v is None:
        return None
    if not last_v:
        return None if not this_v else 1.0
    return round((this_v - last_v) / last_v, 2)


def _source(name: str, sql: str, params: dict) -> tuple[str, str, dict]:
    return name, sql, params


async def _scalar(session: AsyncSession, *, source: str, sql: str, params: dict,
                  missing: list[str], row_counts: dict[str, int]) -> int | None:
    try:
        value = (await session.execute(text(sql), params)).scalar()
        row_counts[source] = 1
        return int(value or 0)
    except Exception as exc:  # noqa: BLE001 —— 单指标失败必须降级为数据缺口，不阻断整包
        missing.append(source)
        await log.awarning("weekly fact query failed", source=source, error=str(exc)[:200])
        return None


def _metric(this_v: int | None, last_v: int | None) -> dict:
    return {"this": this_v, "last": last_v, "change": _change(this_v, last_v)}


async def build_weekly_factpack(
    session: AsyncSession,
    *,
    tenant_id: int,
    period: str | None = None,
    now: datetime | None = None,
) -> dict:
    """构建周报事实包；返回 {payload, payload_sha, data_quality}。"""
    now = now or datetime.now(UTC)
    start, end = resolve_period(period, now)
    prev_start = start - timedelta(days=WEEK_DAYS)
    p = {"t": tenant_id, "s": start.isoformat(), "e": end.isoformat(),
         "ps": prev_start.isoformat(), "pe": start.isoformat()}
    missing: list[str] = []
    row_counts: dict[str, int] = {}

    queries = {
        "leads_new": (
            "SELECT count(*) FROM crm_lead WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND gmt_create_time >= :s AND gmt_create_time < :e",
            "SELECT count(*) FROM crm_lead WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND gmt_create_time >= :ps AND gmt_create_time < :pe",
        ),
        "opps_new": (
            "SELECT count(*) FROM crm_opportunity WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND gmt_create_time >= :s AND gmt_create_time < :e",
            "SELECT count(*) FROM crm_opportunity WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND gmt_create_time >= :ps AND gmt_create_time < :pe",
        ),
        "opps_won": (
            "SELECT count(*) FROM crm_opportunity WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND stage_code='won' AND gmt_modify_time >= :s AND gmt_modify_time < :e",
            "SELECT count(*) FROM crm_opportunity WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND stage_code='won' AND gmt_modify_time >= :ps AND gmt_modify_time < :pe",
        ),
        "contracts_new": (
            "SELECT count(*) FROM crm_contract WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND gmt_create_time >= :s AND gmt_create_time < :e",
            "SELECT count(*) FROM crm_contract WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND gmt_create_time >= :ps AND gmt_create_time < :pe",
        ),
        "receivable_sum": (
            "SELECT COALESCE(sum(money),0) FROM crm_receivables WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND check_status=2 AND COALESCE(return_time, gmt_create_time) >= :s "
            "AND COALESCE(return_time, gmt_create_time) < :e",
            "SELECT COALESCE(sum(money),0) FROM crm_receivables WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND check_status=2 AND COALESCE(return_time, gmt_create_time) >= :ps "
            "AND COALESCE(return_time, gmt_create_time) < :pe",
        ),
        "activities": (
            "SELECT count(*) FROM crm_activity WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND gmt_create_time >= :s AND gmt_create_time < :e",
            "SELECT count(*) FROM crm_activity WHERE tenant_id=:t AND deleted_at IS NULL "
            "AND gmt_create_time >= :ps AND gmt_create_time < :pe",
        ),
    }
    metrics: dict[str, dict] = {}
    for name, (cur_sql, prev_sql) in queries.items():
        this_v = await _scalar(session, source=f"{name}.this", sql=cur_sql, params=p,
                               missing=missing, row_counts=row_counts)
        last_v = await _scalar(session, source=f"{name}.last", sql=prev_sql, params=p,
                               missing=missing, row_counts=row_counts)
        metrics[name] = _metric(this_v, last_v)

    top_opportunities: list[dict] = []
    try:
        rows = (await session.execute(text(
            "SELECT o.id, o.project_name, o.estimate_amount, o.win_rate, o.estimate_bid_date, "
            "       c.customer_name "
            "FROM crm_opportunity o LEFT JOIN crm_customer c "
            "  ON c.id = o.customer_id AND c.tenant_id = o.tenant_id "
            "WHERE o.tenant_id = :t AND o.deleted_at IS NULL "
            "  AND (o.stage_code IS NULL OR o.stage_code NOT IN ('lost','closed')) "
            "ORDER BY o.estimate_amount DESC NULLS LAST, o.id DESC LIMIT 5"), p)).mappings().all()
        row_counts["top_opportunities"] = len(rows)
        for r in rows:
            bid = r["estimate_bid_date"]
            days_to_deadline = None
            if bid is not None:
                if bid.tzinfo is None:
                    bid = bid.replace(tzinfo=UTC)
                days_to_deadline = max(0.0, (bid - now).total_seconds() / 86400.0)
            score = score_brief_item({
                "type": "opportunity",
                "_features": {
                    "amount": float(r["estimate_amount"] or 0),
                    "win_rate": r["win_rate"],
                    "days_to_deadline": days_to_deadline,
                    "days_since_touch": None,
                    "days_since_created": None,
                },
                "_score_reasons": [f"金额 {float(r['estimate_amount'] or 0):,.0f}"] if r["estimate_amount"] else [],
            }, now=now)
            top_opportunities.append({
                "id": str(r["id"]), "name": r["project_name"],
                "customer_name": r["customer_name"],
                "amount": float(r["estimate_amount"] or 0),
                "win_rate": r["win_rate"],
                "days_to_deadline": round(days_to_deadline, 1) if days_to_deadline is not None else None,
                "score": score["score"],
                "score_components": score["components"],
                "score_reasons": score["reasons"],
            })
    except Exception as exc:  # noqa: BLE001
        missing.append("top_opportunities")
        await log.awarning("weekly top opportunities query failed", error=str(exc)[:200])

    evidence: dict[str, object] = {}
    for name, m in metrics.items():
        for key, value in m.items():
            evidence[f"{name}.{key}"] = value
    for i, item in enumerate(top_opportunities):
        evidence[f"top_opportunities[{i}].score"] = item["score"]
        evidence[f"top_opportunities[{i}].amount"] = item["amount"]

    data_quality = {
        "queries_ok": not missing,
        "sources": ["crm_lead", "crm_opportunity", "crm_contract", "crm_receivables", "crm_activity"],
        "row_counts": row_counts,
        "missing_sources": missing,
        "stale_sources": [],
        "sample_sufficient": metrics.get("leads_new", {}).get("this") is not None,
        "as_of": now.isoformat(),
        "timezone": "Asia/Shanghai",
        "definitions": {
            "leads_new": "gmt_create_time 在周期内且 deleted_at IS NULL",
            "opps_new": "gmt_create_time 在周期内且 deleted_at IS NULL",
            "opps_won": "stage_code=won 且 gmt_modify_time 在周期内",
            "contracts_new": "gmt_create_time 在周期内且 deleted_at IS NULL",
            "receivable_sum": "check_status=2 且 COALESCE(return_time, gmt_create_time) 在周期内",
            "activities": "gmt_create_time 在周期内且 deleted_at IS NULL",
        },
    }
    payload = {
        "factpack_version": "1.0",
        "kind": "weekly_report",
        "period": {"start": start.isoformat(), "end": end.isoformat(), "timezone": "Asia/Shanghai"},
        "metrics": metrics,
        "entities": {"top_opportunities": top_opportunities},
        "data_quality": data_quality,
        "evidence_index": evidence,
    }
    return {"payload": payload, "payload_sha": sha256_json(payload), "data_quality": data_quality}


__all__ = ["build_weekly_factpack", "resolve_period", "sha256_json"]
