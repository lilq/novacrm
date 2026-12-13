"""报告渲染与证据校验（AI_INSIGHT_GOVERNANCE_DESIGN §4.1/§4.2）。

边界：
- 表格、TL;DR、口径、缺口由代码渲染；LLM 只提供 conclusion/claims/risks/next_step；
- 每条 claim/risk 必须带 evidence_key，未命中事实包证据索引即标 unverified 并计数；
- LLM 不可用或输出非法时走确定性 fallback，并显式标记 generated_by=rule_fallback。
"""
from __future__ import annotations

import hashlib
from typing import Any

MAX_UNVERIFIED_RATIO = 0.2


def _fmt_int(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "—"


def _fmt_money(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return f"¥{float(value):,.0f}"
    except (TypeError, ValueError):
        return "—"


def _fmt_change(value: Any) -> str:
    if value is None:
        return "—"
    try:
        pct = float(value) * 100
    except (TypeError, ValueError):
        return "—"
    return f"{pct:+.0f}%"


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else []


def validate_claims(items: list, evidence_index: dict) -> tuple[list[dict], list[dict]]:
    """把 claim/risk 分成有效与未验证两组；不删除未验证项（保留可见、计数）。"""
    valid: list[dict] = []
    unverified: list[dict] = []
    for raw in _as_list(items):
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text") or raw.get("point") or "").strip()
        key = str(raw.get("evidence_key") or "").strip()
        if not text:
            continue
        item = {"text": text[:500], "evidence_key": key or None}
        if key and key in evidence_index:
            valid.append(item)
        else:
            unverified.append(item)
    return valid, unverified


def _is_degraded(factpack: dict, unverified_count: int, total_claims: int) -> tuple[bool, str | None]:
    dq = factpack.get("data_quality") or {}
    if not dq.get("queries_ok", True):
        return True, "QUERY_FAILED"
    if dq.get("missing_sources"):
        return True, "MISSING_SOURCE"
    if dq.get("sample_sufficient") is False:
        return True, "NO_SAMPLE"
    if total_claims and unverified_count / total_claims > MAX_UNVERIFIED_RATIO:
        return True, "LOW_EVIDENCE"
    return False, None


def fallback_narrative(factpack: dict) -> dict:
    """LLM 不可用时的确定性叙事：只陈述事实，不做归因。"""
    metrics = factpack.get("metrics") or {}
    leads = metrics.get("leads_new") or {}
    opps = metrics.get("opps_new") or {}
    won = metrics.get("opps_won") or {}
    return {
        "conclusion": (
            f"本周新增线索 {_fmt_int(leads.get('this'))} 条、商机 {_fmt_int(opps.get('this'))} 个、"
            f"赢单 {_fmt_int(won.get('this'))} 个。AI 解读不可用，以下为确定性指标。"
        ),
        "claims": [],
        "risks": [],
        "next_step": "待模型恢复后重跑归因；先按指标表人工复盘。",
    }


def _metric_table(factpack: dict) -> list[str]:
    metrics = factpack.get("metrics") or {}
    defs = (factpack.get("data_quality") or {}).get("definitions") or {}
    labels = {"leads_new": "新增线索", "opps_new": "新增商机", "opps_won": "赢单",
              "contracts_new": "新增合同", "receivable_sum": "回款金额", "activities": "跟进活动"}
    lines = ["| 指标 | 本周 | 上周 | 环比 | 口径 |", "|---|---:|---:|---:|---|"]
    for key, label in labels.items():
        m = metrics.get(key) or {}
        value = m.get("this")
        text = _fmt_money(value) if key == "receivable_sum" else _fmt_int(value)
        prev = m.get("last")
        prev_text = _fmt_money(prev) if key == "receivable_sum" else _fmt_int(prev)
        lines.append(f"| {label} | {text} | {prev_text} | {_fmt_change(m.get('change'))} | {defs.get(key, '')} |")
    return lines


def _narrative_section(narrative: dict, valid: list[dict], unverified: list[dict]) -> list[str]:
    lines: list[str] = []
    conclusion = str(narrative.get("conclusion") or "").strip()
    if conclusion:
        lines.extend([conclusion, ""])
    if valid:
        lines.append("### 关键结论")
        for item in valid:
            lines.append(f"- {item['text']}（证据：`{item['evidence_key']}`）")
        lines.append("")
    if unverified:
        lines.append("### 未通过证据校验的结论")
        for item in unverified:
            lines.append(f"- {item['text']}（证据键未命中：`{item.get('evidence_key') or '缺失'}`）")
        lines.append("")
    risks = _as_list(narrative.get("risks"))
    if risks:
        lines.append("### 风险提示")
        for item in risks:
            if isinstance(item, dict):
                key = item.get("evidence_key")
                suffix = f"（证据：`{key}`）" if key in (narrative.get("_evidence_index") or {}) else ""
                lines.append(f"- {item.get('text') or item.get('point') or ''}{suffix}")
        lines.append("")
    next_step = str(narrative.get("next_step") or "").strip()
    if next_step:
        lines.extend(["### 下周关注", next_step, ""])
    return lines


def _entity_section(factpack: dict) -> list[str]:
    items = ((factpack.get("entities") or {}).get("top_opportunities")) or []
    if not items:
        return ["本周无进入 Top 的进行中商机。", ""]
    lines = ["| # | 商机 | 客户 | 金额 | 赢率 | 距截止 | 评分 | 理由 |",
             "|---|---|---|---:|---:|---:|---:|---|"]
    for i, item in enumerate(items, 1):
        deadline = item.get("days_to_deadline")
        deadline_text = f"{deadline:.0f} 天" if deadline is not None else "—"
        win = f"{item.get('win_rate')}%" if item.get("win_rate") is not None else "—"
        reasons = "、".join(item.get("score_reasons") or []) or "综合"
        lines.append(f"| {i} | {item.get('name', '')} | {item.get('customer_name') or '—'} | "
                     f"{_fmt_money(item.get('amount'))} | {win} | {deadline_text} | "
                     f"{item.get('score', 0):.2f} | {reasons} |")
    lines.append("")
    return lines


def _quality_section(factpack: dict) -> list[str]:
    dq = factpack.get("data_quality") or {}
    lines = ["## 数据口径与缺口", ""]
    if dq.get("missing_sources"):
        lines.append("**数据不完整：以下指标查询失败，相关结论不可作为经营判断依据。**")
        lines.append("")
        for source in dq["missing_sources"]:
            lines.append(f"- 缺失/失败：`{source}`")
        lines.append("")
    if dq.get("stale_sources"):
        lines.append(f"- 数据可能滞后：{', '.join(dq['stale_sources'])}")
    lines.append(f"- 统计截止：{dq.get('as_of') or '—'}（{dq.get('timezone') or 'Asia/Shanghai'}）")
    if dq.get("sample_sufficient") is False:
        lines.append("- 样本不足：本期数据不足以判断趋势，仅展示已发生的绝对值。")
    lines.append("")
    return lines


def render_report(factpack: dict, narrative: dict | None, *, generated_by: str = "llm",
                  degraded_reason: str | None = None) -> tuple[str, dict]:
    """渲染 canonical report；返回 (markdown, content_json)。"""
    period = factpack.get("period") or {}
    title = f"经营周报 {period.get('start', '')} ~ {period.get('end', '')}"
    narrative = narrative if isinstance(narrative, dict) else {}
    evidence = factpack.get("evidence_index") or {}
    valid, unverified = validate_claims(_as_list(narrative.get("claims")), evidence)
    degraded, auto_reason = _is_degraded(factpack, len(unverified), len(valid) + len(unverified))
    if generated_by != "llm":
        degraded = True
        auto_reason = auto_reason or degraded_reason or "LLM_FALLBACK"
    reason = degraded_reason or auto_reason

    lines = [f"# {title}", "", "## TL;DR", ""]
    conclusions = [str(narrative.get("conclusion") or "").strip()] if narrative.get("conclusion") else []
    metrics = factpack.get("metrics") or {}
    lines.append(f"- 新增线索 {_fmt_int((metrics.get('leads_new') or {}).get('this'))} 条"
                 f"（环比 {_fmt_change((metrics.get('leads_new') or {}).get('change'))}）")
    lines.append(f"- 新增商机 {_fmt_int((metrics.get('opps_new') or {}).get('this'))} 个；"
                 f"赢单 {_fmt_int((metrics.get('opps_won') or {}).get('this'))} 个")
    lines.append(f"- 回款 {_fmt_money((metrics.get('receivable_sum') or {}).get('this'))}")
    if conclusions:
        lines.append(f"- {conclusions[0][:160]}")
    lines.extend(["", "## 经营概览", ""])
    lines.extend(_metric_table(factpack))
    lines.extend(["", "## 深度归因", ""])
    narrative_with_evidence = dict(narrative)
    narrative_with_evidence["_evidence_index"] = evidence
    lines.extend(_narrative_section(narrative_with_evidence, valid, unverified))
    lines.extend(["## 亮点与风险对象", ""])
    lines.extend(_entity_section(factpack))
    lines.extend(_quality_section(factpack))
    if degraded:
        lines.append(f"> 本报告已降级：`{reason or 'DEGRADED'}`。请结合缺口说明阅读，不要将缺失数据视为零业务。")
        lines.append("")
    content_md = "\n".join(lines).strip() + "\n"
    content_json = {
        "title": title,
        "period": period,
        "metrics": metrics,
        "entities": factpack.get("entities") or {},
        "conclusion": narrative.get("conclusion") or "",
        "claims": valid,
        "unverified_claims": unverified,
        "risks": _as_list(narrative.get("risks")),
        "next_step": narrative.get("next_step") or "",
        "data_quality": factpack.get("data_quality") or {},
        "generated_by": generated_by,
        "degraded": degraded,
        "degraded_reason": reason,
    }
    return content_md, content_json


def content_sha(content_md: str) -> str:
    return hashlib.sha256(content_md.encode("utf-8")).hexdigest()


def render_channel(content_md: str, content_json: dict, channel: str, report_url: str = "") -> str:
    """渠道视图：由 canonical report 派生，不另写一份内容。"""
    conclusion = str(content_json.get("conclusion") or "").strip()
    metrics = content_json.get("metrics") or {}
    lines = [f"经营周报 {content_json.get('period', {}).get('start', '')} ~ "
             f"{content_json.get('period', {}).get('end', '')}",
             f"新增线索 {_fmt_int((metrics.get('leads_new') or {}).get('this'))}；"
             f"新增商机 {_fmt_int((metrics.get('opps_new') or {}).get('this'))}；"
             f"赢单 {_fmt_int((metrics.get('opps_won') or {}).get('this'))}"]
    if conclusion:
        lines.append(conclusion[:200])
    if content_json.get("degraded"):
        lines.append(f"数据提示：{content_json.get('degraded_reason') or '部分数据缺失'}")
    if report_url:
        lines.append(f"完整报告：{report_url}")
    text = "\n".join(lines)
    limits = {"feishu": 9000, "webhook": 9000, "telegram": 4096, "inbox": 2000}
    limit = limits.get(channel, 4000)
    return text[:limit]


__all__ = ["content_sha", "fallback_narrative", "render_channel", "render_report", "validate_claims"]
