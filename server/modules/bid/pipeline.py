"""标书多轮起草管道（C-R03；pydantic-graph 管道——设计 v2.2 §6.1 / AI_DESIGN §5 A5）。

管道四步 + 打回一次（〔AI4〕）：
  draft（起草，citations 由模型产出+逐字校验） → align（要求逐条对齐 → 对齐矩阵）
  → risk（废标风险清单：LLM + 确定性硬项双轨） → gate（缺陷判定） ─ 有缺陷且未打回 → rewrite
                                                                              └ 无缺陷/已打回 → finalize
写限草稿区〔R16〕：产物只落 kb_pipeline_run（草稿区表）与返回值，**不落正式分册**——
人经既有 POST /sections 保存（审定=人工，bid_doc.approve 在 global_forbidden）。
断点续跑（§2-1：pydantic-graph 不做持久化——每段产物落库）：每节点完成即写
kb_pipeline_run；续跑时从表重建 state，已完成节点幂等跳过（不重跑）。
报价测算（quote_hint）算术由代码做——见 quote_hint.py（本管道不含算术，只引用历史报价素材）。
本模块不 import ai/：skill body 由组装层注入，LLM 走 infra 网关。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from pydantic_graph import End, GraphBuilder
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.llm_gateway import LlmUnavailable, chat_completion
from infra.llm_json import parse_json_object
from infra.log import get_logger
from infra.snowflake import new_id

from .draft import DraftUnavailable

log = get_logger("bid.pipeline")

ROUTE_KEY = "doc.long"
AGENT_ID = "a5_bid"
PIPELINE_KIND = "bid_draft"
MAX_SECTIONS = 3          # 三分册：1商务 / 2资信 / 3技术（I6 口径）
MAX_SRC_CHARS = 12000


@dataclass
class PipelineState:
    sections: dict = field(default_factory=dict)      # {1: {title, content, citations[]}, ...}
    align_matrix: list = field(default_factory=list)  # [{requirement, status: covered|partial|missing, evidence}]
    risk_list: list = field(default_factory=list)     # [{item, severity: hard|soft, evidence}]
    defects: list = field(default_factory=list)
    retry_used: bool = False
    rewritten: bool = False


@dataclass
class Deps:
    session: AsyncSession
    tenant_id: int
    run_key: str                       # 业务键（bid_request:{id}）——断点续跑定位
    materials: dict                    # {requirements: [招标要求], criteria: [评分标准], sources: [{title, text}]}
    skill_body: str | None = None
    skill_version: str = "v1"
    skill_data_class: int | None = None
    person: tuple[int, str] = (0, "pipeline")


async def _persist_node(deps: Deps, node: str, seq: int, output: dict, status: str = "ok",
                        error: str | None = None) -> None:
    """节点产物落库（断点续跑载体；草稿区〔R16〕）。"""
    from sqlalchemy import text as _t

    await deps.session.execute(_t(
        "INSERT INTO kb_pipeline_run (id, tenant_id, pipeline_kind, run_key, node, seq, status, "
        "input_summary, output, error, creator_id, creator_name, gmt_create_time) "
        "VALUES (:id, :t, :k, :rk, :n, :seq, :st, :inp, CAST(:out AS jsonb), :err, :c, :cn, now()) "
        "ON CONFLICT DO NOTHING"),
        {"id": new_id(), "t": deps.tenant_id, "k": PIPELINE_KIND, "rk": deps.run_key, "n": node,
         "seq": seq, "st": status, "inp": json.dumps(list(deps.materials.keys()), ensure_ascii=False)[:500],
         "out": json.dumps(output, ensure_ascii=False, default=str)[:20000], "err": error,
         "c": deps.person[0], "cn": deps.person[1]})


async def _load_state_from_persist(deps: Deps, state: PipelineState) -> None:
    """从落库产物重建 state（续跑：已完成节点不重跑）。"""
    from sqlalchemy import text as _t

    rows = (await deps.session.execute(_t(
        "SELECT node, seq, output, status FROM kb_pipeline_run WHERE tenant_id = :t AND run_key = :rk "
        "AND deleted_at IS NULL AND status = 'ok' ORDER BY id"),
        {"t": deps.tenant_id, "rk": deps.run_key})).mappings().all()
    for r in rows:
        out = r["output"] or {}
        if r["node"] == "draft" and out.get("sections"):
            state.sections = out["sections"]
        elif r["node"] == "align" and out.get("align_matrix"):
            state.align_matrix = out["align_matrix"]
        elif r["node"] == "risk" and out.get("risk_list"):
            state.risk_list = out["risk_list"]
        elif r["node"] == "gate" and out.get("retry_used"):
            state.retry_used = True
            state.defects = out.get("defects") or []
        elif r["node"] == "rewrite" and out.get("sections"):
            state.sections = out["sections"]
            state.rewritten = True


def _sections_done(state: PipelineState) -> bool:
    return bool(state.sections) and len(state.sections) >= 1


async def _llm_json(deps: Deps, system: str, user: str, *, max_tokens: int = 3000,
                    state_truncated: bool = False) -> dict:
    result = await chat_completion(
        tenant_id=deps.tenant_id, route_key=ROUTE_KEY, agent_id=AGENT_ID,
        skill_version=deps.skill_version, call_data_class=deps.skill_data_class,
        system=system, user_content=user, response_json=True, max_tokens=max_tokens,
        temperature=0.3, pool_wait_s=120, state_truncated=state_truncated)
    parsed = parse_json_object(result.content)
    if parsed is None:
        raise ValueError("管道节点输出不是合法 JSON")
    return parsed


def _sources_text(deps: Deps) -> str:
    parts = []
    for s in deps.materials.get("sources", [])[:12]:
        parts.append(f"【{s.get('title', '素材')}】\n{str(s.get('text', ''))[:2000]}")
    return "\n\n".join(parts)[:MAX_SRC_CHARS]


async def node_draft(deps: Deps, state: PipelineState, *, rewrite_hints: list[str] | None = None) -> dict:
    """起草（多轮：每分册一轮；citations 由模型产出 + 逐字校验——P1-7 缺口修复）。"""
    reqs = "\n".join(f"- {r}" for r in deps.materials.get("requirements", [])[:20])
    criteria = "\n".join(f"- {c}" for c in deps.materials.get("criteria", [])[:15])
    hints = ("\n\n上一版存在以下缺陷，修订时逐条解决：\n" + "\n".join(f"- {d}" for d in rewrite_hints)
             if rewrite_hints else "")
    system = (deps.skill_body
              or "你是垂直行业标书起草专家：三分册起草，每个引用必须逐字来自素材，不编造。")
    out: dict = {"sections": {}}
    for st in range(1, MAX_SECTIONS + 1):
        if state.sections.get(str(st)):  # 续跑：已完成分册跳过（不重跑）
            out["sections"][str(st)] = state.sections[str(st)]
            continue
        name = {1: "商务标", 2: "资信标", 3: "技术标"}[st]
        user = (
            f"起草【{name}】分册。严格输出 JSON：\n"
            '{{"content": "分册正文（markdown，800-1500字）", '
            '"citations": [{"quote": "素材逐字片段≤60字", "source": "素材标题"}]}}\n'
            "citations 必须逐字来自下方素材（不得改写拼凑）；无素材支撑的表述不要写。\n"
            f"招标要求：\n{reqs}\n\n评分标准：\n{criteria}\n\n素材：\n{_sources_text(deps)}{hints}")
        parsed = await _llm_json(deps, system, user, max_tokens=2600)
        content = str(parsed.get("content") or "").strip()
        if not content:
            raise DraftUnavailable(f"{name}起草为空")
        cits = _verify_citations(parsed.get("citations") or [], deps)
        out["sections"][str(st)] = {"title": name, "content": content[:6000], "citations": cits}
        state.sections[str(st)] = out["sections"][str(st)]
    return out


def _verify_citations(cits: list, deps: Deps) -> list[dict]:
    """citations 逐字回指素材（证据闭合；不合格丢弃计数——capture 同思路）。"""
    src_all = "\n".join(str(s.get("text", "")) for s in deps.materials.get("sources", []))
    kept, dropped = [], 0
    for c in cits[:12]:
        if not isinstance(c, dict):
            continue
        q = str(c.get("quote") or "").strip()
        if q and q in src_all:
            kept.append({"quote": q[:80], "source": str(c.get("source") or "")[:120], "verified": True})
        else:
            dropped += 1
    return kept


async def node_align(deps: Deps, state: PipelineState) -> dict:
    """要求逐条对齐：招标要求 ↔ 草稿 比对 → 对齐矩阵（covered/partial/missing）。"""
    reqs = [str(r) for r in deps.materials.get("requirements", [])][:20]
    draft_all = "\n".join(s.get("content", "") for s in state.sections.values())[:8000]
    system = ("你是标书合规审查员。逐条比对招标要求与标书草稿，只输出 JSON："
              '{"align_matrix": [{"requirement": "要求原文", "status": "covered|partial|missing", '
              '"evidence": "草稿中的对应表述（missing 时写缺失说明）"}]}。\n'
              "判定口径：covered=草稿有**实质响应**（含具体信息：资质等级/编号/金额/日期/数量等）；"
              "partial=提到了该主题但缺关键要素（如只说『将缴纳保证金』而未给金额与时间，"
              "或只说『业绩丰富』而未列具体项目）；missing=草稿完全未提及该要求，"
              "或只有与要求无关的泛泛表述（如只说『管理体系健全』而未提供要求的认证证书信息）。"
              "每条要求都必须输出一行，不得省略。")
    user = f"招标要求：\n" + "\n".join(f"- {r}" for r in reqs) + f"\n\n标书草稿：\n{draft_all}"
    parsed = await _llm_json(deps, system, user, max_tokens=2200)
    matrix = []
    for it in (parsed.get("align_matrix") or [])[:20]:
        if not isinstance(it, dict):
            continue
        st = it.get("status")
        matrix.append({"requirement": str(it.get("requirement"))[:200],
                       "status": st if st in ("covered", "partial", "missing") else "missing",
                       "evidence": str(it.get("evidence") or "")[:200]})
    return {"align_matrix": matrix}


async def node_risk(deps: Deps, state: PipelineState) -> dict:
    """废标风险清单：LLM 审查 + 确定性硬项双轨（硬项漏检由代码兜底，不依赖模型）。"""
    reqs = "\n".join(f"- {r}" for r in deps.materials.get("requirements", [])[:20])
    draft_all = "\n".join(s.get("content", "") for s in state.sections.values())[:8000]
    system = ("你是投标风控审查员。对照招标要求找出废标风险，只输出 JSON："
              '{"risk_list": [{"item": "风险描述", "severity": "hard|soft", "evidence": "依据（逐字引用要求）"}]}。\n'
              "severity 口径：hard=招标文件**明示**否决/废标/拒收的情形，或「必须/须」类硬性条款"
              "（资质等级/保证金/盖章/截止时间/最高限价）草稿未满足；"
              "soft=「应/建议/宜」类条款缺失或质量瑕疵——只影响得分不直接废标。"
              "拿不准时看招标文件原词：含「否则否决/作废标/拒收」=hard；含「应/建议」=soft。")
    user = f"招标要求：\n{reqs}\n\n标书草稿：\n{draft_all}"
    parsed = await _llm_json(deps, system, user, max_tokens=1800)
    risks = []
    for it in (parsed.get("risk_list") or [])[:12]:
        if not isinstance(it, dict):
            continue
        sev = it.get("severity")
        risks.append({"item": str(it.get("item"))[:200],
                      "severity": sev if sev in ("hard", "soft") else "soft",
                      "evidence": str(it.get("evidence") or "")[:200]})
    # 确定性硬项兜底：要求中含「必须提供XX」而草稿全文无 XX 关键命中 → hard 风险（代码判定，不依赖模型）
    have = {it["item"] for it in risks}
    for r in deps.materials.get("requirements", [])[:20]:
        rs = str(r)
        for token in _hard_tokens(rs):
            if token not in draft_all and not any(token in h for h in have):
                risks.append({"item": f"草稿未响应硬性要求：{rs[:120]}", "severity": "hard",
                              "evidence": f"要求含「{token}」而草稿全文无此关键词（确定性校验）"})
                break
    return {"risk_list": risks[:12]}


def _hard_tokens(requirement: str) -> list[str]:
    """硬性要求的关键词提取（确定性：『必须/须/应提供/不得』句的核心名词——保守取整句切片）。"""
    import re

    tokens = []
    if re.search(r"必须|须|应提供|不得|逾期|拒绝", requirement):
        m = re.search(r"(必须|须|应|不得)[^，。；]{2,20}", requirement)
        if m:
            tokens.append(m.group(0)[-8:])  # 句核心切片（粗粒度但确定性）
    return tokens


async def node_gate(deps: Deps, state: PipelineState) -> str:
    """缺陷判定：missing/hard 命中即缺陷；打回一次（〔AI4〕）——第二次仍缺陷如实放行给人工审定。"""
    state.defects = ([m["requirement"] + "（" + m["evidence"][:60] + "）"
                      for m in state.align_matrix if m["status"] == "missing"]
                     + [r["item"] for r in state.risk_list if r["severity"] == "hard"])[:10]
    return "rewrite" if (state.defects and not state.retry_used) else "finalize"


async def node_rewrite(deps: Deps, state: PipelineState) -> dict:
    """带缺陷清单修补一轮（重写各分册；citations 仍逐字校验）。"""
    state.retry_used = True
    state.rewritten = True
    return await node_draft(deps, state, rewrite_hints=state.defects)


def _build_graph(deps: Deps, state: PipelineState, t0: float):
    """构建图（拓扑单测入口）：draft→align→risk→gate→(rewrite→finalize | finalize)→End。

    终步必须显式 add_edge(s_finalize, gb.end_node)——pydantic-graph 结构校验会拒绝
    「没有边到 End」的图；此前缺此边导致管道在 worker 内 100% 构建失败（异步任务永远 queued）。
    """
    gb = GraphBuilder(name="bid_draft", state_type=PipelineState)

    async def s_draft(ctx):
        out = await node_draft(deps, ctx.state)
        await _persist_node(deps, "draft", 1, out)
        return out

    async def s_align(ctx):
        out = await node_align(deps, ctx.state)
        ctx.state.align_matrix = out["align_matrix"]
        await _persist_node(deps, "align", 1, out)
        return out

    async def s_risk(ctx):
        out = await node_risk(deps, ctx.state)
        ctx.state.risk_list = out["risk_list"]
        await _persist_node(deps, "risk", 1, out)
        return out

    async def s_gate(ctx):
        verdict = await node_gate(deps, ctx.state)
        await _persist_node(deps, "gate", 1, {"verdict": verdict,
                                              "retry_used": ctx.state.retry_used,
                                              "defects": ctx.state.defects})
        return verdict

    async def s_rewrite(ctx):
        out = await node_rewrite(deps, ctx.state)
        await _persist_node(deps, "rewrite", 1, {"sections": out["sections"]})
        return out

    async def s_finalize(ctx):
        st: PipelineState = ctx.state
        result = {
            "sections": st.sections,
            "align_matrix": st.align_matrix,
            "risk_list": st.risk_list,
            "defects": st.defects,
            "rewritten": st.rewritten,
            "citations_verified": sum(len(s.get("citations") or []) for s in st.sections.values()),
            "latency_ms": int((time.perf_counter() - t0) * 1000),
        }
        return End(result)

    s1, s2, s3, s4, s5, s6 = (gb.step(f, node_id=n) for f, n in
                              [(s_draft, "draft"), (s_align, "align"), (s_risk, "risk"),
                               (s_gate, "gate"), (s_rewrite, "rewrite"), (s_finalize, "finalize")])
    dec = gb.decision(note="缺陷则打回一次（〔AI4〕）")
    dec = dec.branch(gb.match(str, matches=lambda v: v == "rewrite").to(s5))
    dec = dec.branch(gb.match(str, matches=lambda v: v == "finalize").to(s6))
    gb.add_edge(gb.start_node, s1)
    gb.add_edge(s1, s2)
    gb.add_edge(s2, s3)
    gb.add_edge(s3, s4)
    gb.add_edge(s4, dec)
    gb.add_edge(s5, s6)  # 打回修补后直接收尾（第二次仍缺陷如实放行人工审定）
    gb.add_edge(s6, gb.end_node)  # 结构校验：终步显式连到 End 节点
    return gb.build()


async def run_bid_pipeline(deps: Deps) -> dict:
    """管道主入口：断点续跑（落库产物重建 state）→ 图执行 → 草稿区产物。

    pydantic-graph 持久化边界（§2-1）：图内不做持久化，续跑由 _load_state_from_persist +
    节点幂等跳过实现——同 run_key 重入不重跑已完成节点。"""
    t0 = time.perf_counter()
    state = PipelineState()
    await _load_state_from_persist(deps, state)
    graph = _build_graph(deps, state, t0)
    r = await graph.run(state=state)
    return r.data  # End.data = finalize 产物（草稿区，不落正式分册〔R16〕）


__all__ = ["Deps", "PipelineState", "PIPELINE_KIND", "LlmUnavailable", "run_bid_pipeline"]
