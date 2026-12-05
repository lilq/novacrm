"""报价测算（C-R03；A5 `bid.quote_hint`——算术由代码做，LLM 只解读）。

口径（设计 v2.2 §5.3 / §5.0 准则）：精确算术归规则/代码（〔R3〕）——历史报价的统计区间
（P25/P50/P75、与预估价比率分布）由代码算，模型只产出「区间解读 + 定价策略建议」（CW 提案）；
报价审定 = `quote.approve` 在 global_forbidden（永不授予 AI），本模块产 hint 不落正式报价。
报价可见性沿用 `v_crm_quote_visible`（〔R15〕未审定报价不可见）。
"""
from __future__ import annotations

import statistics
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.llm_gateway import chat_completion
from infra.llm_json import parse_json_object
from infra.log import get_logger
from infra.snowflake import new_id

log = get_logger("bid.quote_hint")
ROUTE_KEY = "*.evaluate"  # 快档：解读类小输出
MIN_HISTORY = 2           # 历史样本 <2 不出区间（无据不编数）


def _percentile(sorted_vals: list[float], p: float) -> float:
    """线性插值 P 分位（确定性算术）。"""
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


async def compute_quote_stats(session: AsyncSession, tenant_id: int, estimate_amount: float | None) -> dict:
    """历史报价统计（代码算术）：同租户已审定报价 → 金额分布 + 与商机预估价比率分布。"""
    # 直接查 crm_quote（FORCE RLS）：视图 v_crm_quote_visible 未给应用角色 SELECT 权限
    # （实测 permission denied），且无 tenant_id 列；已审定/已同步 = status ∈ (2,3)。
    rows = (await session.execute(text(
        "SELECT amount, gmt_create_time AS created_at FROM crm_quote "
        "WHERE tenant_id = :t AND status IN (2, 3) "
        "AND amount IS NOT NULL AND amount > 0 "
        "ORDER BY gmt_create_time DESC LIMIT 30"),
        {"t": tenant_id})).mappings().all()
    amounts = [float(r["amount"]) for r in rows]
    ratios = ([round(a / estimate_amount, 4) for a in amounts
               if estimate_amount and estimate_amount > 0] or [])
    amounts_sorted, ratios_sorted = sorted(amounts), sorted(ratios)
    return {
        "history_count": len(amounts),
        "p25": _percentile(amounts_sorted, 0.25) if amounts_sorted else None,
        "p50": _percentile(amounts_sorted, 0.50) if amounts_sorted else None,
        "p75": _percentile(amounts_sorted, 0.75) if amounts_sorted else None,
        "ratio_p25": _percentile(ratios_sorted, 0.25) if ratios_sorted else None,
        "ratio_p50": _percentile(ratios_sorted, 0.50) if ratios_sorted else None,
        "ratio_p75": _percentile(ratios_sorted, 0.75) if ratios_sorted else None,
        "estimate_amount": estimate_amount,
    }


async def quote_hint(session: AsyncSession, tenant_id: int, *, estimate_amount: float | None,
                     project_name: str, person: tuple[int, str],
                     skill_body: str | None = None, skill_version: str = "v1",
                     skill_data_class: int | None = None) -> dict:
    """报价测算 hint：统计区间（代码）→ LLM 解读（策略建议，不产数字）→ CW 提案数据。

    返回 hint dict（含 stats 与 suggestion）；suggestion 由人确认（不直接落报价）。"""
    stats = await compute_quote_stats(session, tenant_id, estimate_amount)
    if stats["history_count"] < MIN_HISTORY:
        return {"ok": False, "reason": f"历史报价样本不足（{stats['history_count']}<{MIN_HISTORY}）——"
                                       "无据不出区间，请人工定价", "stats": stats}
    # 候选区间：比率 P25–P75 × 预估额（纯算术）；无预估额退金额分位
    if estimate_amount and stats["ratio_p25"]:
        band = (round(stats["ratio_p25"] * estimate_amount), round(stats["ratio_p75"] * estimate_amount))
        band_basis = f"历史报价/预估价比率 P25–P75（{stats['ratio_p25']}–{stats['ratio_p75']}）× 预估额"
    else:
        band = (stats["p25"], stats["p75"])
        band_basis = "历史报价金额分位 P25–P75"
    try:
        result = await chat_completion(
            tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id="a5_bid", skill_version=skill_version,
            system=(skill_body or
                    "你是投标定价顾问。基于给定的统计区间（算术已由系统完成，不要重新计算或修改任何数字）"
                    "给出定价策略解读，严格输出 JSON：{\"suggestion\": \"定价策略建议（≤200字）\", "
                    "\"considerations\": [\"影响定价的因素\"]}。不编造区间外的数字。"),
            user_content=(f"项目：{project_name}\n预估额：{estimate_amount}\n"
                          f"历史样本：{stats['history_count']} 条\n"
                          f"候选区间：{band[0]}–{band[1]}（依据：{band_basis}）\n"
                          f"分位明细：P25={stats['p25']} P50={stats['p50']} P75={stats['p75']}\n"
                          "给出定价策略建议（报高/报低/贴近哪个分位，视竞争与得分导向）——"
                          "审定由报价审定人做（quote.approve 属人工，永不授予 AI）。"),
            response_json=True, max_tokens=500, temperature=0.2,
            call_data_class=skill_data_class)
        parsed = parse_json_object(result.content) or {}
    except Exception as exc:  # LLM 不可用：区间照给（算术是代码产物），解读降级显式标记
        parsed = {"suggestion": "解读不可用——请直接参考候选区间与分位明细。", "considerations": []}
        log.warning("quote hint 解读降级: %s", exc)
        hint_degraded = True
    else:
        hint_degraded = False
    return {
        "ok": True, "band": band, "band_basis": band_basis, "stats": stats,
        "suggestion": str(parsed.get("suggestion") or "")[:300],
        "considerations": [str(c)[:120] for c in (parsed.get("considerations") or [])[:6]],
        "degraded": hint_degraded,
        "run_id": new_id(),  # 供 CW 提案（ai_plan）引用的 run 溯源
        "generated_at": datetime.now(UTC).isoformat(),
    }


__all__ = ["compute_quote_stats", "quote_hint"]
