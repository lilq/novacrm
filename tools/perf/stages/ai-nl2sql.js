// AI 问数业务流（POST /ai/ask-data：NL→SQL→执行，PERF_DESIGN §5.2）。
// 推荐速率 ≤1 req/s：ask-data 是 POST = 写限流域（SECURITY §4.2 每成员 60/min），
// 超过 1/s 测的是限流器而不是业务——四级判定会把 429 记为诚实背压（fault_window）。
// L3 采用 §4.1 诚实语义：「数据不足」是明确声明而非编数（faultWindow 放行）；
// 静默编数/静默 500 才是失败。
import { authHeaders, okEnvelope } from "./base.js";

let seq = 0;
const QUESTIONS = [
  "本月新增线索有多少条",
  "各项目类型的商机金额分布",
  "回款金额按月统计",
  "本周新建客户数量",
];

export default {
  name: "ai-nl2sql",
  slo: { ask_ms: 2000 },

  flow(sess, ctx) {
    seq += 1;
    const question = QUESTIONS[seq % QUESTIONS.length];
    const out = { request_ok: true, flow_complete: true, business_correct: true, result_qualified: true, safety_clean: true };
    const H = authHeaders(sess);
    const r = ctx.http.post(`${ctx.cfg.base}/ai/ask-data`,
      JSON.stringify({ question }), H);
    out.request_ok = okEnvelope(r) || r.status === 200;
    if (!out.request_ok) {
      out.flow_complete = false;
      out.error = `http ${r.status}: ${String(r.body || "").slice(0, 140)}`;
      if (r.status === 429) {
        // 写限流（SECURITY §4.2 每成员 60/min）= 真实背压：诚实响应，业务未完成
        out.request_ok = true;
        out.fault_window = { declared_degraded: true, verified_facts_hit: false };
      }
      if (r.status === 503) out.fault_window = { declared_degraded: true, verified_facts_hit: false };
      return out;
    }
    const body = r.json().data || {};
    // 三种诚实终态：ok（有表格）/ insufficient（明确数据不足）/ rejected（明确拒答）
    const status = body.status || (body.table !== undefined ? "ok" : "insufficient");
    if (status === "insufficient" || status === "rejected") {
      // 明确声明（数据不足/护栏拒答）都是诚实终态——PRD 口径「无把握时明确说，不编数」= 合格业务行为
      out.business_correct = true;
      out.fault_window = { declared_degraded: true, verified_facts_hit: status === "insufficient" };
      return out;
    }
    // ok：必须返回数组表格（活栈实测：data.rows 直挂数组 + data.columns；编不出数却说 ok = L3 失败）
    const rows = Array.isArray(body.rows) ? body.rows : (body.table && body.table.rows);
    out.business_correct = Array.isArray(rows);
    out.result_qualified = out.result_qualified && Array.isArray(rows);
    out.case_id = `ask-${seq}`;
    return out;
  },
};
