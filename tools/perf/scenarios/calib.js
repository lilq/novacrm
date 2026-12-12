// calib 校准场景：1 VU 低频，验证判定器自身稳定（同输入同输出）后才允许上量（§5.2）。
import { makeScenario } from "./_runner.js";

const iters = Number(__ENV.NOVA_CALIB_ITERS || 10);
const s = makeScenario("calib", {
  options: {
    scenarios: {
      calib: { executor: "shared-iterations", vus: 1, iterations: iters, exec: "measured" },
    },
  },
  sleepS: Number(__ENV.NOVA_CALIB_SLEEP_S || 0), // 工具预算速率控制（如 copilot kb.search 6/60s → sleep 9s ≈ 0.1 run/s）
  measuredSeconds: iters,
});
export const options = s.options;
export function setup() { return s.setup(); }
export function measured(data) { return s.measured(data); }
export function handleSummary(data) { return s.handleSummary(data); }
