// e1 流量突变场景：min 两级强度阶跃（月末集中回款/投标截止峰值），判据为拐点恢复时长
// 与「诚实的降级」声明正确率（§5.2 / §4.1 faultBoundary）。
import { makeScenario } from "./_runner.js";

const base = Number(__ENV.NOVA_E1_BASE || 5);
const spike = Number(__ENV.NOVA_E1_SPIKE || 40);
const s = makeScenario("e1", {
  options: {
    scenarios: {
      e1: { executor: "ramping-arrival-rate", startRate: base, timeUnit: "1s",
        stages: [
          { target: base, duration: "30s" },
          { target: base, duration: "30s" },
          { target: spike, duration: "15s" },   // 突变窗
          { target: base, duration: "60s" },    // 恢复窗
        ], exec: "measured", preAllocatedVUs: 60, maxVUs: 80 },
    },
  },
  sleepS: 0,
  measuredSeconds: 135,
});
export const options = s.options;
export function setup() { return s.setup(); }
export function measured(data) { return s.measured(data); }
export function handleSummary(data) { return s.handleSummary(data); }
