/** 全部功能入口页(APP 导航枢纽):按域分组列出全部 PC 侧功能入口,与 PRD §6 导航域一致。
 *  高频入口保留在工作台;此处是完备面——保证「PC 有、APP 就有」的可发现性。 */

import React from "react";
import { ScrollView, SectionList, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { AiBadge } from "../components/aiui";

interface FeatureItem { target: string; label: string; note?: string; ai?: boolean }
interface Section { domain: string; data: FeatureItem[] }

const SECTIONS: Section[] = [
  { domain: "协作与商务", data: [
    { target: "Calendar", label: "日历", note: "P20 · 拜访计划与任务截止按月聚合" },
    { target: "Contracts", label: "合同", note: "P15 · 赢单合同/提交审批/登记回款" },
    { target: "Receivables", label: "回款台账", note: "P16 · 已核销统计" },
    { target: "Invoices", label: "发票", note: "P17 · 待开/已开/作废" },
    { target: "MergeCustomers", label: "客户合并", note: "P10 · 仅租户管理员" },
    { target: "Collisions", label: "撞单申请", note: "P14 · 集团查重/仲裁申请" },
    { target: "LeadImport", label: "线索导入", note: "P06 · 粘贴 CSV 导入" },
  ] },
  { domain: "项目与绩效", data: [
    { target: "OppList", label: "商机列表", note: "P11/P13 · 搜索/详情时间线" },
    { target: "Reports", label: "报表中心", note: "P35 · 6 张内置报表" },
    { target: "TargetTree", label: "目标树", note: "P23 · 制定/分解/提交审核" },
    { target: "TargetBoard", label: "达成看板", note: "P24 · 生效根目标聚合" },
    { target: "Assessments", label: "考核表", note: "P25 · 自评/经理评分/归档" },
  ] },
  { domain: "AI 能力", data: [
    { target: "AiTeam", label: "AI 团队", note: "P41-43/P45 · 名册/工具/运行/提案/用量", ai: true },
    { target: "AiGovernance", label: "AI 治理台", note: "P44 · 止血/AUTO_WRITE/overlay", ai: true },
    { target: "AiConfig", label: "AI 配置", note: "P50 · 开关/公海规则/保护字段", ai: true },
    { target: "AiQuality", label: "AI 质量承诺", note: "P46 · 可用率/采纳率/撤销率", ai: true },
    { target: "InsightGovernance", label: "洞察治理", note: "改判台账/Agent 文档/分类覆盖/预筛", ai: true },
    { target: "Memory", label: "我的记忆", note: "AI 对我的了解 + 记忆管理", ai: true },
    { target: "AiEndpoints", label: "AI 服务商", note: "P52 · 端点登记/数据密级(只读)", ai: true },
    { target: "CollectionSources", label: "采集源管理", note: "P68 · manual/mcp/http_import(仅管理员)", ai: true },
    { target: "FetchLogs", label: "抓取日志", note: "P69 · 粘贴条目触发抓取", ai: true },
    { target: "ReviewQueue", label: "复核队列", note: "P70 · 低置信条目采纳/拒绝", ai: true },
    { target: "Provenance", label: "出处与失效", note: "P39 · 文档版本/审核留痕/反馈采纳率", ai: true },
  ] },
  { domain: "组织与审计", data: [
    { target: "Account", label: "账号与安全", note: "P51 · 个人资料/改密/会话设备管理" },
    { target: "Org", label: "组织与角色", note: "P48 · 部门/角色/成员" },
    { target: "FieldsFlow", label: "字段与流程", note: "P49 · 阶段模板(只读)" },
    { target: "Audit", label: "日志与回收站", note: "P54 · 审计/恢复" },
  ] },
  { domain: "集团(跨租户)", data: [
    { target: "GroupHub", label: "集团工作台", note: "P55 · 接入/邀请/概览" },
    { target: "GroupApprovals", label: "集团审批待办", note: "P56 · 投影裁决" },
    { target: "GroupReports", label: "集团视图报表", note: "P57 · 只读聚合" },
    { target: "GroupBrowse", label: "子公司只读浏览", note: "P58 · 商机/客户" },
    { target: "GroupTargets", label: "集团目标", note: "P59 · 制定/分解" },
    { target: "GroupCollisions", label: "撞单仲裁", note: "P60 · 三选项裁决/SLA" },
    { target: "GroupMembers", label: "集团成员与管辖", note: "P61 · 邀请成员" },
    { target: "ApprovalFlows", label: "审批组策略", note: "P62 · 流配置(只读)" },
    { target: "GroupAudit", label: "跨租户审计", note: "P63 · 双侧留痕" },
    { target: "GroupAiGov", label: "集团 AI 治理", note: "P64 · 只汇总" },
  ] },
];

export function AllFeaturesScreen({ navigation }: { navigation?: { navigate?: (s: string, p?: object) => void } }) {
  return (
    <SectionList
      style={{ flex: 1, backgroundColor: extraColors.surfaceAlt }}
      contentContainerStyle={{ paddingBottom: 20 }}
      sections={SECTIONS}
      keyExtractor={(i) => i.target}
      renderSectionHeader={({ section }) => (
        <Text style={st.domain}>{section.domain}</Text>
      )}
      renderItem={({ item }) => (
        <TouchableOpacity style={st.row} disabled={!navigation} onPress={() => navigation?.navigate?.(item.target)}>
          <View style={{ flex: 1 }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
              <Text style={st.label}>{item.label}</Text>
              {item.ai && <AiBadge />}
            </View>
            {item.note ? <Text style={st.note}>{item.note}</Text> : null}
          </View>
          <Text style={{ color: colors.border, fontSize: 16 }}>›</Text>
        </TouchableOpacity>
      )}
    />
  );
}

/** P47 注册引导(创建租户 + 管理员):POST /auth/register → 自动登录 → 进入工作台。 */
import { useState } from "react";
import { apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

export function RegisterScreen({ onDone }: { onDone?: () => void }) {
  const [form, setForm] = useState({ tenant_name: "", admin_email: "", admin_name: "", admin_password: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    setError(null);
    setBusy(true);
    try {
      await apiPost("/auth/register", form);
      // 注册成功回登录页,用新管理员账号进入(与 PC Register 同构:注册→登录→引导)
      onDone?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "注册失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ScrollView style={{ flex: 1, backgroundColor: extraColors.surfaceAlt }} contentContainerStyle={{ padding: 20 }}>
      <Text style={st.title}>创建新工作区</Text>
      <Text style={st.note}>注册租户与第一个管理员;注册成功后返回登录页,用新管理员账号登录。</Text>
      {error ? <Text style={st.err}>{error}</Text> : null}
      <View style={st.card}>
        <Text style={st.label2}>企业/工作区名称 *</Text>
        <TextInput style={st.input} placeholder="如:演示集团" value={form.tenant_name} onChangeText={(v) => setForm({ ...form, tenant_name: v })} />
        <Text style={st.label2}>管理员邮箱 *</Text>
        <TextInput style={st.input} placeholder="admin@example.com" autoCapitalize="none" keyboardType="email-address" value={form.admin_email} onChangeText={(v) => setForm({ ...form, admin_email: v })} />
        <Text style={st.label2}>管理员姓名</Text>
        <TextInput style={st.input} placeholder="显示名" value={form.admin_name} onChangeText={(v) => setForm({ ...form, admin_name: v })} />
        <Text style={st.label2}>管理员密码 *(≥8 位,含字母和数字)</Text>
        <TextInput style={st.input} secureTextEntry placeholder="密码" value={form.admin_password} onChangeText={(v) => setForm({ ...form, admin_password: v })} />
        <TouchableOpacity
          style={[st.btn, (!form.tenant_name || !form.admin_email || form.admin_password.length < 8 || busy) && { opacity: 0.5 }]}
          onPress={submit}
          disabled={busy}>
          <Text style={{ color: extraColors.white, fontWeight: "600" }}>{busy ? "创建中…" : "创建工作区"}</Text>
        </TouchableOpacity>
        <TouchableOpacity onPress={() => onDone?.()}>
          <Text style={{ color: colors.primary, fontSize: 13, textAlign: "center", marginTop: 12 }}>已有工作区?返回登录</Text>
        </TouchableOpacity>
      </View>
    </ScrollView>
  );
}

const st = StyleSheet.create({
  domain: { fontSize: 12, fontWeight: "700", color: colors.mutedForeground, paddingHorizontal: 14, paddingTop: 16, paddingBottom: 6 },
  row: { flexDirection: "row", alignItems: "center", backgroundColor: extraColors.white, paddingHorizontal: 14, paddingVertical: 12, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.secondary },
  label: { fontSize: 15, fontWeight: "500", color: colors.sidebarAccent },
  note: { fontSize: 11, color: extraColors.subtle, marginTop: 2 },
  title: { fontSize: 20, fontWeight: "700", color: colors.foreground },
  note2: { fontSize: 12, color: colors.mutedForeground, marginTop: 4 },
  label2: { fontSize: 12, color: colors.mutedForeground, marginTop: 10 },
  input: { backgroundColor: extraColors.white, borderWidth: 1, borderColor: extraColors.hairline, borderRadius: 10, padding: 12, fontSize: 14, marginTop: 4 },
  card: { backgroundColor: extraColors.white, borderRadius: 14, padding: 16, marginTop: 14 },
  btn: { backgroundColor: colors.primary, borderRadius: 12, paddingVertical: 12, alignItems: "center", marginTop: 16 },
  err: { color: colors.destructive, fontSize: 13, backgroundColor: "#fef2f2", padding: 10, borderRadius: 8, marginTop: 10 },
});
