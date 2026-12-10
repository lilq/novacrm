/** 安全态势（APP）：安全事件/出域摘要——与 PC 端同一后端契约（AI_SECURITY §8.2/§5.3）。 */

import React, { useCallback, useState } from "react";
import { ScrollView, View, Text, RefreshControl, StyleSheet } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { ApiError, apiGet } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface Posture {
  open_events: number; events_24h: number; egress_24h: number;
  active_waivers: number; sla_overdue_30m: number;
}
interface SecEvent {
  id: string; severity: string; category: string; title: string; status: string;
  source: string; detected_at: string;
}
interface Egress {
  id: string; actor_name: string | null; action: string; object_type: string;
  object_id: string | null; row_count: number; destination: string; labeling_applied: boolean; time: string;
}
interface Waiver {
  id: string; artifact_type: string; contract_ref: string; status: number;
  effective_from: string | null; effective_to: string | null;
}

const SEV_COLOR: Record<string, string> = {
  "SEC-P0": colors.destructive, "SEC-P1": "#ea580c", "SEC-P2": "#ca8a04",
};

export default function SecurityScreen() {
  const [posture, setPosture] = useState<Posture | null>(null);
  const [events, setEvents] = useState<SecEvent[]>([]);
  const [egress, setEgress] = useState<Egress[]>([]);
  const [waivers, setWaivers] = useState<Waiver[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [p, ev, eg, wv] = await Promise.all([
        apiGet<Posture>("/security/posture"),
        apiGet<{ items: SecEvent[] }>("/security/events?limit=50"),
        apiGet<{ items: Egress[] }>("/security/egress?limit=50"),
        apiGet<Waiver[]>("/security/waivers"),
      ]);
      setPosture(p);
      setEvents(ev.items ?? []);
      setEgress(eg.items ?? []);
      setWaivers(wv ?? []);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "安全态势加载失败");
    } finally {
      setLoading(false);
    }
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  return (
    <ScrollView style={{ flex: 1, backgroundColor: extraColors.surfaceAlt }} contentContainerStyle={{ padding: 16 }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}>
      {error && <Text style={[S.notice, { color: colors.destructive, backgroundColor: "#fef2f2" }]}>{error}</Text>}
      <View style={S.grid}>
        {[
          ["未关闭事件", posture?.open_events],
          ["24h 事件", posture?.events_24h],
          ["24h 出域", posture?.egress_24h],
          ["生效豁免", posture?.active_waivers],
          ["P0/P1 逾期", posture?.sla_overdue_30m],
        ].map(([label, value]) => (
          <View key={String(label)} style={S.metric}>
            <Text style={S.metricLabel}>{label}</Text>
            <Text style={S.metricValue}>{value ?? "-"}</Text>
          </View>
        ))}
      </View>

      <View style={S.card}>
        <Text style={S.cardTitle}>安全事件（SEC-P0/P1 需 30 分钟内响应）</Text>
        {events.map((ev) => (
          <View key={ev.id} style={S.row}>
            <View style={{ flex: 1 }}>
              <Text style={S.title} numberOfLines={2}>
                <Text style={{ color: SEV_COLOR[ev.severity] ?? colors.mutedForeground, fontWeight: "700" }}>{ev.severity} </Text>
                {ev.title}
              </Text>
              <Text style={S.meta}>{ev.category} · {ev.source} · {ev.status} · {String(ev.detected_at).slice(0, 19)}</Text>
            </View>
          </View>
        ))}
        {!events.length && !error && <Text style={S.meta}>暂无安全事件</Text>}
      </View>

      <View style={S.card}>
        <Text style={S.cardTitle}>数据出域（最近 50 条）</Text>
        {egress.map((r) => (
          <View key={r.id} style={S.row}>
            <View style={{ flex: 1 }}>
              <Text style={S.title}>{r.action} · {r.object_type}#{r.object_id ?? "-"}</Text>
              <Text style={S.meta}>
                {r.actor_name ?? "-"} · {r.row_count} 行 · 去向 {r.destination} · {r.labeling_applied ? "已标识" : "未标识"} · {String(r.time).slice(0, 19)}
              </Text>
            </View>
          </View>
        ))}
        {!egress.length && !error && <Text style={S.meta}>暂无出域记录</Text>}
      </View>

      {waivers.length > 0 && (
        <View style={S.card}>
          <Text style={S.cardTitle}>标识豁免（平台双人登记）</Text>
          {waivers.map((w) => (
            <View key={w.id} style={S.row}>
              <Text style={S.title}>{w.artifact_type} · {w.contract_ref}</Text>
              <Text style={S.meta}>
                {w.status === 1 ? "生效" : w.status === 0 ? "待确认" : "已撤销/过期"} ·{" "}
                {w.effective_to ? `至 ${String(w.effective_to).slice(0, 19)}` : "无失效期"}
              </Text>
            </View>
          ))}
        </View>
      )}
    </ScrollView>
  );
}

const S = StyleSheet.create({
  grid: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginBottom: 8 },
  metric: { width: "31%", backgroundColor: extraColors.white, borderRadius: 10, padding: 12 },
  metricLabel: { fontSize: 11, color: colors.mutedForeground },
  metricValue: { fontSize: 22, fontWeight: "700", marginTop: 4, color: colors.foreground },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 14, marginBottom: 8 },
  cardTitle: { fontSize: 14, fontWeight: "600", marginBottom: 6 },
  row: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.secondary, paddingVertical: 8 },
  title: { fontSize: 13, color: extraColors.foregroundSoft },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 3, lineHeight: 16 },
  notice: { borderRadius: 8, padding: 10, marginBottom: 10, fontSize: 12 },
});
