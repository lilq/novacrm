/** I4 Copilot（P01 增强，双端 1:1）：自由文本 → M0 意图路由 → 提案卡（确认才执行）。
 * 无对象上下文的「跟进/补要素」会被 clarify（不瞎猜）；带上下文的入口从详情页跳转（route params context）。 */

import React, { useState } from "react";
import { View, Text, ScrollView, TextInput, TouchableOpacity, StyleSheet, Alert } from "react-native";
import { apiPost, ApiError } from "../api/client";

interface CopilotAction {
  action_id: string; tool_id: string; description: string;
  args: Record<string, unknown>; evidence: string | null; effect: string;
}
interface CopilotResp {
  status: string; actions: CopilotAction[];
  restricted: { tool_id: string; reason: string }[]; clarify: string | null;
  classify_mode: string; degraded: boolean; replayed?: boolean; reject_reasons?: string[];
}

const TOOL_LABEL: Record<string, string> = {
  "crm.task.create": "建任务",
  "crm.activity.create": "写跟进",
  "crm.opportunity.update": "补全商机要素",
};

export default function CopilotScreen({ route }: { route?: { params?: { context?: Record<string, number> } } }) {
  const [text, setText] = useState("");
  const [resp, setResp] = useState<CopilotResp | null>(null);
  const [busy, setBusy] = useState(false);
  const [decided, setDecided] = useState<Record<string, string>>({});
  const context = route?.params?.context;

  const ask = async () => {
    if (text.trim().length < 10 || busy) return;
    setBusy(true);
    try {
      const r = await apiPost<CopilotResp>("/ai/copilot", { text: text.trim(), context: context ?? null });
      setResp(r);
    } catch (e) {
      Alert.alert("助手不可用", e instanceof ApiError ? e.message : "稍后再试");
    } finally {
      setBusy(false);
    }
  };

  const decide = async (actionId: string, confirm: boolean) => {
    setBusy(true);
    try {
      const r = await apiPost<{ status: string }>(`/ai/actions/${actionId}/confirm`, { confirm });
      setDecided((m) => ({ ...m, [actionId]: r.status }));
    } catch (e) {
      Alert.alert("执行失败", e instanceof ApiError ? e.message : "稍后再试");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ScrollView style={{ flex: 1, backgroundColor: "#f5f6f8" }} contentContainerStyle={{ padding: 16 }}>
      <Text style={styles.intro}>
        告诉助手你要做什么（建任务 / 写跟进 / 补全商机要素）。所有写动作先出提案卡，你确认后才执行——AI 不直接改数据。
      </Text>
      {context ? <Text style={styles.ctx}>已带上下文：{JSON.stringify(context)}</Text> : <Text style={styles.ctx}>无页面上下文（跟进/补要素类诉求会先反问）</Text>}
      <TextInput
        style={styles.input} multiline placeholder="例如：给客户建个任务：下周三前提交技术方案，截止2026-11-25"
        value={text} onChangeText={setText}
      />
      <TouchableOpacity style={[styles.primary, (busy || text.trim().length < 10) && { opacity: 0.5 }]} onPress={ask} disabled={busy}>
        <Text style={{ color: "#fff", fontWeight: "600", fontSize: 14 }}>{busy ? "解析中…" : "让助手规划"}</Text>
      </TouchableOpacity>

      {resp && (
        <View style={{ marginTop: 14 }}>
          <Text style={styles.meta}>
            路由：{resp.classify_mode === "llm" ? "模型意图分类" : "规则兜底"}{resp.degraded ? "（模型不可用已降级）" : ""}{resp.replayed ? " · 同内容重放" : ""}
          </Text>
          {resp.status === "failed" && (
            <View style={styles.failBox}>
              <Text style={{ color: "#b91c1c", fontSize: 12 }}>产出未通过验收（已打回一次）：{(resp.reject_reasons ?? []).join("；")} —— 已升级人工</Text>
            </View>
          )}
          {resp.clarify && (
            <View style={styles.clarifyBox}><Text style={{ color: "#b45309", fontSize: 13 }}>❓ {resp.clarify}</Text></View>
          )}
          {resp.actions.map((a) => (
            <View key={a.action_id} style={styles.card}>
              <View style={{ flexDirection: "row", alignItems: "center" }}>
                <Text style={styles.cardTitle}>{TOOL_LABEL[a.tool_id] ?? a.tool_id}</Text>
                <Text style={styles.cardTag}>{a.effect}</Text>
                {decided[a.action_id] ? (
                  <Text style={{ marginLeft: "auto", fontSize: 12, color: decided[a.action_id] === "executed" ? "#16a34a" : "#6b7280" }}>
                    {decided[a.action_id] === "executed" ? "已执行 ✓" : decided[a.action_id]}
                  </Text>
                ) : null}
              </View>
              <Text style={styles.cardDesc}>{a.description}</Text>
              <Text style={styles.cardArgs}>{JSON.stringify(a.args, null, 2)}</Text>
              {a.evidence ? <Text style={styles.cardEvidence}>原文依据：「{a.evidence}」</Text> : null}
              {!decided[a.action_id] && (
                <View style={{ flexDirection: "row", gap: 10, marginTop: 10 }}>
                  <TouchableOpacity style={[styles.btn, { backgroundColor: "#e5e7eb" }]} onPress={() => decide(a.action_id, false)} disabled={busy}>
                    <Text style={{ color: "#374151", fontSize: 13 }}>拒绝</Text>
                  </TouchableOpacity>
                  <TouchableOpacity style={[styles.btn, { backgroundColor: "#16a34a" }]} onPress={() => decide(a.action_id, true)} disabled={busy}>
                    <Text style={{ color: "#fff", fontSize: 13, fontWeight: "600" }}>确认执行</Text>
                  </TouchableOpacity>
                </View>
              )}
            </View>
          ))}
          {resp.restricted.length > 0 && (
            <View style={styles.restrictedBox}>
              {resp.restricted.map((x, i) => (
                <Text key={i} style={{ color: "#6b7280", fontSize: 12, lineHeight: 18 }}>⛔ {x.tool_id}：{x.reason}</Text>
              ))}
            </View>
          )}
        </View>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  intro: { fontSize: 13, color: "#6b7280", lineHeight: 20, marginBottom: 8 },
  ctx: { fontSize: 11, color: "#9ca3af", marginBottom: 10 },
  input: { backgroundColor: "#fff", borderRadius: 10, padding: 12, fontSize: 14, minHeight: 90, textAlignVertical: "top" },
  primary: { backgroundColor: "#2563eb", borderRadius: 10, padding: 12, alignItems: "center", marginTop: 10 },
  meta: { fontSize: 11, color: "#9ca3af", marginBottom: 8 },
  clarifyBox: { backgroundColor: "#fffbeb", borderWidth: 1, borderColor: "#fcd34d", borderRadius: 10, padding: 10, marginBottom: 8 },
  failBox: { backgroundColor: "#fef2f2", borderRadius: 10, padding: 10, marginBottom: 8 },
  card: { backgroundColor: "#fff", borderRadius: 10, padding: 12, marginBottom: 10 },
  cardTitle: { fontSize: 14, fontWeight: "600" },
  cardTag: { fontSize: 10, color: "#9ca3af", marginLeft: 8 },
  cardDesc: { fontSize: 12, color: "#6b7280", marginTop: 2 },
  cardArgs: { fontSize: 11, color: "#374151", backgroundColor: "#f5f6f8", padding: 8, borderRadius: 6, marginTop: 6 },
  cardEvidence: { fontSize: 11, color: "#16a34a", marginTop: 4 },
  btn: { flex: 1, borderRadius: 8, padding: 10, alignItems: "center" },
  restrictedBox: { backgroundColor: "#f5f6f8", borderRadius: 10, padding: 10 },
});
