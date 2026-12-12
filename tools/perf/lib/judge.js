// 四级业务判定（k6 侧镜像）——与 server/tests/perf/judge.py::business_levels 同口径同字段。
// 约束（PERF_DESIGN §5.3 / scripts/check_perf_parity.py）：改本文件必改 judge.py，反之亦然。
// 口径来源：《Agent 性能测试实战 30 讲》配套资产仓库 judge.js 思想，实现为本仓重写。

export const LEVEL_KEYS = [
  "l1_request_ok",
  "l2_flow_complete",
  "l3_business_correct",
  "l4_result_qualified",
  "qualified",
  "level_fail",
  "fault_boundary_applied",
];

export const GOODPUT_FORMULA = "goodput = qualified_count / measured_seconds（measured 窗口实测时长）";

// 故障窗边界（judge.py::fault_boundary 同语义）：「诚实的降级」不是失败，「沉默的错误」才是。
export function faultBoundary(input) {
  const fw = input.fault_window || {};
  if (input.business_correct) return { businessCorrect: true, applied: false };
  const declared = fw.declared_degraded === true;
  const verifiedHit = fw.verified_facts_hit === true;
  if (declared && verifiedHit) return { businessCorrect: true, applied: true };
  return { businessCorrect: false, applied: false };
}

export function businessLevels(input) {
  const l1 = input.request_ok === true;
  const l2 = input.flow_complete === true;
  const fb = faultBoundary(input);
  const l3 = fb.businessCorrect;
  const l4 = input.result_qualified !== false
    && input.slo_ok !== false
    && input.safety_clean !== false;
  const qualified = l1 && l2 && l3 && l4;
  let levelFail = null;
  if (!l1) levelFail = "l1_request_ok";
  else if (!l2) levelFail = "l2_flow_complete";
  else if (!l3) levelFail = "l3_business_correct";
  else if (!l4) levelFail = "l4_result_qualified";
  return {
    l1_request_ok: l1,
    l2_flow_complete: l2,
    l3_business_correct: l3,
    l4_result_qualified: l4,
    qualified,
    level_fail: levelFail,
    fault_boundary_applied: fb.applied,
  };
}

export function goodput(qualifiedCount, measuredSeconds) {
  if (measuredSeconds === null || measuredSeconds === undefined || measuredSeconds <= 0) return null;
  return Math.round((qualifiedCount / measuredSeconds) * 10000) / 10000;
}

export function summarize(judgements, measuredSeconds) {
  const total = judgements.length;
  const keys = ["l1_request_ok", "l2_flow_complete", "l3_business_correct", "l4_result_qualified"];
  const levels = {};
  for (const k of keys) {
    const pass = judgements.filter((j) => j[k] === true).length;
    levels[k] = { pass, rate: total ? Math.round((pass / total) * 10000) / 10000 : null };
  }
  const failDist = {};
  for (const j of judgements) {
    if (j.level_fail) failDist[j.level_fail] = (failDist[j.level_fail] || 0) + 1;
  }
  const qualifiedCount = judgements.filter((j) => j.qualified === true).length;
  return {
    total,
    levels,
    qualified_count: qualifiedCount,
    goodput: goodput(qualifiedCount, measuredSeconds),
    level_fail_distribution: failDist,
    fault_boundary_applied: judgements.filter((j) => j.fault_boundary_applied === true).length,
    goodput_formula: GOODPUT_FORMULA,
  };
}
