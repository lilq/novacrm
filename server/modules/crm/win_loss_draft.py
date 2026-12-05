"""中标/失标分析报告 AI 起草（I6；PRD §5.10 AI 能力表 / TECH §4.4）。

- 聚合本项目报价（crm_quote）、标书分册（crm_bid_doc_section）、跟进时间线（crm_activity）、
  招标信息（competitor/evaluate）→ LLM 起草各维度 → crm_win_loss_report status=0 草稿 + ai_citations
- **报告确认归档属人工动作（FORBIDDEN 给 AI）**：草稿须经 POST .../reports/{id}/archive 人工确认；
  归档回写 opp.report_archived=true 并允许置终态（crm/service.archive_report）
- 报告类型由商机终态方向决定：end_type 未定时按请求指定（1 中标 / 2 失标）
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.llm_gateway import chat_completion
from infra.llm_json import parse_json_object
from infra.snowflake import new_id
from modules.bid.models import BidDocSection, Quote, TenderingInfo
from modules.crm.models import CrmActivity, CrmOpportunity, CrmWinLossReport

log = logging.getLogger("nova.crm.win_loss_draft")

ROUTE_KEY = "doc.long"  # A-04：赢输单报告起草（生产代码只引用路由键）
POOL_WAIT_S = 600

DIMENSIONS = {
    1: [("price_review", "报价水平（赢点：报价与控制价/竞对的相对位置）"),
        ("qualification", "资质匹配（赢点）"), ("technology", "技术方案优势"),
        ("competitor", "客户关系与竞对表现"), ("reason", "中标成因小结")],
    2: [("price_review", "价格差距（输点：与中标价的差距）"),
        ("qualification", "资质短板（输点）"), ("technology", "技术方案不足"),
        ("competitor", "竞对情况（对手是谁/赢在哪）"), ("reason", "失标成因小结")],
}


async def _gather(session: AsyncSession, tenant_id: int, opp: CrmOpportunity,
                 rtype: int, caller_tokens: list[str] | None = None) -> tuple[str, list[dict], bool]:
    """聚合本项目事实素材；返回 (素材文本, citations, 素材是否被裁)。只喂事实，标注「无数据」让模型留空。

    素材按条数/字数硬裁（报价 5 条、标书各 300 字、跟进 10 条各 80 字）；是否真的裁掉了内容须如实
    上报（〔MM45〕）——复盘是在这些事实上起草的，静默裁剪必须可观测。"""
    cites: list[dict] = []
    cut = False
    lines = [f"商机：{opp.project_name}（估算金额 {opp.estimate_amount or '未填'}）",
             f"阶段：{opp.stage_code or '-'} / 招标编号 {opp.tender_code or '-'}"]

    quotes = (await session.execute(
        select(Quote).where(Quote.tenant_id == tenant_id, Quote.opp_id == opp.id)
        .order_by(Quote.version.desc()))).scalars().all()
    if quotes:
        lines.append("报价记录：")
        cut = cut or len(quotes) > 5
        for q in quotes[:5]:
            st = {0: "草稿", 1: "待审定", 2: "已审定", 3: "已同步"}.get(q.status, q.status)
            lines.append(f"- v{q.version}：{q.amount:,.0f} 元（{st}）")
            cites.append({"field": "price_review", "evidence": f"报价 v{q.version} {q.amount}"})
    else:
        lines.append("报价记录：无")

    req_row = (await session.execute(
        select(_bid_request_cls()).where(
            _bid_request_cls().tenant_id == tenant_id, _bid_request_cls().opp_id == opp.id,
            _bid_request_cls().deleted_at.is_(None)).limit(1))).scalar_one_or_none()
    if req_row is not None:
        secs = (await session.execute(
            select(BidDocSection).where(BidDocSection.tenant_id == tenant_id,
                                        BidDocSection.request_id == req_row.id)
            .order_by(BidDocSection.version.desc()))).scalars().all()
        latest: dict[int, str] = {}
        for s in secs:
            latest.setdefault(s.section_type, s.content or "")
        names = {1: "商务标", 2: "资信标", 3: "技术标"}
        for st, content in latest.items():
            if content:
                cut = cut or len(content) > 300
                lines.append(f"{names[st]}要点：{content[:300]}")
                cites.append({"field": "technology", "evidence": f"{names[st]}：{content[:60]}"})
        if req_row.tender_extract:
            te = req_row.tender_extract
            lines.append(f"招标要素：评分点 {te.get('score_points') or '未抽取'}；保证金 {te.get('earnest_money') or '未抽取'}")
    else:
        lines.append("标书：无投标申请记录")

    acts = (await session.execute(
        select(CrmActivity).where(CrmActivity.tenant_id == tenant_id, CrmActivity.activity_type == 3,
                                  CrmActivity.activity_type_id == opp.id,
                                  CrmActivity.deleted_at.is_(None))
        .order_by(CrmActivity.id.desc()).limit(15))).scalars().all()
    if acts:
        lines.append("近期跟进：")
        cut = cut or len(acts) > 10
        for a in acts[:10]:
            cut = cut or len(a.content or "") > 80
            lines.append(f"- {a.gmt_create_time:%m-%d} {a.category or '跟进'}：{(a.content or '')[:80]}")
            cites.append({"field": "reason", "evidence": (a.content or "")[:60]})

    info = (await session.execute(
        select(TenderingInfo).where(TenderingInfo.tenant_id == tenant_id,
                                    TenderingInfo.opp_id == opp.id))).scalar_one_or_none()
    if info is not None:
        if info.competitor:
            lines.append("已知竞对：" + info.competitor)
            cites.append({"field": "competitor", "evidence": info.competitor})
        if info.evaluate:
            lines.append("业主评价：" + info.evaluate)

    # 知识库先例/竞对/标书参考（KB §3.1 precedent 源）：把历史同类结论带进复盘，
    # 检索失败不阻断（素材缺失可见，报告仍需人工归档）。
    try:
        from modules.kb.service import search as kb_search

        kb_out = await kb_search(
            session, tenant_id=tenant_id, user_id=0,
            query=f"{opp.project_name} {'中标' if rtype == 1 else '失标'} 复盘 先例 竞对",
            space_keys=["precedent", "competitor", "bid_lib"], k=5,
            caller_tokens=caller_tokens,
        )
        kb_hits = kb_out.get("hits") or []
        if kb_hits:
            lines.append("知识库先例/竞对参考：")
            for h in kb_hits:
                text = (h.get("text") or h.get("quote") or "")
                cut = cut or len(text) > 240
                lines.append(f"- {h.get('title') or '未命名'}：{text[:240]}")
                cites.append({"field": "reason", "evidence": f"KB：{h.get('title')}",
                              "kind": "kb", "chunk_id": h.get("chunk_id"),
                              "doc_version": h.get("doc_version"),
                              "source_trust": h.get("source_trust")})
    except Exception as exc:
        log.warning("win-loss kb search degraded: %s", exc)
    return "\n".join(lines), cites, cut


def _bid_request_cls():
    from modules.bid.models import BidRequest
    return BidRequest


_DIM_KEYS = {k for dims in DIMENSIONS.values() for k, _ in dims}


async def draft_win_loss_report(session: AsyncSession, tenant_id: int, opp_id: int,
                                rtype: int, actor: tuple[int, str],
                                caller_tokens: list[str] | None = None,
                                skill_body: str | None = None,
                                skill_version: str = "v1",
                                skill_data_class: int | None = None) -> CrmWinLossReport:
    """AI 起草分析报告 → status=0 草稿（不回写 report_archived——归档必须人工确认）。

    skill_body/skill_version 由组装层注入（模块层不 import ai）；skill 正文是唯一 rubric 通道。
    """
    from modules.crm.service import ValidationError, get_opportunity

    if rtype not in (1, 2):
        raise ValidationError("报告类型非法（1 中标 / 2 失标）")
    opp = await get_opportunity(session, tenant_id, opp_id)
    if opp.end_type is not None:
        raise ValidationError("商机已处于终态，不可再起草报告")
    material, cites, state_cut = await _gather(session, tenant_id, opp, rtype, caller_tokens)
    dims = "\n".join(f"- {k}: {label}" for k, label in DIMENSIONS[rtype])
    label = "中标" if rtype == 1 else "失标"
    result = await chat_completion(
        tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id="a5_bid", skill_version=skill_version,
        system=(skill_body or
                "你是投标复盘分析师：只输出 JSON，只基于给定事实起草，素材没有的维度写"
                "「（素材缺失，请人工补充）」，禁止编造报价数字与竞对信息。"),
        user_content=(f"以下是一段{label}复盘的事实素材：\n\n{material}\n\n"
                      f"按维度起草{label}分析报告：\n{dims}\n\n"
                      '输出 JSON：{"summary": "一句话纪要（≥30字）", "price_review": "...", '
                      '"qualification": "...", "technology": "...", "competitor": "...", "reason": "..."}'),
        response_json=True, max_tokens=2500, temperature=0.3, pool_wait_s=POOL_WAIT_S,
        call_data_class=skill_data_class,
        state_truncated=state_cut)  # 〔MM45〕素材被裁须记账：模型基于残缺事实起草复盘
    parsed = parse_json_object(result.content)
    if not parsed or not (parsed.get("summary") or "").strip():
        raise ValueError("模型未返回有效报告草稿，请重试或人工填写")
    sections = {k: (parsed.get(k) or "").strip()[:2000] or "（素材缺失，请人工补充）"
                for k, _ in DIMENSIONS[rtype]}
    sections["summary"] = parsed["summary"].strip()[:2000]
    rep = CrmWinLossReport(id=new_id(), tenant_id=tenant_id, opp_id=opp_id, type=rtype,
                           sections=sections, status=0, ai_citations={
                               "citations": cites[:30],
                               "endpoint": result.endpoint_id,
                               "degraded": result.degraded,
                               "usage": {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out},
                               "drafted_at": datetime.now(UTC).isoformat()},
                           creator_id=actor[0], creator_name=actor[1])
    session.add(rep)
    await session.flush()
    return rep
