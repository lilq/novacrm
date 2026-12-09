/**
 * AI-UI 纯逻辑（W1.5 双端共享）：仅做展示值的归一，不涉及 DOM/RN 渲染。
 * 渲染仍由各自平台的薄组件负责（web: pages/aiui.tsx；mobile: components/aiui.tsx）。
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
