// CRM 主线业务流（线索列表→详情→建线索→跟进→立项，PERF_DESIGN §5.2 场景映射表）。
// L3 判定字段：响应回读与请求意图一致（project_name 回显 / establish 产出 opportunity+customer）。
//
// 并发正确性（首跑实证）：k6 每 VU 独立 JS VM——模块级 seq 各 VU 从 0 起，project_name/
// customer_name 跨 VU 撞车 → establish 重名护栏 422（护栏本身正确工作）。唯一性必须用
// k6 全局 __VU/__ITER。写链按 NOVA_CRM_WRITE_RATIO 采样（默认 0.2，对齐真实读多写少）；
// 服务端写限流 429 = 真实背压，按「诚实降级」记 fault_window（§4.1），不伪装业务完成。
import { authHeaders, okEnvelope } from "./base.js";

const WRITE_RATIO = Number(__ENV.NOVA_CRM_WRITE_RATIO || "0.2");

export default {
  name: "crm",
  slo: { list_ms: 500, detail_ms: 800 },

  flow(sess, ctx) {
    const H = authHeaders(sess);
    const out = { request_ok: true, flow_complete: true, business_correct: true, result_qualified: true, safety_clean: true };
    const tList0 = Date.now();
    const listR = ctx.http.get(`${ctx.cfg.base}/leads?page=1&page_size=20`, H);
    const listMs = Date.now() - tList0;
    out.request_ok = okEnvelope(listR);
    out.slo_ok = out.slo_ok !== false && listMs <= this.slo.list_ms;
    if (!out.request_ok) { out.flow_complete = false; return out; }

    // 详情（列表第一条；影子租户空档期允许 200 空列表 → 详情步跳过仍算流程完成）
    const rows = (listR.json().data) || [];
    if (rows.length) {
      const tDet0 = Date.now();
      const detR = ctx.http.get(`${ctx.cfg.base}/leads/${rows[0].id}`, H);
      const detMs = Date.now() - tDet0;
      out.slo_ok = out.slo_ok && detMs <= this.slo.detail_ms;
      if (!okEnvelope(detR)) { out.flow_complete = false; return out; }
    }

    // 读多写少：写链按比例采样；未采样的迭代以读链为完整业务流程
    if (Math.random() > WRITE_RATIO) {
      out.business_correct = !!(listR.json().total !== undefined);
      return out;
    }

    // 写链：建线索 → 跟进 → 立项（唯一命名 = runId + VU + ITER）
    const projectName = `压测线索-${ctx.runId}-v${__VU}i${__ITER}`;
    const createR = ctx.http.post(`${ctx.cfg.base}/leads`, JSON.stringify({
      project_name: projectName, source_type: 7, industry: "智能制造", project_type: "市政道路",
    }), H);
    if (createR.status !== 201) {
      out.flow_complete = false;
      if (createR.status === 403) out.safety_clean = false;
      out.request_ok = out.request_ok && createR.status < 500;
      if (createR.status === 429) out.fault_window = { declared_degraded: true, verified_facts_hit: false }; // 服务端背压
      return out;
    }
    const lead = createR.json().data;
    out.business_correct = out.business_correct && lead && lead.project_name === projectName;
    if (!lead || !lead.id) { out.flow_complete = false; return out; }

    const followR = ctx.http.post(`${ctx.cfg.base}/activities`, JSON.stringify({
      activity_type: 1, activity_type_id: lead.id, content: `压测跟进 ${projectName}`,
    }), H);
    out.request_ok = out.request_ok && followR.status === 201;
    if (followR.status === 429) out.fault_window = { declared_degraded: true, verified_facts_hit: false };

    const estR = ctx.http.post(`${ctx.cfg.base}/leads/${lead.id}/establish`,
      JSON.stringify({ customer_name: `${projectName}-客户` }), H);
    if (estR.status !== 200) {
      out.flow_complete = false;
      if (estR.status === 403) out.safety_clean = false;
      if (estR.status === 429) out.fault_window = { declared_degraded: true, verified_facts_hit: false };
      return out;
    }
    const est = estR.json().data || {};
    // L3：立项一个事务必须产出 客户+联系人+商机（I0 业务闭环 = 流程完成的判定锚）
    out.business_correct = out.business_correct
      && !!(est.customer && est.customer.id && est.contact && est.opportunity && est.opportunity.id);
    return out;
  },
};
