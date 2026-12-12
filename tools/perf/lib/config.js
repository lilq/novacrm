// 环境配置解析（纯函数层，无 k6 依赖——selfcheck.mjs 可离线导入）。
// 全部配置经环境变量注入，缺省值对齐 compose 内网拓扑（k6 容器加入 novacrm_internal 网络）。
// 影子租户（PERF_DESIGN §6.2）：压测数据全部归属专用影子租户，凭据由环境注入。

export function loadConfig(env = (typeof __ENV !== "undefined" ? __ENV : process.env)) {
  const base = env.BASE || "http://api:8000/api/v1";
  // WS 基址：环境注入可能已带 /ws（run-isolated.sh），防双拼——ws://api:8000/ws/ws 握手 404
  const wsRaw = env.WS_BASE || base.replace(/^http/, "ws").replace(/\/api\/v1$/, "");
  const wsBase = wsRaw.endsWith("/ws") ? wsRaw : wsRaw + "/ws";
  return {
    base,
    wsBase,
    email: env.PERF_EMAIL || "perf@nova.cn",
    password: env.PERF_PASSWORD || "PerfPass1234",
    tenantName: env.PERF_TENANT_NAME || "性能压测影子租户",
    // 影子租户之外的写入禁止：judge 侧 L3 断言依赖本租户上下文
    datasetTier: env.PERF_DATASET_TIER || "reference",
    version: env.NOVA_VERSION || "dev",
    gitSha: env.NOVA_GIT_SHA || "unknown",
    stage: env.PERF_STAGE || "crm",
  };
}

export function parseThresholdSpec(spec) {
  // "p(95)<800|rate<0.01" → ["p(95)<800", "rate<0.01"]
  return String(spec).split("|").filter(Boolean);
}

export function stageLabel(stage) {
  return `nova_stage=${stage}`;
}
