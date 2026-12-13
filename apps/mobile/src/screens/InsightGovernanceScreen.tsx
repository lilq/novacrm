/** 洞察治理·移动端（AI_INSIGHT_GOVERNANCE_DESIGN §4.4/§4.10/§4.11）。
 * 改判台账 / Agent 入职文档 / 分类覆盖度 / 预筛试算——营销人员在外也能查看治理数据。
 * 写入类治理动作（发布 manifest、修改 taxonomy）仍由后端权限与审批控制。
 */
import React, { useCallback, useState } from "react";
import { ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface LedgerRow {
  id: string; obj_type: string; obj_id: string; kind: string;
  reason: string | null; caveat: string | null; decided_at: string | null;
}
interface Manifest { id: string; version: number; sha: string; content: Record<string, unknown> }
interface Coverage {
  version: string; total: number; classified: number; unclassified: number;
  coverage: number; suggested_terms: { term: string; count: number }[];
}
interface PrefilterResult {
  action: string; rule_id: string | null; reason: string;
  strong_hits: string[]; weak_hits: string[]; negative_hits: string[];
}

type Tab = "ledger" | "manifest" | "taxonomy" | "prefilter";

export function InsightGovernanceScreen() {
  const [tab, setTab] = useState<Tab>("ledger");
  const [ledger, setLedger] = useState<LedgerRow[]>([]);
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [text, setText] = useState("某市政务云招标公告，预算 1000 万");
  const [pf, setPf] = useState<PrefilterResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [l, m, c] = await Promise.all([
        apiGet<LedgerRow[]>("/insights/governance/decision-ledger?limit=20").catch(() => []),
        apiGet<Manifest | null>("/insights/governance/agent-manifest/active").catch(() => null),
        apiGet<Coverage>("/insights/governance/taxonomy/coverage?limit=50").catch(() => null),
      ]);
      setLedger(l ?? []);
      setManifest(m);
      setCoverage(c);
    } catch (e2) {
      setError(e2 instanceof ApiError ? e2.message : "治理数据加载失败");
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const runPrefilter = async () => {
    setBusy(true); setError(null);
    try { setPf(await apiPost<PrefilterResult>("/insights/governance/prefilter/classify", { text })); }
    catch (e2) { setError(e2 instanceof ApiError ? e2.message : "预筛试算失败"); }
    finally { setBusy(false); }
  };

  if (error && !ledger.length && !manifest && !coverage) return <EmptyState text={error} />;
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
      <View style={S.chipRow}>
        {([["ledger", "改判台账"], ["manifest", "Agent 文档"], ["taxonomy", "分类覆盖"], ["prefilter", "预筛试算"]] as [Tab, string][]).map(([k, label]) => (
          <TouchableOpacity key={k} style={[S.chip, tab === k && S.chipActive]} onPress={() => setTab(k)}>
            <Text style={{ fontSize: 11, color: tab === k ? extraColors.white : extraColors.foregroundSoft }}>{label}</Text>
          </TouchableOpacity>
        ))}
      </View>
      {!!error && <Text style={S.err}>{error}</Text>}
      {tab === "ledger" && (
        <View style={S.card}>
          <Text style={S.title}>人工改判台账（近 20 条）</Text>
          {ledger.map((r) => (
            <View key={r.id} style={S.row}>
              <Text style={S.rowTitle}>{r.kind} · {r.obj_type}#{r.obj_id}</Text>
              <Text style={S.meta}>{r.reason ?? "—"}{r.caveat ? `（${r.caveat}）` : ""} · {r.decided_at?.slice(0, 16) ?? "—"}</Text>
            </View>
          ))}
          {!ledger.length && <Text style={S.meta}>暂无可查看的改判记录（需 ff_decision_ledger）</Text>}
        </View>
      )}
      {tab === "manifest" && (
        <View style={S.card}>
          <Text style={S.title}>Agent 入职文档</Text>
          {manifest ? (
            <>
              <Text style={S.meta}>v{manifest.version} · sha {manifest.sha.slice(0, 12)}</Text>
              <Text style={S.body}>{JSON.stringify(manifest.content, null, 2).slice(0, 4000)}</Text>
            </>
          ) : <Text style={S.meta}>暂无已批准的 manifest（需 ff_agent_manifest）</Text>}
        </View>
      )}
      {tab === "taxonomy" && (
        <View style={S.card}>
          <Text style={S.title}>分类覆盖度</Text>
          {coverage ? (
            <>
              <Text style={S.meta}>
                版本 {coverage.version} · 已分类 {coverage.classified}/{coverage.total} · 覆盖率 {(coverage.coverage * 100).toFixed(1)}%
              </Text>
              {!!coverage.suggested_terms.length && (
                <Text style={S.body}>
                  新标签建议：{coverage.suggested_terms.map((x) => `${x.term}(${x.count})`).join("、")}
                </Text>
              )}
              <Text style={S.meta}>管理员确认后才生效（不会自动改 taxonomy）</Text>
            </>
          ) : <Text style={S.meta}>暂无可分析条目（需 ff_taxonomy_v2）</Text>}
        </View>
      )}
      {tab === "prefilter" && (
        <View style={S.card}>
          <Text style={S.title}>采集预筛试算</Text>
          <TextInput style={S.input} value={text} onChangeText={setText} multiline placeholder="粘贴一条采集内容" />
          <TouchableOpacity style={S.btn} onPress={runPrefilter} disabled={busy || !text.trim()}>
            <Text style={S.btnText}>{busy ? "试算中…" : "试算"}</Text>
          </TouchableOpacity>
          {pf && (
            <View style={{ marginTop: 10 }}>
              <Text style={S.rowTitle}>判定：{pf.action}（{pf.rule_id ?? "no_rule"}）</Text>
              <Text style={S.meta}>{pf.reason}</Text>
              <Text style={S.meta}>强信号 {pf.strong_hits.join("、") || "—"} · 弱信号 {pf.weak_hits.join("、") || "—"} · 负向 {pf.negative_hits.join("、") || "—"}</Text>
            </View>
          )}
        </View>
      )}
    </ScrollView>
  );
}

const S = StyleSheet.create({
  chipRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginBottom: 10 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 14, paddingHorizontal: 10, paddingVertical: 5 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  card: { backgroundColor: colors.card, borderRadius: 10, padding: 14, marginBottom: 10 },
  title: { fontSize: 15, fontWeight: "600", color: colors.foreground, marginBottom: 6 },
  row: { paddingVertical: 8, borderTopWidth: 1, borderTopColor: extraColors.hairline },
  rowTitle: { fontSize: 13, color: extraColors.foregroundSoft },
  meta: { fontSize: 11, color: colors.mutedForeground, marginTop: 2 },
  body: { fontSize: 12, lineHeight: 18, color: extraColors.foregroundSoft, marginTop: 8 },
  input: { borderWidth: 1, borderColor: colors.border, borderRadius: 8, padding: 10, minHeight: 80, fontSize: 12, color: colors.foreground },
  btn: { backgroundColor: colors.primary, borderRadius: 8, paddingHorizontal: 12, paddingVertical: 8, marginTop: 8, alignSelf: "flex-start" },
  btnText: { color: extraColors.white, fontSize: 12, fontWeight: "600" },
  err: { fontSize: 12, color: colors.destructive, backgroundColor: extraColors.dangerBg, borderRadius: 6, padding: 8, marginBottom: 8 },
});
