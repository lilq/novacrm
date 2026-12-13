/** 设置（P53 基础版，双端 1:1）：功能开关自助管理（租户级 toggle）。 */

import { EmptyState } from "../components/ui";
import React, { useCallback, useState } from "react";
import { ScrollView, View, Text, TextInput, StyleSheet, TouchableOpacity, RefreshControl, Alert, Linking } from "react-native";
import { useFocusEffect, useNavigation } from "@react-navigation/native";
import { api, apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";
import { AiMcpAgentGrantsPanel } from "./AiOpsPanels";

interface FlagsResp { [key: string]: { tenant_id: number | null; enabled: boolean }[] }

const FLAG_LABELS: Record<string, { label: string; toggleable: boolean; hint?: string }> = {
  ff_daily_brief: { label: "每日简报", toggleable: true, hint: "工作台显示跟进建议" },
  ff_pool_rules: { label: "线索/客户公海", toggleable: true, hint: "自动回收与领取" },
  ff_rag: { label: "知识问答（问一问）", toggleable: true, hint: "开启后知识库检索/引用/反馈可用（入库管理不受限）" },
  ff_ai_capture: { label: "AI 智能录入/抽取/起草", toggleable: true, hint: "拜访记录、合同发票、话术、采集（与 PC 设置页同一开关）" },
  ff_tools: { label: "AI 工具助手（Copilot）", toggleable: true, hint: "建任务/写跟进/补全要素——全部先提案、确认才执行" },
  ff_org_roles: { label: "组织与角色", toggleable: false },
  ff_mobile_app: { label: "APP 端能力", toggleable: false },
  ff_kill_switch: { label: "AI 全局止血", toggleable: true, hint: "开启后所有 AI 入口暂停，业务读写不受影响" },
};

interface Wf {
  id: string; name: string; description?: string | null; dsl: Record<string, unknown>;
  enabled: boolean; dsl_version: number; time?: string;
}
interface McpSrv {
  id: number; name: string; scope: string[]; allowed_tools: string[]; status: string;
  granted: boolean; health_status?: string | null;
}
const WF_SAMPLE = JSON.stringify({
  trigger: { event: "crm.lead.created", conditions: [{ field: "payload.status", op: "eq", value: 1 }] },
  actions: [{ type: "suggestion", conclusion: "新线索待评估", next_step: "打开线索详情" }],
}, null, 2);

export default function SettingsScreen() {
  const nav = useNavigation<any>();
  const [flags, setFlags] = useState<FlagsResp>({});
  const [workflows, setWorkflows] = useState<Wf[]>([]);
  const [wfName, setWfName] = useState("");
  const [wfDsl, setWfDsl] = useState(WF_SAMPLE);
  const [mcpServers, setMcpServers] = useState<McpSrv[]>([]);
  const [mcpAdmin, setMcpAdmin] = useState(false);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setFlags(await apiGet<FlagsResp>("/flags"));
      try { const wf = await apiGet<{ items: Wf[] }>("/ai/workflows"); setWorkflows(wf.items ?? []); }
      catch { setWorkflows([]); }  // 非管理员 403：不展示工作流区
      try {
        const mc = await apiGet<{ items: McpSrv[]; admin: boolean }>("/mcp/servers");
        setMcpServers(mc.items ?? []); setMcpAdmin(!!mc.admin);
      } catch { setMcpServers([]); setMcpAdmin(false); }
    } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const isOn = (key: string) => (flags[key] ?? []).some((r) => r.enabled);

  const toggle = async (key: string) => {
    try {
      await apiPost("/flags/set", { flag_key: key, enabled: !isOn(key) });
      await load();
    } catch (e) {
      Alert.alert("操作失败", e instanceof Error ? e.message : "");
    }
  };
  // V3-P1-4：AI 工作流（列表/启停/运行/新建；DSL 只允许白名单动作）
  const wfToggle = async (w: Wf) => {
    try {
      await api.put(`/ai/workflows/${w.id}`, { name: w.name, description: w.description, dsl: w.dsl, enabled: !w.enabled });
      await load();
    } catch (e) { Alert.alert("操作失败", e instanceof Error ? e.message : ""); }
  };
  const wfRun = async (w: Wf) => {
    try {
      const r = await api.post<{ status: string }>(`/ai/workflows/${w.id}/run`, { payload: {} });
      Alert.alert("已运行", r.status);
      await load();
    } catch (e) { Alert.alert("运行失败", e instanceof Error ? e.message : ""); }
  };
  const wfCreate = async () => {
    if (wfName.trim().length < 2) { Alert.alert("名称太短", "工作流名称至少 2 个字"); return; }
    try {
      const dsl = JSON.parse(wfDsl);
      await api.post("/ai/workflows", { name: wfName.trim(), dsl });
      setWfName("");
      await load();
    } catch (e) { Alert.alert("创建失败", e instanceof Error ? e.message : "检查 DSL JSON"); }
  };
  const mcpConsent = async (s: McpSrv) => {
    try { await api.post(`/mcp/servers/${s.id}/consent`, { scopes: s.scope, tool_allowlist: s.allowed_tools }); await load(); }
    catch (e) { Alert.alert("授权失败", e instanceof Error ? e.message : ""); }
  };
  const mcpRevoke = async (s: McpSrv) => {
    try { await api.del(`/mcp/servers/${s.id}/consent`); await load(); }
    catch (e) { Alert.alert("撤销失败", e instanceof Error ? e.message : ""); }
  };
  const mcpHealth = async (s: McpSrv) => {
    try { const r = await api.post<{ health: string }>(`/mcp/servers/${s.id}/health`, {}); Alert.alert("健康检查", r.health); await load(); }
    catch (e) { Alert.alert("健康检查失败", e instanceof Error ? e.message : ""); }
  };
  const mcpOauth = async (s: McpSrv) => {
    try {
      const r = await api.post<{ authorization_url: string }>(`/mcp/servers/${s.id}/oauth/start`, {});
      await Linking.openURL(r.authorization_url);
    } catch (e) { Alert.alert("OAuth 发起失败", e instanceof Error ? e.message : ""); }
  };
  const wfDelete = (w: Wf) => {
    Alert.alert("删除工作流", `确认删除「${w.name}」？`, [
      { text: "取消", style: "cancel" },
      { text: "删除", style: "destructive", onPress: async () => {
        try { await api.del(`/ai/workflows/${w.id}`); await load(); }
        catch (e) { Alert.alert("删除失败", e instanceof Error ? e.message : ""); }
      } },
    ]);
  };

  return (
    <ScrollView style={{ flex: 1, backgroundColor: extraColors.surfaceAlt }} contentContainerStyle={{ padding: 16 }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}>
      {Object.entries(FLAG_LABELS).map(([key, spec]) => {
        const on = isOn(key);
        return (
          <View key={key} style={styles.row}>
            <View style={{ flex: 1, paddingRight: 10 }}>
              <Text style={styles.label}>{spec.label}</Text>
              <Text style={styles.meta}>{key} · {on ? "已开启" : "已关闭"}{spec.hint ? `（${spec.hint}）` : ""}</Text>
            </View>
            {spec.toggleable && (
              <TouchableOpacity
                style={[styles.switch, on && styles.switchOn]}
                onPress={() => toggle(key)}
                accessibilityLabel={spec.label}
              >
                <View style={[styles.knob, on && styles.knobOn]} />
              </TouchableOpacity>
            )}
          </View>
        );
      })}
      <View style={styles.wfCard}>
        <Text style={styles.label}>AI 工作流</Text>
        <Text style={styles.meta}>V3-P1-4 · 条件 → 通知/建任务 Plan/建议卡（仅租户管理员）</Text>
        {workflows.map((w) => (
          <View key={w.id} style={styles.wfRow}>
            <View style={{ flex: 1, paddingRight: 8 }}>
              <Text style={styles.label}>{w.name} <Text style={styles.meta}>{w.enabled ? "启用" : "停用"} · v{w.dsl_version}</Text></Text>
              <Text style={styles.meta} numberOfLines={2}>{JSON.stringify(w.dsl)}</Text>
            </View>
            <TouchableOpacity style={styles.smallBtn} onPress={() => wfToggle(w)}><Text style={styles.smallBtnText}>{w.enabled ? "停用" : "启用"}</Text></TouchableOpacity>
            <TouchableOpacity style={styles.smallBtn} onPress={() => wfRun(w)}><Text style={styles.smallBtnText}>运行</Text></TouchableOpacity>
            <TouchableOpacity style={styles.smallBtn} onPress={() => wfDelete(w)}><Text style={[styles.smallBtnText, { color: colors.destructive }]}>删除</Text></TouchableOpacity>
          </View>
        ))}
        {!workflows.length && <Text style={styles.meta}>还没有工作流（或当前账号不是租户管理员）</Text>}
        <TextInput style={styles.input} placeholder="工作流名称" value={wfName} onChangeText={setWfName} />
        <TextInput style={[styles.input, styles.dslInput]} multiline placeholder="DSL JSON" value={wfDsl} onChangeText={setWfDsl} />
        <TouchableOpacity style={styles.createBtn} onPress={wfCreate}>
          <Text style={{ color: extraColors.white, fontSize: 13, fontWeight: "600" }}>新建工作流</Text>
        </TouchableOpacity>
      </View>
      {(mcpServers.length > 0 || mcpAdmin) && (
        <View style={styles.wfCard}>
          <Text style={styles.label}>MCP 连接</Text>
          <Text style={styles.meta}>V3-P1-7 · 平台预审 + 租户授权 + 健康（未授权调用 = 0）</Text>
          {mcpServers.map((s) => (
            <View key={s.id} style={styles.wfRow}>
              <View style={{ flex: 1, paddingRight: 8 }}>
                <Text style={styles.label}>{s.name} <Text style={styles.meta}>{s.status} · {s.granted ? "已授权" : "未授权"} · {s.health_status ?? "unknown"}</Text></Text>
                <Text style={styles.meta} numberOfLines={2}>scopes：{s.scope.join("/") || "—"} · 工具：{s.allowed_tools.join("/") || "—"}</Text>
              </View>
              {mcpAdmin && (
                <>
                  <TouchableOpacity style={styles.smallBtn} onPress={() => mcpOauth(s)}><Text style={styles.smallBtnText}>OAuth</Text></TouchableOpacity>
                  <TouchableOpacity style={styles.smallBtn} onPress={() => (s.granted ? mcpRevoke(s) : mcpConsent(s))}>
                    <Text style={styles.smallBtnText}>{s.granted ? "撤销" : "授权"}</Text>
                  </TouchableOpacity>
                  <TouchableOpacity style={styles.smallBtn} onPress={() => mcpHealth(s)}><Text style={styles.smallBtnText}>健康</Text></TouchableOpacity>
                </>
              )}
            </View>
          ))}
          {!mcpServers.length && <Text style={styles.meta}>暂无已预审的 MCP server</Text>}
          {mcpAdmin && mcpServers.length > 0 && <AiMcpAgentGrantsPanel servers={mcpServers} />}
        </View>
      )}
      <TouchableOpacity style={styles.createBtn} onPress={() => nav.navigate("Security")}>
        <Text style={{ color: extraColors.white, fontSize: 13, fontWeight: "600" }}>安全态势（事件 / 出域 / SLA）</Text>
      </TouchableOpacity>
      <EmptyState text="开关为租户级（仅影响本租户）。用量见「AI 团队」相关页面。" />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  row: { backgroundColor: extraColors.white, borderRadius: 10, padding: 14, marginBottom: 8, flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  label: { fontSize: 14, fontWeight: "600" },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 3, lineHeight: 16 },
  switch: { width: 48, height: 26, borderRadius: 13, backgroundColor: colors.border, padding: 2 },
  switchOn: { backgroundColor: colors.primary },
  knob: { width: 22, height: 22, borderRadius: 11, backgroundColor: extraColors.white },
  knobOn: { marginLeft: 22 },
  wfCard: { backgroundColor: extraColors.white, borderRadius: 10, padding: 14, marginTop: 8, marginBottom: 8 },
  wfRow: { flexDirection: "row", alignItems: "center", gap: 6, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.secondary, paddingVertical: 8 },
  smallBtn: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 8, paddingVertical: 4 },
  smallBtnText: { fontSize: 11, color: extraColors.foregroundSoft },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 8, padding: 10, marginTop: 8, fontSize: 13 },
  dslInput: { height: 120, textAlignVertical: "top", fontFamily: "monospace", fontSize: 11 },
  createBtn: { backgroundColor: colors.primary, borderRadius: 8, paddingVertical: 10, alignItems: "center", marginTop: 8 },
});
