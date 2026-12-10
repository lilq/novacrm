"""Agentic RAG（V3-P0-1）：在既有混合检索之上做有界多跳。

流程（全部有界，超限即停并返回已有证据）：
  规划（LLM 结构化）→ 逐子查询 kb.search（复用权限/密级/rerank）→ 代码充分性判定
  → 不充分则缺口补检（≤1 次）→ kb_answer.answer（既有引用逐字校验/拒答）

硬约束：
  - 不新增策略执行点：检索仍走 modules.kb.service.search（RLS/权限/密级/集团令牌排除全部沿用）
  - max_queries=4（用户检索配额 6 次/分钟，留 2 次余量）；max_rounds=2；软截止 30s
  - 规划/补检失败 → 自动退回单查询并显式 degraded，不静默
  - 每次调用写 agent_runs（turns/tool_calls/trace_id），供轨迹评测
"""
from __future__ import annotations

import hashlib
import json
import time

from infra.llm_gateway import ContractError, LlmUnavailable, LocalPoolFull
from infra.log import get_logger
from infra.llm_json import parse_json_object
from infra.otel import new_trace_id
from infra.quota import QuotaExceeded
from modules.kb import answer as kb_answer
from modules.kb import service as kb
from infra.model_call import call_model

log = get_logger("kb.agentic")

MAX_SUBQUERIES = 3
MAX_ROUNDS = 2
MAX_QUERIES = 4          # 3 首轮 + 1 补检；用户检索配额 6 次/分钟，留余量
MAX_HITS = 24
ANSWER_HITS = 12
SOFT_DEADLINE_S = 30.0
ALLOWED_SPACES = {"corp_manual", "bid_lib", "tech_lib", "policy", "precedent", "competitor", "manual_upload"}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _plan_prompt(query: str, space_key: str | None) -> tuple[str, str]:
    system = (
        "你是 NovaCRM 企业知识库的检索规划器。把用户问题拆成最多 3 个可独立检索的子查询，"
        "用于多跳检索；不要改写事实，不要编造。若问题本身足够单一，只给 1 个子查询。"
        "可选空间：corp_manual（企业知识）、bid_lib（标书库）、tech_lib（技术库）、"
        "policy（制度库）、precedent（先例库）、competitor（竞对情报）、manual_upload（个人上传）。"
        "只输出 JSON：{\"need_multi_hop\": true/false, \"subqueries\": [\"...\"], "
        "\"spaces\": [\"bid_lib\"], \"rationale\": \"一句话\"}。"
    )
    user = f"用户问题：{query}\n"
    if space_key:
        user += f"限定空间：{space_key}\n"
    return system, user


async def _plan(session, *, tenant_id: int, query: str, space_key: str | None) -> tuple[list[str], list[str], bool, int, int, str | None]:
    """返回 (subqueries, spaces, degraded, tokens_in, tokens_out, trace_id)。失败则单查询。"""
    system, user = _plan_prompt(query, space_key)
    try:
        result = await call_model(
            tenant_id=tenant_id, route_key="router.classify", system=system, user_content=user,
            temperature=0.1, max_tokens=300, response_json=True, agent_id="a4_intel",
            skill_version="kb.agentic_plan@v1", call_data_class=2, state_truncated=False,
        )
        data = parse_json_object(result.content) or {}
    except (LlmUnavailable, LocalPoolFull, QuotaExceeded, ContractError) as exc:
        log.warning("agentic plan degraded", error=str(exc))
        return [query], ([space_key] if space_key else []), True, 0, 0, None

    raw = data.get("subqueries") or []
    subqueries: list[str] = []
    for q in raw[:MAX_SUBQUERIES]:
        q = str(q or "").strip()[:200]
        if len(q) >= 2 and q not in subqueries:
            subqueries.append(q)
    if not subqueries:
        subqueries = [query]
    spaces = [s for s in (data.get("spaces") or []) if s in ALLOWED_SPACES][:3]
    if space_key:
        spaces = [space_key]
    return subqueries, spaces, False, result.tokens_in, result.tokens_out, result.trace_id


async def _refine(session, *, tenant_id: int, query: str, subqueries: list[str],
                  missing_reason: str, hints: list[str] | None = None) -> tuple[str | None, int, int, str | None]:
    """缺口补检：生成 1 个补充查询；失败返回 None（不阻断）。hints = 关系图邻居术语。"""
    system = ("你是检索补检器。根据原问题、已检索子查询、缺口说明和相邻实体，生成 1 个新的检索查询，"
              "只输出 JSON {\"query\": \"...\"}；不要重复已有子查询。")
    hint_text = ("\n相邻实体（关系图，1 跳）：" + "、".join((hints or [])[:4])) if hints else ""
    user = (f"原问题：{query}\n已检索：{json.dumps(subqueries, ensure_ascii=False)}\n"
            f"缺口：{missing_reason}{hint_text}")
    try:
        result = await call_model(
            tenant_id=tenant_id, route_key="router.classify", system=system, user_content=user,
            temperature=0.2, max_tokens=120, response_json=True, agent_id="a4_intel",
            skill_version="kb.agentic_refine@v1", call_data_class=2, state_truncated=False,
        )
        q = str((parse_json_object(result.content) or {}).get("query") or "").strip()[:200]
        return (q or None), result.tokens_in, result.tokens_out, result.trace_id
    except (LlmUnavailable, LocalPoolFull, QuotaExceeded, ContractError) as exc:
        log.warning("agentic refine degraded", error=str(exc))
        return None, 0, 0, None


def _merge_hits(existing: dict[str, dict], hits: list[dict]) -> None:
    for h in hits:
        key = str(h.get("chunk_id") or "")
        if not key:
            continue
        old = existing.get(key)
        if old is None or float(h.get("fused") or 0) > float(old.get("fused") or 0):
            existing[key] = h


def _judge_sufficiency(subqueries: list[str], hits: list[dict], need_multi_hop: bool) -> tuple[bool, str]:
    if not hits:
        return False, "所有子查询均无命中"
    docs = {str(h.get("doc_id")) for h in hits if h.get("doc_id") is not None}
    top = max((float(h.get("fused") or 0) for h in hits), default=0.0)
    if top < 0.35:
        return False, f"最高融合分 {top:.2f} < 0.35（证据相关性不足）"
    if need_multi_hop and len(docs) < 2:
        return False, f"多跳问题只覆盖 {len(docs)} 个文档，需至少 2 个"
    return True, f"{len(subqueries)} 个子查询有命中，覆盖 {len(docs)} 个文档，最高分 {top:.2f}"


async def answer_agentic(session, *, tenant_id: int, user_id: int, query: str,
                         space_key: str | None = None, caller_tokens: list[str] | None = None,
                         require_serving: str | None = None) -> dict:
    """Agentic 问答主入口。返回 {search, answer, agentic}。"""
    t0 = time.monotonic()
    trace_id = new_trace_id()
    steps: list[dict] = []
    tokens_in = tokens_out = 0
    degraded_reasons: list[str] = []

    subqueries, spaces, plan_degraded, tin, tout, plan_trace = await _plan(
        session, tenant_id=tenant_id, query=query, space_key=space_key)
    tokens_in += tin
    tokens_out += tout
    trace_id = plan_trace or trace_id
    if plan_degraded:
        degraded_reasons.append("检索规划器不可用——已退回单查询检索")
    steps.append({"tool": "llm.plan", "ok": not plan_degraded, "n": len(subqueries),
                  "ms": None, "error": "plan_degraded" if plan_degraded else None,
                  "queries": subqueries})

    hits_by_id: dict[str, dict] = {}
    hit_sets: list[list[dict]] = []
    last_search: dict = {"hits": [], "refused": True, "refuse_reason": "无检索结果",
                         "top_cosine": None, "vector_enabled": False, "latency_ms": 0,
                         "rerank_degraded": False, "cache_hit": False}
    queries_run: list[str] = []
    rounds = 0
    need_multi_hop = len(subqueries) > 1
    missing_reason = ""
    graph_terms: list[dict] = []

    while rounds < MAX_ROUNDS and len(queries_run) < MAX_QUERIES:
        rounds += 1
        this_round: list[str] = subqueries if rounds == 1 else [subqueries[-1]]
        round_hits: list[dict] = []
        for sq in this_round:
            if len(queries_run) >= MAX_QUERIES or time.monotonic() - t0 > SOFT_DEADLINE_S:
                break
            q0 = time.monotonic()
            try:
                kw = {"space_key": space_key} if space_key else (
                    {"space_keys": spaces} if len(spaces) > 1 else
                    ({"space_key": spaces[0]} if spaces else {}))
                res = await kb.search(session, tenant_id, user_id, sq, k=8,
                                      caller_tokens=caller_tokens, **kw)
                last_search = res
                _merge_hits(hits_by_id, res.get("hits") or [])
                hit_sets.append(res.get("hits") or [])
                round_hits.extend(res.get("hits") or [])
                queries_run.append(sq)
                steps.append({"tool": "kb.search", "ok": True, "n": len(res.get("hits") or []),
                              "ms": int((time.monotonic() - q0) * 1000), "error": None,
                              "args_digest": _digest(sq)})
            except kb.KbRateLimit as exc:
                degraded_reasons.append(f"检索配额受限，提前结束（{exc}）")
                steps.append({"tool": "kb.search", "ok": False, "n": 0,
                              "ms": int((time.monotonic() - q0) * 1000), "error": "rate_limit",
                              "args_digest": _digest(sq)})
                break
            except Exception as exc:  # 单个子查询失败不拖垮整次问答
                log.warning("agentic subquery degraded", error=str(exc))
                steps.append({"tool": "kb.search", "ok": False, "n": 0,
                              "ms": int((time.monotonic() - q0) * 1000), "error": str(exc)[:120],
                              "args_digest": _digest(sq)})

        merged = sorted(hits_by_id.values(), key=lambda h: -float(h.get("fused") or 0))[:MAX_HITS]
        passed, reason = _judge_sufficiency(queries_run or subqueries, merged, need_multi_hop)
        if passed or rounds >= MAX_ROUNDS or len(queries_run) >= MAX_QUERIES:
            missing_reason = reason
            break
        # 第一轮不充分 → 关系图 1 跳邻居 + 补检一次（图只改写查询，不绕开 kb.search 权限）
        try:
            from modules.kb.graph import expand_from_hits

            graph_terms = await expand_from_hits(session, tenant_id, merged[:8], limit=4)
        except Exception as exc:
            log.warning("kb graph expand degraded", error=str(exc))
        refined, tin, tout, _ = await _refine(
            session, tenant_id=tenant_id, query=query, subqueries=queries_run, missing_reason=reason,
            hints=[g["entity"] for g in graph_terms])
        tokens_in += tin
        tokens_out += tout
        if refined and refined not in queries_run:
            subqueries = [refined]
            steps.append({"tool": "llm.refine", "ok": True, "n": 1, "ms": None,
                          "error": None, "query": refined})
        else:
            missing_reason = reason
            break

    merged = sorted(hits_by_id.values(), key=lambda h: -float(h.get("fused") or 0))
    passed, reason = _judge_sufficiency(queries_run or subqueries, merged, need_multi_hop)
    final_hits = merged[:ANSWER_HITS]
    answer_out = await kb_answer.answer(
        session, tenant_id, user_id, query, final_hits, require_serving=require_serving)
    answer_tokens = answer_out.get("tokens") or {}
    tokens_in += int(answer_tokens.get("in") or 0)
    tokens_out += int(answer_tokens.get("out") or 0)

    # 合并检索元信息：沿用 kb.search 的 top-level 字段（含拒答/向量/rerank 降级/延迟）
    search_out = dict(last_search)
    search_out["hits"] = final_hits
    search_out["refused"] = bool(answer_out.get("refused")) or not final_hits
    search_out["refuse_reason"] = answer_out.get("refuse_reason")
    search_out["latency_ms"] = int((time.monotonic() - t0) * 1000)

    degraded = bool(plan_degraded or answer_out.get("degraded") or degraded_reasons)
    trace = {
        "enabled": True,
        "rounds": rounds,
        "queries": queries_run,
        "subqueries": subqueries,
        "spaces": spaces if not space_key else [space_key],
        "sufficiency": {"passed": passed, "reason": reason or missing_reason},
        "graph": {"neighbors": graph_terms},
        "degraded": degraded,
        "degraded_reason": "；".join(degraded_reasons) or answer_out.get("degraded_reason"),
        "trace_id": trace_id,
    }

    # 轨迹/成本数据随结果返回，由 api 层写 agent_runs（modules/ 禁 import ai/ —— 分层机检）
    trace["steps"] = steps
    trace["tokens_in"] = tokens_in
    trace["tokens_out"] = tokens_out
    trace["model"] = answer_out.get("model")
    return {"search": search_out, "answer": answer_out, "agentic": trace}
