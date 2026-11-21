/** 线索列表 + 详情 + 客户 360 + 任务 + Inbox（I0 只读骨架，单文件承载简页面）。 */

import React, { useCallback, useState } from "react";
import { View, Text, FlatList, StyleSheet, RefreshControl, ScrollView } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet } from "../api/client";

const STATUS = ["待处理", "跟进中", "培育中", "已立项", "无效"];

function ListSkeleton({ data, render }: { data: unknown[]; render: (item: never) => React.ReactElement }) {
  if (!data.length) return <Text style={styles.empty}>暂无数据</Text>;
  return (
    <FlatList
      data={data}
      keyExtractor={(i, idx) => String(idx)}
      renderItem={({ item }) => render(item as never)}
      contentContainerStyle={{ padding: 16 }}
      refreshControl={<RefreshControl refreshing={false} onRefresh={() => {}} />}
    />
  );
}

export function LeadsScreen() {
  const [leads, setLeads] = useState<{ id: number; project_name: string; status: number; stale: boolean; contact_mobile_mask: string | null }[]>([]);
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try { setLeads(await apiGet("/leads?page_size=30")); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  return (
    <FlatList
      data={leads}
      keyExtractor={(i) => String(i.id)}
      contentContainerStyle={{ padding: 16 }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
      renderItem={({ item }) => (
        <View style={styles.row}>
          <Text style={styles.rowTitle}>{item.stale ? "● " : ""}{item.project_name}</Text>
          <Text style={styles.meta}>{STATUS[item.status]}</Text>
        </View>
      )}
    />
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
      ListEmptyComponent={<Text style={styles.empty}>暂无客户（线索立项后生成）</Text>}
    />
  );
}

export function TasksScreen() {
  const [tasks, setTasks] = useState<{ id: number; title: string; status: number; deadline: string | null }[]>([]);
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try { setTasks(await apiGet("/tasks?page_size=30")); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const st = ["待办", "完成", "逾期"];
  return (
    <FlatList
      data={tasks}
      keyExtractor={(i) => String(i.id)}
      contentContainerStyle={{ padding: 16 }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
      renderItem={({ item }) => (
        <View style={styles.row}>
          <Text style={[styles.rowTitle, item.status === 1 && { color: "#9ca3af" }]}>{item.title}</Text>
          <Text style={[styles.meta, item.status === 2 && { color: "#dc2626" }]}>
            {st[item.status]} · {item.deadline?.slice(0, 10) ?? "无期限"}
          </Text>
        </View>
      )}
      ListEmptyComponent={<Text style={styles.empty}>暂无任务</Text>}
    />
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
  row: { backgroundColor: "#fff", borderRadius: 10, padding: 12, marginBottom: 8, flexDirection: "row", justifyContent: "space-between" },
  rowTitle: { fontSize: 14, flexShrink: 1, marginRight: 8 },
  meta: { fontSize: 12, color: "#6b7280" },
  empty: { fontSize: 13, color: "#9ca3af", textAlign: "center", padding: 24 },
});
