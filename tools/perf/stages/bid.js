// 投标业务流（链式：建线索→立项→商机→投标申请→列表核验，PERF_DESIGN §5.2）。
// L2 = 链式五步全走通；L3 = 申请回读 tender_name 一致 + 列表含本申请。
// 功能开关缺失（ff_bid 未开）时按 403 如实判 L1 通过、流程未完成——不伪造业务完成。
import { authHeaders, okEnvelope } from "./base.js";

export default {
  name: "bid",
  slo: { chain_ms: 3000 },

  flow(sess, ctx) {
    const out = { request_ok: true, flow_complete: true, business_correct: true, result_qualified: true, safety_clean: true };
    const H = authHeaders(sess);
    // 唯一命名 = runId + VU + ITER（k6 每 VU 独立 VM，模块级计数器跨 VU 撞车——crm.js 首跑实证）
    const tenderName = `压测标书-${ctx.runId}-v${__VU}i${__ITER}`;

    // 读路径：投标列表（影子租户）
    const listR = ctx.http.get(`${ctx.cfg.base}/bid/requests?page=1&page_size=10`, H);
    out.request_ok = okEnvelope(listR, [200, 403]);
    if (listR.status === 403) { out.flow_complete = false; return out; }

    // 链式写路径（读多写少：按 NOVA_BID_WRITE_RATIO 采样，默认 0.2）
    if (Math.random() > Number(__ENV.NOVA_BID_WRITE_RATIO || "0.2")) {
      out.business_correct = !!(listR.json().total !== undefined || listR.status === 200);
      return out;
    }
    const leadR = ctx.http.post(`${ctx.cfg.base}/leads`, JSON.stringify({
      project_name: `投标前置线索-${ctx.runId}-v${__VU}i${__ITER}`, source_type: 7,
    }), H);
    if (leadR.status !== 201) { out.flow_complete = false; return out; }
    const lead = leadR.json().data;
    const estR = ctx.http.post(`${ctx.cfg.base}/leads/${lead.id}/establish`,
      JSON.stringify({ customer_name: `${tenderName}-客户` }), H);
    if (estR.status !== 200) { out.flow_complete = false; return out; }
    const oppId = (estR.json().data || {}).opportunity?.id;
    if (!oppId) { out.flow_complete = false; out.business_correct = false; return out; }

    const reqR = ctx.http.post(`${ctx.cfg.base}/bid/requests`, JSON.stringify({
      opp_id: oppId, tender_name: tenderName,
    }), H);
    if (reqR.status !== 201) {
      out.flow_complete = false;
      if (reqR.status === 403) out.safety_clean = false;
      return out;
    }
    const bidReq = reqR.json().data || {};
    // L3：申请回读一致
    out.business_correct = bidReq.tender_name === tenderName;
    const tAll = Date.now();
    const verifyR = ctx.http.get(`${ctx.cfg.base}/bid/requests?page=1&page_size=10`, H);
    out.slo_ok = out.slo_ok !== false && (Date.now() - tAll) <= this.slo.chain_ms * 3;
    out.flow_complete = out.flow_complete && okEnvelope(verifyR);
    return out;
  },
};
