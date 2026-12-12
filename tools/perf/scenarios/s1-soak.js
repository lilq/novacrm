// s1 长稳场景：30% 容量低强度长时窗（默认 240s 可调；正式 4h 口径 NOVA_S1_S=14400）。
// 稳定门禁判据（verify-run）：错误率漂移、四级通过率衰减（§8.1 perf-stability）。
import { makeScenario } from "./_runner.js";

const rate = Number(__ENV.NOVA_S1_RATE || 3);
const durS = Number(__ENV.NOVA_S1_S || 240);
const vus = Math.max(rate * 2, 10);
const s = makeScenario("s1", {
  options: {
    scenarios: {
      s1_warmup: { executor: "ramping-arrival-rate", startRate: 1, timeUnit: "1s",
        stages: [{ target: rate, duration: "20s" }], exec: "warmup", preAllocatedVUs: vus, maxVUs: vus },
      s1: { executor: "constant-arrival-rate", rate, timeUnit: "1s", startTime: "22s",
        duration: `${durS}s`, exec: "measured", preAllocatedVUs: vus, maxVUs: vus },
    },
    thresholds: { "http_req_failed{window:measured}": ["rate<0.01"] },
  },
  measuredSeconds: durS,
});
export const options = s.options;
export function setup() { return s.setup(); }
export function warmup(data) { return s.warmup(data); }
export function measured(data) { return s.measured(data); }
export function handleSummary(data) { return s.handleSummary(data); }
