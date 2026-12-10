/** RN 侧设计 token（阶段 4.3）——**唯一事实源是 `packages/shared/tokens.json`**。
 *
 * RN 没有 CSS 变量，只能以常量形式引用；为避免「web 改了色、app 没跟」这类漂移，
 * 本文件与 `apps/web/src/index.css` 的 `@theme` 块由 `server/scripts/check_tokens.py` 对齐校验。
 * 改色顺序：tokens.json → 本文件 + index.css → 跑 `make static-checks`。
 *
 * 命名与 CSS token 一一对应（`--color-sidebar-primary` ↔ `sidebarPrimary`）。
 */

export const colors = {
  background: "#ffffff",
  foreground: "#111827",
  card: "#ffffff",
  cardForeground: "#111827",
  popover: "#ffffff",
  popoverForeground: "#111827",
  primary: "#2563eb",
  primaryForeground: "#ffffff",
  secondary: "#f3f4f6",
  secondaryForeground: "#111827",
  muted: "#f3f4f6",
  mutedForeground: "#6b7280",
  accent: "#eff6ff",
  accentForeground: "#1d4ed8",
  destructive: "#dc2626",
  destructiveForeground: "#ffffff",
  border: "#d1d5db",
  input: "#d1d5db",
  ring: "#3b82f6",
  sidebar: "#111827",
  sidebarForeground: "#f3f4f6",
  sidebarAccent: "#1f2937",
  sidebarPrimary: "#2563eb",
  sidebarBorder: "#374151",
  sidebarMuted: "#9ca3af",
} as const;

/** RN 专属补充色（web 无对应 CSS 变量，故放在 mobileOnly 段，由 check_tokens 只校验本端）。 */
export const extraColors = {
  white: "#ffffff",
  foregroundSoft: "#374151",
  subtle: "#9ca3af",
  surfaceAlt: "#f5f6f8",
  success: "#166534",
  hairline: "#e5e7eb",
  warning: "#b45309",
  warningBg: "#fffbeb",
  dangerStrong: "#991b1b",
  successBg: "#dcfce7",
  successSolid: "#16a34a",
  dangerBg: "#fee2e2",
  canvas: "#f9fafb",
} as const;

/** 业务标签色（来源类型/阶段/风险等级等）：值集中在 tokens.json，页面不得再写裸 hex。 */
export const tagColors = {
  tag1: "#059669",
  tag2: "#0ea5e9",
  tag3: "#15803d",
  tag4: "#334155",
  tag5: "#4338ca",
  tag6: "#4b5563",
  tag7: "#4f46e5",
  tag8: "#6d28d9",
  tag9: "#7e22ce",
  tag10: "#92400e",
  tag11: "#93c5fd",
  tag12: "#b91c1c",
  tag13: "#bfdbfe",
  tag14: "#c2410c",
  tag15: "#c7d2fe",
  tag16: "#ca8a04",
  tag17: "#d8b4fe",
  tag18: "#d97706",
  tag19: "#dbeafe",
  tag20: "#ea580c",
  tag21: "#ede9fe",
  tag22: "#eef0f3",
  tag23: "#eef2ff",
  tag24: "#eff6ff",
  tag25: "#f0fdf4",
  tag26: "#f59e0b",
  tag27: "#fca5a5",
  tag28: "#fcd34d",
  tag29: "#fde68a",
  tag30: "#fef2f2",
  tag31: "#fef3c7",
  tag32: "#ffedd5",
} as const;

export const radius = { lg: 8, md: 6, sm: 4 } as const;

export const space = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24 } as const;

export type ColorToken = keyof typeof colors;
