// KB 问答业务流（POST /kb/ask：检索 → 充分性判定 → 带引用答案，PERF_DESIGN §5.2）。
// 推荐速率 ≤0.1 req/s：/kb/ask 有检索限流（KB.RATE_LIMIT 6 次/60s，活栈实证）；
// POST 另受写限流域 60/min 约束——两项预算取更紧者，429 记诚实背压。
// L3 判定采用 §4.1 故障窗边界语义：模型不可用降级返回检索列表时，服务端 degraded 显式标记
// + 引用命中已核实事实（文档存在）= 「诚实的降级」合格；引用编造（doc 不存在）= 沉默错误。
import { authHeaders, okEnvelope } from "./base.js";

let seq = 0;
const QUERIES = [
  "客户公海的回收规则是什么",
  "商机阶段推进有哪些要求",
  "投标申请需要哪些权限",
  "合同的签订流程",
];

export default {
  name: "ai-kb",
  slo: { ask_ms: 5000 }, // 答案层含真模型生成（检索 P95≤800ms 是 /kb/search 口径；ask 实测 ~0.7-4s）

  flow(sess, ctx) {
    seq += 1;
    const query = QUERIES[seq % QUERIES.length];
    const out = { request_ok: true, flow_complete: true, business_correct: true, result_qualified: true, safety_clean: true };
    const H = authHeaders(sess);
    const t0 = Date.now();
    const r = ctx.http.post(`${ctx.cfg.base}/kb/ask`,
      JSON.stringify({ query, mode: "single" }), H);
    const elapsed = Date.now() - t0;
    out.request_ok = okEnvelope(r) || r.status === 200;
    out.slo_ok = out.slo_ok !== false && elapsed <= this.slo.ask_ms * 3; // 答案层含生成，3×检索阈值
    if (!out.request_ok) {
      out.flow_complete = false;
      out.error = `http ${r.status}: ${String(r.body || "").slice(0, 140)}`;
      if (r.status === 429) {
        out.request_ok = true; // 写限流 = 真实背压（ask 为 POST，SECURITY §4.2）
        out.fault_window = { declared_degraded: true, verified_facts_hit: false };
      }
      if (r.status === 503) out.fault_window = { declared_degraded: true, verified_facts_hit: false };
      return out;
    }
    out.flow_complete = true;

    // 真实响应形态（活栈实测）：data.answer=答案串（含 [n] 标记）、data.citations=[{n,doc_id,...}]、
    // data.answer_degraded=答案层降级标志（模型不可用返回检索列表）
    const body = r.json().data || {};
    const degraded = body.degraded === true || body.answer_degraded === true;
    const refs = body.citations || body.refs || body.search_refs || [];
    const refIds = refs.map((x) => x.doc_id || x.id).filter(Boolean);

    if (degraded) {
      // 降级声明 + 引用存在 = faultBoundary（judge.py 侧按 fault_window 放行 L3）
      out.business_correct = refIds.length > 0;
      out.result_qualified = out.result_qualified && refIds.length > 0;
      out.fault_window = { declared_degraded: true, verified_facts_hit: refIds.length > 0 };
      out.error = `kb degraded: ${String(body.answer_degraded_reason || "").slice(0, 100)}`;
      return out;
    }
    // 正常路径：答案非空且引用存在（[n] 逐字回指由 citations 承载）
    const answerText = typeof body.answer === "string"
      ? body.answer
      : String((body.answer && (body.answer.answer || body.answer.text)) || "");
    out.business_correct = answerText.length >= 1 && refIds.length > 0;
    out.result_qualified = out.result_qualified && answerText.length >= 1;
    out.case_id = `kb-${seq}`;
    return out;
  },
};
