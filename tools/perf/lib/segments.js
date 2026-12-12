// 流式片段事件口径的 JS 镜像——与 server/infra/stream_metrics.py 同源同义（PERF_DESIGN §4.3〔P6〕）。
// 约束：改本文件必改 stream_metrics.py（scripts/check_perf_parity.py 机检 tokenize 规则指纹）。
// 规则：空块/心跳不充当首 Token；空白字符是正文；缺失记 null 不填 0；
//       token 到达时刻 = 末字符所属片段到达时刻（同片段多 token 差为 0）；
//       字符事件间隔单独保留，不得读作 TPOT。
// 纯函数层：selfcheck.mjs 可导入。

export const MAX_INTERVAL_SAMPLES = 100;
export const TOKEN_BOUNDARY_SOURCE = "tools/perf/lib/segments.js::tokenize（镜像 infra/stream_metrics.py::tokenize）";

const CJK = "\\u3400-\\u4dbf\\u4e00-\\u9fff\\u3000-\\u303f\\uff01-\\uff65";
const TOKEN_RE = new RegExp(`[${CJK}]|[^\\s${CJK}]+|\\s+`, "g");

export function tokenize(text) {
  if (text === null || text === undefined) return [];
  return String(text).match(TOKEN_RE) || [];
}

export function isEffectiveAnswer(content) {
  if (content === null || content === undefined) return false;
  return String(content) !== "";
}

function intervals(times) {
  const out = [];
  let prev = null;
  for (const t of times) {
    if (t === null || t === undefined) continue;
    if (prev !== null) out.push(Math.round((t - prev) * 1000) / 1000);
    prev = t;
  }
  return out;
}

// events: [{content, tMs}] 或 [content]（缺时刻）
export function computeStreamMetrics(events) {
  let ttftMs = null, tpotMs = null;
  let tokenCount = 0, firstTokenAt = null, lastTokenAt = null;
  let emptyChunks = 0, effectiveChunks = 0;
  const charTimes = [];
  const tokenTimes = [];
  for (const item of events || []) {
    const isPair = Array.isArray(item) || (item && typeof item === "object" && ("content" in item || "0" in item));
    let content, tMs;
    if (Array.isArray(item)) { content = item[0]; tMs = item[1]; }
    else if (item && typeof item === "object") { content = item.content; tMs = item.tMs; }
    else if (isPair) { content = item["0"]; tMs = item["1"]; }
    else { content = item; tMs = null; }
    let stamp = null;
    if (tMs !== null && tMs !== undefined) {
      const v = Number(tMs);
      if (!Number.isNaN(v)) stamp = v;
    }
    if (!isEffectiveAnswer(content)) { emptyChunks += 1; continue; }
    effectiveChunks += 1;
    if (ttftMs === null) ttftMs = stamp;
    charTimes.push(stamp);
    const tokens = tokenize(content);
    if (!tokens.length) continue;
    tokenCount += tokens.length;
    if (firstTokenAt === null) firstTokenAt = stamp;
    lastTokenAt = stamp;
    for (let i = 0; i < tokens.length; i++) tokenTimes.push(stamp);
  }
  const tokInt = intervals(tokenTimes);
  if (tokInt.length > 0 && tokenCount > 1) {
    tpotMs = Math.round((tokInt.reduce((a, b) => a + b, 0) / tokInt.length) * 1000) / 1000;
  }
  return {
    ttft_ms: ttftMs,
    tpot_ms: tpotMs,
    token_count: tokenCount,
    first_token_at_ms: firstTokenAt,
    last_token_at_ms: lastTokenAt,
    empty_chunks: emptyChunks,
    effective_chunks: effectiveChunks,
    char_interval_ms: intervals(charTimes).slice(0, MAX_INTERVAL_SAMPLES),
    token_boundary_source: TOKEN_BOUNDARY_SOURCE,
  };
}
