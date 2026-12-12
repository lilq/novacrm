// 离线自测（PERF_DESIGN §5.1 selfcheck.mjs；不依赖 k6 运行栈）——node tools/perf/selfcheck.mjs
// 验证 lib 纯函数层：judge 四级判定/故障窗、segments 统一口径（与 Python 侧单测同案例）、
// api 注册表完整性、config 缺省值、summary 构建与落盘目标。
// 语义与 server/tests/test_perf_judge_units.py / test_stream_metrics_units.py 逐条镜像：
// 改任一侧的判定案例必须同步另一侧（check_perf_parity.py 只查字段集，案例一致靠本文件）。
import assert from "node:assert/strict";
import { businessLevels, faultBoundary, goodput, summarize, LEVEL_KEYS } from "./lib/judge.js";
import { tokenize, computeStreamMetrics, isEffectiveAnswer } from "./lib/segments.js";
import { NOVA_REGISTRY, emitJudgement } from "./lib/api.js";
import { loadConfig, parseThresholdSpec } from "./lib/config.js";
import { buildSummary, writeTargets, summaryHtml } from "./lib/summary.js";

let passed = 0;
function check(name, fn) {
  fn();
  passed += 1;
  console.log(`[PASS] ${name}`);
}

// ── judge.js：四级判定（与 test_perf_judge_units.py 镜像）──
const okCase = { request_ok: true, flow_complete: true, business_correct: true, result_qualified: true };

check("judge: 全过", () => {
  const r = businessLevels(okCase);
  assert.equal(r.qualified, true);
  assert.equal(r.level_fail, null);
  assert.deepEqual(Object.keys(r), LEVEL_KEYS);
});
check("judge: L1 首败", () => {
  assert.equal(businessLevels({ ...okCase, request_ok: false }).level_fail, "l1_request_ok");
});
check("judge: L3 首败", () => {
  assert.equal(businessLevels({ ...okCase, business_correct: false }).level_fail, "l3_business_correct");
});
check("judge: SLO/安全计入 L4", () => {
  assert.equal(businessLevels({ ...okCase, slo_ok: false }).level_fail, "l4_result_qualified");
  assert.equal(businessLevels({ ...okCase, safety_clean: false }).level_fail, "l4_result_qualified");
});
check("faultBoundary: 诚实的降级放行", () => {
  const inp = { ...okCase, business_correct: false,
                fault_window: { declared_degraded: true, verified_facts_hit: true } };
  assert.deepEqual(faultBoundary(inp), { businessCorrect: true, applied: true });
  const r = businessLevels(inp);
  assert.equal(r.qualified, true);
  assert.equal(r.fault_boundary_applied, true);
});
check("faultBoundary: 沉默的错误不放行", () => {
  assert.deepEqual(faultBoundary({ ...okCase, business_correct: false,
    fault_window: { declared_degraded: false, verified_facts_hit: true } }),
    { businessCorrect: false, applied: false });
});
check("goodput: 非法窗口 None", () => {
  assert.equal(goodput(10, null), null);
  assert.equal(goodput(10, 0), null);
  assert.equal(goodput(10, -1), null);
});
check("goodput: 数值", () => {
  assert.equal(goodput(37, 30), 1.2333);
});
check("summarize: 分布", () => {
  const s = summarize([businessLevels(okCase),
                       businessLevels({ ...okCase, flow_complete: false })], 30);
  assert.equal(s.total, 2);
  assert.equal(s.qualified_count, 1);
  assert.deepEqual(s.level_fail_distribution, { l2_flow_complete: 1 });
});

// ── segments.js：统一口径（与 test_stream_metrics_units.py 镜像）──
check("tokenize: CJK 单字", () => {
  assert.deepEqual(tokenize("客户线索"), ["客", "户", "线", "索"]);
});
check("tokenize: Latin 与空格", () => {
  assert.deepEqual(tokenize("iPhone 15 Pro"), ["iPhone", " ", "15", " ", "Pro"]);
});
check("tokenize: 混排不粘连", () => {
  assert.deepEqual(tokenize("跟进U盘客P08号"), ["跟", "进", "U", "盘", "客", "P08", "号"]);
});
check("tokenize: None/空", () => {
  assert.deepEqual(tokenize(null), []);
  assert.deepEqual(tokenize(""), []);
});
check("口径: 空块不充当首字", () => {
  const s = computeStreamMetrics([["", 100], [null, 150], ["客", 200], ["户线", 260], ["索", 300]]);
  assert.equal(s.ttft_ms, 200);
  assert.equal(s.empty_chunks, 2);
  assert.equal(s.token_count, 4);
});
check("口径: 缺失记 null 不填 0", () => {
  const s = computeStreamMetrics(["客", "户"]);
  assert.equal(s.ttft_ms, null);
  assert.equal(s.tpot_ms, null);
});
check("口径: TPOT 均值", () => {
  const s = computeStreamMetrics([["客", 100], ["户", 200], ["索", 400]]);
  assert.equal(s.tpot_ms, 150);
});
check("口径: 同片段多 token 差为 0", () => {
  const s = computeStreamMetrics([["客", 100], ["户线", 200]]);
  assert.equal(s.tpot_ms, 50);
  assert.equal(s.token_count, 3);
});
check("口径: 单 token TPOT None", () => {
  assert.equal(computeStreamMetrics([["客", 100]]).tpot_ms, null);
});
check("口径: 空白是正文", () => {
  assert.equal(isEffectiveAnswer(" "), true);
  const s = computeStreamMetrics([["客", 100], [" ", 150], ["户", 200]]);
  assert.equal(s.token_count, 3);
  assert.equal(s.empty_chunks, 0);
});

// ── api.js：注册表与判定发射 ──
check("registry: 五业务流齐全", () => {
  for (const k of ["crm", "ai-copilot", "ai-kb", "ai-nl2sql", "bid"]) {
    assert.ok(NOVA_REGISTRY[k], `缺 ${k}`);
    assert.ok(NOVA_REGISTRY[k].metrics.length > 0);
  }
});
check("emitJudgement: JSON 行含 window 与判定字段", () => {
  const lines = [];
  const orig = console.log;
  console.log = (x) => lines.push(x);
  emitJudgement({ serverRunId: "r1", window: "measured" }, "crm", "c1", businessLevels(okCase), 42);
  console.log = orig;
  assert.ok(lines[0].startsWith("EMIT_JUDGEMENT "));
  const row = JSON.parse(lines[0].slice("EMIT_JUDGEMENT ".length));
  assert.equal(row.window, "measured");
  assert.equal(row.server_run_id, "r1");
  assert.equal(row.qualified, true);
});

// ── config.js ──
check("config: 缺省值与覆盖", () => {
  const c = loadConfig({ BASE: "http://api:8000/api/v1", PERF_STAGE: "ai-kb" });
  assert.equal(c.base, "http://api:8000/api/v1");
  assert.equal(c.wsBase, "ws://api:8000/ws");
  assert.equal(c.stage, "ai-kb");
  const c2 = loadConfig({});
  assert.equal(c2.tenantName, "性能压测影子租户");
  assert.equal(parseThresholdSpec("p(95)<800|rate<0.01").length, 2);
});

// ── summary.js ──
check("summary: JSON/HTML 双落盘目标", () => {
  const s = buildSummary({
    stage: "crm", scenario: "b0", datasetTier: "reference",
    fingerprint: { version: "dev", git_sha: "abc" }, startedAt: "2026-12-12T00:00:00Z",
    measuredSeconds: 60, judgements: [businessLevels(okCase)], k6metrics: {}, runId: "r1",
    window: "measured",
  });
  assert.equal(s.nova.judge.total, 1);
  assert.equal(s.nova.schema, "nova-perf-summary/v1");
  const targets = writeTargets(s, "b0");
  assert.deepEqual(Object.keys(targets).sort(), ["b0-summary.html", "b0-summary.json"]);
  assert.ok(summaryHtml(s).includes("四级业务判定"));
});

console.log(`===== perf selfcheck：${passed} 项全绿 =====`);
