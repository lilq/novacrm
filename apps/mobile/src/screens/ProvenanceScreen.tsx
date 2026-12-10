/** P39 出处与失效看板（阶段 4.1 补齐：此前 mobile 无对应屏，矩阵里登记为 missing）。
 *
 * 与 web 同源接口：`GET /kb/documents`（文档版本/状态/审核留痕）、`GET /kb/feedback/summary`
 * （问答反馈采纳率）。APP 侧只读（TECH §9〔R6〕：桌面看板类允许简化，但**查看不豁免**）。
 */

import React, { useCallback, useState } from "react";
import {
  FlatList, RefreshControl, ScrollView, StyleSheet, Text, View,
} from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet, ApiError } from "../api/client";
import { colors, extraColors } from "../theme/tokens";
import { EmptyState, Notice } from "../components/ui";
import { AiBadge } from "../components/aiui";

interface Doc {
  id: string; space_key: string; title: string; doc_type: string;
  doc_version: number; state: string; chunk_count: number; time: string;
  updated: string | null; creator_name: string; reviewer_id: string | null;
  review_note: string | null; valid_to: string | null;
}

interface FbSummary {
  adopted: number; rejected: number; adoption_rate: number | null;
  recent_rejections: { comment: string; title: string; time: string }[];
}

const STATE_LABEL: Record<string, string> = {
  proposed: "待审", active: "生效", needs_review: "待复审", archived: "归档", rejected: "已拒",
};

export default function ProvenanceScreen() {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [fb, setFb] = useState<FbSummary | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const [d, f] = await Promise.all([
        apiGet<Doc[]>("/kb/documents?page_size=200"),
        apiGet<FbSummary>("/kb/feedback/summary"),
      ]);
      setDocs(Array.isArray(d) ? d : []);
      setFb(f ?? null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "加载失败，请下拉重试");
    } finally {
      setLoading(false);
    }
  }, []);

  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const expiring = docs.filter((d) => d.valid_to && new Date(d.valid_to).getTime() < Date.now());

  return (
    <ScrollView
      style={styles.page}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
      contentContainerStyle={{ paddingBottom: 24 }}
    >
      <View style={styles.headerRow}>
        <Text style={styles.title}>出处与失效</Text>
        <AiBadge />
        <Text style={styles.muted}>KB §6.1</Text>
      </View>
      {err && <Notice tone="danger">{err}</Notice>}

      <View style={styles.card}>
        <Text style={styles.cardTitle}>问答反馈采纳率</Text>
        <Text style={styles.metric}>
          {fb?.adoption_rate == null ? "暂无数据" : `${Math.round(fb.adoption_rate * 100)}%`}
        </Text>
        <Text style={styles.muted}>
          采纳 {fb?.adopted ?? 0} · 驳回 {fb?.rejected ?? 0}
        </Text>
      </View>

      <View style={styles.card}>
        <Text style={styles.cardTitle}>近期驳回（改知识库的依据）</Text>
        {(fb?.recent_rejections ?? []).length === 0 ? (
          <Text style={styles.muted}>暂无</Text>
        ) : (
          (fb?.recent_rejections ?? []).map((r, i) => (
            <Text key={i} style={styles.line}>· {r.title}：{r.comment}（{r.time}）</Text>
          ))
        )}
      </View>

      <View style={styles.card}>
        <Text style={styles.cardTitle}>文档版本与审核留痕</Text>
        <Text style={styles.muted}>共 {docs.length} 份，其中 {expiring.length} 份已过有效期</Text>
        <FlatList
          scrollEnabled={false}
          data={docs}
          keyExtractor={(d) => d.id}
          ListEmptyComponent={<EmptyState text="暂无文档" />}
          renderItem={({ item }) => (
            <View style={styles.docRow}>
              <Text style={styles.docTitle} numberOfLines={1}>{item.title}</Text>
              <Text style={styles.muted}>
                v{item.doc_version} · {STATE_LABEL[item.state] ?? item.state} · {item.chunk_count} 块
                {item.creator_name ? ` · 录入 ${item.creator_name}` : ""}
                {item.reviewer_id ? " · 已审" : ""}
              </Text>
              {item.valid_to && (
                <Text style={[styles.muted, new Date(item.valid_to).getTime() < Date.now() && styles.warn]}>
                  有效期至 {item.valid_to.slice(0, 10)}
                </Text>
              )}
              {item.review_note && <Text style={styles.note}>审核意见：{item.review_note}</Text>}
            </View>
          )}
        />
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: colors.secondary },
  headerRow: { flexDirection: "row", alignItems: "center", gap: 8, padding: 16, paddingBottom: 8 },
  title: { fontSize: 18, fontWeight: "600", color: colors.foreground },
  card: { backgroundColor: colors.card, marginHorizontal: 16, marginTop: 12, borderRadius: 8, padding: 14 },
  cardTitle: { fontSize: 14, fontWeight: "600", color: colors.foreground, marginBottom: 6 },
  metric: { fontSize: 26, fontWeight: "700", color: colors.primary },
  muted: { fontSize: 12, color: colors.mutedForeground },
  line: { fontSize: 12, color: extraColors.foregroundSoft, marginTop: 4 },
  err: { marginHorizontal: 16, marginTop: 8, color: "#b91c1c", backgroundColor: "#fef2f2", padding: 8, borderRadius: 6, fontSize: 12 },
  docRow: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.border, paddingVertical: 8 },
  docTitle: { fontSize: 13, fontWeight: "500", color: colors.foreground },
  warn: { color: extraColors.warning },
  note: { fontSize: 12, color: extraColors.foregroundSoft, marginTop: 2 },
});
