/** AI 质量承诺·人机协作块（从 AiTeamScreens 拆出，避免文件大小棘轮增长）。
 * 数据源：GET /ai/quality/report 的 collaboration（provenance 聚合）。
 */
import React from "react";
import { StyleSheet, Text, View } from "react-native";
import { colors, extraColors } from "../theme/tokens";

interface Collaboration {
  enabled?: boolean; total?: number; first_pass_accept_rate?: number | null;
  rewrite_rate?: number | null; provenance_coverage?: { rate: number | null } | null;
  note?: string;
}
interface ReportLike {
  collaboration?: Collaboration | null;
  derived_coverage?: { kinds: number } | null;
  cost_units?: number;
  note?: string | null;
}

const pct = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(1)}%`);

export function AiQualityExtra({ report }: { report: ReportLike }) {
  const c = report.collaboration;
  if (!c) return null;
  return (
    <View style={S.card}>
      <Text style={S.title}>人机协作(provenance)</Text>
      {c.enabled ? (
        <Text style={S.meta}>
          AI 草稿 {c.total ?? 0} · 一次采纳 {pct(c.first_pass_accept_rate)}
          {" "}· 改写 {pct(c.rewrite_rate)} · 覆盖率 {pct(c.provenance_coverage?.rate)}
        </Text>
      ) : (
        <Text style={S.meta}>{c.note ?? "人机协作未开启（ff_collab_metrics）"}</Text>
      )}
      <Text style={S.meta}>派生层能力 {report.derived_coverage?.kinds ?? 0} 种 · 成本单位 {report.cost_units ?? 0}</Text>
      {report.note ? <Text style={S.meta}>{report.note}</Text> : null}
    </View>
  );
}

const S = StyleSheet.create({
  card: { backgroundColor: colors.card, borderRadius: 10, padding: 12, marginBottom: 10 },
  title: { fontSize: 13, fontWeight: "600", color: colors.foreground, marginBottom: 4 },
  meta: { fontSize: 11, color: colors.mutedForeground },
});
