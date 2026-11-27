/** 共享 AI 组件（C-R10 mobile 侧；与 web src/pages/aiui.tsx 1:1 对齐——集合一致性由
 * server/scripts/check_component_parity.py 机检）：AI 标识 / 降级提示 / 引用 chips /
 * 可撤销卡 / 来源面板。
 * 口径（设计 v2.2 §6.9）：AI 生成内容 100% 带显式标识（不可自助关闭）；降级显式说明原因；
 * 可撤销卡 = 72h（24h–7d 租户配置）撤销窗口内的 L1 动作（P1-05：移动端补齐，双端 1:1 成立）。 */
import React, { useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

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

/** 可撤销卡（L1 自动动作的 72h 撤销窗口；撤销走 POST /ai/gov/actions/{id}/undo——与 web 同接口）。 */
export function UndoCard({ actionId, title, detail, deadline, onUndone }: {
  actionId: string; title: string; detail?: string; deadline?: string; onUndone?: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [done, setDone] = useState(false);
  const undo = async () => {
    setBusy(true);
    setErr("");
    try {
      const { apiPost } = await import("../api/client");
      await apiPost(`/ai/gov/actions/${actionId}/undo`, { confirm: true });
      setDone(true);
      onUndone?.();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "撤销失败");
    } finally {
      setBusy(false);
    }
  };
  if (done) {
    return (
      <View testID={`undo-card-done-${actionId}`} style={s.undoDone}>
        <Text style={s.undoDoneText}>已撤销（回滚完成）</Text>
      </View>
    );
  }
  return (
    <View testID={`undo-card-${actionId}`} style={s.undoCard}>
      <View style={s.undoHead}>
        <Text style={s.undoTitle} numberOfLines={1}>{title}</Text>
        <Pressable testID={`undo-btn-${actionId}`} onPress={undo} disabled={busy} style={s.undoBtn}>
          <Text style={s.undoBtnText}>{busy ? "撤销中…" : "撤销"}</Text>
        </Pressable>
      </View>
      {detail ? <Text style={s.undoDetail}>{detail.slice(0, 120)}</Text> : null}
      {deadline ? <Text style={s.undoDeadline}>撤销窗口截止：{deadline}</Text> : null}
      {err ? <Text style={s.undoErr}>{err}</Text> : null}
    </View>
  );
}

/** 来源面板（问数/画像的证据面：审计三件 SMQ+SQL+guard 或事实包键——与 web SourcePanel 1:1）。 */
export function SourcePanel({ rows }: { rows: { label: string; value: string; ok?: boolean }[] }) {
  const [open, setOpen] = useState(false);
  if (!rows?.length) return null;
  return (
    <View testID="ai-source-panel" style={s.sourcePanel}>
      <Pressable onPress={() => setOpen(!open)}>
        <Text style={s.sourceToggle}>
          来源与判定（{rows.length}）{open ? "▲" : "▼"}
        </Text>
      </Pressable>
      {open && (
        <View style={s.sourceBody}>
          {rows.map((r, i) => (
            <View key={i} style={s.sourceRow}>
              <Text style={[s.sourceMark, { color: r.ok === false ? "#dc2626" : r.ok ? "#16a34a" : "#9ca3af" }]}>
                {r.ok === false ? "✕" : r.ok ? "✓" : "·"}
              </Text>
              <Text style={s.sourceLabel}>{r.label}</Text>
              <Text style={s.sourceValue} numberOfLines={2}>{r.value.slice(0, 160)}</Text>
            </View>
          ))}
        </View>
      )}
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
  undoCard: { backgroundColor: "#fff", borderColor: "#e5e7eb", borderWidth: 1, borderRadius: 6, padding: 8, marginTop: 4 },
  undoHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  undoTitle: { color: "#374151", fontSize: 12, fontWeight: "600", flexShrink: 1 },
  undoBtn: { borderColor: "#fca5a5", borderWidth: 1, borderRadius: 4, paddingHorizontal: 8, paddingVertical: 3, backgroundColor: "#fef2f2" },
  undoBtnText: { color: "#dc2626", fontSize: 11 },
  undoDetail: { color: "#6b7280", fontSize: 11, marginTop: 3 },
  undoDeadline: { color: "#9ca3af", fontSize: 10, marginTop: 2 },
  undoErr: { color: "#dc2626", fontSize: 11, marginTop: 3 },
  undoDone: { backgroundColor: "#f3f4f6", borderRadius: 6, padding: 8, marginTop: 4 },
  undoDoneText: { color: "#6b7280", fontSize: 11 },
  sourcePanel: { marginTop: 6 },
  sourceToggle: { color: "#6b7280", fontSize: 11 },
  sourceBody: { backgroundColor: "#f9fafb", borderColor: "#f3f4f6", borderWidth: 1, borderRadius: 6, padding: 8, marginTop: 3 },
  sourceRow: { flexDirection: "row", alignItems: "flex-start", marginTop: 2 },
  sourceMark: { fontSize: 11, width: 14 },
  sourceLabel: { color: "#6b7280", fontSize: 11, width: 88 },
  sourceValue: { color: "#374151", fontSize: 11, flex: 1, fontFamily: "monospace" },
});
