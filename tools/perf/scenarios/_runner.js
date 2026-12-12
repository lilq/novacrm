// 场景骨架工厂（PERF_DESIGN §5.1）：「怎么加压」的唯一变化点；六个场景文件只声明 options。
// 判定双通道（对齐课程架构）：①逐笔判定 EMIT_JUDGEMENT 走 stdout（run-isolated.sh 落盘
// judgements.jsonl，orchestrator/verify-run.py 聚合为门禁输入与判定报告）；②k6 Trend/Counter
// （nova_ttft_ms/nova_tpot_ms/判定计数）进 handleSummary 的 <scenario>-summary.json。
// 双窗口（warmup/measured）：warmup 判定照常发射但 window=warmup——门禁只认 measured。
import http from "k6/http";
import { sleep } from "k6";
import { Trend, Counter } from "k6/metrics";
import { login, fingerprint, runFlowOnce } from "../stages/base.js";
import { resolveStage } from "../stages/index.js";
import { loadConfig } from "../lib/config.js";
import { buildSummary, writeTargets } from "../lib/summary.js";

// k6 指标注册必须在 init 上下文（模块顶层）
const TTFT = new Trend("nova_ttft_ms", true);
const TPOT = new Trend("nova_tpot_ms", true);
const J_TOTAL = new Counter("nova_judge_total");
const J_QUALIFIED = new Counter("nova_judge_qualified");
const J_LEVEL = new Counter("nova_judge_level_fail");

export function makeScenario(name, def) {
  // def: { options, opts: {}, sleepS, measuredSeconds, turns?, streamTimeoutMs? }
  const sleepS = def.sleepS === undefined ? 1 : def.sleepS;

  function flowOnce(window_, data) {
    const cfg = loadConfig();
    const stage = resolveStage(cfg.stage);
    const ctx = {
      cfg, http, stage,
      runId: (data && data.runId) || __ENV.NOVA_PERF_RUN_ID || "local",
      window: window_,
      opts: Object.assign({}, def.opts || {}),
      slo: stage.slo || {},
      judgements: [],
      counters: { iterations: 0, qualified: 0 },
      iteration: __ITER,
    };
    const j = runFlowOnce(stage, data.sess, ctx);
    const tags = { stage: cfg.stage, window: window_, scenario: name };
    J_TOTAL.add(1, tags);
    J_QUALIFIED.add(j.qualified ? 1 : 0, tags);
    if (j.level_fail) J_LEVEL.add(1, Object.assign({}, tags, { level: j.level_fail }));
    if (j.stream && j.stream.ttft_ms !== null && j.stream.ttft_ms !== undefined) {
      TTFT.add(j.stream.ttft_ms, tags);
      if (j.stream.tpot_ms !== null && j.stream.tpot_ms !== undefined) TPOT.add(j.stream.tpot_ms, tags);
    }
    if (sleepS > 0) sleep(sleepS);
    return j;
  }

  function collectK6Metrics(data) {
    const out = {};
    for (const [key, m] of Object.entries(data.metrics || {})) {
      if (!key.startsWith("nova_") && key !== "http_req_duration" && key !== "http_req_failed"
          && key !== "ws_connecting" && key !== "data_received") continue;
      const v = m.values || {};
      out[key] = {
        type: m.type,
        avg: v.avg !== undefined ? Math.round(v.avg * 100) / 100 : undefined,
        p90: v["p(90)"] !== undefined ? Math.round(v["p(90)"] * 100) / 100 : undefined,
        p95: v["p(95)"] !== undefined ? Math.round(v["p(95)"] * 100) / 100 : undefined,
        max: v.max !== undefined ? Math.round(v.max * 100) / 100 : undefined,
        count: v.count,
        rate: v.rate !== undefined ? Math.round(v.rate * 10000) / 10000 : undefined,
      };
    }
    return out;
  }

  return {
    options: def.options,

    setup() {
      const cfg = loadConfig();
      const sess = login(cfg);
      const fp = fingerprint(cfg);
      if (!fp.reachable) {
        throw new Error("health 指纹探活不可达（PERF_DESIGN §5.1）：压测前必须确认「测的是哪一版」");
      }
      // 指纹偏差告警（不阻断——k6 侧 env 期望值由 run manifest 承载，偏差在 verify-run 判定）
      if (__ENV.NOVA_GIT_SHA && fp.git_sha && __ENV.NOVA_GIT_SHA !== fp.git_sha) {
        console.log(`WARN fingerprint mismatch: env=${__ENV.NOVA_GIT_SHA} server=${fp.git_sha}`);
      }
      return {
        sess,
        fp,
        runId: __ENV.NOVA_PERF_RUN_ID || `local-${Date.now()}`,
        cfg,
      };
    },

    warmup: def.warmup === false ? undefined : function (data) { flowOnce("warmup", data); },
    measured: function (data) { flowOnce("measured", data); },

    handleSummary(data) {
      const cfg = loadConfig();
      const s = buildSummary({
        stage: cfg.stage,
        scenario: name,
        datasetTier: cfg.datasetTier,
        fingerprint: { version: __ENV.NOVA_VERSION || null, git_sha: __ENV.NOVA_GIT_SHA || null },
        startedAt: new Date().toISOString(),
        measuredSeconds: def.measuredSeconds || null,
        judgements: [],  // 逐笔判定走 JSONL 通道（run-isolated.sh 落盘），此处为 k6 侧聚合面
        k6metrics: collectK6Metrics(data),
        runId: __ENV.NOVA_PERF_RUN_ID || `local-${Date.now()}`,
        window: "measured",
      });
      return writeTargets(s, name);
    },
  };
}
