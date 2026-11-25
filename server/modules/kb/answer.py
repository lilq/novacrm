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

import json
import re

from infra.log import get_logger
from infra.llm_gateway import LlmUnavailable, LocalPoolFull, chat_completion
from infra.quota import QuotaExceeded

log = get_logger("kb.answer")

# 充分性词面阈值：命中 chunk 与问题的关键词重叠比例低于此 → 判定「检索结果不足以作答」
SUFFICIENCY_OVERLAP_MIN = 0.12
MAX_CONTEXT_CHUNKS = 6   # 喂给模型的 chunk 上限（context_budget 约 12k 内）
_CHUNK_CHARS = 700       # 每 chunk 最多带的字符数


def _keywords(q: str) -> set[str]:
    """问题关键词 = 拉丁词 + 中文 2-gram（Python 侧无分词器；bigram 对中文检索关联判断够用）。"""
    out: set[str] = set()
    for w in re.findall(r"[a-zA-Z0-9_]{2,}", q or ""):
        out.add(w.lower())
    han = re.sub(r"[^\u4e00-\u9fff]", "", q or "")
    out.update(han[i:i + 2] for i in range(len(han) - 1))
    return out


def sufficiency(query: str, hits: list[dict]) -> bool:
    """独立充分性判定（答案层自有，不复用 TAU）：命中与问题的词面重叠判断。

    规则（确定性，可单测）：任一 hit 的（关键词命中数 / 问题关键词数）≥ SUFFICIENCY_OVERLAP_MIN
    → 充分；否则拒答。这不是语义判定而是「检索是否关联到问题」的底线检查——语义层面由
    模型自评（insufficient → 拒答）补足。
    """
    if not hits:
        return False
    kws = _keywords(query)
    if not kws:
        return True  # 无法词面判断（纯虚词问题）→ 交给模型自评
    for h in hits:
        text = (h.get("quote") or "") + (h.get("title") or "")
        overlap = sum(1 for k in kws if k in text) / len(kws)
        if overlap >= SUFFICIENCY_OVERLAP_MIN:
            return True
    return False


def _build_context(hits: list[dict]) -> tuple[str, list[dict]]:
    """命中 → 带编号的上下文块（供模型引用；引用编号 = [n]）。"""
    parts, numbered = [], []
    for i, h in enumerate(hits[:MAX_CONTEXT_CHUNKS], start=1):
        label = f"[{i}] {h.get('title') or '未命名'}（{h.get('space_key') or ''}）："
        text = (h.get("quote") or "")[:_CHUNK_CHARS]
        parts.append(f"{label}\n{text}")
        numbered.append({"n": i, "hit": h})
    return "\n\n".join(parts), numbered


_VERIFY_RE = re.compile(r"\[(\d+)\]")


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
    system = (
        "你是 NovaCRM 知识库的问答助手。**只依据给定的资料块回答**，每个事实句尾标注来源编号 [n]。"
        "资料不足以回答时输出 JSON {\"insufficient\": true}。"
        "不要编造资料里没有的内容；不要输出资料外的知识。"
        "回答用简体中文，纯文本，句尾带 [n] 引用编号。只输出 JSON："
        '{"answer": "带 [n] 引用的答案文本", "insufficient": false, "confidence": 0-1}')
    user = f"问题：{query}\n\n资料块：\n{context}"

    retry_note = None
    for attempt in (1, 2):  # 打回一次（〔AI4〕）
        try:
            result = await chat_completion(
                tenant_id=tenant_id, route_key="chat.assistant",
                system=system + (f"\n\n上一轮验收不合格：{retry_note}请修正后重新输出。" if retry_note else ""),
                user_content=user, temperature=0.1, max_tokens=900,
                agent_id="m0_copilot", skill_version="v1",
                response_json=True, require_serving=require_serving, state_truncated=False,
            )
        except (LlmUnavailable, LocalPoolFull, QuotaExceeded) as exc:
            log.awarning("answer degraded (llm unavailable)", error=str(exc))
            return {"answer": None, "citations": [], "refused": False,
                    "refuse_reason": None, "degraded": True,
                    "degraded_reason": f"模型暂不可用，返回检索列表（{type(exc).__name__}）",
                    "model": None}
        from ai.capture import _parse_json

        try:
            data = _parse_json(result.content)
        except Exception:
            data = {}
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
            chunk_text = numbered[n - 1]["hit"].get("quote") or ""
            probe = sentence[:m.start()].strip()[-20:]
            if probe and probe not in chunk_text:
                unverified.append(n)
        if unverified and attempt == 1:
            retry_note = f"引用 [n]={sorted(set(unverified))} 的句子在对应资料块中找不到原文（引用必须逐字来自资料）"
            continue
        citations = [{"n": n, "chunk_id": numbered[n - 1]["hit"].get("chunk_id"),
                      "doc_id": numbered[n - 1]["hit"].get("doc_id"),
                      "seq": numbered[n - 1]["hit"].get("seq"),
                      "title": numbered[n - 1]["hit"].get("title"),
                      "verified": n not in unverified} for n in cited]
        return {"answer": answer_text, "citations": citations, "refused": False,
                "refuse_reason": None,
                "degraded": bool(unverified),  # 打回一次仍失败的引用 → 显式降级标记（不静默）
                "degraded_reason": "部分引用未通过逐字校验" if unverified else None,
                "model": result.model, "tokens": {"in": result.tokens_in, "out": result.tokens_out}}
    # 两次都失败（不可达路径，防御）
    return {"answer": None, "citations": [], "refused": True,
            "refuse_reason": retry_note or "答案生成失败", "degraded": True, "model": None}
