// W3.5 最小压测（k6）：健康检查 + 时延阈值。
// 运行（需栈在跑）：k6 run tools/perf/k6_smoke.js
//   BASE=http://127.0.0.1:8000/api/v1 k6 run tools/perf/k6_smoke.js
import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  vus: 5,
  duration: "30s",
  thresholds: {
    http_req_duration: ["p(95)<800"], // 对齐检索/详情 P95 SLA 量级
    http_req_failed: ["rate<0.01"],
  },
};

const BASE = __ENV.BASE || "http://127.0.0.1:8000/api/v1";

export default function () {
  const r = http.get(`${BASE}/health`);
  check(r, { "health 200": (x) => x.status === 200 });
  sleep(1);
}
