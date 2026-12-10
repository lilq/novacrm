/** 三库查看（P32 APP 形态）：资质/业绩/技术只读列表 + 检索（PRD §6：APP 查看/检索/拍照上传附件，
 * 批量维护在 PC）。资质到期红黄标（60/30 天预警 + 〔R43〕过期标记）。
 * 阶段 4.1 动作对齐：补「模板（P34）」与「招标信息（P33）」只读 Tab——〔R6〕豁免的是维护交互，
 * 不豁免查看（web 的删除/编辑/台账仍在 PC）。 */
import React, { useCallback, useState } from "react";
import { FlatList, RefreshControl, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { apiGet, ApiError } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface QualifyRow { id: string; qtype: number; name: string; cert_type?: string | null; expired_at: string; valid: boolean; warn_level: number | null }
interface PerfRow { id: string; project_name: string; customer_name?: string | null; contract_amount?: number | null; role?: string | null }
interface TechRow { id: string; title: string; category_path?: string | null; summary?: string | null }
interface TplRow { id: string; name: string; section_type: number; file_id?: string | null; latest_version: number; time?: string }
interface TenderingRow {
  id: string; opp_id: string; tender_time?: string | null;
  earnest_money?: number | null; evaluate?: string | null; competitor?: string | null;
  due_days?: number | null; notice_url?: string | null;
}

const TABS: [number, string][] = [[0, "资质"], [1, "业绩"], [2, "技术"], [3, "模板"], [4, "招标"]];

export default function LibraryScreen() {
  const [tab, setTab] = useState(0);
  const [kw, setKw] = useState("");
  const [qual, setQual] = useState<QualifyRow[]>([]);
  const [perf, setPerf] = useState<PerfRow[]>([]);
  const [tech, setTech] = useState<TechRow[]>([]);
  const [tpl, setTpl] = useState<TplRow[]>([]);
  const [tend, setTend] = useState<TenderingRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const q = kw.trim() ? `keyword=${encodeURIComponent(kw.trim())}` : "";
      if (tab === 0) setQual(await apiGet<QualifyRow[]>(`/bid/qualify?only_valid=false${q ? `&${q}` : ""}`));
      else if (tab === 1) setPerf(await apiGet<PerfRow[]>(`/bid/performance${q ? `?${q}` : ""}`));
      else if (tab === 2) setTech(await apiGet<TechRow[]>(`/bid/tech${q ? `?${q}` : ""}`));
      else if (tab === 3) setTpl((await apiGet<TplRow[]>("/bid/templates")) ?? []);
      else {
        const r = await apiGet<{ info: TenderingRow[] }>("/bid/tendering");
        setTend(r?.info ?? []);
      }
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [tab, kw]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  return (
    <View style={{ flex: 1, backgroundColor: extraColors.surfaceAlt }}>
      <View style={styles.tabs}>
        {TABS.map(([k, label]) => (
          <TouchableOpacity key={k} style={[styles.tab, tab === k ? styles.tabOn : null]} onPress={() => setTab(k)}>
            <Text style={[styles.tabText, tab === k ? styles.tabTextOn : null]}>{label}</Text>
          </TouchableOpacity>
        ))}
      </View>
      {tab < 3 && (
        <View style={{ padding: 12 }}>
          <TextInput style={styles.search} placeholder="检索（资质名称 / 项目名 / 标题）" value={kw}
            onChangeText={setKw} onSubmitEditing={load} returnKeyType="search" />
        </View>
      )}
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
                {!r.valid ? <Text style={[styles.badge, { backgroundColor: extraColors.dangerBg, color: colors.destructive }]}>已过期</Text>
                  : r.warn_level ? <Text style={[styles.badge, { backgroundColor: r.warn_level === 30 ? extraColors.dangerBg : "#fef3c7", color: r.warn_level === 30 ? colors.destructive : extraColors.warning }]}>{r.warn_level} 天内到期</Text>
                  : <Text style={[styles.badge, { backgroundColor: extraColors.successBg, color: extraColors.successSolid }]}>有效</Text>}
              </View>
              <Text style={styles.meta}>{r.cert_type ?? "资质"} · 有效期至 {String(r.expired_at).slice(0, 10)}{r.qtype === 2 ? " · 人员" : ""}</Text>
            </View>
          )}
          ListEmptyComponent={<EmptyState text={err ?? "暂无资质记录（维护入口在 PC 三库页）"} />}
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
          ListEmptyComponent={<EmptyState text={err ?? "暂无业绩记录（维护入口在 PC 三库页）"} />}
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
          ListEmptyComponent={<EmptyState text={err ?? "暂无技术文档（维护入口在 PC 三库页）"} />}
        />
      )}
      {tab === 3 && (
        <FlatList
          data={tpl}
          keyExtractor={(i) => i.id}
          contentContainerStyle={{ padding: 12, paddingTop: 0 }}
          refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
          renderItem={({ item: r }) => (
            <View style={styles.card}>
              <Text style={styles.title} numberOfLines={1}>{r.name}</Text>
              <Text style={styles.meta}>
                版本 v{r.latest_version} · {r.file_id ? "已上传文件" : "未上传"} · {String(r.time ?? "").slice(0, 10)}
              </Text>
            </View>
          )}
          ListEmptyComponent={<EmptyState text={err ?? "暂无模板（维护入口在 PC 三库页）"} />}
        />
      )}
      {tab === 4 && (
        <FlatList
          data={tend}
          keyExtractor={(i) => i.id}
          contentContainerStyle={{ padding: 12, paddingTop: 0 }}
          refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
          renderItem={({ item: r }) => (
            <View style={styles.card}>
              <Text style={styles.title} numberOfLines={1}>商机 #{r.opp_id}</Text>
              <Text style={styles.meta}>
                开标 {r.tender_time ? String(r.tender_time).slice(0, 16).replace("T", " ") : "-"}
                {r.evaluate ? ` · 评估 ${r.evaluate}` : ""}{r.competitor ? ` · 竞争 ${r.competitor}` : ""}
              </Text>
              <Text style={styles.meta}>
                保证金 {r.earnest_money != null ? `${r.earnest_money.toLocaleString()} 元` : "-"}
                {r.due_days != null ? ` · 倒计时 ${r.due_days} 天` : ""}
              </Text>
              {!!r.notice_url && <Text style={styles.sectionText} numberOfLines={1}>{r.notice_url}</Text>}
            </View>
          )}
          ListEmptyComponent={<EmptyState text={err ?? "暂无招标信息（维护入口在 PC 三库页）"} />}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  tabs: { flexDirection: "row", padding: 12, gap: 6 },
  tab: { flex: 1, backgroundColor: extraColors.white, borderRadius: 10, paddingVertical: 8, alignItems: "center", borderWidth: 1, borderColor: extraColors.hairline },
  tabOn: { backgroundColor: colors.primary, borderColor: colors.primary },
  tabText: { fontSize: 13, color: colors.mutedForeground },
  tabTextOn: { color: extraColors.white, fontWeight: "600" },
  search: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, fontSize: 13 },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 10 },
  title: { fontSize: 14, fontWeight: "600", flex: 1, marginRight: 8 },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 3 },
  sectionText: { fontSize: 12, color: "#4b5563", marginTop: 4, lineHeight: 17 },
  badge: { fontSize: 10, borderRadius: 6, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
});
