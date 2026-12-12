// 运行摘要构建（PERF_DESIGN §9.3〔P13〕）：JSON（机器可读，喂门禁 verify-run.py）
// + HTML（人读判定表看板）。纯函数层：selfcheck.mjs 可导入。
// HTML 模板内联无外链（离线归档惯例）。落盘由 k6 handleSummary 返回对象完成
// （k6 会把返回对象的键写为文件，scenarios/*.js 调用 buildSummary + writeTargets）。

import { summarize, GOODPUT_FORMULA } from "./judge.js";

export function buildSummary({ stage, scenario, datasetTier, fingerprint, startedAt, measuredSeconds,
                               judgements, k6metrics, runId, serverRunIds, window }) {
  const judgement = summarize(judgements, measuredSeconds);
  return {
    nova: {
      run_id: runId,
      stage,
      scenario,
      dataset_tier: datasetTier,
      window: window || "measured",
      measured_seconds: measuredSeconds,
      started_at: startedAt,
      version_fingerprint: fingerprint,
      server_run_ids: serverRunIds || [],
      goodput_formula: GOODPUT_FORMULA,
      judge: judgement,
      k6_metrics: k6metrics || {},
      schema: "nova-perf-summary/v1",
    },
  };
}

export function summaryHtml(s) {
  const n = s.nova;
  const j = n.judge;
  const esc = (x) => String(x === null || x === undefined ? "—" : x).replace(/[<>&]/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;" }[c]));
  const rows = Object.entries(j.levels || {})
    .map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v.pass)}/${esc(j.total)}</td><td>${esc(v.rate === null ? "—" : v.rate)}</td></tr>`)
    .join("");
  const fails = Object.entries(j.level_fail_distribution || {})
    .map(([k, v]) => `${esc(k)}: ${esc(v)}`).join("，") || "无";
  return `<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>NovaCRM 压测判定 ${esc(n.stage)}/${esc(n.scenario)}</title>
<style>body{font-family:system-ui,sans-serif;margin:24px;color:#1f2328}table{border-collapse:collapse;margin:12px 0}td,th{border:1px solid #d0d7de;padding:6px 14px}h2{margin:18px 0 6px}code{background:#f6f8fa;padding:2px 6px}.pass{color:#1a7f37}.fail{color:#cf222e}</style></head><body>
<h1>NovaCRM 压测判定表（统一口径 judge）</h1>
<p>run_id=<code>${esc(n.run_id)}</code>｜stage=<b>${esc(n.stage)}</b>｜scenario=<b>${esc(n.scenario)}</b>｜数据档=<code>${esc(n.dataset_tier)}</code>｜窗口=${esc(n.window)}（${esc(n.measured_seconds)}s）</p>
<p>版本指纹=<code>${esc((n.version_fingerprint || {}).version)}</code>/<code>${esc((n.version_fingerprint || {}).git_sha)}</code>｜started=${esc(n.started_at)}</p>
<h2>四级业务判定（200 ≠ 任务完成）</h2>
<table><tr><th>级别</th><th>通过</th><th>比率</th></tr>${rows}</table>
<p>合格业务 <b>${esc(j.qualified_count)}</b>，Goodput <b class="${j.goodput === null ? "fail" : "pass"}">${esc(j.goodput)}</b>（${esc(j.goodput_formula)}）</p>
<p>首败分布：${fails}｜故障窗边界放行 ${esc(j.fault_boundary_applied)} 笔</p>
<h2>k6 指标（measured 窗口）</h2>
<table><tr><th>指标</th><th>值</th></tr>${Object.entries(n.k6_metrics || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}</table>
<p style="color:#888;font-size:12px">schema ${esc(n.schema)}｜口径来源 infra/stream_metrics.py + tests/perf/judge.py（与 k6 侧逐键对齐）</p>
</body></html>`;
}

// handleSummary 返回：k6 将键写为文件（相对 cwd，即 run 目录）
export function writeTargets(s, prefix) {
  return {
    [`${prefix}-summary.json`]: JSON.stringify(s, null, 2),
    [`${prefix}-summary.html`]: summaryHtml(s),
  };
}
