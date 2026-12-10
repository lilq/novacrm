/** 拜访（业务流）：①创建拜访计划 → ②到场打卡（GPS 必填 + 记录）→ 签到与跟进合一存储。 */

import React, { useCallback, useState } from "react";
import { View, Text, TextInput, TouchableOpacity, StyleSheet, ScrollView, Alert, Platform } from "react-native";
import { Picker } from "@react-native-picker/picker";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import Geolocation from "@react-native-community/geolocation";
import DateTimePicker, { DateTimePickerAndroid } from "@react-native-community/datetimepicker";
import { apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

const VISIT_TYPES = ["初访", "例行拜访", "技术交流", "商务谈判"];
const STATUS = ["计划中", "已完成", "已取消"];

interface Visit {
  id: number; customer_id: number | null; opp_id: number | null; lead_id: number | null;
  visit_type: number; status: number; plan_time: string | null; purpose: string | null;
  sign_lat: number | null; sign_lng: number | null; sign_time: string | null;
  location_text: string | null; record_content: string | null; creator_name: string | null;
}

export default function VisitSignScreen() {
  const [visits, setVisits] = useState<Visit[]>([]);
  const [customers, setCustomers] = useState<{ id: number; customer_name: string }[]>([]);
  const [opps, setOpps] = useState<{ id: number; project_name: string }[]>([]);
  const [leads, setLeads] = useState<{ id: number; project_name: string }[]>([]);
  const [tab, setTab] = useState<0 | 1>(0);
  const [loading, setLoading] = useState(false);
  const [showPlan, setShowPlan] = useState(false);
  const [signing, setSigning] = useState<Visit | null>(null);
  const [form, setForm] = useState({ visit_type: 0, customer_id: "", opp_id: "", lead_id: "", plan_time: "", purpose: "" });
  const [signForm, setSignForm] = useState({ record_content: "", location_text: "" });
  const [geo, setGeo] = useState<{ lat: number | null; lng: number | null; error: string | null; loading: boolean }>({ lat: null, lng: null, error: null, loading: false });

  const [showIosPicker, setShowIosPicker] = useState(false);

  // Android 命令式两步（date → time）；iOS 组件式 mode=datetime 合并选择（跨平台兼容）
  const openPlanDatePicker = () => {
    if (Platform.OS === "ios") {
      setShowIosPicker(true);
      return;
    }
    const current = form.plan_time ? new Date(form.plan_time) : new Date();
    DateTimePickerAndroid.open({
      value: current,
      mode: "date",
      onChange: (_e, d) => {
        if (!d) return;
        DateTimePickerAndroid.open({
          value: d,
          mode: "time",
          is24Hour: true,
          onChange: (_e2, t) => {
            if (!t) return;
            const combined = new Date(d);
            combined.setHours(t.getHours(), t.getMinutes(), 0, 0);
            setForm({ ...form, plan_time: combined.toISOString() });
          },
        });
      },
    });
  };

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setVisits(await apiGet(`/visits?status=${tab}&page_size=50`));
      setCustomers(await apiGet("/customers?page_size=200"));
      setOpps(await apiGet("/opportunities?page_size=200"));
      setLeads(await apiGet("/leads?page_size=200"));
    } finally { setLoading(false); }
  }, [tab]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const locate = () => {
    setGeo({ lat: null, lng: null, error: null, loading: true });
    Geolocation.getCurrentPosition(
      (pos) => setGeo({ lat: pos.coords.latitude, lng: pos.coords.longitude, error: null, loading: false }),
      (err) => setGeo({ lat: null, lng: null, error: err.message || "定位失败", loading: false }),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 }
    );
  };

  const createPlan = async () => {
    if (!form.plan_time) { Alert.alert("提示", "计划拜访时间必填"); return; }
    if (!form.customer_id && !form.opp_id && !form.lead_id) { Alert.alert("提示", "拜访计划必须关联客户/商机/线索至少其一"); return; }
    try {
      await apiPost("/visits", {
        visit_type: form.visit_type + 1,
        customer_id: form.customer_id || null,
        opp_id: form.opp_id || null,
        lead_id: form.lead_id || null,
        plan_time: form.plan_time,
        purpose: form.purpose || null,
      });
      setForm({ visit_type: 0, customer_id: "", opp_id: "", lead_id: "", plan_time: "", purpose: "" });
      setShowPlan(false);
      setTab(0);
      load();
    } catch (e) { Alert.alert("创建失败", e instanceof Error ? e.message : ""); }
  };

  const signin = async () => {
    if (geo.lat == null || geo.lng == null) { Alert.alert("未定位", "拜访真实性验证需要 GPS——请先点「采集定位」"); return; }
    if (!signForm.record_content.trim()) { Alert.alert("提示", "请填写拜访记录（做了什么）"); return; }
    try {
      await apiPost(`/visits/${signing!.id}/signin`, {
        sign_lat: geo.lat, sign_lng: geo.lng,
        location_text: signForm.location_text || `${geo.lat.toFixed(5)}, ${geo.lng.toFixed(5)}`,
        record_content: signForm.record_content.trim(),
      });
      setSigning(null);
      setTab(1);
      Alert.alert("打卡成功", "时间 + GPS 定位 + 拜访记录已一并存储，并同步到客户/项目时间线");
      load();
    } catch (e) { Alert.alert("打卡失败", e instanceof Error ? e.message : ""); }
  };

  return (
    <View style={{ flex: 1 }}>
      <View style={{ flexDirection: "row", padding: 12, gap: 8 }}>
        <TouchableOpacity style={[styles.tabChip, tab === 0 && styles.tabChipActive]} onPress={() => setTab(0)}>
          <Text style={{ fontSize: 13, color: tab === 0 ? extraColors.white : extraColors.foregroundSoft }}>我的计划</Text>
        </TouchableOpacity>
        <TouchableOpacity style={[styles.tabChip, tab === 1 && styles.tabChipActive]} onPress={() => setTab(1)}>
          <Text style={{ fontSize: 13, color: tab === 1 ? extraColors.white : extraColors.foregroundSoft }}>已完成拜访</Text>
        </TouchableOpacity>
      </View>

      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 16 }}>
        {tab === 0 && (
          <TouchableOpacity style={styles.planButton} onPress={() => { setShowPlan(true); }}>
            <Text style={styles.planButtonText}>+ 新建拜访计划（先计划，后打卡）</Text>
          </TouchableOpacity>
        )}

        {visits.map((v) => (
          <View key={v.id} style={styles.rowCard}>
            <Text style={styles.rowTitle}>{VISIT_TYPES[v.visit_type - 1]} · {STATUS[v.status]}</Text>
            <Text style={styles.meta}>
              {v.status === 0 ? `计划时间：${v.plan_time ? v.plan_time.slice(0, 16).replace("T", " ") : "待定"}` : `签到：${v.sign_time ? v.sign_time.slice(0, 16).replace("T", " ") : "-"}`}
            </Text>
            <Text style={styles.rowContent}>{v.purpose ?? "-"}</Text>
            {v.status === 1 && (
              <>
                <Text style={styles.geoText}>📍 {v.location_text ?? `${v.sign_lat?.toFixed(3)}, ${v.sign_lng?.toFixed(3)}`}</Text>
                <Text style={styles.rowContent}>{v.record_content}</Text>
              </>
            )}
            {v.status === 0 && (
              <TouchableOpacity style={styles.signButton} onPress={() => { setSigning(v); setSignForm({ record_content: "", location_text: "" }); locate(); }}>
                <Text style={styles.signText}>📍 去打卡（GPS + 跟进记录）</Text>
              </TouchableOpacity>
            )}
          </View>
        ))}
        {!visits.length && (
          <EmptyState text={tab === 0 ? "暂无拜访计划——点上方按钮创建（业务流：先计划 → 到场打卡 → 记录合一）" : "暂无已完成拜访"} />
        )}
      </ScrollView>

      {showPlan && (
        <View style={styles.modalMask}>
          <ScrollView style={styles.modalScroll} contentContainerStyle={styles.modalBody}>
            <Text style={styles.modalTitle}>新建拜访计划（① 先计划）</Text>
            <Text style={styles.label}>拜访类型</Text>
            <View style={styles.pickerWrap}>
              <Picker selectedValue={String(form.visit_type)} onValueChange={(v: string) => setForm({ ...form, visit_type: Number(v) })}>
                {VISIT_TYPES.map((v, i) => <Picker.Item key={v} label={v} value={String(i)} />)}
              </Picker>
            </View>
            <Text style={styles.label}>关联客户（三选一）</Text>
            <View style={styles.pickerWrap}>
              <Picker selectedValue={form.customer_id} onValueChange={(v: string) => setForm({ ...form, customer_id: v })}>
                <Picker.Item label="— 不关联 —" value="" />
                {customers.map((c) => <Picker.Item key={c.id} label={c.customer_name} value={String(c.id)} />)}
              </Picker>
            </View>
            <Text style={styles.label}>关联商机（有项目时选）</Text>
            <View style={styles.pickerWrap}>
              <Picker selectedValue={form.opp_id} onValueChange={(v: string) => setForm({ ...form, opp_id: v })}>
                <Picker.Item label="— 不关联 —" value="" />
                {opps.map((o) => <Picker.Item key={o.id} label={o.project_name} value={String(o.id)} />)}
              </Picker>
            </View>
            <Text style={styles.label}>关联线索（出差初访）</Text>
            <View style={styles.pickerWrap}>
              <Picker selectedValue={form.lead_id} onValueChange={(v: string) => setForm({ ...form, lead_id: v })}>
                <Picker.Item label="— 不关联 —" value="" />
                {leads.map((l) => <Picker.Item key={l.id} label={l.project_name} value={String(l.id)} />)}
              </Picker>
            </View>
            <Text style={styles.label}>计划拜访时间 *</Text>
            <TouchableOpacity style={styles.input} onPress={openPlanDatePicker}>
              <Text style={{ fontSize: 14, color: form.plan_time ? colors.foreground : extraColors.subtle }}>
                {form.plan_time ? form.plan_time.replace("T", " ").slice(0, 16) : "选择计划拜访时间"}
              </Text>
            </TouchableOpacity>
            {Platform.OS === "ios" && showIosPicker && (
              <DateTimePicker
                value={form.plan_time ? new Date(form.plan_time) : new Date()}
                mode="datetime"
                onChange={(_e, d) => {
                  setShowIosPicker(false);
                  if (d) setForm({ ...form, plan_time: d.toISOString() });
                }}
              />
            )}
            <Text style={styles.label}>拜访目的</Text>
            <TextInput style={[styles.input, { height: 60 }]} placeholder="要做什么（如：幕墙项目二期商务洽谈）" value={form.purpose} onChangeText={(v) => setForm({ ...form, purpose: v })} multiline />
            <TouchableOpacity style={styles.signButton} onPress={createPlan}>
              <Text style={styles.signText}>创建计划</Text>
            </TouchableOpacity>
            <TouchableOpacity onPress={() => setShowPlan(false)} style={{ padding: 10 }}>
              <Text style={{ textAlign: "center", color: colors.mutedForeground }}>取消</Text>
            </TouchableOpacity>
          </ScrollView>
        </View>
      )}

      {signing && (
        <View style={styles.modalMask}>
          <ScrollView contentContainerStyle={styles.modalBody}>
            <Text style={styles.modalTitle}>📍 到场打卡（② 签到 + 跟进合一）</Text>
            <View style={styles.metaCard}>
              <Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>计划：{VISIT_TYPES[signing.visit_type - 1]} · {signing.plan_time?.slice(0, 16).replace("T", " ")}</Text>
              <Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>目的：{signing.purpose ?? "-"}</Text>
            </View>
            <TouchableOpacity style={styles.geoButton} onPress={locate}>
              <Text style={styles.geoText}>
                {geo.loading ? "定位中…" : geo.lat && geo.lng ? `✅ 定位成功：${geo.lat.toFixed(5)}, ${geo.lng.toFixed(5)}` : `📍 采集定位（必填）${geo.error ? `——${geo.error}` : ""}`}
              </Text>
            </TouchableOpacity>
            <Text style={styles.label}>拜访记录（做了什么、聊了什么）</Text>
            <TextInput style={[styles.input, { height: 80 }]} placeholder="与打卡的 GPS/时间一起存储" value={signForm.record_content} onChangeText={(v) => setSignForm({ ...signForm, record_content: v })} multiline />
            <Text style={styles.label}>地点描述（可选）</Text>
            <TextInput style={styles.input} placeholder="默认记录 GPS 坐标" value={signForm.location_text} onChangeText={(v) => setSignForm({ ...signForm, location_text: v })} />
            <TouchableOpacity style={[styles.signButton, { backgroundColor: extraColors.successSolid }]} onPress={signin}>
              <Text style={styles.signText}>确认打卡（签到 = 跟进记录）</Text>
            </TouchableOpacity>
            <TouchableOpacity onPress={() => setSigning(null)} style={{ padding: 10 }}>
              <Text style={{ textAlign: "center", color: colors.mutedForeground }}>取消</Text>
            </TouchableOpacity>
          </ScrollView>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  tabChip: { flex: 1, borderWidth: 1, borderColor: colors.border, borderRadius: 10, paddingVertical: 8, alignItems: "center", backgroundColor: extraColors.white },
  tabChipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  planButton: { backgroundColor: colors.primary, borderRadius: 12, padding: 14, marginBottom: 12 },
  planButtonText: { color: extraColors.white, fontSize: 14, fontWeight: "600", textAlign: "center" },
  rowCard: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 10 },
  rowTitle: { fontSize: 14, fontWeight: "600" },
  rowContent: { fontSize: 13, color: extraColors.foregroundSoft, marginTop: 4 },
  meta: { fontSize: 12, color: colors.mutedForeground, marginTop: 2 },
  modalMask: { position: "absolute", inset: 0, backgroundColor: "rgba(0,0,0,0.5)", zIndex: 10 },
  modalScroll: { flex: 1 },
  modalBody: { padding: 20, backgroundColor: extraColors.surfaceAlt, flexGrow: 1 },
  modalTitle: { fontSize: 16, fontWeight: "600", marginBottom: 12 },
  label: { fontSize: 12, color: colors.mutedForeground, marginBottom: 4 },
  metaCard: { backgroundColor: "#eff6ff", borderRadius: 10, padding: 10, marginBottom: 10 },
  pickerWrap: { backgroundColor: extraColors.white, borderRadius: 10, marginBottom: 10, borderWidth: 1, borderColor: extraColors.hairline },
  input: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 10, fontSize: 14 },
  geoButton: { backgroundColor: "#eff6ff", borderRadius: 10, padding: 14, marginBottom: 10, borderWidth: 1, borderColor: "#bfdbfe" },
  geoText: { fontSize: 13, color: colors.accentForeground },
  signButton: { backgroundColor: colors.primary, borderRadius: 10, padding: 14, alignItems: "center", marginTop: 6 },
  signText: { color: extraColors.white, fontWeight: "600" },
});
