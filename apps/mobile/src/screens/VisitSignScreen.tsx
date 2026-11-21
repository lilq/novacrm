/** 拜访签到（出差场景主场）：GPS 定位必填 + 关联客户/商机/线索 + 记录。 */

import React, { useCallback, useState } from "react";
import { View, Text, TextInput, TouchableOpacity, StyleSheet, ScrollView, Alert } from "react-native";
import { Picker } from "@react-native-picker/picker";
import { useFocusEffect } from "@react-navigation/native";
import Geolocation from "@react-native-community/geolocation";
import { apiGet, apiPost } from "../api/client";

const VISIT_TYPES = ["初访", "例行拜访", "技术交流", "商务谈判"];

export default function VisitSignScreen() {
  const [visits, setVisits] = useState<{ id: number; record_content: string | null; sign_lat: number | null; sign_lng: number | null; sign_time: string | null; location_text: string | null }[]>([]);
  const [customers, setCustomers] = useState<{ id: number; customer_name: string }[]>([]);
  const [opps, setOpps] = useState<{ id: number; project_name: string }[]>([]);
  const [leads, setLeads] = useState<{ id: number; project_name: string }[]>([]);
  const [loading, setLoading] = useState(false);
  const [form, setForm] = useState({ visit_type: 0, customer_id: "", opp_id: "", lead_id: "", record_content: "" });
  const [geo, setGeo] = useState<{ lat: number | null; lng: number | null; error: string | null; loading: boolean }>({ lat: null, lng: null, error: null, loading: false });

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setVisits(await apiGet("/visits?page_size=30"));
      setCustomers(await apiGet("/customers?page_size=200"));
      setOpps(await apiGet("/opportunities?page_size=200"));
      setLeads(await apiGet("/leads?page_size=200"));
    } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const locate = () => {
    setGeo({ lat: null, lng: null, error: null, loading: true });
    Geolocation.getCurrentPosition(
      (pos) => setGeo({ lat: pos.coords.latitude, lng: pos.coords.longitude, error: null, loading: false }),
      (err) => setGeo({ lat: null, lng: null, error: err.message || "定位失败", loading: false }),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 }
    );
  };

  const sign = async () => {
    if (geo.lat == null || geo.lng == null) {
      Alert.alert("未定位", "拜访真实性验证需要 GPS 定位——请先点「采集定位」");
      return;
    }
    if (!form.customer_id && !form.opp_id && !form.lead_id) {
      Alert.alert("缺关联对象", "拜访必须关联客户/商机/线索至少其一");
      return;
    }
    try {
      await apiPost("/visits", {
        visit_type: form.visit_type + 1,
        customer_id: form.customer_id || null,
        opp_id: form.opp_id || null,
        lead_id: form.lead_id || null,
        record_content: form.record_content || null,
        sign_lat: geo.lat,
        sign_lng: geo.lng,
        location_text: `${geo.lat!.toFixed(5)}, ${geo.lng!.toFixed(5)}`,
      });
      setForm({ visit_type: 0, customer_id: "", opp_id: "", lead_id: "", record_content: "" });
      Alert.alert("签到成功", `时间已自动记录 · 定位 ${geo.lat.toFixed(5)}, ${geo.lng.toFixed(5)}`);
      load();
    } catch (e) {
      Alert.alert("签到失败", e instanceof Error ? e.message : "");
    }
  };

  return (
    <ScrollView style={styles.container} keyboardShouldPersistTaps="handled">
      <Text style={styles.section}>拜访签到</Text>
      <TouchableOpacity style={styles.geoButton} onPress={locate}>
        <Text style={styles.geoText}>
          {geo.loading ? "定位中…" : geo.lat && geo.lng ? `✅ 定位成功：${geo.lat.toFixed(5)}, ${geo.lng.toFixed(5)}` : `📍 采集定位（必填）${geo.error ? `——${geo.error}` : ""}`}
        </Text>
      </TouchableOpacity>
      <Text style={styles.label}>拜访类型</Text>
      <View style={styles.typeRow}>
        {VISIT_TYPES.map((v, i) => (
          <TouchableOpacity key={v} style={[styles.typeChip, form.visit_type === i && styles.typeChipActive]} onPress={() => setForm({ ...form, visit_type: i })}>
            <Text style={{ fontSize: 12, color: form.visit_type === i ? "#fff" : "#374151" }}>{v}</Text>
          </TouchableOpacity>
        ))}
      </View>
      <Text style={styles.label}>关联客户（三选一）</Text>
      <View style={styles.pickerWrap}>
        <Picker selectedValue={form.customer_id} onValueChange={(v) => setForm({ ...form, customer_id: v, opp_id: "", lead_id: "" })}>
          <Picker.Item label="— 不关联 —" value="" />
          {customers.map((c) => <Picker.Item key={c.id} label={c.customer_name} value={String(c.id)} />)}
        </Picker>
      </View>
      <Text style={styles.label}>关联商机（三选一）</Text>
      <View style={styles.pickerWrap}>
        <Picker selectedValue={form.opp_id} onValueChange={(v) => setForm({ ...form, opp_id: v, customer_id: "", lead_id: "" })}>
          <Picker.Item label="— 不关联 —" value="" />
          {opps.map((o) => <Picker.Item key={o.id} label={o.project_name} value={String(o.id)} />)}
        </Picker>
      </View>
      <Text style={styles.label}>关联线索（三选一，出差初访）</Text>
      <View style={styles.pickerWrap}>
        <Picker selectedValue={form.lead_id} onValueChange={(v) => setForm({ ...form, lead_id: v, customer_id: "", opp_id: "" })}>
          <Picker.Item label="— 不关联 —" value="" />
          {leads.map((l) => <Picker.Item key={l.id} label={l.project_name} value={String(l.id)} />)}
        </Picker>
      </View>
      <Text style={styles.label}>拜访记录</Text>
      <TextInput style={[styles.input, { height: 80 }]} placeholder="做了什么、聊了什么…" value={form.record_content} onChangeText={(v) => setForm({ ...form, record_content: v })} multiline />
      <TouchableOpacity style={styles.signButton} onPress={sign}>
        <Text style={styles.signText}>确认签到（时间+定位自动记录）</Text>
      </TouchableOpacity>

      <Text style={styles.section}>我的拜访记录</Text>
      {visits.map((v) => (
        <View key={v.id} style={styles.rowCard}>
          <Text style={styles.rowTitle}>{v.record_content ?? "（无记录内容）"}</Text>
          <Text style={styles.meta}>
            {v.sign_time?.slice(0, 16).replace("T", " ")} · {v.location_text ?? (v.sign_lat != null ? `${v.sign_lat.toFixed(3)}, ${v.sign_lng?.toFixed(3)}` : "无定位")}
          </Text>
        </View>
      ))}
      {!visits.length && <Text style={styles.empty}>暂无拜访记录</Text>}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, padding: 16, backgroundColor: "#f5f6f8" },
  section: { fontSize: 16, fontWeight: "600", marginVertical: 10 },
  geoButton: { backgroundColor: "#eff6ff", borderRadius: 10, padding: 14, marginBottom: 10, borderWidth: 1, borderColor: "#bfdbfe" },
  geoText: { fontSize: 13, color: "#1d4ed8" },
  label: { fontSize: 12, color: "#6b7280", marginTop: 4, marginBottom: 4 },
  typeRow: { flexDirection: "row", gap: 8, marginBottom: 8 },
  typeChip: { borderWidth: 1, borderColor: "#d1d5db", borderRadius: 14, paddingHorizontal: 12, paddingVertical: 6 },
  typeChipActive: { backgroundColor: "#2563eb", borderColor: "#2563eb" },
  pickerWrap: { backgroundColor: "#fff", borderRadius: 10, marginBottom: 8, borderWidth: 1, borderColor: "#e5e7eb" },
  input: { backgroundColor: "#fff", borderRadius: 10, padding: 12, marginBottom: 10, fontSize: 14 },
  signButton: { backgroundColor: "#16a34a", borderRadius: 10, padding: 14, alignItems: "center", marginVertical: 10 },
  signText: { color: "#fff", fontWeight: "600" },
  rowCard: { backgroundColor: "#fff", borderRadius: 10, padding: 12, marginBottom: 8 },
  rowTitle: { fontSize: 14 },
  meta: { fontSize: 12, color: "#6b7280", marginTop: 4 },
  empty: { fontSize: 13, color: "#9ca3af", textAlign: "center", padding: 24 },
});
