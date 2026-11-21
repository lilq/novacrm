/** 工作台（只读骨架：待办 + 线索概览）。 */

import React from "react";
import { View, Text, FlatList, StyleSheet, RefreshControl } from "react-native";
import { useState, useCallback } from "react";
import { TouchableOpacity } from "react-native";
import { apiGet } from "../api/client";

interface Todo { id: number; title: string; deadline: string | null; overdue: boolean }
interface Lead { id: number; project_name: string; status: number; stale: boolean }

const STATUS = ["待处理", "跟进中", "培育中", "已立项", "无效"];

export default function WorkbenchScreen({ navigation }: { navigation: { navigate: (s: string, p?: object) => void } }) {
  const [todos, setTodos] = React.useState<Todo[]>([]);
  const [leads, setLeads] = React.useState<Lead[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setTodos(await apiGet<Todo[]>("/inbox/todos"));
      setLeads(await apiGet<Lead[]>("/leads?page_size=5"));
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  return (
    <FlatList
      data={leads}
      keyExtractor={(i) => String(i.id)}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
      contentContainerStyle={styles.container}
      ListHeaderComponent={
        <View>
          <TouchableOpacity style={styles.aiButton} onPress={() => navigation.navigate("AiCapture")}>
            <Text style={styles.aiButtonText}>🤖 AI 录入（说一遍拜访经过 → 自动生成线索）</Text>
          </TouchableOpacity>
          {error && <Text style={styles.error}>{error}</Text>}
          <Text style={styles.section}>我的待办</Text>
          {todos.slice(0, 5).map((t) => (
            <View key={t.id} style={styles.row}>
              <Text style={styles.rowTitle}>{t.overdue ? "⚠ " : ""}{t.title}</Text>
              <Text style={styles.meta}>{t.deadline?.slice(0, 10) ?? "无期限"}</Text>
            </View>
          ))}
          {!todos.length && <Text style={styles.empty}>暂无待办</Text>}
          <Text style={styles.section}>最近线索</Text>
        </View>
      }
      renderItem={({ item }) => (
        <View style={styles.row}>
          <Text style={styles.rowTitle}>{item.stale ? "● " : ""}{item.project_name}</Text>
          <Text style={styles.meta}>{STATUS[item.status]}</Text>
        </View>
      )}
      ListEmptyComponent={<Text style={styles.empty}>暂无线索</Text>}
    />
  );
}

const styles = StyleSheet.create({
  container: { padding: 16, backgroundColor: "#f5f6f8" },
  aiButton: { backgroundColor: "#2563eb", borderRadius: 12, padding: 14, marginBottom: 12 },
  aiButtonText: { color: "#fff", fontSize: 14, fontWeight: "600", textAlign: "center" },
  section: { fontSize: 16, fontWeight: "600", marginTop: 12, marginBottom: 8 },
  row: { backgroundColor: "#fff", borderRadius: 10, padding: 12, marginBottom: 8, flexDirection: "row", justifyContent: "space-between" },
  rowTitle: { fontSize: 14, flex: 1, marginRight: 8 },
  meta: { fontSize: 12, color: "#6b7280" },
  empty: { fontSize: 13, color: "#9ca3af", textAlign: "center", padding: 12 },
  error: { color: "#dc2626", fontSize: 12, backgroundColor: "#fef2f2", padding: 8, borderRadius: 8 },
});
