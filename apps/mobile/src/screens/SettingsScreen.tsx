/** 设置（P53 基础版，双端 1:1）：功能开关自助管理（租户级 toggle）。 */

import React, { useCallback, useState } from "react";
import { ScrollView, View, Text, StyleSheet, TouchableOpacity, RefreshControl, Alert } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet, apiPost } from "../api/client";

interface FlagsResp { [key: string]: { tenant_id: number | null; enabled: boolean }[] }

const FLAG_LABELS: Record<string, { label: string; toggleable: boolean; hint?: string }> = {
  ff_daily_brief: { label: "每日简报", toggleable: true, hint: "工作台显示跟进建议" },
  ff_pool_rules: { label: "线索/客户公海", toggleable: true, hint: "自动回收与领取" },
  ff_rag: { label: "知识问答（问一问）", toggleable: true, hint: "开启后知识库检索/引用/反馈可用（入库管理不受限）" },
  ff_tools: { label: "AI 工具助手（Copilot）", toggleable: true, hint: "建任务/写跟进/补全要素——全部先提案、确认才执行" },
  ff_org_roles: { label: "组织与角色", toggleable: false },
  ff_mobile_app: { label: "APP 端能力", toggleable: false },
  ff_kill_switch: { label: "AI 全局止血", toggleable: true, hint: "开启后所有 AI 入口暂停，业务读写不受影响" },
};

export default function SettingsScreen() {
  const [flags, setFlags] = useState<FlagsResp>({});
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try { setFlags(await apiGet<FlagsResp>("/flags")); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const isOn = (key: string) => (flags[key] ?? []).some((r) => r.enabled);

  const toggle = async (key: string) => {
    try {
      await apiPost("/flags/set", { flag_key: key, enabled: !isOn(key) });
      await load();
    } catch (e) {
      Alert.alert("操作失败", e instanceof Error ? e.message : "");
    }
  };

  return (
    <ScrollView style={{ flex: 1, backgroundColor: "#f5f6f8" }} contentContainerStyle={{ padding: 16 }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}>
      {Object.entries(FLAG_LABELS).map(([key, spec]) => {
        const on = isOn(key);
        return (
          <View key={key} style={styles.row}>
            <View style={{ flex: 1, paddingRight: 10 }}>
              <Text style={styles.label}>{spec.label}</Text>
              <Text style={styles.meta}>{key} · {on ? "已开启" : "已关闭"}{spec.hint ? `（${spec.hint}）` : ""}</Text>
            </View>
            {spec.toggleable && (
              <TouchableOpacity
                style={[styles.switch, on && styles.switchOn]}
                onPress={() => toggle(key)}
                accessibilityLabel={spec.label}
              >
                <View style={[styles.knob, on && styles.knobOn]} />
              </TouchableOpacity>
            )}
          </View>
        );
      })}
      <Text style={styles.hint}>开关为租户级（仅影响本租户）。用量见「AI 团队」相关页面。</Text>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  row: { backgroundColor: "#fff", borderRadius: 10, padding: 14, marginBottom: 8, flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  label: { fontSize: 14, fontWeight: "600" },
  meta: { fontSize: 11, color: "#9ca3af", marginTop: 3, lineHeight: 16 },
  hint: { fontSize: 12, color: "#9ca3af", textAlign: "center", padding: 16, lineHeight: 18 },
  switch: { width: 48, height: 26, borderRadius: 13, backgroundColor: "#d1d5db", padding: 2 },
  switchOn: { backgroundColor: "#2563eb" },
  knob: { width: 22, height: 22, borderRadius: 11, backgroundColor: "#fff" },
  knobOn: { marginLeft: 22 },
});
