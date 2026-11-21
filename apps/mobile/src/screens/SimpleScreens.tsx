/** 线索列表（+新建）/ 客户 360（只读，客户由立项生成）/ 任务（+新建/完成） / Inbox（只读骨架）。 */

import React, { useCallback, useState } from "react";
import { View, Text, FlatList, StyleSheet, RefreshControl, TextInput, TouchableOpacity, Modal, Alert } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet, apiPost } from "../api/client";

const STATUS = ["待处理", "跟进中", "培育中", "已立项", "无效"];

export function LeadsScreen({ navigation }: { navigation: { navigate: (s: string, p?: object) => void } }) {
  const [leads, setLeads] = useState<{ id: number; project_name: string; status: number; stale: boolean; contact_mobile_mask: string | null }[]>([]);
  const [loading, setLoading] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try { setLeads(await apiGet("/leads?page_size=30")); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  return (
    <View style={{ flex: 1 }}>
      <FlatList
        data={leads}
        keyExtractor={(i) => String(i.id)}
        contentContainerStyle={{ padding: 16 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        renderItem={({ item }) => (
          <TouchableOpacity style={styles.row} onPress={() => navigation.navigate("LeadDetail", { id: item.id })}>
            <Text style={styles.rowTitle}>{item.stale ? "● " : ""}{item.project_name}</Text>
            <Text style={styles.meta}>{STATUS[item.status]}</Text>
          </TouchableOpacity>
        )}
      />
      <TouchableOpacity style={styles.fab} onPress={() => setShowNew(true)}>
        <Text style={{ color: "#fff", fontSize: 24 }}>＋</Text>
      </TouchableOpacity>
      <NewLeadModal visible={showNew} onClose={() => setShowNew(false)} onCreated={() => { setShowNew(false); load(); }} />
    </View>
  );
}

function NewLeadModal({ visible, onClose, onCreated }: { visible: boolean; onClose: () => void; onCreated: () => void }) {
  const [form, setForm] = useState({ project_name: "", contact_name: "", contact_mobile: "", tender_code: "", intent_amount: "" });
  const [busy, setBusy] = useState(false);
  const create = async () => {
    if (!form.project_name.trim()) return;
    setBusy(true);
    try {
      await apiPost("/leads", { ...form, intent_amount: form.intent_amount ? Number(form.intent_amount) : null });
      setForm({ project_name: "", contact_name: "", contact_mobile: "", tender_code: "", intent_amount: "" });
      onCreated();
    } catch (e) {
      Alert.alert("创建失败", e instanceof Error ? e.message : "");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <View style={styles.modalMask}>
        <View style={styles.modalBody}>
          <Text style={styles.modalTitle}>新建线索</Text>
          <TextInput style={styles.input} placeholder="项目名称 *" value={form.project_name} onChangeText={(v) => setForm({ ...form, project_name: v })} />
          <TextInput style={styles.input} placeholder="联系人" value={form.contact_name} onChangeText={(v) => setForm({ ...form, contact_name: v })} />
          <TextInput style={styles.input} placeholder="联系手机号（加密存储）" keyboardType="phone-pad" value={form.contact_mobile} onChangeText={(v) => setForm({ ...form, contact_mobile: v })} />
          <TextInput style={styles.input} placeholder="招标编号" value={form.tender_code} onChangeText={(v) => setForm({ ...form, tender_code: v })} />
          <TextInput style={styles.input} placeholder="意向金额（元）" keyboardType="number-pad" value={form.intent_amount} onChangeText={(v) => setForm({ ...form, intent_amount: v })} />
          <View style={{ flexDirection: "row", gap: 10 }}>
            <TouchableOpacity style={[styles.button, { flex: 1, backgroundColor: "#e5e7eb" }]} onPress={onClose}>
              <Text style={{ textAlign: "center" }}>取消</Text>
            </TouchableOpacity>
            <TouchableOpacity style={[styles.button, { flex: 1 }]} onPress={create} disabled={busy || !form.project_name}>
              <Text style={styles.buttonText}>{busy ? "创建中…" : "创建"}</Text>
            </TouchableOpacity>
          </View>
        </View>
      </View>
    </Modal>
  );
}

export function Customer360Screen() {
  const [customers, setCustomers] = useState<{ id: number; customer_name: string; customer_code: string; mobile_mask: string | null }[]>([]);
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try { setCustomers(await apiGet("/customers?page_size=30")); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  return (
    <View style={{ flex: 1 }}>
      <FlatList
        data={customers}
        keyExtractor={(i) => String(i.id)}
        contentContainerStyle={{ padding: 16 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        renderItem={({ item }) => (
          <View style={styles.row}>
            <View style={{ flex: 1 }}>
              <Text style={styles.rowTitle}>{item.customer_name}</Text>
              <Text style={styles.meta}>{item.customer_code}</Text>
            </View>
            <Text style={styles.meta}>{item.mobile_mask ?? ""}</Text>
          </View>
        )}
      />
      <Text style={styles.hint}>客户由线索立项生成（双端 1:1 口径：不直接新增客户）</Text>
    </View>
  );
}

export function TasksScreen() {
  const [tasks, setTasks] = useState<{ id: number; title: string; status: number; deadline: string | null }[]>([]);
  const [loading, setLoading] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [title, setTitle] = useState("");
  const [deadline, setDeadline] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try { setTasks(await apiGet("/tasks?page_size=30")); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const st = ["待办", "完成", "逾期"];
  const complete = async (id: number) => {
    try { await apiPost(`/tasks/${id}/complete`, {}); await load(); } catch (e) { Alert.alert("操作失败", e instanceof Error ? e.message : ""); }
  };
  const create = async () => {
    if (!title.trim()) return;
    setBusy(true);
    try {
      await apiPost("/tasks", { title: title.trim(), deadline: deadline ? new Date(deadline).toISOString() : null });
      setTitle(""); setDeadline(""); setShowNew(false); await load();
    } catch (e) { Alert.alert("创建失败", e instanceof Error ? e.message : ""); } finally { setBusy(false); }
  };
  return (
    <View style={{ flex: 1 }}>
      <FlatList
        data={tasks}
        keyExtractor={(i) => String(i.id)}
        contentContainerStyle={{ padding: 16 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        renderItem={({ item }) => (
          <View style={styles.row}>
            <View style={{ flex: 1, paddingRight: 8 }}>
              <Text style={[styles.rowTitle, item.status === 1 && { color: "#9ca3af" }]}>{item.title}</Text>
              <Text style={[styles.meta, item.status === 2 && { color: "#dc2626" }]}>
                {st[item.status]} · {item.deadline?.slice(0, 10) ?? "无期限"}
              </Text>
            </View>
            {item.status !== 1 && (
              <TouchableOpacity style={styles.miniButton} onPress={() => complete(item.id)}>
                <Text style={{ color: "#2563eb" }}>完成</Text>
              </TouchableOpacity>
            )}
          </View>
        )}
      />
      <TouchableOpacity style={styles.fab} onPress={() => setShowNew(true)}>
        <Text style={{ color: "#fff", fontSize: 24 }}>＋</Text>
      </TouchableOpacity>
      <Modal visible={showNew} transparent animationType="slide" onRequestClose={() => setShowNew(false)}>
        <View style={styles.modalMask}>
          <View style={styles.modalBody}>
            <Text style={styles.modalTitle}>新建任务</Text>
            <TextInput style={styles.input} placeholder="任务标题 *" value={title} onChangeText={setTitle} />
            <TextInput style={styles.input} placeholder="期限（YYYY-MM-DD HH:MM，可空）" value={deadline} onChangeText={setDeadline} />
            <View style={{ flexDirection: "row", gap: 10 }}>
              <TouchableOpacity style={[styles.button, { flex: 1, backgroundColor: "#e5e7eb" }]} onPress={() => setShowNew(false)}>
                <Text style={{ textAlign: "center" }}>取消</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.button, { flex: 1 }]} onPress={create} disabled={busy || !title}>
                <Text style={styles.buttonText}>{busy ? "创建中…" : "创建"}</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

export function InboxScreen() {
  const [todos, setTodos] = useState<{ id: number; title: string; overdue: boolean; deadline: string | null }[]>([]);
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try { setTodos(await apiGet("/inbox/todos")); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  return (
    <FlatList
      data={todos}
      keyExtractor={(i) => String(i.id)}
      contentContainerStyle={{ padding: 16 }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
      renderItem={({ item }) => (
        <View style={styles.row}>
          <Text style={styles.rowTitle}>{item.overdue ? "⚠ " : ""}{item.title}</Text>
          <Text style={styles.meta}>{item.deadline?.slice(0, 10) ?? "无期限"}</Text>
        </View>
      )}
      ListEmptyComponent={<Text style={styles.empty}>🎉 没有待办</Text>}
    />
  );
}

const styles = StyleSheet.create({
  row: { backgroundColor: "#fff", borderRadius: 10, padding: 12, marginBottom: 8, flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  rowTitle: { fontSize: 14, flexShrink: 1, marginRight: 8 },
  meta: { fontSize: 12, color: "#6b7280" },
  empty: { fontSize: 13, color: "#9ca3af", textAlign: "center", padding: 24 },
  hint: { fontSize: 12, color: "#9ca3af", textAlign: "center", padding: 12 },
  fab: { position: "absolute", right: 20, bottom: 24, width: 52, height: 52, borderRadius: 26, backgroundColor: "#2563eb", alignItems: "center", justifyContent: "center", elevation: 4 },
  miniButton: { borderWidth: 1, borderColor: "#2563eb", borderRadius: 8, paddingHorizontal: 10, paddingVertical: 4 },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 24 },
  modalBody: { backgroundColor: "#fff", borderRadius: 14, padding: 20 },
  modalTitle: { fontSize: 16, fontWeight: "600", marginBottom: 12 },
  input: { backgroundColor: "#f5f6f8", borderRadius: 10, padding: 12, marginBottom: 10, fontSize: 14 },
  button: { backgroundColor: "#2563eb", borderRadius: 10, padding: 13, alignItems: "center" },
  buttonText: { color: "#fff", fontWeight: "600" },
});
