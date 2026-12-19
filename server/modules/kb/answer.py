"""答案层（B-R01，AI_DESIGN §7.3 步⑤ / 设计 v2.2 P0-3）：检索命中 → 带引用答案。

口径：
- **独立充分性判定**（不复用检索层弱 τ——τ 只留在检索层）：命中为空 / 命中与问题无关联
  （词面重叠率 = 0）/ 模型自评 insufficient → 拒答。拒答是答案层的判定，不依赖向量余弦。
- 引用逐字回指：答案中的引用段必须能在对应 chunk 原文里**逐字找到**（引用正确率的机检面；
  〔AI4〕打回一次——校验失败把错误回喂模型重试一次，仍失败 → 显式 degraded 并附未校验引用说明）。
- 模型不可用 / 预算拒 → 检索列表降级返回（answer=None + refused=false + degraded 标记——
  用户仍拿到「检索列表」这个确定性结果，不静默假装无答案）。
"""
from __future__ import annotations

import re

from infra.context_assembler import CacError, CacItem, assemble
from infra.log import get_logger
from infra.llm_gateway import LlmUnavailable, LocalPoolFull
from infra.quota import QuotaExceeded
from infra.model_call import call_model

log = get_logger("kb.answer")

KB_CAC_BUDGET_TOKENS = 24000


async def _cac_mode(tenant_id: int) -> str:
    """CC4：`ff_cac_assembler` 三态（读不到/失败按 off = 旧行为）。"""
    try:
        from modules.identity.service import is_flag_value

        raw = await is_flag_value(tenant_id, "ff_cac_assembler")
    except Exception:  # noqa: BLE001 —— 开关读取失败不阻断答案
        return "off"
    if raw is True:
        return "on"
    text = str(raw).strip().lower() if raw is not None else ""
    return text if text in ("on", "shadow", "off") else "off"


def build_kb_system(system: str, context: str, data_class: int,
                    *, retry_note: str | None = None) -> str:
    """CC4 纯函数：KB 答案的 system 经统一装配器（Z1 指令 + Z4 资料块）。

    装配失败（预算/L4 冲突）由调用方回退 legacy prompt——答案可用性优先于分区严格性。
    """
    items = [CacItem("Z1", "kb.answer.instructions", system,
                     provenance="platform", data_class=1)]
    if retry_note:
        items.append(CacItem("Z1", "kb.answer.retry",
                             f"上一轮验收不合格：{retry_note}请修正后重新输出。",
                             provenance="platform", data_class=1))
    items.append(CacItem("Z4", "kb.search", context, provenance="kb",
                         data_class=max(1, int(data_class)), taint=1))
    return assemble(items, skill_id="kb.answer", budget_tokens=KB_CAC_BUDGET_TOKENS).system

# 充分性词面阈值：命中 chunk 与问题的关键词重叠比例低于此 → 判定「检索结果不足以作答」
SUFFICIENCY_OVERLAP_MIN = 0.12
# 领域同义词归一（词面判定用）：开票/开具 → 发票；收款 → 回款（知识库语料多用「回款/发票」）
_QUERY_SYNONYMS = (("开票", "发票"), ("开具", "发票"), ("收款", "回款"))
# 语义支撑阈值（独立于检索层 τ=0.35）：向量 top1 余弦 ≥0.55 时允许进入模型自评，
# 避免「开票/收款」这类词面差异把正确召回误判为无关（模型仍可用 insufficient 拒答）。
SUFFICIENCY_COSINE_MIN = 0.55
MAX_CONTEXT_CHUNKS = 6   # 喂给模型的 chunk 上限（context_budget 约 12k 内）
_CHUNK_CHARS = 1800      # 每 chunk 最多带的字符数（检索层已回 text；quote 仅作 UI 摘要）


def _chunk_text(hit: dict) -> str:
    """答案层取完整 chunk 文本；兼容只有 quote 的旧调用/缓存。"""
    return str(hit.get("text") or hit.get("quote") or "")


def _keywords(q: str) -> set[str]:
    """问题关键词 = 拉丁词 + 中文 2-gram（Python 侧无分词器；bigram 对中文检索关联判断够用）。"""
    out: set[str] = set()
    for w in re.findall(r"[a-zA-Z0-9_]{2,}", q or ""):
        out.add(w.lower())
    han = re.sub(r"[^\u4e00-\u9fff]", "", q or "")
    out.update(han[i:i + 2] for i in range(len(han) - 1))
    return out


def _normalized_query(q: str) -> str:
    text = q or ""
    for src, dst in _QUERY_SYNONYMS:
        text = text.replace(src, dst)
    return text


def sufficiency(query: str, hits: list[dict]) -> bool:
    """独立充分性判定（答案层自有，不复用 TAU）：命中与问题的词面重叠判断。

    规则（确定性，可单测）：任一 hit 的（关键词命中数 / 问题关键词数）≥ SUFFICIENCY_OVERLAP_MIN
    → 充分；或任一命中向量余弦 ≥ SUFFICIENCY_COSINE_MIN（语义支撑，独立于检索 τ）→ 交模型自评；
    否则拒答。语义层面最终由模型自评（insufficient → 拒答）补足。
    """
    if not hits:
        return False
    kws = _keywords(_normalized_query(query))
    if any((h.get("cosine") or 0.0) >= SUFFICIENCY_COSINE_MIN for h in hits):
        return True
    if not kws:
        return True  # 无法词面判断（纯虚词问题）→ 交给模型自评
    for h in hits:
        text = _chunk_text(h) + (h.get("title") or "")
        overlap = sum(1 for k in kws if k in text) / len(kws)
        if overlap >= SUFFICIENCY_OVERLAP_MIN:
            return True
    return False


def _build_context(hits: list[dict]) -> tuple[str, list[dict]]:
    """命中 → 带编号的上下文块（供模型引用；引用编号 = [n]）。"""
    parts, numbered = [], []
    for i, h in enumerate(hits[:MAX_CONTEXT_CHUNKS], start=1):
        label = (f"[{i}] {h.get('title') or '未命名'}（{h.get('space_key') or ''}"
                 f" · {h.get('source_trust') or 'tenant_authored'}）：")
        text = _chunk_text(h)[:_CHUNK_CHARS]
        parts.append(f"{label}\n{text}")
        numbered.append({"n": i, "hit": h})
    return "\n\n".join(parts), numbered


_VERIFY_RE = re.compile(r"\[(\d+)\]")


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _cited_probe_ok(sentence: str, chunk_text: str) -> bool:
    """引用句逐字回指：取句尾连续原文片段（20/12/8 字），任一命中即通过。

    为什么不是整句严格等值：模型常在短句前补主语/标题词（如「幕墙铝型材应采用 6063-T5」
    比原文多「幕墙」），整句比对会把**真实引用**误判为未验证；这里要求至少 8 个连续字符
    逐字出现在对应 chunk（空白归一），仍能拦住改写/编造（机器可判、可单测）。
    """
    probe = _norm_ws(sentence)
    body = _norm_ws(chunk_text)
    if not probe:
        return True
    for n in (20, 12, 8):
        if len(probe) >= n and probe[-n:] in body:
            return True
    return len(probe) < 8 and probe in body



async def answer(session, tenant_id: int, user_id: int, query: str, hits: list[dict],
                 *, require_serving: str | None = None) -> dict:
    """答案合成主入口。返回 {answer, citations, refused, refuse_reason, degraded, model}。

    打回一次（〔AI4〕）：模型产出的引用若「编号越界」→ 回喂错误重试一次；仍失败 → degraded。
    引用文本逐字校验：模型产出的引用句在 chunk 原文中找得到 → 引用正确（≥0.95 的机检口径）。
    """
    if not sufficiency(query, hits):
        return {"answer": None, "citations": [], "refused": True,
                "refuse_reason": "知识库中没有与该问题相关的内容（独立充分性判定不足）",
                "degraded": False, "model": None}

    context, numbered = _build_context(hits)
    # 本次 prompt 的聚合密级：命中里取最大（网关按端点 data_class_max 再拒一次；L4 已在检索层剔除）
    call_dc = max([int(h.get("data_class") or 2) for h in hits] or [2])
    system = (
        "你是 NovaCRM 知识库的问答助手。**只依据给定的资料块回答**，每个事实句尾标注来源编号 [n]。"
        "引用句必须逐字摘自对应资料块的连续原文，不要改写、不要补标题或主语前缀；"
        "无法逐字引用时不要标注 [n]。"
        "资料不足以回答时输出 JSON {\"insufficient\": true}。"
        "不要编造资料里没有的内容；不要输出资料外的知识。"
        "回答用简体中文，纯文本，句尾带 [n] 引用编号。只输出 JSON："
        '{"answer": "带 [n] 引用的答案文本", "insufficient": false, "confidence": 0-1}')
    user = f"问题：{query}\n\n资料块：\n{context}"
    # CC4：on 时资料块进 Z4、指令进 Z1（用户问题作为唯一 user turn）；shadow 不改行为
    cac_mode = await _cac_mode(tenant_id)

    retry_note = None
    for attempt in (1, 2):  # 打回一次（〔AI4〕）
        call_system = system + (f"\n\n上一轮验收不合格：{retry_note}请修正后重新输出。" if retry_note else "")
        user_content = user
        if cac_mode == "on":
            try:
                call_system = build_kb_system(system, context, call_dc, retry_note=retry_note)
                user_content = f"问题：{query}"
            except CacError as exc:  # 预算/分区失败：回退 legacy，答案可用性优先
                await log.awarning("kb answer cac fallback", error=str(exc))
        try:
            result = await call_model(
                tenant_id=tenant_id, route_key="chat.assistant",
                system=call_system,
                user_content=user_content, temperature=0.1, max_tokens=900,
                agent_id="m0_copilot", skill_version="v1",
                response_json=True, require_serving=require_serving, state_truncated=False,
                call_data_class=call_dc,
            )
        except (LlmUnavailable, LocalPoolFull, QuotaExceeded) as exc:
            await log.awarning("answer degraded (llm unavailable)", error=str(exc))
            return {"answer": None, "citations": [], "refused": False,
                    "refuse_reason": None, "degraded": True,
                    "degraded_reason": f"模型暂不可用，返回检索列表（{type(exc).__name__}）",
                    "model": None}
        from infra.llm_json import parse_json_object

        data = parse_json_object(result.content) or {}
        if data.get("insufficient"):
            return {"answer": None, "citations": [], "refused": True,
                    "refuse_reason": "知识库中的资料不足以回答该问题（模型自评）",
                    "degraded": False, "model": result.model}
        answer_text = str(data.get("answer") or "")
        cited = sorted({int(n) for n in _VERIFY_RE.findall(answer_text)})
        bad = [n for n in cited if n < 1 or n > len(numbered)]
        if bad:
            retry_note = f"引用编号越界 {bad}（资料块共 {len(numbered)} 块）"
            continue
        # 引用逐字校验：每个引用编号对应的句子片段须在 chunk 原文中逐字出现（抽样：引用句尾前 20 字）
        unverified = []
        for sentence in re.split(r"[。；;\n]", answer_text):
            m = _VERIFY_RE.search(sentence)
            if not m:
                continue
            n = int(m.group(1))
            chunk_text = _chunk_text(numbered[n - 1]["hit"])
            if not _cited_probe_ok(sentence[:m.start()], chunk_text):
                unverified.append(n)
        if unverified and attempt == 1:
            retry_note = f"引用 [n]={sorted(set(unverified))} 的句子在对应资料块中找不到原文（引用必须逐字来自资料）"
            continue
        citations = [{"n": n, "chunk_id": numbered[n - 1]["hit"].get("chunk_id"),
                      "doc_id": numbered[n - 1]["hit"].get("doc_id"),
                      "doc_version": numbered[n - 1]["hit"].get("doc_version"),
                      "seq": numbered[n - 1]["hit"].get("seq"),
                      "title": numbered[n - 1]["hit"].get("title"),
                      "space_key": numbered[n - 1]["hit"].get("space_key"),
                      "heading_path": numbered[n - 1]["hit"].get("heading_path") or [],
                      "source_trust": numbered[n - 1]["hit"].get("source_trust"),
                      "verified": n not in unverified} for n in cited]
        return {"answer": answer_text, "citations": citations, "refused": False,
                "refuse_reason": None,
                "degraded": bool(unverified),  # 打回一次仍失败的引用 → 显式降级标记（不静默）
                "degraded_reason": "部分引用未通过逐字校验" if unverified else None,
                "model": result.model, "tokens": {"in": result.tokens_in, "out": result.tokens_out}}
    # 两次都失败（不可达路径，防御）
    return {"answer": None, "citations": [], "refused": True,
            "refuse_reason": retry_note or "答案生成失败", "degraded": True, "model": None}
