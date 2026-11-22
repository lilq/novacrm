/** 商机看板（P12，移动端简化形态：阶段分组 + 点卡片选阶段推进；拖拽属 PC 端交互）。 */

import React, { useCallback, useState } from "react";
import { View, Text, ScrollView, StyleSheet, RefreshControl, TouchableOpacity, Alert, Modal } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet, apiPost } from "../api/client";

interface Stage { id: number; code: string; name: string; is_terminal: boolean }
interface Opp { id: number; project_name: string; stage_code: string | null; estimate_amount: number | null; end_type: number | null }

export default function BoardScreen() {
  const [stages, setStages] = useState<Stage[]>([]);
  const [opps, setOpps] = useState<Opp[]>([]);
  const [loading, setLoading] = useState(false);
  const [pick, setPick] = useState<Opp | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [st, op] = await Promise.all([
        apiGet<Stage[]>("/fields-flow/stages"),
        apiGet<Opp[]>("/opportunities?page_size=200"),
      ]);
      setStages(st);
      setOpps(op);
    } finally {
      setLoading(false);
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const advance = async (opp: Opp, stage: string) => {
    if (opp.stage_code === stage) return;
    try {
      await apiPost(`/opportunities/${opp.id}/stage`, { stage_code: stage });
      setPick(null);
      await load();
    } catch (e) {
      Alert.alert("推进失败", e instanceof Error ? e.message : "");
    }
  };

  const cards = opps.filter((o) => o.end_type == null); // 终态不进看板（双端同口径）
  const cols = stages.filter((s) => !s.is_terminal);

  return (
    <View style={{ flex: 1 }}>
      <ScrollView horizontal style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {cols.map((s) => {
          const list = cards.filter((c) => c.stage_code === s.code);
          return (
            <View key={s.code} style={styles.col}>
              <View style={styles.colHead}>
                <Text style={styles.colTitle}>{s.name}</Text>
                <Text style={styles.colCount}>{list.length}</Text>
              </View>
              {list.map((c) => (
                <TouchableOpacity key={c.id} style={styles.card} onPress={() => setPick(c)}>
                  <Text style={styles.cardTitle} numberOfLines={2}>{c.project_name}</Text>
                  <Text style={styles.cardMeta}>{c.estimate_amount != null ? `${Number(c.estimate_amount).toLocaleString()} 元` : "金额未填"}</Text>
                </TouchableOpacity>
              ))}
              {!list.length && <Text style={styles.colEmpty}>空</Text>}
            </View>
          );
        })}
        {!cols.length && !loading && <Text style={styles.colEmpty}>本租户尚无阶段模板</Text>}
      </ScrollView>

      <Modal visible={pick != null} transparent animationType="slide" onRequestClose={() => setPick(null)}>
        <View style={styles.modalMask}>
          <View style={styles.modalBody}>
            <Text style={styles.modalTitle}>推进阶段：{pick?.project_name}</Text>
            {cols.map((s) => (
              <TouchableOpacity
                key={s.code}
                style={[styles.stageOption, pick?.stage_code === s.code && styles.stageOptionOn]}
                onPress={() => pick && advance(pick, s.code)}
              >
                <Text style={[styles.stageOptionText, pick?.stage_code === s.code && { color: "#fff" }]}>
                  {s.name}{pick?.stage_code === s.code ? "（当前）" : ""}
                </Text>
              </TouchableOpacity>
            ))}
            <TouchableOpacity style={[styles.stageOption, { backgroundColor: "#e5e7eb" }]} onPress={() => setPick(null)}>
              <Text style={[styles.stageOptionText, { color: "#374151" }]}>取消</Text>
            </TouchableOpacity>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  col: { width: 220, marginRight: 10, backgroundColor: "#eef0f3", borderRadius: 12, padding: 8 },
  colHead: { flexDirection: "row", justifyContent: "space-between", paddingHorizontal: 4, paddingTop: 2, paddingBottom: 6 },
  colTitle: { fontSize: 14, fontWeight: "600", color: "#374151" },
  colCount: { fontSize: 12, color: "#6b7280", backgroundColor: "#fff", borderRadius: 8, paddingHorizontal: 7, overflow: "hidden" },
  card: { backgroundColor: "#fff", borderRadius: 10, padding: 10, marginBottom: 8 },
  cardTitle: { fontSize: 13, fontWeight: "600" },
  cardMeta: { fontSize: 11, color: "#6b7280", marginTop: 3 },
  colEmpty: { fontSize: 12, color: "#9ca3af", textAlign: "center", padding: 16 },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 24 },
  modalBody: { backgroundColor: "#fff", borderRadius: 14, padding: 20 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 12 },
  stageOption: { borderWidth: 1, borderColor: "#d1d5db", borderRadius: 10, padding: 11, marginBottom: 8 },
  stageOptionOn: { backgroundColor: "#2563eb", borderColor: "#2563eb" },
  stageOptionText: { fontSize: 14, color: "#374151", textAlign: "center" },
});
