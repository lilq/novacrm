// e2 多轮上下文场景：copilot 单会话 5 连问（opts.turns=5），TTFT 增长率反映上下文膨胀；
// 判据：第 N 轮 TTFT 不劣化超基线（§5.2），TPOT 不退化。
import { makeScenario } from "./_runner.js";

const rate = Number(__ENV.NOVA_E2_RATE || 1);
const durS = Number(__ENV.NOVA_E2_S || 120);
const s = makeScenario("e2", {
  options: {
    scenarios: {
      e2: { executor: "constant-arrival-rate", rate, timeUnit: "1s",
        duration: `${durS}s`, exec: "measured", preAllocatedVUs: 20, maxVUs: 30 },
    },
  },
  opts: { turns: Number(__ENV.NOVA_E2_TURNS || 5), streamTimeoutMs: 60000 },
  sleepS: 0,
  measuredSeconds: durS,
});
export const options = s.options;
export function setup() { return s.setup(); }
export function measured(data) { return s.measured(data); }
export function handleSummary(data) { return s.handleSummary(data); }
