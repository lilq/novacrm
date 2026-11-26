/** 共享 AI 组件（C-R10 mobile 侧；与 web src/pages/aiui.tsx 1:1 对齐）：
 * AI 标识（显式、不可自助关闭）/ 降级提示 / 引用 chips。 */
import React from "react";
import { StyleSheet, Text, View } from "react-native";

/** 「AI 生成」显式标识。 */
export function AiBadge() {
  return (
    <View testID="ai-badge" style={s.badge}>
      <Text style={s.badgeText}>✦ AI 生成</Text>
    </View>
  );
}

/** 降级提示（ADR-033 不静默）。 */
export function DegradedNotice({ reason, fallbackNote }: { reason?: string | null; fallbackNote?: string }) {
  if (!reason && !fallbackNote) return null;
  return (
    <View testID="ai-degraded" style={s.degraded}>
      <Text style={s.degradedTitle}>⚠ AI 能力降级——以下为规则/模板结果，非模型产出</Text>
      {reason ? <Text style={s.degradedLine}>原因：{reason}</Text> : null}
      {fallbackNote ? <Text style={s.degradedLine}>{fallbackNote}</Text> : null}
    </View>
  );
}

/** 引用列表（逐字回指；折叠态显示条数）。 */
export function CitationList({ citations }: { citations: { quote?: string; source?: string }[] }) {
  if (!citations?.length) return null;
  return (
    <View testID="ai-citations" style={s.citations}>
      <Text style={s.citationsHead}>引用来源（{citations.length}）：</Text>
      {citations.slice(0, 5).map((c, i) => (
        <Text key={i} style={s.citationsLine}>
          「{(c.quote || "").slice(0, 50)}{(c.quote || "").length > 50 ? "…" : ""}」
          {c.source ? ` —— ${c.source}` : ""}
        </Text>
      ))}
    </View>
  );
}

const s = StyleSheet.create({
  badge: {
    alignSelf: "flex-start", backgroundColor: "#eef2ff", borderColor: "#c7d2fe", borderWidth: 1,
    borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2,
  },
  badgeText: { color: "#4338ca", fontSize: 10, fontWeight: "600" },
  degraded: { backgroundColor: "#fffbeb", borderColor: "#fde68a", borderWidth: 1, borderRadius: 6, padding: 8 },
  degradedTitle: { color: "#92400e", fontSize: 11, fontWeight: "600" },
  degradedLine: { color: "#b45309", fontSize: 11, marginTop: 2 },
  citations: { marginTop: 6, borderLeftWidth: 2, borderLeftColor: "#c7d2fe", paddingLeft: 8 },
  citationsHead: { color: "#4f46e5", fontSize: 11 },
  citationsLine: { color: "#6b7280", fontSize: 11, marginTop: 2 },
});
