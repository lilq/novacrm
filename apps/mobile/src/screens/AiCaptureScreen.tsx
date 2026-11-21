/** AI 录入（APP 主场）：粘贴/口述拜访记录 → 大模型结构化抽取（证据回指）→ 人确认写库。 */

import React, { useState } from "react";
import { View, Text, TextInput, TouchableOpacity, StyleSheet, ScrollView, Alert } from "react-native";
import { apiGet, apiPost } from "../api/client";

interface CaptureResult {
  action_id: string;
  run_id: string;
  status: string;
  extraction: Record<string, unknown>;
  endpoint: string;
  tokens: { in: number; out: number };
  latency_ms: number;
  evidence_tier: string;
}

const FIELDS: [string, string][] = [
  ["project_name", "项目名称"],
  ["customer_name", "客户单位"],
  ["contact_name", "联系人"],
  ["contact_mobile", "联系电话"],
  ["intent_amount", "意向金额（元）"],
  ["tender_code", "招标编号"],
  ["stage_hint", "阶段判断"],
  ["commitment", "客户承诺"],
  ["risk", "风险提示"],
  ["next_step", "下一步建议"],
];

export default function AiCaptureScreen({ navigation }: { navigation: { goBack: () => void; navigate: (s: string, p?: object) => void } }) {
  const [raw, setRaw] = useState("");
  const [result, setResult] = useState<CaptureResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const capture = async () => {
    if (raw.trim().length < 10) {
      Alert.alert("提示", "请输入至少 10 个字的拜访/沟通记录");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const data = await apiPost<CaptureResult>("/ai/capture", { raw_text: raw.trim() });
      setResult(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "解析失败");
    } finally {
      setBusy(false);
    }
  };

  const decide = async (confirm: boolean) => {
    if (!result) return;
    setBusy(true);
    try {
      const d = await apiPost<{ status: string; lead_id?: number }>(`/ai/actions/${result.action_id}/confirm`, { confirm });
      if (d.status === "confirmed" && d.lead_id) {
        Alert.alert("已创建线索", `线索编号 ${String(d.lead_id).slice(-8)}，可在「线索」Tab 查看`, [
          { text: "查看线索", onPress: () => navigation.navigate("LeadDetail", { id: d.lead_id! }) },
          { text: "返回", onPress: () => navigation.goBack() },
        ]);
      } else {
        navigation.goBack();
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };

  const extraction = (result?.extraction ?? {}) as Record<string, unknown>;
  const evidence = (extraction.evidence ?? {}) as Record<string, string>;

  return (
    <ScrollView style={styles.container} keyboardShouldPersistTaps="handled">
      {!result && (
        <>
          <Text style={styles.hint}>
            把刚才的拜访/电话沟通用几句话描述出来，AI 自动生成线索（时间、金额、联系人自动结构化）。
            输出是提案卡，确认后才写入系统。
          </Text>
          <TextInput
            style={[styles.input, { height: 120 }]}
            placeholder="例：今天下午拜访了杭州湾建设集团的王总，对接总部大楼幕墙项目，意向金额800万，客户关注工期，下一步发方案，电话13911112222"
            value={raw}
            onChangeText={setRaw}
            multiline
          />
          {error && <Text style={styles.error}>{error}</Text>}
          <TouchableOpacity style={styles.button} onPress={capture} disabled={busy || raw.trim().length < 10}>
            <Text style={styles.buttonText}>{busy ? "大模型解析中（约 5-15 秒）…" : "🤖 AI 解析"}</Text>
          </TouchableOpacity>
        </>
      )}

      {result && (
        <>
          <View style={styles.metaCard}>
            <Text style={styles.metaText}>
              解析完成：{result.tokens.in}/{result.tokens.out} tokens · {result.latency_ms}ms · 证据等级 {result.evidence_tier}
            </Text>
          </View>
          {FIELDS.map(([key, label]) => {
            const v = extraction[key];
            const ev = evidence[key];
            return (
              <View key={key} style={styles.fieldRow}>
                <Text style={styles.fieldLabel}>{label}</Text>
                <View style={{ flex: 1 }}>
                  <Text style={styles.fieldValue}>{v == null || v === "" ? "-" : String(v)}</Text>
                  {!!ev && <Text style={styles.evidence}>「{String(ev)}」← 原文回指</Text>}
                </View>
              </View>
            );
          })}
          {error && <Text style={styles.error}>{error}</Text>}
          <TouchableOpacity style={[styles.button, styles.confirm]} onPress={() => decide(true)} disabled={busy}>
            <Text style={styles.buttonText}>{busy ? "写入中…" : "✅ 确认采纳（创建线索）"}</Text>
          </TouchableOpacity>
          <TouchableOpacity style={styles.rejectButton} onPress={() => decide(false)} disabled={busy}>
            <Text style={{ color: "#6b7280", textAlign: "center" }}>拒绝采纳</Text>
          </TouchableOpacity>
        </>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, padding: 16, backgroundColor: "#f5f6f8" },
  hint: { fontSize: 13, color: "#6b7280", marginBottom: 12, lineHeight: 20 },
  input: { backgroundColor: "#fff", borderRadius: 10, padding: 12, marginBottom: 12, fontSize: 14, textAlignVertical: "top" },
  button: { backgroundColor: "#2563eb", borderRadius: 10, padding: 14, alignItems: "center", marginBottom: 10 },
  confirm: { backgroundColor: "#16a34a" },
  buttonText: { color: "#fff", fontWeight: "600" },
  rejectButton: { padding: 12, alignItems: "center" },
  error: { color: "#dc2626", backgroundColor: "#fef2f2", padding: 8, borderRadius: 8, marginBottom: 10, fontSize: 13 },
  metaCard: { backgroundColor: "#eff6ff", borderRadius: 10, padding: 10, marginBottom: 10 },
  metaText: { fontSize: 12, color: "#1d4ed8" },
  fieldRow: { backgroundColor: "#fff", borderRadius: 10, padding: 12, marginBottom: 6, flexDirection: "row" },
  fieldLabel: { fontSize: 13, color: "#6b7280", width: 90 },
  fieldValue: { fontSize: 13 },
  evidence: { fontSize: 11, color: "#16a34a", marginTop: 2 },
});
