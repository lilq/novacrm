/** 客户 360 移动端详情（P08 1:1）：客户信息 + 联系人/关键人影响力 + 商机 + 时间线。
 * 联系人影响力与 PC 同一 API：/insights/governance/customers/{id}/contacts/influence。
 */
import React, { useCallback, useState } from "react";
import { ScrollView, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface Customer {
  id: number; customer_name: string; customer_code: string;
  mobile_mask: string | null; address: string | null; last_time: string | null;
}
interface Contact { id: number; name: string; mobile_mask: string | null; is_primary: boolean }
interface Opportunity { id: number; project_name: string; stage_code: string | null; estimate_amount: number | null; end_type: number | null }
interface Timeline { id: number; category: string | null; content: string | null; time: string }
interface Customer360Data {
  customer: Customer; contacts: Contact[]; opportunities: Opportunity[]; timeline: Timeline[];
}
interface InfluenceContact {
  contact_id: number; name: string; post: string | null; decision_role: number | null;
  is_primary: boolean; score: number; reasons: string[]; rank: number; share: number;
}
interface InfluenceData { contacts: InfluenceContact[]; gaps: string[]; version: string }

const ROLE_LABEL: Record<number, string> = { 1: "决策者", 2: "影响者", 3: "使用者", 4: "把关者" };

export function CustomerDetailScreen({ route }: { route?: { params?: { id?: number } } }) {
  const id = route?.params?.id;
  const [data, setData] = useState<Customer360Data | null>(null);
  const [influence, setInfluence] = useState<InfluenceData | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!id) return;
    setError(null);
    try {
      setData(await apiGet<Customer360Data>(`/customers/${id}`));
      try { setInfluence(await apiGet<InfluenceData>(`/insights/governance/customers/${id}/contacts/influence`)); }
      catch { setInfluence(null); }
    } catch (e2) {
      setError(e2 instanceof ApiError ? e2.message : "客户详情加载失败");
    }
  }, [id]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  if (!id) return <EmptyState text="缺少客户 ID" />;
  if (error) return <EmptyState text={error} />;
  if (!data) return <EmptyState text="加载中…" />;
  const d = data;
  const influenceByContact = new Map((influence?.contacts ?? []).map((c) => [c.contact_id, c]));
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 14 }}>
      <View style={S.card}>
        <Text style={S.title}>{d.customer.customer_name}</Text>
        <Text style={S.meta}>{d.customer.customer_code} · {d.customer.mobile_mask ?? "—"}</Text>
        <Text style={S.meta}>{d.customer.address ?? "地址未填"} · 最近跟进 {d.customer.last_time?.slice(0, 10) ?? "—"}</Text>
      </View>

      <View style={S.card}>
        <Text style={S.section}>联系人 / 关键人（{d.contacts.length}）</Text>
        {d.contacts.map((c) => {
          const inf = influenceByContact.get(c.id);
          return (
            <View key={c.id} style={S.row}>
              <View style={{ flex: 1, paddingRight: 8 }}>
                <Text style={S.rowTitle}>
                  {inf ? `#${inf.rank} ` : ""}{c.name}
                  {c.is_primary ? <Text style={S.primary}> 主联系人</Text> : null}
                  {inf?.decision_role ? <Text style={S.meta}> · {ROLE_LABEL[inf.decision_role] ?? "角色未知"}</Text> : null}
                </Text>
                <Text style={S.meta}>{inf?.reasons?.join(" · ") || c.mobile_mask || "暂无互动/角色信息"}</Text>
              </View>
              {inf && (
                <View style={{ alignItems: "flex-end" }}>
                  <Text style={S.score}>{inf.score.toFixed(2)}</Text>
                  <Text style={S.meta}>份额 {(inf.share * 100).toFixed(0)}%</Text>
                </View>
              )}
            </View>
          );
        })}
        {!d.contacts.length && <Text style={S.meta}>暂无联系人</Text>}
        {!!influence?.gaps?.length && <Text style={S.warn}>决策链缺口：{influence.gaps.join("、")}</Text>}
      </View>

      <View style={S.card}>
        <Text style={S.section}>商机（{d.opportunities.length}）</Text>
        {d.opportunities.map((o) => (
          <View key={o.id} style={S.row}>
            <Text style={[S.rowTitle, { flex: 1 }]}>{o.project_name}</Text>
            <Text style={S.meta}>{o.stage_code ?? "—"}{o.estimate_amount != null ? ` · ${o.estimate_amount}` : ""}</Text>
          </View>
        ))}
        {!d.opportunities.length && <Text style={S.meta}>暂无商机</Text>}
      </View>

      <View style={S.card}>
        <Text style={S.section}>跟进记录（{d.timeline.length}）</Text>
        {d.timeline.map((t) => (
          <View key={t.id} style={{ paddingVertical: 6, borderTopWidth: 1, borderTopColor: extraColors.hairline }}>
            <Text style={S.rowTitle}>{t.content ?? "—"}</Text>
            <Text style={S.meta}>{t.time?.slice(0, 16).replace("T", " ")} · {t.category ?? "跟进"}</Text>
          </View>
        ))}
        {!d.timeline.length && <Text style={S.meta}>暂无跟进记录</Text>}
      </View>
    </ScrollView>
  );
}

const S = StyleSheet.create({
  card: { backgroundColor: colors.card, borderRadius: 10, padding: 14, marginBottom: 10 },
  title: { fontSize: 17, fontWeight: "700", color: colors.foreground },
  section: { fontSize: 14, fontWeight: "600", color: colors.foreground, marginBottom: 6 },
  meta: { fontSize: 11, color: colors.mutedForeground, marginTop: 2 },
  row: { flexDirection: "row", alignItems: "center", paddingVertical: 8, borderTopWidth: 1, borderTopColor: extraColors.hairline },
  rowTitle: { fontSize: 13, color: extraColors.foregroundSoft },
  primary: { fontSize: 10, color: colors.primary },
  score: { fontSize: 15, fontWeight: "600", color: colors.foreground },
  warn: { fontSize: 11, color: extraColors.warning, backgroundColor: extraColors.warningBg, borderRadius: 6, padding: 6, marginTop: 8 },
});
