/** AI 问数（P36，双端 1:1 对齐 PC AskData.tsx）：自然语言查数据——只读、只出表格与口径说明。
 *
 * 每次问答：生成 SQL → 安全校验（只读安全视图/函数白名单/强制 LIMIT）→ 只读事务执行 → 原始与改写 SQL 均进审计。
 * 无把握时明确回答「数据不足」，不编数。门控 ff_nl2sql（默认关）——关闭时提示去设置页开启。 */

import { EmptyState } from "../components/ui";
import React, { useCallback, useState } from "react";
import { ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { ApiError, apiGet, apiPost } from "../api/client";
import { AiBadge, LineageData, MetricLineage, SourcePanel } from "../components/aiui";
import { colors, extraColors } from "../theme/tokens";

interface AskResult {
  run_id: string;
  status: "ok" | "insufficient" | "rejected" | "failed";
  note: string | null;
  question: string;
  sql_original: string | null;
  sql: string | null;
  source: { views: string[]; filters: string };
  latency_ms: number;
  columns?: string[];
  rows?: Record<string, unknown>[];
  row_count?: number;
  truncated?: boolean;
  limit?: number;
  reason?: string | null;
  suggest_reports?: boolean;
  hint?: string;
  // C-R06 审计三件（SMQ + 编译/改写 SQL + guard 判定）与 EXPLAIN 预检
  smq_raw?: string | null;
  guard?: { verdict: string; reason: string | null };
  explain?: { est_rows?: number; total_cost?: number };
  semantic_metrics?: { id: string; name: string; view: string; column: string;
    description?: string; unit?: string | null; formula_sql?: string | null;
    synonyms?: string[]; match_score?: number }[];
}
interface History { question: string; sql: string | null; status: string; row_count: number | null; time: string }

const STAGE: Record<string, string> = { valid: "有效项目", bidding: "投标中", opened: "已开标", won: "中标", lost: "失标", closed: "合同签订" };

const STATUS: Record<string, [string, string, string]> = {
  ok: ["已出数", extraColors.successBg, extraColors.success],
  insufficient: ["数据不足", "#fef3c7", extraColors.warning],
  rejected: ["未生成可执行的查询", extraColors.dangerBg, extraColors.dangerStrong],
  failed: ["执行失败", extraColors.dangerBg, extraColors.dangerStrong],
};

const money = (v: number) => v.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
const fmtTime = (s: string) => s.slice(0, 16).replace("T", " ");

export default function AskDataScreen() {
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<AskResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [disabled, setDisabled] = useState(false);
  const [showSql, setShowSql] = useState(false);
  const [history, setHistory] = useState<History[]>([]);
  const [lineage, setLineage] = useState<LineageData | null>(null);
  const loadLineage = async (metricId: string) => {
    try { setLineage(await apiGet<LineageData>(`/ai/semantic/lineage?metric_id=${metricId}`)); }
    catch { setLineage(null); }
  };

  const loadHistory = useCallback(async () => {
    try {
      setHistory(await apiGet<History[]>("/ai/ask-data/history"));
    } catch { /* 历史拉取失败不打断主流程 */ }
  }, []);
  useFocusEffect(useCallback(() => { void loadHistory(); }, [loadHistory]));

  const ask = async () => {
    const question = q.trim();
    if (question.length < 4 || busy) return;
    setBusy(true);
    setError(null);
    setResult(null);
    setShowSql(false);
    try {
      const d = await apiPost<AskResult>("/ai/ask-data", { question });
      setResult(d);
      setDisabled(false);
      void loadHistory();
    } catch (e) {
      if (e instanceof ApiError && e.code === "NL2SQL.DISABLED") setDisabled(true);
      setError(e instanceof ApiError ? e.message : "问数失败");
    } finally {
      setBusy(false);
    }
  };

  // 与 PC cell() 1:1：阶段码给中文；金额列千分位；数字串识别
  const cell = (col: string, v: unknown) => {
    if (v === null || v === undefined) return "-";
    if (col === "stage_code") return STAGE[String(v)] ?? String(v);
    if (typeof v === "number") return /amount|money|planned|actual/i.test(col) ? money(v) : String(v);
    if (typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v) && !/^\d{4}-\d{2}/.test(v)) return /amount|money|planned|actual/i.test(col) ? money(Number(v)) : v;
    return String(v);
  };

  const d = result;
  const sourceRows = d ? [
    { label: "SMQ 语义查询（模型输出）", value: d.smq_raw ?? "（SMQ 路径未命中——直出 SQL 回退）" },
    { label: "编译/改写后 SQL（guard 通过）", value: d.sql ?? "—", ok: d.status === "ok" },
    { label: "guard 判定", value: d.guard ? `${d.guard.verdict}${d.guard.reason ? "：" + d.guard.reason : ""}` : "—", ok: d.guard?.verdict === "pass" },
    { label: "EXPLAIN 预检", value: d.explain?.est_rows != null ? `估算 ${d.explain.est_rows} 行 / 成本 ${d.explain.total_cost ?? "-"}` : "—", ok: true },
    { label: "数据范围", value: d.source?.filters ?? "租户内 · 只读安全视图", ok: true },
  ] : [];

  return (
    <View style={{ flex: 1 }}>
      {disabled && (
        <View style={styles.disabledBar}><Text style={{ color: extraColors.warning, fontSize: 12 }}>AI 问数未开启（ff_nl2sql）：请到「设置」开启</Text></View>
      )}
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 16 }} keyboardShouldPersistTaps="handled">
        <Text style={styles.pageDesc}>只读：只查租户内、你数据范围内的只读安全视图，单次最多 1000 行；未审定的报价不在可查范围。</Text>
        <View style={styles.inputRow}>
          <TextInput
            style={styles.input}
            placeholder="用一句话描述你想看的数据（≥4 个字）"
            value={q}
            maxLength={500}
            onChangeText={setQ}
            onSubmitEditing={ask}
          />
          <TouchableOpacity style={[styles.askBtn, (busy || q.trim().length < 4) && { opacity: 0.5 }]} onPress={ask} disabled={busy}>
            <Text style={{ color: extraColors.white, fontWeight: "600", fontSize: 14 }}>{busy ? "…" : "提问"}</Text>
          </TouchableOpacity>
        </View>
        <Text style={styles.example}>例：「本月各阶段的商机有多少？」</Text>

        {error ? <View style={styles.errBox}><Text style={styles.errText}>{error}</Text></View> : null}

        {d && (
          <View style={styles.resultCard}>
            <View style={{ flexDirection: "row", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
              <Text style={[styles.statusBadge, { backgroundColor: STATUS[d.status]?.[1] ?? colors.secondary, color: STATUS[d.status]?.[2] ?? colors.mutedForeground }]}>
                {STATUS[d.status]?.[0] ?? d.status}
              </Text>
              <AiBadge />
              <Text style={styles.latency}>{d.latency_ms} ms</Text>
              <TouchableOpacity style={{ marginLeft: "auto" }} onPress={() => setShowSql(!showSql)}>
                <Text style={styles.sqlToggle}>{showSql ? "收起 SQL" : "查看 SQL"}</Text>
              </TouchableOpacity>
            </View>
            <Text style={styles.question}>{d.question}</Text>
            {d.status === "ok" && d.columns ? (
              <>
                <ScrollView horizontal showsHorizontalScrollIndicator>
                  <View>
                    <View style={[styles.tr, styles.th]}>
                      {d.columns.map((c) => <Text key={c} style={styles.thText}>{c}</Text>)}
                    </View>
                    {(d.rows ?? []).map((row, i) => (
                      <View key={i} style={[styles.tr, i % 2 === 1 && { backgroundColor: extraColors.canvas }]}>
                        {d.columns!.map((c) => <Text key={c} style={styles.tdText} numberOfLines={1}>{cell(c, row[c])}</Text>)}
                      </View>
                    ))}
                  </View>
                </ScrollView>
                {!d.rows?.length && <EmptyState>查询结果为空</EmptyState>}
                <Text style={styles.caliber}>
                  共 {d.row_count} 行{d.truncated ? `（已达 ${d.limit} 行上限，结果被截断，请收窄条件）` : ""} · 口径：{d.source.filters} · 数据源：{d.source.views.join("、") || "-"}
                </Text>
                <SourcePanel rows={sourceRows} />
                {(d.semantic_metrics?.length ?? 0) > 0 && (
                  <View style={{ marginTop: 6 }}>
                    <Text style={styles.caliber}>命中口径（点按看血缘）：</Text>
                    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 4 }}>
                      {d.semantic_metrics!.map((sm) => (
                        <TouchableOpacity key={sm.id} onPress={() => void loadLineage(sm.id)}>
                          <Text style={{ color: "#4f46e5", fontSize: 12 }}>{sm.name}（{sm.view}.{sm.column}）</Text>
                        </TouchableOpacity>
                      ))}
                    </View>
                    <MetricLineage data={lineage} />
                  </View>
                )}
              </>
            ) : null}
            {d.status !== "ok" && (
              <View style={{ marginTop: 8 }}>
                <Text style={{ fontSize: 13, color: extraColors.foregroundSoft, lineHeight: 19 }}>{d.note ?? d.reason ?? "未能出数"}</Text>
                {d.suggest_reports ? <EmptyState>{d.hint ?? ""}建议改用 PC 端内置报表（P35）查看。</EmptyState> : null}
              </View>
            )}
            {showSql && (
              <View style={styles.sqlBox}>
                {d.sql_original && d.sql_original !== d.sql ? (
                  <>
                    <Text style={styles.sqlLabel}>模型生成（原始）</Text>
                    <Text style={styles.sqlText}>{d.sql_original}</Text>
                  </>
                ) : null}
                <Text style={styles.sqlLabel}>实际执行（安全层改写后：强制 LIMIT {d.limit ?? 1000}）</Text>
                <Text style={styles.sqlText}>{d.sql ?? "（未生成）"}</Text>
              </View>
            )}
          </View>
        )}

        <View style={styles.historyCard}>
          <Text style={styles.historyTitle}>我的问答历史（最近 50 条）</Text>
          {history.length === 0 ? (
            <EmptyState>还没有提问记录</EmptyState>
          ) : (
            history.map((h, i) => {
              const st = STATUS[h.status];
              return (
                <View key={i} style={[styles.historyRow, i % 2 === 1 && { backgroundColor: extraColors.canvas }]}>
                  <Text style={styles.historyTime}>{fmtTime(h.time)}</Text>
                  <Text style={styles.historyQuestion} numberOfLines={1}>{h.question ?? "-"}</Text>
                  <Text style={[styles.statusBadge, { backgroundColor: st?.[1] ?? colors.secondary, color: st?.[2] ?? colors.mutedForeground }]}>{st?.[0] ?? h.status}</Text>
                  <Text style={styles.historyCount}>{h.row_count ?? "-"}</Text>
                </View>
              );
            })
          )}
        </View>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  disabledBar: { backgroundColor: "#fffbeb", borderBottomWidth: 1, borderBottomColor: "#fcd34d", padding: 10 },
  pageDesc: { fontSize: 12, color: colors.mutedForeground, marginBottom: 10, lineHeight: 18 },
  inputRow: { flexDirection: "row", gap: 8 },
  input: { flex: 1, backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 12, fontSize: 14 },
  askBtn: { backgroundColor: colors.primary, borderRadius: 10, paddingHorizontal: 16, justifyContent: "center" },
  example: { fontSize: 11, color: extraColors.subtle, marginTop: 6 },
  errBox: { backgroundColor: "#fef2f2", borderRadius: 10, padding: 10, marginTop: 10 },
  errText: { color: colors.destructive, fontSize: 13 },
  resultCard: { backgroundColor: extraColors.white, borderRadius: 12, padding: 12, marginTop: 12 },
  statusBadge: { fontSize: 11, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  latency: { fontSize: 11, color: extraColors.subtle },
  sqlToggle: { fontSize: 12, color: colors.primary, fontWeight: "600" },
  question: { fontSize: 13, color: "#4b5563", marginTop: 6 },
  tr: { flexDirection: "row", borderWidth: StyleSheet.hairlineWidth, borderTopWidth: 0, borderColor: extraColors.hairline },
  th: { backgroundColor: colors.secondary, borderTopWidth: StyleSheet.hairlineWidth },
  thText: { fontSize: 12, color: colors.mutedForeground, fontWeight: "600", padding: 8, minWidth: 96 },
  tdText: { fontSize: 12, color: extraColors.foregroundSoft, padding: 8, minWidth: 96, maxWidth: 260 },
  caliber: { fontSize: 11, color: colors.mutedForeground, marginTop: 8, lineHeight: 17 },
  hint: { fontSize: 12, color: extraColors.subtle, marginTop: 6, lineHeight: 17 },
  sqlBox: { backgroundColor: colors.foreground, borderRadius: 8, padding: 10, marginTop: 10 },
  sqlLabel: { fontSize: 10, color: extraColors.subtle, marginTop: 6 },
  sqlText: { fontSize: 11, color: colors.secondary, fontFamily: "monospace", lineHeight: 16 },
  historyCard: { backgroundColor: extraColors.white, borderRadius: 12, padding: 12, marginTop: 14, marginBottom: 20 },
  historyTitle: { fontSize: 13, fontWeight: "600", color: extraColors.foregroundSoft, marginBottom: 8 },
  historyRow: { flexDirection: "row", alignItems: "center", gap: 8, paddingVertical: 6, paddingHorizontal: 4, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.secondary },
  historyTime: { fontSize: 11, color: extraColors.subtle, width: 82 },
  historyQuestion: { flex: 1, fontSize: 12, color: extraColors.foregroundSoft },
  historyCount: { fontSize: 11, color: extraColors.subtle, width: 30, textAlign: "right" },
});
