/** AI 经营周报（移动端只读；AI_INSIGHT_GOVERNANCE_DESIGN §4.1）。
 * 挂在 P35 报表中心内，不新增路由；生成/复核/发布留在 PC。
 */
import React, { useCallback, useState } from "react";
import { ScrollView, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface AiReportMeta {
  report_id: string; title: string; period_start: string; period_end: string;
  status: string; current_revision: number | null; degraded: boolean | null;
  degraded_reason: string | null; generated_by: string | null;
}
interface AiReportDetail extends AiReportMeta { content_md: string }

const STATUS_LABEL: Record<string, string> = {
  draft: "草稿", in_review: "待复核", approved: "已批准", published: "已发布",
  archived: "已归档", superseded: "已被替代", discarded: "已废弃",
};

export function AiReportsPanel() {
  const [reports, setReports] = useState<AiReportMeta[]>([]);
  const [detail, setDetail] = useState<AiReportDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (id?: string) => {
    setError(null);
    setLoading(true);
    try {
      const list = await apiGet<AiReportMeta[]>("/insight-reports");
      setReports(list ?? []);
      const target = id ?? list?.[0]?.report_id;
      if (target) setDetail(await apiGet<AiReportDetail>(`/insight-reports/${target}`));
      else setDetail(null);
    } catch (e2) {
      setError(e2 instanceof ApiError ? e2.message : "AI 周报加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useFocusEffect(useCallback(() => { load(); }, [load]));

  if (error) return <EmptyState text={`${error}（需租户管理员开启 ff_report_artifact）`} />;

  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
      <View style={S.chipRow}>
        {reports.map((r) => (
          <TouchableOpacity key={r.report_id} style={[S.chip, detail?.report_id === r.report_id && S.chipActive]}
            onPress={() => load(r.report_id)}>
            <Text style={{ fontSize: 11, color: detail?.report_id === r.report_id ? extraColors.white : extraColors.foregroundSoft }}>
              {r.period_start} ~ {r.period_end}
            </Text>
          </TouchableOpacity>
        ))}
      </View>
      {!reports.length && !loading && <EmptyState text="暂无 AI 周报；管理员可在 PC 报表中心生成" />}
      {detail && (
        <View style={S.card}>
          <Text style={S.title}>{detail.title}</Text>
          <Text style={S.meta}>
            {STATUS_LABEL[detail.status] ?? detail.status} · v{detail.current_revision ?? "-"} · {detail.generated_by ?? "-"}
          </Text>
          {detail.degraded && <Text style={S.warn}>数据降级：{detail.degraded_reason ?? "部分数据缺失"}</Text>}
          <Text style={S.body}>{detail.content_md}</Text>
        </View>
      )}
    </ScrollView>
  );
}

const S = StyleSheet.create({
  chipRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginBottom: 8 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 14, paddingHorizontal: 10, paddingVertical: 5 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  card: { backgroundColor: colors.card, borderRadius: 10, padding: 14, marginBottom: 10 },
  title: { fontSize: 15, fontWeight: "600", color: colors.foreground },
  meta: { fontSize: 11, color: colors.mutedForeground, marginTop: 4 },
  warn: { fontSize: 11, color: extraColors.warning, backgroundColor: extraColors.warningBg, borderRadius: 6, padding: 6, marginTop: 6 },
  body: { fontSize: 13, lineHeight: 21, color: extraColors.foregroundSoft, marginTop: 10 },
});
