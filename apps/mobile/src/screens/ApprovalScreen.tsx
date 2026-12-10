/** 审批中心（P18，双端 1:1；APP I5 增量「审批中心（待我审批/我发起）+ 卡片撤销」）：
 * 待我审批 → 同意/拒绝（拒绝必填理由）；我发起 → 状态跟踪 + 撤回。 */
import React, { useCallback, useState } from "react";
import { View, Text, FlatList, StyleSheet, TouchableOpacity, RefreshControl, TextInput, Modal, Alert } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { apiGet, apiPost, ApiError } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface TodoItem {
  task_id: string; instance_id: string; biz_type: string;
  biz: { name?: string; money?: number; check_status?: number };
  submitter_id: string; submitter_name?: string; due_at: string | null; time: string;
}
interface MineItem {
  instance_id: string; biz_type: string; status: number;
  biz: { name?: string; money?: number }; time: string;
}
const BIZ_LABEL: Record<string, string> = { contract: "合同", receivables: "回款", contract_void: "合同作废" };
const INST_STATUS: Record<number, string> = { 0: "进行中", 1: "已通过", 2: "已拒绝", 3: "已撤回" };

export default function ApprovalScreen() {
  const [tab, setTab] = useState<"todo" | "mine">("todo");
  const [todo, setTodo] = useState<TodoItem[]>([]);
  const [mine, setMine] = useState<MineItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [rejecting, setRejecting] = useState<TodoItem | null>(null);
  const [comment, setComment] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setTodo(await apiGet<TodoItem[]>("/approvals/todo"));
      setMine(await apiGet<MineItem[]>("/approvals/mine"));
    } catch (e) {
      Alert.alert("加载失败", e instanceof ApiError ? e.message : "请重试");
    } finally {
      setLoading(false);
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const money = (n?: number) => (n != null ? `${n.toLocaleString()} 元` : "");
  const refresh = () => { load(); };

  const approve = async (t: TodoItem) => {
    setBusy(true);
    try {
      await apiPost(`/approvals/${t.instance_id}/decide`, { decision: "approve" });
      Alert.alert("已同意", `${BIZ_LABEL[t.biz_type] ?? t.biz_type}审批通过`);
      refresh();
    } catch (e) {
      Alert.alert("操作失败", e instanceof ApiError ? e.message : "请重试");
    } finally {
      setBusy(false);
    }
  };
  const doReject = async () => {
    if (!rejecting) return;
    if (comment.trim().length < 2) { Alert.alert("提示", "拒绝必须附理由"); return; }
    setBusy(true);
    try {
      await apiPost(`/approvals/${rejecting.instance_id}/decide`, { decision: "reject", comment: comment.trim() });
      setRejecting(null); setComment("");
      Alert.alert("已拒绝", "审批单已拒绝");
      refresh();
    } catch (e) {
      Alert.alert("操作失败", e instanceof ApiError ? e.message : "请重试");
    } finally {
      setBusy(false);
    }
  };
  const withdraw = async (instanceId: string) => {
    setBusy(true);
    try {
      await apiPost(`/approvals/${instanceId}/withdraw`);
      Alert.alert("已撤回");
      refresh();
    } catch (e) {
      Alert.alert("撤回失败", e instanceof ApiError ? e.message : "请重试");
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={{ flex: 1 }}>
      <View style={styles.tabs}>
        <TouchableOpacity testID="approval-tab-todo" style={[styles.tab, tab === "todo" && styles.tabOn]} onPress={() => setTab("todo")}>
          <Text style={[styles.tabText, tab === "todo" && styles.tabTextOn]}>待我审批（{todo.length}）</Text>
        </TouchableOpacity>
        <TouchableOpacity testID="approval-tab-mine" style={[styles.tab, tab === "mine" && styles.tabOn]} onPress={() => setTab("mine")}>
          <Text style={[styles.tabText, tab === "mine" && styles.tabTextOn]}>我发起（{mine.length}）</Text>
        </TouchableOpacity>
      </View>
      <FlatList
        data={tab === "todo" ? todo : (mine as unknown as TodoItem[])}
        keyExtractor={(i) => (tab === "todo" ? (i as TodoItem).task_id : (i as unknown as MineItem).instance_id)}
        contentContainerStyle={{ padding: 16 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        renderItem={({ item }) => {
          if (tab === "todo") {
            const t = item as TodoItem;
            return (
              <View style={styles.card}>
                <Text style={styles.cardTitle}>{BIZ_LABEL[t.biz_type] ?? t.biz_type}{t.biz.name ? ` · ${t.biz.name}` : ""}{money(t.biz.money) && ` · ${money(t.biz.money)}`}</Text>
                <Text style={styles.meta}>发起人 {t.submitter_name ?? `#${t.submitter_id}`} · {t.time?.slice(0, 16).replace("T", " ")} 提交{t.due_at ? " · 有 SLA" : ""}</Text>
                <View style={{ flexDirection: "row", gap: 10, marginTop: 10 }}>
                  <TouchableOpacity style={[styles.btn, { backgroundColor: extraColors.successSolid, flex: 1 }]} onPress={() => approve(t)} disabled={busy}>
                    <Text style={styles.btnText}>同意</Text>
                  </TouchableOpacity>
                  <TouchableOpacity style={[styles.btn, { backgroundColor: colors.destructive, flex: 1 }]}
                    onPress={() => { setRejecting(t); setComment(""); }} disabled={busy}>
                    <Text style={styles.btnText}>拒绝</Text>
                  </TouchableOpacity>
                </View>
              </View>
            );
          }
          const m = item as unknown as MineItem;
          return (
            <View style={styles.card}>
              <View style={{ flexDirection: "row", alignItems: "center" }}>
                <Text style={styles.cardTitle}>{BIZ_LABEL[m.biz_type] ?? m.biz_type}{m.biz.name ? ` · ${m.biz.name}` : ""}{money(m.biz.money) && ` · ${money(m.biz.money)}`}</Text>
                <Text style={[styles.stateBadge, { color: m.status === 1 ? extraColors.successSolid : m.status === 2 ? colors.destructive : m.status === 3 ? extraColors.subtle : colors.primary, marginLeft: "auto" }]}>
                  {INST_STATUS[m.status] ?? m.status}
                </Text>
              </View>
              <Text style={styles.meta}>{m.time?.slice(0, 16).replace("T", " ")}</Text>
              {m.status === 0 && (
                <TouchableOpacity style={[styles.btn, { backgroundColor: extraColors.hairline, marginTop: 10 }]} onPress={() => withdraw(m.instance_id)} disabled={busy}>
                  <Text style={{ color: extraColors.foregroundSoft, fontSize: 13, textAlign: "center" }}>撤回</Text>
                </TouchableOpacity>
              )}
            </View>
          );
        }}
        ListEmptyComponent={<EmptyState text={tab === "todo" ? "暂无待审批单据" : "暂无发起记录（合同/回款提交审批后在这里跟踪）"} />}
      />

      <Modal visible={!!rejecting} transparent animationType="slide" onRequestClose={() => setRejecting(null)}>
        <View style={styles.modalMask}>
          <View style={styles.modalBody}>
            <Text style={styles.modalTitle}>拒绝审批（必须附理由）</Text>
            <TextInput style={[styles.input, { height: 90 }]} multiline
              placeholder="拒绝理由：金额不符 / 材料缺失…" value={comment} onChangeText={setComment} />
            <View style={{ flexDirection: "row", gap: 10 }}>
              <TouchableOpacity style={[styles.btn, { flex: 1, backgroundColor: extraColors.hairline }]} onPress={() => setRejecting(null)}>
                <Text style={{ textAlign: "center", color: extraColors.foregroundSoft }}>取消</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.btn, { flex: 1, backgroundColor: colors.destructive }]} onPress={doReject} disabled={busy}>
                <Text style={styles.btnText}>确认拒绝</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  tabs: { flexDirection: "row", padding: 10, gap: 6 },
  tab: { flex: 1, borderWidth: 1, borderColor: colors.border, borderRadius: 8, paddingVertical: 8, alignItems: "center" },
  tabOn: { backgroundColor: colors.primary, borderColor: colors.primary },
  tabText: { fontSize: 13, color: extraColors.foregroundSoft },
  tabTextOn: { color: extraColors.white, fontWeight: "600" },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 10 },
  cardTitle: { fontSize: 14, fontWeight: "600" },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 3 },
  btn: { borderRadius: 8, paddingVertical: 9, alignItems: "center" },
  btnText: { color: extraColors.white, fontSize: 13, fontWeight: "600", textAlign: "center" },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 24 },
  modalBody: { backgroundColor: extraColors.white, borderRadius: 14, padding: 20 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 12 },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 12, marginBottom: 12, fontSize: 14 },
  stateBadge: { fontSize: 11, fontWeight: "600" },
});
