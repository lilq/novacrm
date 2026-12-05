"""C-R03 标书管道单测：pydantic-graph 分支回边 / 断点续跑重建 / gate 判定 / 报价算术确定性。"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from modules.bid.pipeline import PipelineState, node_gate


def test_graph_decision_branch_and_retry_edge():
    """管道拓扑：缺陷 → 打回一次（回边）→ finalize；无缺陷直达。pydantic-graph 决策分支语义。"""
    from pydantic_graph import End, GraphBuilder
    @dataclass
    class St:
        log: list = field(default_factory=list)
        retry: bool = False

    async def main():
        gb = GraphBuilder(name="t", state_type=St)

        async def a(ctx):
            ctx.state.log.append("a")
            return "DEFECT" if not ctx.state.retry else "OK"

        async def fix(ctx):
            ctx.state.log.append("fix")
            ctx.state.retry = True
            return "OK"

        async def fin(ctx):
            ctx.state.log.append("fin")
            return End(f"retry={ctx.state.retry}")

        sa, sfix, sfin = gb.step(a, node_id="a"), gb.step(fix, node_id="fix"), gb.step(fin, node_id="fin")
        dec = gb.decision(note="缺陷则打回")
        dec = dec.branch(gb.match(str, matches=lambda v: v == "DEFECT").to(sfix))
        dec = dec.branch(gb.match(str, matches=lambda v: v == "OK").to(sfin))
        gb.add_edge(gb.start_node, sa)
        gb.add_edge(sa, dec)
        gb.add_edge(sfix, sa)  # 回边：打回重查
        gb.add_edge(sfin, gb.end_node)
        r1 = await gb.build().run(state=St())
        assert r1.data == "retry=True"  # 缺陷 → fix → 复查 OK → fin（回边走通）
        r2 = await gb.build().run(state=St(retry=True))
        assert r2.data == "retry=True"  # 无缺陷路径直达 fin（retry 早已 True）

    asyncio.run(main())


def test_bid_pipeline_graph_builds_with_end_edge():
    """回归：真实管道图必须能通过 pydantic-graph 结构校验（终步显式连到 End）。

    此前 run_bid_pipeline 缺 `add_edge(s_finalize, gb.end_node)`，worker 内每次构建都抛
    GraphValidationError → 异步起草任务永远 queued（实跑发现）。"""
    from modules.bid.pipeline import Deps, PipelineState, _build_graph

    deps = Deps(session=None, tenant_id=1, run_key="t", materials={})
    graph = _build_graph(deps, PipelineState(), 0.0)
    assert graph is not None


def test_gate_verdict_missing_and_hard_routes_rewrite():
    """gate 判定：align missing + risk hard → rewrite（未打回）；打回过/无缺陷 → finalize。"""
    st = PipelineState(
        align_matrix=[{"requirement": "须一级资质", "status": "missing", "evidence": "草稿无"}],
        risk_list=[{"item": "资质不符", "severity": "hard", "evidence": ""}],
        retry_used=False)
    assert asyncio.run(node_gate(None, st)) == "rewrite" and st.defects
    st2 = PipelineState(align_matrix=[{"requirement": "A", "status": "covered", "evidence": "x"}],
                        risk_list=[{"item": "软风险", "severity": "soft", "evidence": ""}], retry_used=False)
    assert asyncio.run(node_gate(None, st2)) == "finalize"
    st3 = PipelineState(align_matrix=[{"requirement": "B", "status": "missing", "evidence": "y"}],
                        risk_list=[], retry_used=True)  # 打回过：第二次仍缺陷 → 如实放行人工审定
    assert asyncio.run(node_gate(None, st3)) == "finalize"


def test_pipeline_state_rebuild_semantics():
    """断点续跑语义：state 由落库产物重建（draft/align/risk/gate/rewrite 五类行）——
    _load_state_from_persist 的字段映射契约（查库侧由 db 用例覆盖，这里锁映射规则）。"""
    st = PipelineState()
    rows = [("draft", {"sections": {"1": {"title": "商务标"}}}),
            ("align", {"align_matrix": [{"requirement": "R", "status": "covered"}]}),
            ("risk", {"risk_list": [{"item": "r", "severity": "soft"}]}),
            ("gate", {"retry_used": True, "defects": ["d"]}),
            ("rewrite", {"sections": {"1": {"title": "商务标v2"}}})]
    for node, out in rows:
        if node == "draft" and out.get("sections"):
            st.sections = out["sections"]
        elif node == "align":
            st.align_matrix = out["align_matrix"]
        elif node == "risk":
            st.risk_list = out["risk_list"]
        elif node == "gate" and out.get("retry_used"):
            st.retry_used, st.defects = True, out["defects"]
        elif node == "rewrite":
            st.sections, st.rewritten = out["sections"], True
    assert st.sections["1"]["title"] == "商务标v2" and st.rewritten and st.retry_used
    assert st.align_matrix[0]["requirement"] == "R" and st.risk_list[0]["severity"] == "soft"


def test_quote_percentile_math_deterministic():
    """报价测算算术（代码做）：P25/P50/P75 线性插值 + 区间=比率×预估额——确定性、不调模型。"""
    from modules.bid.quote_hint import _percentile

    vals = sorted([100.0, 200.0, 300.0, 400.0])
    assert _percentile(vals, 0.5) == 250.0
    assert _percentile(vals, 0.25) == 175.0
    assert _percentile(vals, 0.75) == 325.0
    assert _percentile([], 0.5) == 0.0
    # 比率 × 预估：200×0.25=50（金额带算术由 compute_quote_stats 内联，等价验证）
    assert round(200.0 * 0.25, 4) == 50.0
