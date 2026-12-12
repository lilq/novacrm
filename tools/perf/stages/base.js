// 适配器骨架（PERF_DESIGN §5.1 stages/base.js）：登录、鉴权头、指纹探活、流程执行外壳。
// 「怎么压」（scenarios）与「压什么」（stages）在此解耦：新增业务流只写一个 stage 模块。
import http from "k6/http";
import { businessLevels, summarize } from "../lib/judge.js";
import { emitJudgement } from "../lib/api.js";
import { computeStreamMetrics } from "../lib/segments.js";

export function authHeaders(sess) {
  return {
    headers: {
      Authorization: `Bearer ${sess.token}`,
      "X-Tenant-Id": String(sess.tenantId),
      "Content-Type": "application/json",
    },
  };
}

// 登录 + 影子租户解析（response envelope：{code:"OK", data:{access_token, tenants:[{id}]}}）
export function login(cfg) {
  const r = http.post(`${cfg.base}/auth/login`,
    JSON.stringify({ email: cfg.email, password: cfg.password }),
    { headers: { "Content-Type": "application/json" } });
  if (r.status !== 200) {
    throw new Error(`perf login failed: ${r.status} ${r.body && r.body.slice(0, 160)}（影子租户未初始化？先跑 scripts/seed_perf.py）`);
  }
  const d = r.json().data;
  return { token: d.access_token, tenantId: d.tenants[0].id, email: cfg.email };
}

// 版本指纹探活（PERF_DESIGN §5.1 fingerprint.js 职责并入 base：压测前校验「测的是哪一版」）
export function fingerprint(cfg) {
  const r = http.get(`${cfg.base}/health`);
  if (r.status !== 200) return { version: null, git_sha: null, reachable: false };
  const d = r.json().data || {};
  return { version: d.version || null, git_sha: d.git_sha || null, reachable: true };
}

// 统一响应断言：nova envelope 200/201 且 code=OK
export function okEnvelope(r, allowed = [200, 201, 202]) {
  if (!allowed.includes(r.status)) return false;
  try { return r.json().code === "OK"; } catch { return false; }
}

// 一次业务流程执行 → 逐笔判定（EMIT_JUDGEMENT）+ 返回判定对象。
// stage.flow(sess, ctx) 返回 {request_ok, flow_complete, business_correct, result_qualified,
//   slo_ok, safety_clean, fault_window, stream?: [{content,tMs}], server_run_id?, case_id?}
export function runFlowOnce(stage, sess, ctx) {
  const t0 = Date.now();
  let out;
  try {
    out = stage.flow(sess, ctx);
  } catch (e) {
    out = { request_ok: false, flow_complete: false, business_correct: false,
            result_qualified: false, error: String(e).slice(0, 200) };
  }
  // 流式事件 → 统一口径（infra/stream_metrics.py 的 JS 镜像）
  let streamStats = null;
  if (out.stream && out.stream.length) {
    streamStats = computeStreamMetrics(out.stream);
    if (streamStats.ttft_ms !== null && ctx.slo && ctx.slo.ttft_ms) {
      // TTFT SLO 计入 l4（缺省 None 不判负）
      out.slo_ok = (out.slo_ok !== false) && streamStats.ttft_ms <= ctx.slo.ttft_ms;
    }
  }
  const judgement = businessLevels(out);
  const elapsed = Date.now() - t0;
  let extra = out.error ? { error: out.error } : {};
  if (!judgement.qualified) {
    // 定位子标志（l1–l4 哪个内部维度判负——判定器只输出 level_fail，不输出原因面）
    extra.debug = { rq: out.result_qualified, slo: out.slo_ok, sc: out.safety_clean, bc: out.business_correct };
  }
  ctx.judgements.push({ ...judgement, ...extra, elapsed_ms: elapsed, stream: streamStats, case_id: out.case_id || stage.name });
  emitJudgement({ serverRunId: out.server_run_id, runId: ctx.runId, window: ctx.window, stage: stage.name },
    stage.name, out.case_id || `${stage.name}-${ctx.iteration || ""}${Date.now()}`, judgement, elapsed, extra);
  ctx.counters.iterations += 1;
  if (judgement.qualified) ctx.counters.qualified += 1;
  // 返回判定 + 流式口径（scenarios/_runner 据 stream 向 k6 Trend 注入 TTFT/TPOT）
  return { ...judgement, stream: streamStats };
}

// measured 窗口汇总（场景 handleSummary 调用）
export function measuredSummary(stage, ctx, extra) {
  return summarize(ctx.judgements, ctx.measuredSeconds);
}

export { http };
