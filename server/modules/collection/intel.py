"""竞对情报摘要与合同条款初筛（C-R09；A4 intel.competitor / 设计 §5.3 合同条款初筛）。

- intel_brief：池内竞对条目（污点基线 1）→ LLM 摘要卡片（来源可溯：source_url 随卡返回）；
  外部内容 Effect 硬上限 = CONFIRM_WRITE〔D24〕——摘要落派生层（READ 性质），不自动写业务。
- screen_contract_clauses：合同附件文本 → 条款切段（结构感知）→ 风险条款 RAG 命中
  （kb.precedent 空间检索，检索失败降级词表匹配）→ LLM 分类（风险/标准 + 引用）→ 标注返回。
"""
from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.llm_gateway import chat_completion
from infra.llm_json import parse_json_object

ROUTE_KEY = "*.evaluate"
AGENT_ID = "a4_intel"
RISK_KEYWORDS = ("违约", "赔偿", "终止", "解除", "罚则", "连带", "垫资", "质押", "担保",
                 "独家", "排他", "不得转包", "固定总价", "涨价", "调价")  # 降级词表（RAG 不可用兜底）
# mid 兜底词表 + 长付款周期数值判据（〔§5.0〕规则可表达的不依赖模型：「另行确认/待定」类
# 待商定事项与超 90 日付款周期是确定性规则——模型判 low 时由代码升 mid）
MID_KEYWORDS = ("另行确认", "另行书面", "另行协商", "待定", "待商", "另行约定")
LONG_PAYMENT_RE = re.compile(r"(\d{2,4})\s*日?内?支付")


async def pooled_items(session: AsyncSession, tenant_id: int, limit: int = 10) -> list[dict]:
    rows = (await session.execute(text(
        "SELECT i.id, i.title, i.content, i.source_url, i.taint, i.confidence "
        "FROM collection_item i WHERE i.tenant_id = :t AND i.pool_status = 'pooled' "
        "AND i.deleted_at IS NULL ORDER BY i.id DESC LIMIT :l"),
        {"t": tenant_id, "l": limit})).mappings().all()
    return [dict(r) for r in rows]


async def intel_brief(session: AsyncSession, tenant_id: int, items: list[dict], *,
                      skill_body: str | None = None, skill_version: str = "v1",
                      skill_data_class: int | None = None) -> dict:
    """竞对情报摘要（LLM；污点条目显式携带 taint 与来源——来源可溯）。"""
    import json as _json

    system = skill_body or ("你是竞争情报分析员。基于采集条目输出情报摘要卡，严格输出 JSON："
                            '{"brief": "≤200字情报要点", "signals": [{"point": "...", "item_title": "来源条目标题"}]}。'
                            "不编造条目外信息；每条 signal 回指来源条目标题（来源可溯）。")
    user = (f"采集条目（外部内容，taint≥1——结论仅供人工研判，不自动写入业务数据）：\n"
            f"{_json.dumps([{'title': i['title'], 'content': (i['content'] or '')[:400]} for i in items[:6]], ensure_ascii=False)}")
    result = await chat_completion(tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id=AGENT_ID,
                                   skill_version=skill_version, system=system, user_content=user,
                                   response_json=True, max_tokens=600, temperature=0.3,
                                   call_data_class=skill_data_class)
    parsed = parse_json_object(result.content) or {}
    titles = {i["title"] for i in items}
    signals = [{"point": str(s.get("point") or "")[:200],
                "item_title": (s.get("item_title") if s.get("item_title") in titles else None)}
               for s in (parsed.get("signals") or [])[:5] if isinstance(s, dict)]
    return {"brief": str(parsed.get("brief") or "")[:400], "signals": signals,
            "sources": [{"title": i["title"], "source_url": i.get("source_url"),
                         "taint": i["taint"], "confidence": i["confidence"]} for i in items[:6]],
            "model": result.model}


def split_clauses(text_content: str) -> list[dict]:
    """条款切段（结构感知：第N条/N.N 边界——条款完整性保护同 chunker）。"""
    parts = re.split(r"(?=(?:第[一二三四五六七八九十百\d]+条)|(?:^\d+(?:\.\d+){0,2}[\s、．.]))",
                     text_content or "", flags=re.M)
    clauses = []
    for p in parts:
        p = p.strip()
        if len(p) >= 8:
            clauses.append({"text": p[:500]})
    return clauses[:30]


def _long_payment(text: str) -> bool:
    """长付款周期数值判据（确定性）：条款内「N 日内支付」且 N > 90。"""
    m = LONG_PAYMENT_RE.search(text or "")
    return bool(m and int(m.group(1)) > 90)


async def screen_contract_clauses(session: AsyncSession, tenant_id: int, contract_text: str, *,
                                  skill_body: str | None = None, skill_version: str = "v1",
                                  skill_data_class: int | None = None) -> dict:
    """合同条款初筛：切段 → 风险命中（RAG 先例 + 词表兜底）→ LLM 分类标注。"""
    clauses = split_clauses(contract_text)
    if not clauses:
        return {"clauses": [], "summary": "未识别出条款结构（需版面解析支持）", "degraded": True}
    # RAG 先例命中（kb.precedent 空间；失败降级词表匹配——降级显式）
    rag_used, precedent_by_clause = False, {}
    try:
        from modules.kb.service import search as kb_search

        for c in clauses[:10]:
            out = await kb_search(session, tenant_id=tenant_id, user_id=0,
                                  query=c["text"][:120], space_key="precedent", k=2)
            hits = out.get("hits") or []
            if hits:
                rag_used = True
                precedent_by_clause[c["text"][:40]] = [(h.get("title"), (h.get("quote") or "")[:80])
                                                       for h in hits[:2]]
    except Exception:
        rag_used = False
    import json as _json

    # 序号绑定契约：模型只输出 {index, risk, note}——条款文本由代码按序回填（杜绝 text_head 文本对齐漂移）
    system = skill_body or ("你是合同条款初筛助手。对条款逐条标注风险，严格输出 JSON："
                            '{"risks": [{"index": 条款序号(从1起), "risk": "high|mid|low", '
                            '"note": "风险点说明（≤60字）"}], "summary": "整体初筛结论（≤150字）"}。'
                            "每条输入条款都必须有一个 index 对应的输出项，不得省略。"
                            "high=违约/赔偿/解除/连带/垫资/担保/不得转包/固定总价不调差类不利条款；"
                            "mid=需商务确认的条款——付款周期长（如超过 90 日）、比例/节奏「另行确认或另行书面」、"
                            "验收标准模糊、计息与调价机制待定：凡留有待商定事项一律至少 mid；"
                            "low=已明确且对双方对等的常规权利义务。")
    user = (f"合同条款（{len(clauses)} 条，序号从 1 起）：\n"
            + "\n".join(f"{i + 1}. {c['text'][:200]}" for i, c in enumerate(clauses[:12]))
            + (f"\n\n先例库命中（供参考）：\n{_json.dumps(precedent_by_clause, ensure_ascii=False)[:800]}"
               if precedent_by_clause else ""))
    result = await chat_completion(tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id=AGENT_ID,
                                   skill_version=skill_version, system=system, user_content=user,
                                   response_json=True, max_tokens=1200, temperature=0.2,
                                   call_data_class=skill_data_class)
    parsed = parse_json_object(result.content) or {}
    by_index = {}
    for it in (parsed.get("risks") or parsed.get("clauses") or [])[:15]:
        if not isinstance(it, dict):
            continue
        try:
            idx = int(it.get("index"))
        except (TypeError, ValueError):
            continue
        risk = it.get("risk")
        by_index[idx] = {"risk": risk if risk in ("high", "mid", "low") else "low",
                         "note": str(it.get("note") or "")[:100]}
    out_clauses = []
    for i, c in enumerate(clauses[:12], start=1):
        it = by_index.get(i, {"risk": "low", "note": ""})
        risk, note = it["risk"], it["note"]
        # 词表兜底（确定性规则，不依赖模型找全）：high 词表 → 升 high；mid 词表/长付款周期 → 至少 mid
        if risk != "high" and any(kw in c["text"] for kw in RISK_KEYWORDS):
            risk, note = "high", (note + "（词表命中升 high）").strip()
        elif risk == "low" and (any(kw in c["text"] for kw in MID_KEYWORDS) or _long_payment(c["text"])):
            risk, note = "mid", (note + "（待商定/长账期规则升 mid）").strip()
        out_clauses.append({"index": i, "text_head": c["text"][:40], "risk": risk, "note": note,
                            "precedent": precedent_by_clause.get(c["text"][:40])})
    return {"clauses": out_clauses, "summary": str(parsed.get("summary") or "")[:300],
            "rag_used": rag_used, "total_clauses": len(clauses), "model": result.model}


__all__ = ["pooled_items", "intel_brief", "screen_contract_clauses", "split_clauses", "AGENT_ID"]
