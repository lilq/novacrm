/** 工作台（P01，双端 1:1）：AI 录入 + 每日简报 + 快捷入口 + 待办 + 线索概览。 */

import { EmptyState } from "../components/ui";
import React from "react";
import { View, Text, FlatList, StyleSheet, RefreshControl } from "react-native";
import { useState, useCallback } from "react";
import { TouchableOpacity } from "react-native";
import { apiGet } from "../api/client";
import { AiBadge, DegradedNotice } from "../components/aiui";
import { colors, extraColors } from "../theme/tokens";

interface Todo { id: number; title: string; deadline: string | null; overdue: boolean }
interface Lead { id: number; project_name: string; status: number; stale: boolean }
interface BriefItem { type: string; obj_type: string; obj_id: number; title: string; reason: string; suggestion: string }

const STATUS = ["待处理", "跟进中", "培育中", "已立项", "无效"];
const BRIEF_ICON: Record<string, string> = {
  overdue_task: "⚠️",
  lead_due: "📞",
  commitment_due: "🤝",
  customer_stale: "🏢",
  pool_hint: "🌊",
};

export default function WorkbenchScreen({ navigation }: { navigation: { navigate: (s: string, p?: object) => void } }) {
  const [todos, setTodos] = React.useState<Todo[]>([]);
  const [leads, setLeads] = React.useState<Lead[]>([]);
  const [brief, setBrief] = React.useState<BriefItem[] | null>(null); // null = 未开启/未加载（403 静默）
  const [summary, setSummary] = React.useState<{ summary: string | null; degraded: boolean } | null>(null); // C-R10/B-R06
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    apiGet<{ summary: string | null; degraded: boolean }>("/inbox/summary")
      .then((d) => setSummary(d))
      .catch(() => setSummary(null)); // 摘要不可用不打扰（〔E45〕降级不阻塞主列表）
    setError(null);
    try {
      setTodos(await apiGet<Todo[]>("/inbox/todos"));
      setLeads(await apiGet<Lead[]>("/leads?page_size=5"));
      try {
        const b = await apiGet<BriefItem[]>("/brief");
        setBrief(b);
      } catch {
        setBrief(null); // BRIEF.DISABLED（未开启）→ 不展示简报区
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  const shortcuts: { label: string; target: string }[] = [
    { label: "✅ 审批中心", target: "Approval" },
    { label: "📊 投标中心", target: "Bid" },
    { label: "🗂 三库查看", target: "Library" },
    { label: "💬 问一问", target: "Ask" },
    { label: "📚 知识库", target: "Knowledge" },
    { label: "🌊 公海", target: "Pool" },
    { label: "📊 商机看板", target: "Board" },
    { label: "⚙️ 设置", target: "Settings" },
  ];

  return (
    <FlatList
      data={leads}
      keyExtractor={(i) => String(i.id)}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
      contentContainerStyle={styles.container}
      ListHeaderComponent={
        <View>
          <TouchableOpacity style={styles.aiButton} testID="workbench-ai-capture" onPress={() => navigation.navigate("AiCapture")}>
            {summary && (
              <View testID="inbox-summary" style={styles.summaryCard}>
                <View style={{ flexDirection: "row", alignItems: "center", marginBottom: 4 }}><AiBadge />
                  <Text style={styles.summaryHint}>今日该处理什么</Text></View>
                <Text style={styles.summaryText}>{summary.summary ?? "暂无待处理事项"}</Text>
                {summary.degraded ? <DegradedNotice fallbackNote="AI 摘要暂不可用——以上为确定性聚合结果" /> : null}
                <TouchableOpacity onPress={() => navigation.navigate("Inbox")}>
                  <Text style={styles.summaryAction}>去办理 →</Text>
                </TouchableOpacity>
              </View>
            )}
            <Text style={styles.aiButtonText}>🤖 AI 录入（说一遍拜访经过 → 自动生成线索）</Text>
          </TouchableOpacity>
          <TouchableOpacity style={styles.copilotButton} onPress={() => navigation.navigate("Copilot")}>
            <Text style={styles.copilotText}>🧩 AI 助手（建任务/跟进/补要素 → 提案确认）</Text>
          </TouchableOpacity>
          {/* I7：单独一行入口——快捷入口那排已按 8 个平分宽度，再挤进去会看不清 */}
          <TouchableOpacity style={[styles.copilotButton, { marginBottom: 8 }]} onPress={() => navigation.navigate("Track")}>
            <Text style={styles.copilotText}>📍 外勤轨迹（单独同意 · 工作时段定位上报 · 团队看板）</Text>
          </TouchableOpacity>
          {/* P36 AI 问数（I8 双端 1:1 对齐）：独立行入口，与 AI 助手/外勤轨迹同款 */}
          <TouchableOpacity style={[styles.copilotButton, { marginBottom: 8 }]} onPress={() => navigation.navigate("AskData")}>
            <Text style={styles.copilotText}>📊 AI 问数（自然语言查数据 · 只读安全视图）</Text>
          </TouchableOpacity>
          {/* 全部功能枢纽：保证「PC 有、APP 就有」的可发现性（商务/绩效/集团/AI/管理各域） */}
          <TouchableOpacity style={[styles.copilotButton, { marginBottom: 8 }]} testID="workbench-all-features" onPress={() => navigation.navigate("AllFeatures")}>
            <Text style={styles.copilotText}>🧭 全部功能（合同 · 报表 · 目标 · 集团 · AI 管理）</Text>
          </TouchableOpacity>

          <View style={styles.shortcutRow}>
            {shortcuts.map((s) => (
              <TouchableOpacity key={s.target} testID={`shortcut-${s.target}`} style={styles.shortcut} onPress={() => navigation.navigate(s.target)}>
                <Text style={styles.shortcutText}>{s.label}</Text>
              </TouchableOpacity>
            ))}
          </View>

          {brief && brief.length > 0 && (
            <View style={styles.briefCard}>
              <Text style={styles.briefTitle}>今日简报</Text>
              {brief.slice(0, 5).map((b, i) => (
                <View key={`${b.type}-${b.obj_id}-${i}`} style={styles.briefItem}>
                  <Text style={{ fontSize: 14, marginRight: 6 }}>{BRIEF_ICON[b.type] ?? "📌"}</Text>
                  <View style={{ flex: 1 }}>
                    <Text style={styles.rowTitle}>{b.title}</Text>
                    <Text style={styles.meta}>{b.reason}</Text>
                    <Text style={[styles.meta, { color: extraColors.subtle }]}>建议：{b.suggestion}</Text>
                  </View>
                </View>
              ))}
              <Text style={styles.briefNote}>确定性规则聚合（AI 关闭照常出数）</Text>
            </View>
          )}

          {error && <Text style={styles.error}>{error}</Text>}
          <Text style={styles.section}>我的待办</Text>
          {todos.slice(0, 5).map((t) => (
            <View key={t.id} style={styles.row}>
              <Text style={styles.rowTitle}>{t.overdue ? "⚠ " : ""}{t.title}</Text>
              <Text style={styles.meta}>{t.deadline?.slice(0, 10) ?? "无期限"}</Text>
            </View>
          ))}
          {!todos.length && <EmptyState text="暂无待办" />}
          <Text style={styles.section}>最近线索</Text>
        </View>
      }
      renderItem={({ item }) => (
        <View style={styles.row}>
          <Text style={styles.rowTitle}>{item.stale ? "● " : ""}{item.project_name}</Text>
          <Text style={styles.meta}>{STATUS[item.status]}</Text>
        </View>
      )}
      ListEmptyComponent={<EmptyState text="暂无线索" />}
    />
  );
}

const styles = StyleSheet.create({
  summaryCard: { backgroundColor: "#eef2ff", borderRadius: 8, padding: 10, marginBottom: 8 },
  summaryHint: { color: colors.mutedForeground, fontSize: 11, marginLeft: 6 },
  summaryText: { color: colors.sidebarAccent, fontSize: 13, lineHeight: 18 },
  summaryAction: { color: colors.primary, fontSize: 12, marginTop: 6 },
  container: { padding: 16, backgroundColor: extraColors.surfaceAlt },
  aiButton: { backgroundColor: colors.primary, borderRadius: 12, padding: 14, marginBottom: 8 },
  aiButtonText: { color: extraColors.white, fontSize: 14, fontWeight: "600", textAlign: "center" },
  copilotButton: { borderWidth: 1, borderColor: colors.primary, backgroundColor: extraColors.white, borderRadius: 12, padding: 12, marginBottom: 12 },
  copilotText: { color: colors.primary, fontSize: 14, fontWeight: "600", textAlign: "center" },
  shortcutRow: { flexDirection: "row", gap: 8, marginBottom: 12 },
  shortcut: { flex: 1, backgroundColor: extraColors.white, borderRadius: 10, padding: 10, alignItems: "center" },
  shortcutText: { fontSize: 13, color: extraColors.foregroundSoft },
  briefCard: { backgroundColor: extraColors.white, borderRadius: 12, padding: 12, marginBottom: 12 },
  briefTitle: { fontSize: 15, fontWeight: "600", marginBottom: 8 },
  briefItem: { flexDirection: "row", alignItems: "flex-start", borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.secondary, paddingVertical: 8 },
  briefNote: { fontSize: 11, color: colors.border, marginTop: 6 },
  section: { fontSize: 16, fontWeight: "600", marginTop: 12, marginBottom: 8 },
  row: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 8, flexDirection: "row", justifyContent: "space-between" },
  rowTitle: { fontSize: 14, flex: 1, marginRight: 8 },
  meta: { fontSize: 12, color: colors.mutedForeground },
  error: { color: colors.destructive, fontSize: 12, backgroundColor: "#fef2f2", padding: 8, borderRadius: 8 },
});
