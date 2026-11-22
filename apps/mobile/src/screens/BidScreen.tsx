/** 投标中心（P26/P27 APP 简版，双端 1:1 核心面）：申请列表 + 详情（状态/报价只读跟踪）。
 * 分册编辑/审定操作主战场在 PC（PRD §6 双端差异：制作审定类 PC 主战场，APP 跟踪）。 */
import React, { useCallback, useState } from "react";
import { View, Text, FlatList, StyleSheet, TouchableOpacity, RefreshControl } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet, ApiError } from "../api/client";

interface Req {
  id: string; tender_name: string; tender_code: string | null;
  requester_name?: string | null; head_name?: string | null; status: number;
  reject_reason?: string | null; time: string;
}
interface QuoteRow { id: string; amount: number; version: number; status: number }
const ST: Record<number, string> = { 0: "待受理", 1: "制作中", 2: "审定中", 3: "已同步", 4: "已递交", 20: "已拒绝", 21: "已撤回" };
const ST_COLOR: Record<number, string> = { 0: "#6b7280", 1: "#2563eb", 2: "#d97706", 3: "#16a34a", 4: "#059669", 20: "#dc2626", 21: "#9ca3af" };

export default function BidScreen() {
  const [rows, setRows] = useState<Req[]>([]);
  const [detail, setDetail] = useState<(Req & { quotes: QuoteRow[] }) | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      setRows(await apiGet<Req[]>("/bid/requests?view=all"));
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const openDetail = async (id: string) => {
    try {
      setDetail(await apiGet(`/bid/requests/${id}`));
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "加载失败");
    }
  };

  return (
    <View style={{ flex: 1, backgroundColor: "#f5f6f8" }}>
      <FlatList
        data={rows}
        keyExtractor={(i) => i.id}
        contentContainerStyle={{ padding: 16 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        renderItem={({ item }) => (
          <TouchableOpacity style={styles.card} onPress={() => openDetail(item.id)}>
            <View style={{ flexDirection: "row", alignItems: "center" }}>
              <Text style={styles.title} numberOfLines={1}>{item.tender_name}</Text>
              <Text style={{ marginLeft: "auto", fontSize: 12, fontWeight: "600", color: ST_COLOR[item.status] ?? "#6b7280" }}>
                {ST[item.status] ?? item.status}
              </Text>
            </View>
            <Text style={styles.meta}>发起 {item.requester_name ?? "-"} · 负责 {item.head_name ?? "-"}{item.tender_code ? ` · ${item.tender_code}` : ""}</Text>
          </TouchableOpacity>
        )}
        ListEmptyComponent={<Text style={styles.hint}>{err ?? "暂无投标申请（PC 发起后这里实时跟踪）"}</Text>}
      />
      {detail && (
        <View style={styles.modalMask}>
          <View style={styles.modalBody}>
            <Text style={styles.modalTitle}>{detail.tender_name}</Text>
            <Text style={styles.meta}>状态：{ST[detail.status]} · 发起 {detail.requester_name ?? "-"}</Text>
            {detail.reject_reason ? <Text style={[styles.meta, { color: "#dc2626" }]}>拒绝/打回：{detail.reject_reason}</Text> : null}
            {detail.quotes?.length ? (
              detail.quotes.map((q) => (
                <Text key={q.id} style={styles.quote}>
                  报价 v{q.version}：{q.amount.toLocaleString()} 元 · {q.status === 2 ? "已审定" : q.status === 1 ? "待审定" : "草稿"}
                </Text>
              ))
            ) : (
              <Text style={styles.meta}>暂无可见报价（审定通过后对销售可见〔R15〕）</Text>
            )}
            <TouchableOpacity style={styles.closeBtn} onPress={() => setDetail(null)}>
              <Text style={{ textAlign: "center", color: "#374151" }}>关闭</Text>
            </TouchableOpacity>
          </View>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: "#fff", borderRadius: 10, padding: 12, marginBottom: 10 },
  title: { fontSize: 14, fontWeight: "600", flex: 1, marginRight: 8 },
  meta: { fontSize: 11, color: "#9ca3af", marginTop: 3 },
  hint: { fontSize: 13, color: "#9ca3af", textAlign: "center", padding: 24 },
  modalMask: { position: "absolute", inset: 0, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 24 },
  modalBody: { backgroundColor: "#fff", borderRadius: 14, padding: 20 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 8 },
  quote: { fontSize: 12, color: "#374151", marginTop: 6 },
  closeBtn: { backgroundColor: "#e5e7eb", borderRadius: 8, padding: 10, marginTop: 14 },
});
