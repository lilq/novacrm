/** 商机列表（P11）+ 商机详情（P13，双端 1:1）：列表/搜索/详情时间线与报告。
 *  阶段推进的交互主战场在 P12 商机看板（双端同构），详情页提供只读信息面。 */

import React, { useCallback, useState } from "react";
import { FlatList, RefreshControl, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { apiGet } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface Opp {
  id: number; project_name: string; customer_id: number; stage_code: string | null;
  win_rate: number | null; estimate_amount: number | null; owner_user_id: number | null;
  end_type: number | null; close_reason_code: number | null; end_reason: string | null;
  estimate_bid_date: string | null; tender_code: string | null; bidding_type: number | null;
  tender_opening_time: string | null; window_expired: boolean; lead_id: number | null;
  last_time: string | null; gmt_create_time: string;
}
interface OppDetail extends Opp {
  reports: { id: number; type: number; status: number; sections: unknown; time: string }[];
  timeline: { id: number; category: string; content: string; time: string }[];
}

const STAGE_LABELS: Record<string, string> = {
  valid: "有效项目", bidding: "投标中", opened: "已开标", won: "中标", lost: "失标", closed: "合同签订",
};
const END_LABELS: Record<number, string> = { 1: "中标", 2: "失标", 3: "终止" };
const fmtMoney = (v: number | null) => (v == null ? "-" : `¥${Number(v).toLocaleString("zh-CN", { maximumFractionDigits: 2 })}`);
const fmtTime = (s: string | null) => (s ? s.slice(0, 16).replace("T", " ") : "-");

export function OpportunityListScreen({ navigation }: { navigation?: { navigate?: (s: string, p?: object) => void } }) {
  const [opps, setOpps] = useState<Opp[]>([]);
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (kw = "") => {
    setLoading(true);
    setError(null);
    try {
      const q = kw.trim() ? `&keyword=${encodeURIComponent(kw.trim())}` : "";
      const data = await apiGet<Opp[]>(`/opportunities?page_size=200${q}`);
      setOpps(data ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "商机加载失败");
    } finally {
      setLoading(false);
    }
  }, []);
  useFocusEffect(useCallback(() => { void load(keyword); }, [load, keyword]));

  const stageBadge = (code: string | null) => {
    const label = STAGE_LABELS[code ?? ""] ?? code ?? "-";
    const tone = code === "won" || code === "closed" ? extraColors.successBg : code === "lost" ? extraColors.dangerBg : "#dbeafe";
    const color = code === "won" || code === "closed" ? extraColors.success : code === "lost" ? extraColors.dangerStrong : colors.accentForeground;
    return <Text style={[styles.badge, { backgroundColor: tone, color }]}>{label}</Text>;
  };

  return (
    <View style={{ flex: 1 }}>
      <View style={styles.searchRow}>
        <TextInput
          style={styles.searchInput}
          placeholder="按项目名搜索…"
          value={keyword}
          onChangeText={setKeyword}
          onSubmitEditing={() => void load(keyword)}
        />
        <TouchableOpacity style={styles.searchBtn} onPress={() => void load(keyword)}>
          <Text style={{ color: extraColors.white, fontSize: 13 }}>搜索</Text>
        </TouchableOpacity>
      </View>
      <FlatList
        data={opps}
        keyExtractor={(i) => String(i.id)}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={() => void load(keyword)} />}
        contentContainerStyle={{ padding: 12 }}
        ListEmptyComponent={loading ? undefined : <EmptyState text={error ?? "暂无商机"} />}
        renderItem={({ item }) => (
          <TouchableOpacity style={styles.card} onPress={() => navigation?.navigate?.("OppDetail", { oppId: item.id })}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
              <Text style={styles.name} numberOfLines={1}>{item.project_name}</Text>
              {stageBadge(item.stage_code)}
            </View>
            <View style={{ flexDirection: "row", marginTop: 6, gap: 14 }}>
              <Text style={styles.meta}>金额 {fmtMoney(item.estimate_amount)}</Text>
              <Text style={styles.meta}>赢率 {item.win_rate != null ? `${item.win_rate}%` : "-"}</Text>
              <Text style={styles.meta}>投标 {item.estimate_bid_date ? fmtTime(item.estimate_bid_date).slice(0, 10) : "-"}</Text>
              {item.window_expired ? <Text style={[styles.meta, { color: extraColors.warning }]}>超窗预警</Text> : null}
            </View>
          </TouchableOpacity>
        )}
      />
    </View>
  );
}

export function OpportunityDetailScreen(props: { route?: { params?: { oppId?: number } }; navigation?: { goBack?: () => void } }) {
  const oppId = props.route?.params?.oppId;
  const [d, setD] = useState<OppDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useFocusEffect(useCallback(() => {
    let alive = true;
    (async () => {
      try {
        const data = await apiGet<OppDetail>(`/opportunities/${oppId}`);
        if (alive) { setD(data); setError(null); }
      } catch (e) {
        if (alive) setError(e instanceof Error ? e.message : "商机详情加载失败");
      }
    })();
    return () => { alive = false; };
  }, [oppId]));

  if (error) return <EmptyState text={error} />;
  if (!d || oppId == null) return <EmptyState text="加载中…" />;

  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 16 }}>
      <Text style={styles.detailTitle}>{d.project_name}</Text>
      <View style={{ flexDirection: "row", gap: 6, marginTop: 6, flexWrap: "wrap" }}>
        {(() => {
          const label = STAGE_LABELS[d.stage_code ?? ""] ?? d.stage_code ?? "-";
          const tone = d.stage_code === "won" || d.stage_code === "closed" ? extraColors.successBg : d.stage_code === "lost" ? extraColors.dangerBg : "#dbeafe";
          const color = d.stage_code === "won" || d.stage_code === "closed" ? extraColors.success : d.stage_code === "lost" ? extraColors.dangerStrong : colors.accentForeground;
          return <Text style={[styles.badge, { backgroundColor: tone, color }]}>{label}</Text>;
        })()}
        {d.end_type ? <Text style={[styles.badge, { backgroundColor: colors.secondary, color: colors.mutedForeground }]}>{END_LABELS[d.end_type] ?? `终态${d.end_type}`}</Text> : null}
        {d.window_expired ? <Text style={[styles.badge, { backgroundColor: "#fef3c7", color: extraColors.warning }]}>超窗预警</Text> : null}
      </View>

      <View style={styles.infoCard}>
        <Text style={styles.infoLine}>预计金额：{fmtMoney(d.estimate_amount)}</Text>
        <Text style={styles.infoLine}>赢率：{d.win_rate != null ? `${d.win_rate}%` : "-"}</Text>
        <Text style={styles.infoLine}>预计投标日期：{d.estimate_bid_date ? fmtTime(d.estimate_bid_date).slice(0, 10) : "-"}</Text>
        <Text style={styles.infoLine}>招标编号：{d.tender_code ?? "-"}</Text>
        <Text style={styles.infoLine}>开标时间：{fmtTime(d.tender_opening_time)}</Text>
        {d.end_reason ? <Text style={styles.infoLine}>关闭原因：{d.end_reason}</Text> : null}
        <Text style={styles.infoLine}>创建时间：{fmtTime(d.gmt_create_time)}</Text>
      </View>

      <TouchableOpacity style={styles.linkBtn} onPress={() => props.navigation?.goBack?.()}>
        <Text style={styles.linkText}>← 返回商机列表</Text>
      </TouchableOpacity>

      <Text style={styles.sectionTitle}>时间线（最近 50 条）</Text>
      {d.timeline.length === 0 ? (
        <EmptyState text="暂无动态" />
      ) : d.timeline.map((t) => (
        <View key={t.id} style={styles.timelineRow}>
          <Text style={styles.timelineTime}>{fmtTime(t.time)}</Text>
          <Text style={styles.timelineContent}>{t.content}</Text>
        </View>
      ))}

      <Text style={styles.sectionTitle}>赢单/失标报告</Text>
      {d.reports.length === 0 ? (
        <EmptyState text="暂无报告" />
      ) : d.reports.map((r) => (
        <View key={r.id} style={styles.timelineRow}>
          <Text style={styles.timelineTime}>{fmtTime(r.time)}</Text>
          <Text style={styles.timelineContent}>{r.type === 1 ? "赢单报告" : "失标报告"} · 状态 {r.status}</Text>
        </View>
      ))}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  searchRow: { flexDirection: "row", gap: 8, padding: 12, backgroundColor: extraColors.white, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  searchInput: { flex: 1, backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10, fontSize: 13 },
  searchBtn: { backgroundColor: colors.primary, borderRadius: 10, paddingHorizontal: 14, justifyContent: "center" },
  card: { backgroundColor: extraColors.white, borderRadius: 12, padding: 12, marginBottom: 10 },
  name: { flex: 1, fontSize: 14, fontWeight: "600", color: colors.sidebarAccent },
  badge: { fontSize: 11, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden", alignSelf: "flex-start" },
  meta: { fontSize: 12, color: colors.mutedForeground },
  detailTitle: { fontSize: 18, fontWeight: "700", color: colors.foreground },
  infoCard: { backgroundColor: extraColors.white, borderRadius: 12, padding: 12, marginTop: 12 },
  infoLine: { fontSize: 13, color: extraColors.foregroundSoft, lineHeight: 22 },
  linkBtn: { marginTop: 12, padding: 10, borderRadius: 10, backgroundColor: "#eff6ff", alignItems: "center" },
  linkText: { color: colors.primary, fontSize: 13, fontWeight: "600" },
  sectionTitle: { fontSize: 14, fontWeight: "600", color: extraColors.foregroundSoft, marginTop: 16, marginBottom: 8 },
  timelineRow: { backgroundColor: extraColors.white, borderRadius: 8, padding: 10, marginBottom: 6 },
  timelineTime: { fontSize: 11, color: extraColors.subtle },
  timelineContent: { fontSize: 13, color: extraColors.foregroundSoft, marginTop: 2, lineHeight: 19 },
});
