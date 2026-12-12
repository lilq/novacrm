// c1 容量阶梯场景：到达率 1→50 逐档（ramping-arrival-rate），逐档拐点由 verify-run.py
// 从逐笔 JSONL 按时间分桶聚合产出（PERF_DESIGN §8.1 perf-goodput 判定输入）。
import { makeScenario } from "./_runner.js";

const stepS = Number(__ENV.NOVA_C1_STEP_S || 30);
const steps = [1, 5, 10, 25, 50].map((t) => ({ target: t, duration: `${stepS}s` }));
const s = makeScenario("c1", {
  options: {
    scenarios: {
      c1: { executor: "ramping-arrival-rate", startRate: 1, timeUnit: "1s",
        stages: steps, exec: "measured", preAllocatedVUs: 60, maxVUs: 80 },
    },
  },
  sleepS: 0,
  measuredSeconds: steps.length * stepS,
});
export const options = s.options;
export function setup() { return s.setup(); }
export function measured(data) { return s.measured(data); }
export function handleSummary(data) { return s.handleSummary(data); }
