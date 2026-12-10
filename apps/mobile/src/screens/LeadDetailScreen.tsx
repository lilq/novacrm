/** 线索详情：卡片 + 立项（一个事务）+ 跟进提交/列表（出差场景核心：见客户→录线索→写跟进）。 */

import React, { useCallback, useState } from "react";
import { View, Text, ScrollView, StyleSheet, TextInput, TouchableOpacity, Alert, ActivityIndicator } from "react-native";
import { useFocusEffect, useNavigation } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface Lead {
  id: number; lead_unique_code: string; project_name: string; status: number;
  contact_name: string | null; contact_mobile_mask: string | null; intent_amount: string | null;
  tender_code: string | null; stale: boolean; last_time: string | null;
}
interface Activity { id: number; content: string | null; time: string }
const STATUS = ["待处理", "跟进中", "培育中", "已立项", "无效"];

export default function LeadDetailScreen(props: { route?: { params?: { id?: number } } }) {
  const id = props.route?.params?.id;
  const nav = useNavigation<{ goBack: () => void }>();
  const [lead, setLead] = useState<Lead | null>(null);
  const [acts, setActs] = useState<Activity[]>([]);
  const [follow, setFollow] = useState("");
  const [customerName, setCustomerName] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setLead(await apiGet<Lead>(`/leads/${id}`));
      setActs(await apiGet<Activity[]>(`/activities?activity_type=1&activity_type_id=${id}`));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [id]);

  useFocusEffect(useCallback(() => { load(); }, [load]));

  const addFollow = async () => {
    if (!follow.trim()) return;
    setBusy(true);
    try {
      await apiPost("/activities", { activity_type: 1, activity_type_id: id, content: follow.trim() });
      setFollow("");
      await load();
    } catch (e) {
      Alert.alert("提交失败", e instanceof Error ? e.message : "");
    } finally {
      setBusy(false);
    }
  };

  const establish = async () => {
    setBusy(true);
    try {
      await apiPost(`/leads/${id}/establish`, customerName ? { customer_name: customerName } : {});
      Alert.alert("立项成功", "已在一个事务内生成 客户 + 联系人 + 商机");
      await load();
    } catch (e) {
      Alert.alert("立项失败", e instanceof Error ? e.message : "");
    } finally {
      setBusy(false);
    }
  };

  // 阶段 4.1 动作对齐：web 的「转培育 / 标记无效 / 删除（进回收站）」在移动端此前缺失。
  // 状态 3=已立项只能经 /establish 立项事务置位，故与 web 同条件隐藏操作区。
  const setStatus = async (status: number) => {
    setBusy(true);
    try {
      await apiPost(`/leads/${id}/status`, { status });
      await load();
    } catch (e) {
      Alert.alert("状态更新失败", e instanceof Error ? e.message : "");
    } finally {
      setBusy(false);
    }
  };

  const remove = () => {
    Alert.alert("删除线索", "删除后进入回收站，30 天内可恢复。确认删除？", [
      { text: "取消", style: "cancel" },
      {
        text: "删除",
        style: "destructive",
        onPress: async () => {
          setBusy(true);
          try {
            await apiPost(`/leads/${id}/delete`, {});
            Alert.alert("已删除", "线索已移入回收站");
            nav.goBack();
          } catch (e) {
            Alert.alert("删除失败", e instanceof Error ? e.message : "");
          } finally {
            setBusy(false);
          }
        },
      },
    ]);
  };

  if (loading) return <ActivityIndicator style={{ marginTop: 40 }} />;
  if (error && !lead) return <EmptyState text={error} />;
  if (!lead) return <EmptyState text="线索不存在" />;

  return (
    <ScrollView style={styles.container} keyboardShouldPersistTaps="handled">
      <Text style={styles.title}>{lead.stale ? "● " : ""}{lead.project_name}</Text>
      <Text style={styles.code}>{lead.lead_unique_code} · {STATUS[lead.status]}</Text>
      <View style={styles.card}>
        <Row label="联系人" value={`${lead.contact_name ?? "-"} ${lead.contact_mobile_mask ?? ""}`} />
        <Row label="意向金额" value={lead.intent_amount ? `¥${Number(lead.intent_amount).toLocaleString()}` : "-"} />
        <Row label="招标编号" value={lead.tender_code ?? "-"} />
      </View>

      {lead.status !== 3 && lead.status !== 4 && (
        <View style={styles.card}>
          <Text style={styles.section}>立项（生成 客户+联系人+商机）</Text>
          <TextInput style={styles.input} placeholder="客户名称（默认=项目名）" value={customerName} onChangeText={setCustomerName} />
          <TouchableOpacity style={styles.button} onPress={establish} disabled={busy}>
            <Text style={styles.buttonText}>{busy ? "处理中…" : "确认立项"}</Text>
          </TouchableOpacity>
          <View style={{ flexDirection: "row", gap: 10 }}>
            <TouchableOpacity style={[styles.ghostBtn, { flex: 1 }]} onPress={() => setStatus(2)} disabled={busy}>
              <Text style={styles.ghostText}>转培育中</Text>
            </TouchableOpacity>
            <TouchableOpacity style={[styles.ghostBtn, { flex: 1, borderColor: colors.destructive }]}
              onPress={() => setStatus(4)} disabled={busy}>
              <Text style={[styles.ghostText, { color: colors.destructive }]}>标记无效</Text>
            </TouchableOpacity>
          </View>
          <TouchableOpacity style={[styles.ghostBtn, { borderColor: colors.destructive, marginTop: 10 }]}
            onPress={remove} disabled={busy}>
            <Text style={[styles.ghostText, { color: colors.destructive }]}>删除线索（进回收站）</Text>
          </TouchableOpacity>
        </View>
      )}

      <Text style={styles.section}>跟进记录</Text>
      <TextInput style={styles.input} placeholder="记录跟进内容…" value={follow} onChangeText={setFollow} multiline />
      <TouchableOpacity style={styles.button} onPress={addFollow} disabled={busy || !follow.trim()}>
        <Text style={styles.buttonText}>提交跟进</Text>
      </TouchableOpacity>
      {acts.map((a) => (
        <View key={a.id} style={styles.rowCard}>
          <Text style={styles.rowTitle}>{a.content}</Text>
          <Text style={styles.meta}>{a.time?.slice(0, 16).replace("T", " ")}</Text>
        </View>
      ))}
      {!acts.length && <EmptyState text="暂无跟进" />}
    </ScrollView>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <View style={{ flexDirection: "row", justifyContent: "space-between", paddingVertical: 4 }}>
      <Text style={styles.meta}>{label}</Text>
      <Text style={{ fontSize: 13 }}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, padding: 16, backgroundColor: extraColors.surfaceAlt },
  title: { fontSize: 18, fontWeight: "700" },
  code: { fontSize: 12, color: colors.mutedForeground, marginBottom: 12 },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 12 },
  section: { fontSize: 15, fontWeight: "600", marginVertical: 8 },
  input: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 10, fontSize: 14, textAlignVertical: "top" },
  button: { backgroundColor: colors.primary, borderRadius: 10, padding: 13, alignItems: "center", marginBottom: 10 },
  buttonText: { color: extraColors.white, fontWeight: "600" },
  ghostBtn: { borderWidth: 1, borderColor: colors.border, borderRadius: 8, paddingVertical: 9, alignItems: "center" },
  ghostText: { fontSize: 13, color: colors.foreground },
  rowCard: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 8 },
  rowTitle: { fontSize: 14 },
  meta: { fontSize: 12, color: colors.mutedForeground },
});
