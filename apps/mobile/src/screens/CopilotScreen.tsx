/** I4 Copilot（P01 增强，双端 1:1）：自由文本 → M0 意图路由 → 提案卡（确认才执行）。
 * 无对象上下文的「跟进/补要素」会被 clarify（不瞎猜）；带上下文的入口从详情页跳转（route params context）。
 * 历史提案（P43 双端 1:1）：未处理提案跨会话不丢失——进入本页即加载 proposed 列表，可直接确认/拒绝。 */

import React, { useCallback, useState } from "react";
import { View, Text, ScrollView, TextInput, TouchableOpacity, StyleSheet, Alert, Modal } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet, apiPost, ApiError } from "../api/client";
import { isStepupChallenge, type StepupGrant } from "@nova/api-client";
import { AiBadge, DegradedNotice, UndoCard } from "../components/aiui";
import { colors, extraColors } from "../theme/tokens";

interface CopilotAction {
  action_id: string; tool_id: string; description: string;
  args: Record<string, unknown>; evidence: string | null; effect: string;
  ledger?: string; // "ai_plan" = Plan 单轨（I5 ADR-019）；缺省 = 遗留 ai_action 卡
}
interface CopilotResp {
  status: string; actions: CopilotAction[];
  restricted: { tool_id: string; reason: string }[]; clarify: string | null;
  classify_mode: string; degraded: boolean; replayed?: boolean; reject_reasons?: string[];
}
interface HistAction {
  id: string; kind: string; status: string;
  diff: { tool_call?: { tool_id: string; args: Record<string, unknown> }; create_lead?: Record<string, unknown> } | null;
  evidence: Record<string, unknown> | null;
  proposed_by: number; confirmed_by: number | null; time: string;
  ledger?: string; // "ai_plan" = ai_plan 待确认 Plan；缺省 = ai_action 遗留卡
}
interface AutoAction {
  id: string; tool_id: string | null; status: string; args: Record<string, unknown> | null; time: string;
}

const TOOL_LABEL: Record<string, string> = {
  "crm.task.create": "建任务",
  "crm.activity.create": "写跟进",
  "crm.opportunity.update": "补全商机要素",
};

// 撤销窗口截止显示（后端按 72h 可配裁决——前端 +72h 估显示值，与 web 治理台一致）
const undoDeadline = (time: string) => {
  const t = new Date(time);
  if (Number.isNaN(t.getTime())) return undefined;
  return new Date(t.getTime() + 72 * 3600 * 1000).toLocaleString();
};

export default function CopilotScreen({ route }: { route?: { params?: { context?: Record<string, number> } } }) {
  const [text, setText] = useState("");
  const [resp, setResp] = useState<CopilotResp | null>(null);
  const [busy, setBusy] = useState(false);
  const [pkgCommands, setPkgCommands] = useState<{ package_id: string; command: string }[]>([]);
  const [decided, setDecided] = useState<Record<string, string>>({});
  const [stepup, setStepup] = useState<{ planId: string; grant?: StepupGrant; typed: string; err?: string } | null>(null);
  const [hist, setHist] = useState<HistAction[]>([]);
  const [autoActions, setAutoActions] = useState<AutoAction[]>([]);
  const context = route?.params?.context;

  // P43：每次进入/操作后刷新未处理提案，跨会话不丢——I5 起新提案在 ai_plan（pending），遗留 capture 卡在 ai_action（proposed）
  const loadHist = useCallback(async () => {
    try {
      const all = await apiGet<HistAction[]>("/ai/actions");
      const legacy = all.filter((a) => a.status === "proposed").map((a) => ({ ...a, ledger: undefined as string | undefined }));
      try {
        const plans = await apiGet<{ plans: { id: string; op: string; status: string; diff: { tool_call?: { tool_id: string; args: Record<string, unknown> } } | null; reason: string | null; proposed_by: string; time: string }[] }>(`/ai/gov/plans?status=pending`);
        const planCards: HistAction[] = (plans.plans ?? []).map((p) => ({
          id: p.id, kind: "plan", status: p.status,
          diff: { tool_call: p.diff?.tool_call ? { tool_id: p.diff.tool_call.tool_id, args: p.diff.tool_call.args } : undefined },
          evidence: null, proposed_by: Number(p.proposed_by), confirmed_by: null, time: p.time,
          ledger: "ai_plan",
        }));
        setHist([...planCards, ...legacy]);
      } catch { setHist(legacy); } // Plan 列表失败时至少保留遗留卡
    } catch { /* 提案历史加载失败不打断主流程 */ }
  }, []);

  // C-R10/P1-05（双端 1:1）：L1 自动动作与撤销窗口内可撤销卡——与 web 治理台同一数据源与接口
  const loadAutoActions = useCallback(async () => {
    try {
      const data = await apiGet<{ auto_actions: AutoAction[] }>("/ai/gov/plans");
      setAutoActions((data.auto_actions ?? []).slice(0, 20));
    } catch { /* 自动执行记录加载失败不打断主流程 */ }
  }, []);
  // CC12：已安装技能包声明的快捷指令（声明式；点击仅填入输入框，不自动执行）
  const loadCommands = useCallback(async () => {
    try {
      const r = await apiGet<{ enabled: boolean; commands: { package_id: string; command: string }[] }>("/ai/packages/commands");
      setPkgCommands((r.commands ?? []).slice(0, 8));
    } catch { setPkgCommands([]); }
  }, []);
  useFocusEffect(useCallback(() => { loadHist(); loadAutoActions(); loadCommands(); },
    [loadHist, loadAutoActions, loadCommands]));
  useFocusEffect(useCallback(() => { loadHist(); }, [loadHist]));

  const ask = async () => {
    if (text.trim().length < 10 || busy) return;
    setBusy(true);
    try {
      const r = await apiPost<CopilotResp>("/ai/copilot", { text: text.trim(), context: context ?? null });
      setResp(r);
      await loadHist();
    } catch (e) {
      Alert.alert("助手不可用", e instanceof ApiError ? e.message : "稍后再试");
    } finally {
      setBusy(false);
    }
  };

  const decide = async (actionId: string, confirm: boolean, ledger?: string, stepupCode?: string) => {
    setBusy(true);
    try {
      // I5 ADR-019：copilot 写意图单轨 ai_plan——确认走 /ai/gov/plans/{id}/accept|reject；capture 卡走旧端点
      const r = ledger === "ai_plan"
        ? await apiPost<{ status: string }>(`/ai/gov/plans/${actionId}/${confirm ? "accept" : "reject"}`,
            { note: null, ...(stepupCode ? { stepup_code: stepupCode } : {}) })
        : await apiPost<{ status: string }>(`/ai/actions/${actionId}/confirm`, { confirm });
      setDecided((m) => ({ ...m, [actionId]: r.status }));
      await loadHist();
    } catch (e) {
      // EV8 逐笔授权：423 STEPUP.* → 签发一次性授权码并打开确认框（后端为唯一事实源，前端不读 flag）
      if (e instanceof ApiError && confirm && ledger === "ai_plan" && isStepupChallenge(e.code)) {
        try {
          const grant = await apiPost<StepupGrant>(`/ai/gov/plans/${actionId}/authorize-challenge`, {});
          setStepup({ planId: actionId, grant, typed: "" });
        } catch { Alert.alert("授权失败", "授权码签发失败，请稍后重试"); }
        return;
      }
      Alert.alert("执行失败", e instanceof ApiError ? e.message : "稍后再试");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
    <ScrollView style={{ flex: 1, backgroundColor: extraColors.surfaceAlt }} contentContainerStyle={{ padding: 16 }}>
      <Text style={styles.intro}>
        告诉助手你要做什么（建任务 / 写跟进 / 补全商机要素）。所有写动作先出提案卡，你确认后才执行——AI 不直接改数据。
      </Text>
      {context ? <Text style={styles.ctx}>已带上下文：{JSON.stringify(context)}</Text> : <Text style={styles.ctx}>无页面上下文（跟进/补要素类诉求会先反问）</Text>}
      {pkgCommands.length > 0 && (
        <View style={styles.cmdRow}>
          {pkgCommands.map((c) => (
            <TouchableOpacity key={`${c.package_id}:${c.command}`} style={styles.cmdChip}
              onPress={() => setText((t) => (t ? `${t} ${c.command}` : c.command))}>
              <Text style={styles.cmdText}>{c.command}</Text>
            </TouchableOpacity>
          ))}
        </View>
      )}
      <TextInput
        style={styles.input} multiline placeholder="例如：给客户建个任务：下周三前提交技术方案，截止2026-11-25"
        value={text} onChangeText={setText}
      />
      <TouchableOpacity style={[styles.primary, (busy || text.trim().length < 10) && { opacity: 0.5 }]} onPress={ask} disabled={busy}>
        <Text style={{ color: extraColors.white, fontWeight: "600", fontSize: 14 }}>{busy ? "解析中…" : "让助手规划"}</Text>
      </TouchableOpacity>

      {resp && (
        <View style={{ marginTop: 14 }}>
          <Text style={styles.meta}>
            路由：{resp.classify_mode === "llm" ? "模型意图分类" : "规则兜底"}{resp.replayed ? " · 同内容重放" : ""}
          </Text>
          {resp.degraded ? <DegradedNotice reason="模型不可用——本轮为规则兜底（关键词意图分类），产出仍走人工确认" /> : null}
          {resp.status === "failed" && (
            <View style={styles.failBox}>
              <Text style={{ color: "#b91c1c", fontSize: 12 }}>产出未通过验收（已打回一次）：{(resp.reject_reasons ?? []).join("；")} —— 已升级人工</Text>
            </View>
          )}
          {resp.clarify && (
            <View style={styles.clarifyBox}><Text style={{ color: extraColors.warning, fontSize: 13 }}>❓ {resp.clarify}</Text></View>
          )}
          {resp.actions.map((a) => (
            <View key={a.action_id} style={styles.card}>
              <View style={{ flexDirection: "row", alignItems: "center" }}>
                <Text style={styles.cardTitle}>{TOOL_LABEL[a.tool_id] ?? a.tool_id}</Text>
                <AiBadge />
                <Text style={styles.cardTag}>{a.effect}</Text>
                {decided[a.action_id] ? (
                  <Text style={{ marginLeft: "auto", fontSize: 12, color: decided[a.action_id] === "executed" ? extraColors.successSolid : colors.mutedForeground }}>
                    {decided[a.action_id] === "executed" ? "已执行 ✓" : decided[a.action_id]}
                  </Text>
                ) : null}
              </View>
              <Text style={styles.cardDesc}>{a.description}</Text>
              <Text style={styles.cardArgs}>{JSON.stringify(a.args, null, 2)}</Text>
              {a.evidence ? <Text style={styles.cardEvidence}>原文依据：「{a.evidence}」</Text> : null}
              {!decided[a.action_id] && (
                <View style={{ flexDirection: "row", gap: 10, marginTop: 10 }}>
                  <TouchableOpacity style={[styles.btn, { backgroundColor: extraColors.hairline }]} onPress={() => decide(a.action_id, false, a.ledger)} disabled={busy}>
                    <Text style={{ color: extraColors.foregroundSoft, fontSize: 13 }}>拒绝</Text>
                  </TouchableOpacity>
                  <TouchableOpacity style={[styles.btn, { backgroundColor: extraColors.successSolid }]} onPress={() => decide(a.action_id, true, a.ledger)} disabled={busy}>
                    <Text style={{ color: extraColors.white, fontSize: 13, fontWeight: "600" }}>确认执行</Text>
                  </TouchableOpacity>
                </View>
              )}
            </View>
          ))}
          {resp.restricted.length > 0 && (
            <View style={styles.restrictedBox}>
              {resp.restricted.map((x, i) => (
                <Text key={i} style={{ color: colors.mutedForeground, fontSize: 12, lineHeight: 18 }}>⛔ {x.tool_id}：{x.reason}</Text>
              ))}
            </View>
          )}
        </View>
      )}

      {autoActions.length > 0 && (
        <View style={{ marginTop: 18 }}>
          <Text style={styles.histTitle}>自动执行（L1 · 撤销窗口 72h）</Text>
          {autoActions.map((a) => (
            a.status === "auto_applied" ? (
              <UndoCard
                key={a.id} actionId={a.id}
                title={`自动动作：${a.tool_id ?? "tool"}`}
                detail={a.args ? JSON.stringify(a.args).slice(0, 120) : undefined}
                deadline={undoDeadline(a.time)}
                onUndone={() => { loadAutoActions(); loadHist(); }}
              />
            ) : (
              <View key={a.id} style={styles.card}>
                <Text style={styles.cardTitle}>{a.tool_id ?? "tool"}</Text>
                <Text style={{ fontSize: 11, color: colors.mutedForeground, marginTop: 2 }}>已撤销 · {a.time.slice(0, 16).replace("T", " ")}</Text>
              </View>
            )
          ))}
        </View>
      )}

      {hist.length > 0 && (
        <View style={{ marginTop: 18 }}>
          <Text style={styles.histTitle}>待确认的历史提案（{hist.length}）——换设备/刷新后不丢失</Text>
          {hist.map((a) => {
            const tc = a.diff?.tool_call;
            const done = decided[a.id];
            return (
              <View key={a.id} style={styles.card}>
                <View style={{ flexDirection: "row", alignItems: "center" }}>
                  <Text style={styles.cardTitle}>{tc ? (TOOL_LABEL[tc.tool_id ?? ""] ?? tc.tool_id ?? a.kind) : a.kind === "capture" ? "AI 录入（建线索）" : a.kind}</Text>
                  {done && (
                    <Text style={{ marginLeft: "auto", fontSize: 12, color: done === "executed" || done === "confirmed" ? extraColors.successSolid : colors.mutedForeground }}>
                      {done === "executed" || done === "confirmed" ? "已执行 ✓" : done}
                    </Text>
                  )}
                </View>
                {tc && <Text style={styles.cardArgs}>{JSON.stringify(tc.args, null, 2)}</Text>}
                {!tc && a.diff?.create_lead != null && (
                  <Text style={styles.cardArgs}>线索：{String((a.diff.create_lead as { project_name?: string }).project_name ?? "-")}</Text>
                )}
                {!done && (
                  <View style={{ flexDirection: "row", gap: 10, marginTop: 10 }}>
                    <TouchableOpacity style={[styles.btn, { backgroundColor: extraColors.hairline }]} onPress={() => decide(a.id, false, a.ledger)} disabled={busy}>
                      <Text style={{ color: extraColors.foregroundSoft, fontSize: 13 }}>拒绝</Text>
                    </TouchableOpacity>
                    <TouchableOpacity style={[styles.btn, { backgroundColor: extraColors.successSolid }]} onPress={() => decide(a.id, true, a.ledger)} disabled={busy}>
                      <Text style={{ color: extraColors.white, fontSize: 13, fontWeight: "600" }}>确认执行</Text>
                    </TouchableOpacity>
                  </View>
                )}
              </View>
            );
          })}
        </View>
      )}
    </ScrollView>
      {/* EV8 逐笔授权确认（一次性码，绑定当前 Plan，防转发/重放；后端 423 驱动，前端不读 flag） */}
      <Modal visible={stepup !== null} transparent animationType="fade" onRequestClose={() => setStepup(null)}>
        <View style={{ flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", padding: 24 }}>
          <View style={{ backgroundColor: extraColors.white, borderRadius: 12, padding: 16 }}>
            <Text style={{ fontSize: 16, fontWeight: "600", marginBottom: 8 }}>逐笔授权确认</Text>
            <Text style={{ fontSize: 12, color: "#6b7280", marginBottom: 8 }}>
              该操作需要逐笔授权。授权码绑定当前待办，一次性有效（10 分钟内），请抄写完成确认。
            </Text>
            <View style={{ backgroundColor: "#f3f4f6", borderRadius: 8, padding: 12, marginBottom: 8 }}>
              <Text style={{ fontSize: 20, letterSpacing: 6, textAlign: "center", fontWeight: "600" }}>
                {stepup?.grant?.code ?? "签发中…"}
              </Text>
            </View>
            <TextInput
              style={{ borderWidth: 1, borderColor: "#d1d5db", borderRadius: 8, padding: 10, marginBottom: 4 }}
              placeholder="输入上方授权码"
              value={stepup?.typed ?? ""}
              onChangeText={(v) => setStepup((s0) => (s0 ? { ...s0, typed: v, err: undefined } : s0))}
              autoCapitalize="characters"
            />
            {!!stepup?.err && <Text style={{ color: "#dc2626", fontSize: 12, marginBottom: 4 }}>{stepup.err}</Text>}
            <View style={{ flexDirection: "row", justifyContent: "flex-end", gap: 8, marginTop: 8 }}>
              <TouchableOpacity style={{ paddingVertical: 8, paddingHorizontal: 14, borderRadius: 8, borderWidth: 1, borderColor: "#d1d5db" }}
                onPress={() => setStepup(null)}>
                <Text>取消</Text>
              </TouchableOpacity>
              <TouchableOpacity style={{ paddingVertical: 8, paddingHorizontal: 14, borderRadius: 8, backgroundColor: "#16a34a" }}
                onPress={async () => {
                  if (!stepup?.typed.trim()) { setStepup((s0) => (s0 ? { ...s0, err: "请输入授权码" } : s0)); return; }
                  const s0 = stepup;
                  setStepup(null);
                  await decide(s0.planId, true, "ai_plan", s0.typed.trim());
                }}>
                <Text style={{ color: extraColors.white }}>确认并提交</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </>
  );
}

const styles = StyleSheet.create({
  intro: { fontSize: 13, color: colors.mutedForeground, lineHeight: 20, marginBottom: 8 },
  ctx: { fontSize: 11, color: extraColors.subtle, marginBottom: 10 },
  input: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, fontSize: 14, minHeight: 90, textAlignVertical: "top" },
  primary: { backgroundColor: colors.primary, borderRadius: 10, padding: 12, alignItems: "center", marginTop: 10 },
  meta: { fontSize: 11, color: extraColors.subtle, marginBottom: 8 },
  clarifyBox: { backgroundColor: "#fffbeb", borderWidth: 1, borderColor: "#fcd34d", borderRadius: 10, padding: 10, marginBottom: 8 },
  failBox: { backgroundColor: "#fef2f2", borderRadius: 10, padding: 10, marginBottom: 8 },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 10 },
  cardTitle: { fontSize: 14, fontWeight: "600" },
  cardTag: { fontSize: 10, color: extraColors.subtle, marginLeft: 8 },
  cardDesc: { fontSize: 12, color: colors.mutedForeground, marginTop: 2 },
  cardArgs: { fontSize: 11, color: extraColors.foregroundSoft, backgroundColor: extraColors.surfaceAlt, padding: 8, borderRadius: 6, marginTop: 6 },
  cardEvidence: { fontSize: 11, color: extraColors.successSolid, marginTop: 4 },
  btn: { flex: 1, borderRadius: 8, padding: 10, alignItems: "center" },
  restrictedBox: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10 },
  histTitle: { fontSize: 13, fontWeight: "600", color: extraColors.foregroundSoft, marginBottom: 8 },
  cmdRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginBottom: 8 },
  cmdChip: { borderWidth: 1, borderColor: extraColors.hairline, borderRadius: 12, paddingHorizontal: 8, paddingVertical: 3 },
  cmdText: { fontSize: 11, color: colors.mutedForeground },
});
