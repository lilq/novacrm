// b0 基准场景（PERF_DESIGN §5.2）：warmup/measured 双窗口，默认 5 req/s。
// 输出：<scenario>-summary.json/html + judgements.jsonl（双通道）。
import { makeScenario } from "./_runner.js";

const rate = Number(__ENV.NOVA_B0_RATE || 5);
const warmS = Number(__ENV.NOVA_B0_WARM_S || 30);
const measS = Number(__ENV.NOVA_B0_MEAS_S || 60);
const vus = Math.max(Number(__ENV.NOVA_B0_MAX_VUS || 20), rate * 2);

const s = makeScenario("b0", {
  options: {
    scenarios: {
      b0_warmup: { executor: "ramping-arrival-rate", startRate: Math.ceil(rate / 2),
        timeUnit: "1s", stages: [{ target: rate, duration: `${warmS}s` }], exec: "warmup",
        preAllocatedVUs: vus, maxVUs: vus },
      b0_measured: { executor: "constant-arrival-rate", rate, timeUnit: "1s",
        startTime: `${warmS + 2}s`, duration: `${measS}s`, exec: "measured",
        preAllocatedVUs: vus, maxVUs: vus },
    },
    thresholds: {
      "http_req_failed{window:measured}": ["rate<0.01"],
      "nova_judge_total{window:measured}": [`count>${measS * 0.2}`], // 判定通道活跃下限（tag=window，非场景名）
    },
  },
  measuredSeconds: measS,
});
export const options = s.options;
export function setup() { return s.setup(); }
export function warmup(data) { return s.warmup(data); }
export function measured(data) { return s.measured(data); }
export function handleSummary(data) { return s.handleSummary(data); }
