"""标书分册 AI 起草（I6；PRD §5.10 AI 能力表）。

产出**草稿文本 + 引用清单**，不落库——人审核编辑后经 POST /sections 保存才成正式版本
（PRD：全部带引用，人审核编辑后才算正式版本）。

- 资信标（2）：资质库（〔R43〕only_valid）+ 业绩库自动组装证明文件清单与文字；将过期资质
  不进正文、单列提醒（引用过期资质是废标项）；引用 = 资质/业绩条目
- 技术标（3）：技术库检索（标题/摘要）→ LLM 方案初稿；引用 = 技术文档条目
- 商务标（1）：报价历史 + 招标抽取（保证金/截止）→ LLM 报价测算建议（仅供参考，审定权在人）；
  引用 = 报价版本 + 抽取字段

LLM 服务经 infra.llm_gateway（modules 不直连 SDK，BUILD §4）；仅本地租户由网关兜底断言。
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.llm_gateway import chat_completion
from infra.llm_json import parse_json_object
from modules.bid import service as bid
from modules.bid.models import BidRequest, Quote

log = logging.getLogger("nova.bid.draft")

ROUTE_KEY = "doc.long"  # A-04：三分册起草（生产代码只引用路由键）
POOL_WAIT_S = 600
WARN_WINDOW_DAYS = 60  # 〔R43〕将在投标窗口内过期的资质不进正文（废标风险）


class DraftUnavailable(RuntimeError):
    """素材不足以起草（如资信标资质/业绩全空）——提示人工录入而非空转 LLM。"""


def _expire_soon(expired_at, now: datetime) -> bool:
    dt = expired_at if expired_at.tzinfo else expired_at.replace(tzinfo=UTC)
    return (dt - now).days <= WARN_WINDOW_DAYS


async def _kb_hits(session: AsyncSession, tenant_id: int, query: str,
                   spaces: list[str], k: int = 4,
                   caller_tokens: list[str] | None = None) -> list[dict]:
    """知识库检索（标书库/技术库/竞对）；失败降级为空，不阻断起草（证据缺失显式可见）。"""
    try:
        from modules.kb.service import search as kb_search

        out = await kb_search(session, tenant_id=tenant_id, user_id=0, query=query,
                              space_keys=spaces, k=k, caller_tokens=caller_tokens)
        return out.get("hits") or []
    except Exception as exc:
        log.warning("bid draft kb search degraded: %s", exc)
        return []


def _kb_lines(hits: list[dict], refs: list[dict]) -> list[str]:
    """KB 命中 → 提示词参考段 + references（供人看「这份草稿参考了哪些知识」）。"""
    if not hits:
        return []
    lines = ["【知识库参考（来自已审核知识）】"]
    for h in hits[:5]:
        lines.append(f"- {h.get('title') or '未命名'}（{h.get('space_key') or ''}）："
                     f"{(h.get('text') or h.get('quote') or '')[:400]}")
        refs.append({"kind": "kb", "id": str(h.get("chunk_id")), "name": h.get("title"),
                     "space_key": h.get("space_key"), "doc_version": h.get("doc_version")})
    return lines


async def _draft_credit(session: AsyncSession, tenant_id: int, req: BidRequest,
                        caller_tokens: list[str] | None = None, *,
                        skill_version: str = "v1",
                        skill_data_class: int | None = None) -> dict:
    """资信标：资质 + 业绩组装（〔R43〕排除过期与将过期；将过期单列警示）。"""
    now = datetime.now(UTC)
    quals = await bid.list_library(session, tenant_id, "qualify", only_valid=True, limit=50)
    usable = [q for q in quals if bid.qualify_visible(q, now) and not _expire_soon(q.expired_at, now)]
    soon = [q for q in quals if bid.qualify_visible(q, now) and _expire_soon(q.expired_at, now)]
    perfs = await bid.list_library(session, tenant_id, "performance", limit=30)
    if not usable and not perfs:
        raise DraftUnavailable("资信标素材为空：资质库/业绩库均无可用条目——先在三库录入")

    refs, warns, lines = [], [], ["【可用资质（有效期覆盖投标窗口的）】"]
    for q in usable[:20]:
        lines.append(f"- {q.name}（{q.cert_type or '资质'}{'/' + q.cert_level if q.cert_level else ''}，"
                     f"{q.issuer or ''}颁发，有效期至 {q.expired_at:%Y-%m-%d}）")
        refs.append({"kind": "qualify", "id": str(q.id), "name": q.name,
                     "expired_at": q.expired_at.isoformat()})
    lines.append("", )
    lines.append("【企业业绩】")
    for p in perfs[:20]:
        amt = f"，合同额 {p.contract_amount:,.0f} 元" if p.contract_amount else ""
        lines.append(f"- {p.project_name}（{p.customer_name or ''}{amt}，{p.role or ''}）")
        refs.append({"kind": "performance", "id": str(p.id), "name": p.project_name})
    for q in soon:
        warns.append(f"资质「{q.name}」将于 {q.expired_at:%Y-%m-%d} 到期（{WARN_WINDOW_DAYS} 天窗口内），"
                     f"未复审换证前不写入正文——引用过期资质属废标项")

    kb_hits = await _kb_hits(session, tenant_id,
                             f"{req.tender_name} 资信标 资质 业绩 投标", ["bid_lib", "corp_manual"], 4, caller_tokens)
    kb_lines = _kb_lines(kb_hits, refs)
    if kb_lines:
        lines += ["", *kb_lines]

    result = await chat_completion(
        tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id="a5_bid",
        skill_version=skill_version, call_data_class=skill_data_class,
        system="你是严格的标书起草器：只输出 JSON，不编造素材没有的内容（forbid_claim_without_grounding）。",
        user_content=(f"投标项目：「{req.tender_name}」\n\n" + "\n".join(lines) +
                      "\n\n你是资信标编写专员。根据上面的企业资质与业绩清单（及知识库参考，"
                      "如与结构化清单冲突以清单为准），起草资信标文字初稿："
                      "资质综述（逐项列出名称/等级/有效期）+ 同类业绩综述（项目名/合同额/角色）。"
                      "只使用清单中出现的信息，禁止编造。输出 JSON："
                      '{"content": "资信标正文（markdown，800字内）"}'),
        response_json=True, max_tokens=2500, temperature=0.3, pool_wait_s=POOL_WAIT_S)
    parsed = parse_json_object(result.content)
    content = (parsed or {}).get("content")
    if not content or not isinstance(content, str):
        raise DraftUnavailable("模型未返回有效正文，请重试或人工编写")
    return {"section_type": 2, "content": content.strip()[:200000],
            "citations": [{"field": r["kind"], "evidence": r["name"]} for r in refs[:20]],
            "references": refs, "warnings": warns,
            "endpoint": result.endpoint_id, "degraded": result.degraded,
            "usage": {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out}}


async def _draft_tech(session: AsyncSession, tenant_id: int, req: BidRequest,
                      caller_tokens: list[str] | None = None, *,
                      skill_version: str = "v1",
                      skill_data_class: int | None = None) -> dict:
    """技术标：技术库素材 → 方案初稿。"""
    docs = await bid.list_library(session, tenant_id, "tech", limit=20)
    if not docs:
        raise DraftUnavailable("技术标素材为空：技术库无文档——先录入工法/方案，或直接人工编写")
    refs, lines = [], ["【技术库可用素材】"]
    for d in docs:
        lines.append(f"- {d.title}（{d.category_path or '未分类'}）：{(d.summary or '')[:120]}")
        refs.append({"kind": "tech", "id": str(d.id), "name": d.title})
    kb_hits = await _kb_hits(session, tenant_id,
                             f"{req.tender_name} 技术标 施工组织 工法 质量 安全", ["tech_lib", "bid_lib"], 5, caller_tokens)
    kb_lines = _kb_lines(kb_hits, refs)
    if kb_lines:
        lines += ["", *kb_lines]
    result = await chat_completion(
        tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id="a5_bid",
        skill_version=skill_version, call_data_class=skill_data_class,
        system="你是严格的标书起草器：只输出 JSON，不编造素材没有的内容（forbid_claim_without_grounding）。",
        user_content=(f"投标项目：「{req.tender_name}」\n\n" + "\n".join(lines) +
                      "\n\n你是技术标编写专员。根据项目名称、素材与知识库参考起草方案初稿：总体思路、"
                      "关键工序与工期安排、质量与安全保障（引用素材中的工法名称）。缺失处用（待补充）标注，"
                      "禁止编造工艺参数。输出 JSON：{'content': \"技术标正文（markdown，1200字内）\"}"),
        response_json=True, max_tokens=2500, temperature=0.3, pool_wait_s=POOL_WAIT_S)
    parsed = parse_json_object(result.content)
    content = (parsed or {}).get("content")
    if not content or not isinstance(content, str):
        raise DraftUnavailable("模型未返回有效正文，请重试或人工编写")
    return {"section_type": 3, "content": content.strip()[:200000],
            "citations": [{"field": r["kind"], "evidence": r["name"]} for r in refs[:20]],
            "references": refs, "warnings": [],
            "endpoint": result.endpoint_id, "degraded": result.degraded,
            "usage": {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out}}


async def _draft_commercial(session: AsyncSession, tenant_id: int, req: BidRequest,
                            caller_tokens: list[str] | None = None, *,
                            skill_version: str = "v1",
                            skill_data_class: int | None = None) -> dict:
    """商务标：报价历史 + 抽取要素的测算建议（仅供参考，审定权在人）。"""
    quotes = (await session.execute(
        select(Quote).where(Quote.tenant_id == tenant_id, Quote.request_id == req.id)
        .order_by(Quote.version.desc()))).scalars().all()
    extract = req.tender_extract or {}
    refs, lines = [], [f"招标项目：{req.tender_name}",
                       f"保证金：{extract.get('earnest_money') if extract.get('earnest_money') is not None else '（抽取未见）'}",
                       f"投标截止：{extract.get('deadline') or '（抽取未见）'}",
                       "本申请历史报价：" if quotes else "本申请暂无历史报价："]
    for q in quotes[:5]:
        lines.append(f"- v{q.version}：{q.amount:,.0f} 元（{'已审定' if q.status in (2, 3) else '未审定'}）")
        refs.append({"kind": "quote", "id": str(q.id), "name": f"报价 v{q.version}"})
    kb_hits = await _kb_hits(session, tenant_id,
                             f"{req.tender_name} 报价 中标价 成本 商务条款", ["bid_lib", "competitor"], 4, caller_tokens)
    kb_lines = _kb_lines(kb_hits, refs)
    if kb_lines:
        lines += ["", *kb_lines]
    result = await chat_completion(
        tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id="a5_bid",
        skill_version=skill_version, call_data_class=skill_data_class,
        system="你是商务标报价测算助手：只输出 JSON，只基于给定信息给建议区间与理由，不编造成本数据。",
        user_content="\n".join(lines) +
        '\n\n参考知识库中的历史报价/竞对信息（如有），但不得把参考资料中的具体数字当作本项目报价依据。'
        '输出 JSON：{"content": "报价测算建议（建议区间、上下浮理由、保证金与支付条款提示；300字内）", '
        '"range_low": 数字下限, "range_high": 数字上限}',
        response_json=True, max_tokens=1500, temperature=0.3, pool_wait_s=POOL_WAIT_S)
    parsed = parse_json_object(result.content) or {}
    content = parsed.get("content")
    if not content or not isinstance(content, str):
        raise DraftUnavailable("模型未返回有效测算建议，请重试或人工编写")
    return {"section_type": 1, "content": content.strip()[:200000],
            "citations": [{"field": "quote", "evidence": r["name"]} for r in refs[:5]],
            "references": refs,
            "warnings": ["报价测算建议仅供参考，报价须负责人审定后生效"],
            "range": [parsed.get("range_low"), parsed.get("range_high")],
            "endpoint": result.endpoint_id, "degraded": result.degraded,
            "usage": {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out}}


_DRAFTERS = {1: _draft_commercial, 2: _draft_credit, 3: _draft_tech}


async def draft_section(session: AsyncSession, tenant_id: int, req: BidRequest,
                        section_type: int, caller_tokens: list[str] | None = None, *,
                        skill_version: str = "v1",
                        skill_data_class: int | None = None) -> dict:
    """起草入口：按分册类型分派。非法类型抛 BidError。"""
    drafter = _DRAFTERS.get(section_type)
    if drafter is None:
        raise bid.BidError(f"非法分册类型 {section_type}（1商务/2资信/3技术）")
    return await drafter(session, tenant_id, req, caller_tokens,
                         skill_version=skill_version,
                         skill_data_class=skill_data_class)
