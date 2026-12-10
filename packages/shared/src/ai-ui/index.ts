/**
 * AI-UI 纯逻辑（W1.5 双端共享）：仅做展示值的归一，不涉及 DOM/RN 渲染。
 * 渲染仍由各自平台的薄组件负责（web: pages/aiui.tsx；mobile: components/aiui.tsx）。
 *
 * 阶段 4.2 补充：此前两端各写一份 `conf`/`pctOrDash`，且引用截断长度一个 60 一个 50——
 * 同一份引用在两端显示不同，属「导出集合 1:1、逻辑不同源」的典型漏网。现统一在此，
 * 两端只保留渲染差异。
 */

/** 降级原因归一：空串/空白视为未提供。 */
export function normalizeDegradeReason(reason?: string | null): string | undefined {
  const r = (reason ?? "").trim();
  return r || undefined;
}

/** 撤销窗口截止时间展示：空白视为未提供（窗口公式在服务端 undo_window_hours）。 */
export function formatUndoDeadline(deadline?: string | null): string | undefined {
  const d = (deadline ?? "").trim();
  return d || undefined;
}

/** 「AI 生成」显式标识文案（〔R83〕：显式默认开且租户不可自助关闭——组件不提供关闭口）。 */
export const AI_BADGE_TEXT = "✦ AI 生成";

/** 引用摘录的截断长度（双端必须一致，否则同一引用两端看到的内容不同）。 */
export const CITATION_QUOTE_MAX = 60;

/** 引用摘录：截断并加省略号，统一用「」包裹。 */
export function formatCitationQuote(quote?: string | null, max: number = CITATION_QUOTE_MAX): string {
  const q = quote ?? "";
  const cut = q.length > max ? `${q.slice(0, max)}…` : q;
  return `「${cut}」`;
}

/** 引用出处：`source` 优先，其次 `title`；都没有返回 undefined（不渲染分隔符）。 */
export function formatCitationSource(c?: { source?: string; title?: string } | null): string | undefined {
  const v = (c?.source || c?.title || "").trim();
  return v || undefined;
}

/** 置信度/评分展示：缺失一律「—」（不写 0，避免把「没算」误读成「很低」）。 */
export function formatScore(v?: number | null): string {
  return v === null || v === undefined ? "—" : v.toFixed(2);
}

/** 比率展示（入参是 0–1 的小数）：缺失一律「—」。 */
export function formatPercent(v?: number | null): string {
  return v === null || v === undefined ? "—" : `${(v * 100).toFixed(1)}%`;
}
