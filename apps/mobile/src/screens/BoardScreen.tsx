/** 商机看板（P12，移动端简化形态）：阶段分组 + 点卡片选阶段推进。
 *  推进受阶段准入闸门约束（STAGE.GATE_NOT_PASSED 返回结构化缺失清单）→ 弹窗内当场补全后重推进。 */

import React, { useCallback, useState } from "react";
import { View, Text, ScrollView, StyleSheet, RefreshControl, TouchableOpacity, Modal, TextInput } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet, apiPatch, apiPost, ApiError } from "../api/client";

interface Stage { id: number; code: string; name: string; is_terminal: boolean }
interface Opp { id: number; project_name: string; stage_code: string | null; estimate_amount: number | null; end_type: number | null }
interface MissingItem { field: string; label: string; type: string; options?: number[] }

const OPT_LABELS: Record<number, string> = { 1: "公开招标", 2: "邀请招标", 3: "定向议标" };

export default function BoardScreen() {
  const [stages, setStages] = useState<Stage[]>([]);
  const [opps, setOpps] = useState<Opp[]>([]);
  const [loading, setLoading] = useState(false);
  const [pick, setPick] = useState<Opp | null>(null);
  const [target, setTarget] = useState<string | null>(null); // 补全后的推进目标
  const [missing, setMissing] = useState<MissingItem[]>([]);
  const [gateMsg, setGateMsg] = useState<string | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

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

  const openCard = (opp: Opp) => {
    setPick(opp);
    setTarget(null);
    setMissing([]);
    setGateMsg(null);
    setValues({});
  };

  const advance = async (opp: Opp, stage: string) => {
    if (opp.stage_code === stage) return;
    setBusy(true);
    setGateMsg(null);
    try {
      await apiPost(`/opportunities/${opp.id}/stage`, { stage_code: stage });
      setPick(null);
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.code === "STAGE.GATE_NOT_PASSED") {
        const detail = (e.detail as { detail?: { missing?: MissingItem[] } } | undefined)?.detail;
        const ms = detail?.missing ?? [];
        setTarget(stage);
        setMissing(ms);
        setGateMsg(ms.map((m) => `缺：${m.label}`).join("；") || "准入闸门未通过");
      } else {
        setGateMsg(e instanceof Error ? e.message : "推进失败");
      }
    } finally {
      setBusy(false);
    }
  };

  const saveAndAdvance = async () => {
    if (!pick || !target) return;
    setBusy(true);
    setGateMsg(null);
    try {
      const payload: Record<string, unknown> = {};
      for (const m of missing) {
        if (m.type === "prerequisite") continue;
        const v = values[m.field];
        payload[m.field] = m.type === "select" ? (v ? Number(v) : null) : v || null;
      }
      await apiPatch(`/opportunities/${pick.id}`, payload);
      await apiPost(`/opportunities/${pick.id}/stage`, { stage_code: target });
      setPick(null);
      await load();
    } catch (e) {
      setGateMsg(e instanceof Error ? e.message : "保存失败");
    } finally {
      setBusy(false);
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
                <TouchableOpacity key={c.id} style={styles.card} onPress={() => openCard(c)}>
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
          <ScrollView style={styles.modalScroll} contentContainerStyle={styles.modalBody}>
            <Text style={styles.modalTitle}>推进阶段：{pick?.project_name}</Text>
            {cols.map((s) => (
              <TouchableOpacity
                key={s.code}
                style={[styles.stageOption, pick?.stage_code === s.code && styles.stageOptionOn]}
                onPress={() => pick && advance(pick, s.code)}
                disabled={busy}
              >
                <Text style={[styles.stageOptionText, pick?.stage_code === s.code && { color: "#fff" }]}>
                  {s.name}{pick?.stage_code === s.code ? "（当前）" : ""}
                </Text>
              </TouchableOpacity>
            ))}
            {(missing.length > 0 || gateMsg) && (
              <View style={styles.gateBox}>
                <Text style={styles.gateErr}>{gateMsg}</Text>
                {missing.filter((m) => m.type !== "prerequisite").map((m) => (
                  <View key={m.field}>
                    <Text style={styles.fieldLabel}>{m.label} *</Text>
                    {m.type === "select" ? (
                      <View style={{ flexDirection: "row", gap: 8 }}>
                        {(m.options ?? []).map((o) => (
                          <TouchableOpacity
                            key={o}
                            style={[styles.optChip, values[m.field] === String(o) && styles.optChipOn]}
                            onPress={() => setValues({ ...values, [m.field]: String(o) })}
                          >
                            <Text style={[styles.optChipText, values[m.field] === String(o) && { color: "#fff", fontWeight: "600" }]}>
                              {OPT_LABELS[o] ?? o}
                            </Text>
                          </TouchableOpacity>
                        ))}
                      </View>
                    ) : (
                      <TextInput
                        style={styles.input}
                        placeholder={m.type === "datetime" ? "YYYY-MM-DDTHH:MM" : m.type === "date" ? "YYYY-MM-DD" : m.label}
                        value={values[m.field] ?? ""}
                        onChangeText={(v) => setValues({ ...values, [m.field]: v })}
                      />
                    )}
                  </View>
                ))}
                {missing.some((m) => m.type !== "prerequisite") && (
                  <TouchableOpacity style={styles.saveButton} onPress={saveAndAdvance} disabled={busy}>
                    <Text style={{ color: "#fff", textAlign: "center", fontWeight: "600" }}>
                      {busy ? "保存中…" : "补全并推进"}
                    </Text>
                  </TouchableOpacity>
                )}
              </View>
            )}
            <TouchableOpacity style={[styles.stageOption, { backgroundColor: "#e5e7eb" }]} onPress={() => setPick(null)}>
              <Text style={[styles.stageOptionText, { color: "#374151" }]}>取消</Text>
            </TouchableOpacity>
          </ScrollView>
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
  modalScroll: { maxHeight: 560 },
  modalBody: { backgroundColor: "#fff", borderRadius: 14, padding: 20 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 12 },
  stageOption: { borderWidth: 1, borderColor: "#d1d5db", borderRadius: 10, padding: 11, marginBottom: 8 },
  stageOptionOn: { backgroundColor: "#2563eb", borderColor: "#2563eb" },
  stageOptionText: { fontSize: 14, color: "#374151", textAlign: "center" },
  gateBox: { backgroundColor: "#fffbeb", borderWidth: 1, borderColor: "#fcd34d", borderRadius: 10, padding: 12, marginBottom: 8 },
  gateErr: { fontSize: 13, color: "#b45309", marginBottom: 8, lineHeight: 19 },
  fieldLabel: { fontSize: 12, color: "#6b7280", marginTop: 6, marginBottom: 4 },
  input: { backgroundColor: "#f5f6f8", borderRadius: 10, padding: 10, fontSize: 14 },
  optChip: { borderWidth: 1, borderColor: "#d1d5db", borderRadius: 8, paddingHorizontal: 12, paddingVertical: 6 },
  optChipOn: { backgroundColor: "#2563eb", borderColor: "#2563eb" },
  optChipText: { fontSize: 13, color: "#374151" },
  saveButton: { backgroundColor: "#2563eb", borderRadius: 10, padding: 12, marginTop: 4 },
});
