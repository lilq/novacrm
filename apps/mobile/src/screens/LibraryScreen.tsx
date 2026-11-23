/** 三库查看（P32 APP 形态）：资质/业绩/技术只读列表 + 检索（PRD §6：APP 查看/检索/拍照上传附件，
 * 批量维护在 PC）。资质到期红黄标（60/30 天预警 + 〔R43〕过期标记）。 */
import React, { useCallback, useState } from "react";
import { FlatList, RefreshControl, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet, ApiError } from "../api/client";

interface QualifyRow { id: string; qtype: number; name: string; cert_type?: string | null; expired_at: string; valid: boolean; warn_level: number | null }
interface PerfRow { id: string; project_name: string; customer_name?: string | null; contract_amount?: number | null; role?: string | null }
interface TechRow { id: string; title: string; category_path?: string | null; summary?: string | null }

const TABS: [number, string][] = [[0, "资质"], [1, "业绩"], [2, "技术"]];

export default function LibraryScreen() {
  const [tab, setTab] = useState(0);
  const [kw, setKw] = useState("");
  const [qual, setQual] = useState<QualifyRow[]>([]);
  const [perf, setPerf] = useState<PerfRow[]>([]);
  const [tech, setTech] = useState<TechRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const q = kw.trim() ? `keyword=${encodeURIComponent(kw.trim())}` : "";
      if (tab === 0) setQual(await apiGet<QualifyRow[]>(`/bid/qualify?only_valid=false${q ? `&${q}` : ""}`));
      else if (tab === 1) setPerf(await apiGet<PerfRow[]>(`/bid/performance${q ? `?${q}` : ""}`));
      else setTech(await apiGet<TechRow[]>(`/bid/tech${q ? `?${q}` : ""}`));
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [tab, kw]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  return (
    <View style={{ flex: 1, backgroundColor: "#f5f6f8" }}>
      <View style={styles.tabs}>
        {TABS.map(([k, label]) => (
          <TouchableOpacity key={k} style={[styles.tab, tab === k ? styles.tabOn : null]} onPress={() => setTab(k)}>
            <Text style={[styles.tabText, tab === k ? styles.tabTextOn : null]}>{label}</Text>
          </TouchableOpacity>
        ))}
      </View>
      <View style={{ padding: 12 }}>
        <TextInput style={styles.search} placeholder="检索（资质名称 / 项目名 / 标题）" value={kw}
          onChangeText={setKw} onSubmitEditing={load} returnKeyType="search" />
      </View>
      {tab === 0 && (
        <FlatList
          data={qual}
          keyExtractor={(i) => i.id}
          contentContainerStyle={{ padding: 12, paddingTop: 0 }}
          refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
          renderItem={({ item: r }) => (
            <View style={styles.card}>
              <View style={{ flexDirection: "row", alignItems: "center" }}>
                <Text style={styles.title} numberOfLines={1}>{r.name}</Text>
                {!r.valid ? <Text style={[styles.badge, { backgroundColor: "#fee2e2", color: "#dc2626" }]}>已过期</Text>
                  : r.warn_level ? <Text style={[styles.badge, { backgroundColor: r.warn_level === 30 ? "#fee2e2" : "#fef3c7", color: r.warn_level === 30 ? "#dc2626" : "#b45309" }]}>{r.warn_level} 天内到期</Text>
                  : <Text style={[styles.badge, { backgroundColor: "#dcfce7", color: "#16a34a" }]}>有效</Text>}
              </View>
              <Text style={styles.meta}>{r.cert_type ?? "资质"} · 有效期至 {String(r.expired_at).slice(0, 10)}{r.qtype === 2 ? " · 人员" : ""}</Text>
            </View>
          )}
          ListEmptyComponent={<Text style={styles.hint}>{err ?? "暂无资质记录（维护入口在 PC 三库页）"}</Text>}
        />
      )}
      {tab === 1 && (
        <FlatList
          data={perf}
          keyExtractor={(i) => i.id}
          contentContainerStyle={{ padding: 12, paddingTop: 0 }}
          refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
          renderItem={({ item: r }) => (
            <View style={styles.card}>
              <Text style={styles.title} numberOfLines={1}>{r.project_name}</Text>
              <Text style={styles.meta}>{r.customer_name ?? "-"}{r.contract_amount != null ? ` · ${r.contract_amount.toLocaleString()} 元` : ""}{r.role ? ` · ${r.role}` : ""}</Text>
            </View>
          )}
          ListEmptyComponent={<Text style={styles.hint}>{err ?? "暂无业绩记录（维护入口在 PC 三库页）"}</Text>}
        />
      )}
      {tab === 2 && (
        <FlatList
          data={tech}
          keyExtractor={(i) => i.id}
          contentContainerStyle={{ padding: 12, paddingTop: 0 }}
          refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
          renderItem={({ item: r }) => (
            <View style={styles.card}>
              <Text style={styles.title} numberOfLines={1}>{r.title}</Text>
              <Text style={styles.meta}>{r.category_path ?? "未分类"}</Text>
              {!!r.summary && <Text style={styles.sectionText} numberOfLines={2}>{r.summary}</Text>}
            </View>
          )}
          ListEmptyComponent={<Text style={styles.hint}>{err ?? "暂无技术文档（维护入口在 PC 三库页）"}</Text>}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  tabs: { flexDirection: "row", padding: 12, gap: 8 },
  tab: { backgroundColor: "#fff", borderRadius: 10, paddingVertical: 8, paddingHorizontal: 16, borderWidth: 1, borderColor: "#e5e7eb" },
  tabOn: { backgroundColor: "#2563eb", borderColor: "#2563eb" },
  tabText: { fontSize: 13, color: "#6b7280" },
  tabTextOn: { color: "#fff", fontWeight: "600" },
  search: { backgroundColor: "#fff", borderRadius: 10, padding: 10, fontSize: 13 },
  card: { backgroundColor: "#fff", borderRadius: 10, padding: 12, marginBottom: 10 },
  title: { fontSize: 14, fontWeight: "600", flex: 1, marginRight: 8 },
  meta: { fontSize: 11, color: "#9ca3af", marginTop: 3 },
  sectionText: { fontSize: 12, color: "#4b5563", marginTop: 4, lineHeight: 17 },
  badge: { fontSize: 10, borderRadius: 6, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  hint: { fontSize: 13, color: "#9ca3af", textAlign: "center", padding: 24 },
});
