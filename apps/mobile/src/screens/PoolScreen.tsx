/** 公海（P05/P09，双端 1:1）：线索/客户双 Tab + 领取 + 冷却提示。 */

import React, { useCallback, useState } from "react";
import { View, Text, FlatList, StyleSheet, RefreshControl, TouchableOpacity, Alert } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface PoolRow {
  id: number;
  project_name?: string;
  customer_name?: string;
  customer_code?: string;
  contact_name?: string | null;
  contact_mobile_mask?: string | null;
  pool_time: string | null;
  pre_owner_user_id: number | null;
  can_claim: boolean;
  cooldown_reason: string | null;
}

export default function PoolScreen() {
  const [objType, setObjType] = useState<1 | 2>(1); // 1线索公海 / 2客户公海
  const [rows, setRows] = useState<PoolRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [disabled, setDisabled] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setRows(await apiGet<PoolRow[]>(`/pool/${objType === 1 ? "leads" : "customers"}?page_size=50`));
      setDisabled(false);
    } catch (e) {
      if (e instanceof Error && e.message.includes("POOL.DISABLED")) setDisabled(true);
      else setRows([]);
    } finally {
      setLoading(false);
    }
  }, [objType]);

  useFocusEffect(useCallback(() => { load(); }, [load]));

  const claim = async (id: number) => {
    try {
      await apiPost(`/pool/${objType === 1 ? "leads" : "customers"}/${id}/claim`, {});
      Alert.alert("领取成功", objType === 1 ? "线索已进入「我的线索」" : "客户已进入「我的客户」（含保护期）");
      await load();
    } catch (e) {
      Alert.alert("领取失败", e instanceof Error ? e.message : "");
    }
  };

  return (
    <View style={{ flex: 1 }}>
      <View style={styles.tabs}>
        <TouchableOpacity style={[styles.tab, objType === 1 && styles.tabOn]} onPress={() => setObjType(1)}>
          <Text style={[styles.tabText, objType === 1 && styles.tabTextOn]}>线索公海</Text>
        </TouchableOpacity>
        <TouchableOpacity style={[styles.tab, objType === 2 && styles.tabOn]} onPress={() => setObjType(2)}>
          <Text style={[styles.tabText, objType === 2 && styles.tabTextOn]}>客户公海</Text>
        </TouchableOpacity>
      </View>
      {disabled ? (
        <EmptyState text="公海功能未开启：请管理员在 PC 端「设置」页开启 ff_pool_rules" />
      ) : (
        <FlatList
          data={rows}
          keyExtractor={(i) => String(i.id)}
          contentContainerStyle={{ padding: 16 }}
          refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
          renderItem={({ item }) => (
            <View style={styles.row}>
              <View style={{ flex: 1, paddingRight: 8 }}>
                <Text style={styles.rowTitle}>{item.project_name ?? item.customer_name}</Text>
                <Text style={styles.meta}>
                  {objType === 1
                    ? `${item.contact_name ?? "-"} · ${item.contact_mobile_mask ?? "-"}`
                    : item.customer_code}
                </Text>
                <Text style={styles.meta}>入池 {item.pool_time?.slice(0, 10) ?? "-"} · 原负责人 {item.pre_owner_user_id ?? "-"}</Text>
                {item.cooldown_reason && <Text style={[styles.meta, { color: "#f59e0b" }]}>{item.cooldown_reason}</Text>}
              </View>
              {item.can_claim ? (
                <TouchableOpacity style={styles.claimButton} onPress={() => claim(item.id)}>
                  <Text style={styles.claimText}>领取</Text>
                </TouchableOpacity>
              ) : (
                <Text style={styles.cooldown}>冷却中</Text>
              )}
            </View>
          )}
          ListEmptyComponent={<EmptyState text="公海暂无在池记录（退池/超期回收后自动出现在这里）" />}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  tabs: { flexDirection: "row", padding: 12, gap: 8 },
  tab: { flex: 1, borderWidth: 1, borderColor: colors.border, borderRadius: 10, padding: 8, alignItems: "center" },
  tabOn: { backgroundColor: colors.primary, borderColor: colors.primary },
  tabText: { fontSize: 13, color: extraColors.foregroundSoft },
  tabTextOn: { color: extraColors.white, fontWeight: "600" },
  row: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 8, flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  rowTitle: { fontSize: 14, fontWeight: "600", marginBottom: 2 },
  meta: { fontSize: 12, color: colors.mutedForeground, marginTop: 2 },
  claimButton: { backgroundColor: colors.primary, borderRadius: 8, paddingHorizontal: 14, paddingVertical: 7 },
  claimText: { color: extraColors.white, fontSize: 13, fontWeight: "600" },
  cooldown: { fontSize: 12, color: extraColors.subtle },
});
