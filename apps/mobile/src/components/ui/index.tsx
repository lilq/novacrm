/** RN 设计系统原子（阶段 4.5）：与 web 的 `components/ui/*` 同名同语义，值全部来自 tokens。
 *
 * 为什么集中在一个文件：RN 没有 Tailwind，原子是「StyleSheet + 少量 props」，拆成十几个文件
 * 只会让 import 变长；保持单文件 + 明确分段更实用。新增原子请在这里登记，
 * `check_tokens.py` 会保证不出现裸 hex（页面侧写死颜色即红）。
 */

import React from "react";
import { StyleSheet, Text, TouchableOpacity, View, type StyleProp, type ViewStyle } from "react-native";

import { colors, extraColors, radius, space } from "../../theme/tokens";

/** 卡片：与 web `Card` 对应（白底 + 圆角 + 内边距）。 */
export function Card({ children, style }: { children: React.ReactNode; style?: StyleProp<ViewStyle> }) {
  return <View style={[ui.card, style]}>{children}</View>;
}

export function CardTitle({ children }: { children: React.ReactNode }) {
  return <Text style={ui.cardTitle}>{children}</Text>;
}

type ButtonVariant = "primary" | "secondary" | "danger" | "ghost" | "success";

/** 按钮：与 web `Button` 的 variant 对齐（primary/secondary/danger/ghost）。 */
export function Button({
  children, onPress, variant = "primary", disabled, style,
}: {
  children: React.ReactNode;
  onPress?: () => void;
  variant?: ButtonVariant;
  disabled?: boolean;
  style?: StyleProp<ViewStyle>;
}) {
  return (
    <TouchableOpacity
      accessibilityRole="button"
      accessibilityState={{ disabled: !!disabled }}
      onPress={onPress}
      disabled={disabled}
      style={[ui.btn, ui[`btn_${variant}`], disabled && ui.btnDisabled, style]}
    >
      <Text style={[ui.btnText, variant === "secondary" && ui.btnTextSecondary, variant === "danger" && ui.btnTextDanger]}>
        {children}
      </Text>
    </TouchableOpacity>
  );
}

/** 提示条：与 web `Notice`/`toast` 对应；`tone` 表达语义（成功/警告/危险/信息）。 */
export function Notice({ children, tone = "info" }: { children: React.ReactNode; tone?: "info" | "success" | "warning" | "danger" }) {
  return <Text style={[ui.notice, ui[`notice_${tone}`]]}>{children}</Text>;
}

/** 空态：列表无数据时统一占位（与 web `Empty` 一致）。
 *  `text` 走纯字符串；需要插值/换行时传 children。 */
export function EmptyState({ text, children }: { text?: string; children?: React.ReactNode }) {
  return <Text style={ui.empty}>{children ?? text ?? "暂无数据"}</Text>;
}

/** 徽标：与 web `Badge` 的 tone 对齐。 */
export function Badge({ label, tone = "neutral" }: { label: string; tone?: "neutral" | "success" | "warning" | "danger" | "info" }) {
  return <Text style={[ui.badge, ui[`badge_${tone}`]]}>{label}</Text>;
}

export const ui = StyleSheet.create({
  card: { backgroundColor: colors.card, borderRadius: radius.lg, padding: space.md + 2 },
  cardTitle: { fontSize: 14, fontWeight: "600", color: colors.foreground, marginBottom: space.xs + 2 },

  btn: { borderRadius: radius.md, paddingVertical: space.sm, paddingHorizontal: space.md + 2, alignItems: "center" },
  btn_primary: { backgroundColor: colors.primary },
  btn_secondary: { backgroundColor: colors.secondary },
  btn_danger: { backgroundColor: colors.destructive },
  btn_ghost: { backgroundColor: "transparent" },
  btn_success: { backgroundColor: extraColors.successSolid },
  btnDisabled: { opacity: 0.5 },
  btnText: { color: colors.primaryForeground, fontSize: 13, fontWeight: "600" },
  btnTextSecondary: { color: colors.foreground },
  btnTextDanger: { color: colors.destructiveForeground },

  notice: { fontSize: 12, padding: space.sm + 2, borderRadius: radius.sm, marginBottom: space.sm },
  notice_info: { backgroundColor: colors.accent, color: colors.accentForeground },
  notice_success: { backgroundColor: extraColors.successBg, color: extraColors.success },
  notice_warning: { backgroundColor: extraColors.warningBg, color: extraColors.warning },
  notice_danger: { backgroundColor: extraColors.dangerBg, color: extraColors.dangerStrong },

  empty: { fontSize: 13, color: extraColors.subtle, textAlign: "center", padding: space.xl },

  badge: { fontSize: 11, borderRadius: radius.sm, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  badge_neutral: { backgroundColor: colors.secondary, color: colors.mutedForeground },
  badge_success: { backgroundColor: extraColors.successBg, color: extraColors.success },
  badge_warning: { backgroundColor: extraColors.warningBg, color: extraColors.warning },
  badge_danger: { backgroundColor: extraColors.dangerBg, color: extraColors.dangerStrong },
  badge_info: { backgroundColor: colors.accent, color: colors.accentForeground },
});
