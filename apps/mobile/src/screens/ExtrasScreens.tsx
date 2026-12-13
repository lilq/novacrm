/** 日历(P20,双端 1:1)与账号(P51)屏:
 *  CalendarScreen(P20):按月聚合「拜访计划(plan_time)+ 任务截止(deadline)」——拜访/任务走既有
 *  GET /visits、GET /tasks,服务端无独立 calendar 端点,APP 与 PC 同源聚合口径;
 *  AccountScreen(P51):个人资料(/auth/me)与登录态;改密/会话管理/MFA 服务端端点未落(I8/I9 完整版),
 *  显式说明不静默假装。 */

import React, { useCallback, useMemo, useState } from "react";
import { ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet, apiPost } from "../api/client";
import { session } from "../api/client";
import { colors, extraColors } from "../theme/tokens";
import { AiEndpointOpsPanel } from "./AiOpsPanels";

const fmtDay = (s: string | null) => (s ? s.slice(0, 10) : "");

interface VisitRow { id: number; visit_type: string | null; status: number; plan_time: string | null; purpose: string | null; creator_name: string | null }
interface TaskRow { id: number; title: string; deadline: string | null; status: number }

export function CalendarScreen() {
  const [month, setMonth] = useState(() => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
  });
  const [visits, setVisits] = useState<VisitRow[]>([]);
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [v, t] = await Promise.all([apiGet<VisitRow[]>("/visits?page_size=200"), apiGet<TaskRow[]>("/tasks?page_size=200")]);
      setVisits(v ?? []); setTasks(t ?? []);
    } catch (e2) { setError(e2 instanceof ApiError ? e2.message : "日历数据加载失败"); }
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  // 按月聚合:拜访按 plan_time,任务按 deadline
  const byDay = useMemo(() => {
    const map: Record<string, { visits: VisitRow[]; tasks: TaskRow[] }> = {};
    const bucket = (day: string) => (map[day] ??= { visits: [], tasks: [] });
    for (const v of visits) {
      const day = fmtDay(v.plan_time);
      if (day.startsWith(month)) bucket(day).visits.push(v);
    }
    for (const t of tasks) {
      const day = fmtDay(t.deadline);
      if (day.startsWith(month)) bucket(day).tasks.push(t);
    }
    return map;
  }, [visits, tasks, month]);

  const days = Object.keys(byDay).sort();
  const shiftMonth = (delta: number) => {
    const [y, m] = month.split("-").map(Number);
    const d = new Date(y, m - 1 + delta, 1);
    setMonth(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`);
  };

  return (
    <View style={{ flex: 1 }}>
      <View style={S.regBar}>
        <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => shiftMonth(-1)}><Text style={{ fontSize: 13 }}>‹</Text></TouchableOpacity>
        <Text style={{ fontSize: 15, fontWeight: "600", color: colors.foreground }}>{month}</Text>
        <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => shiftMonth(1)}><Text style={{ fontSize: 13 }}>›</Text></TouchableOpacity>
        <TouchableOpacity style={[S.btn, S.btnPlain, { marginLeft: "auto" }]} onPress={() => setMonth(`${new Date().getFullYear()}-${String(new Date().getMonth() + 1).padStart(2, "0")}`)}>
          <Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>回到本月</Text>
        </TouchableOpacity>
      </View>
      {error ? <EmptyState text={error} /> : (
        <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
          {days.map((day) => (
            <View key={day} style={S.card}>
              <Text style={S.cardTitle}>{day}</Text>
              {byDay[day].visits.map((v) => (
                <Text key={`v${v.id}`} style={S.meta}>📍 拜访({v.visit_type ?? "-"}):{v.purpose ?? "-"} · {v.status === 1 ? "已完成" : "计划"} · {v.creator_name ?? "-"}</Text>
              ))}
              {byDay[day].tasks.map((t) => (
                <Text key={`t${t.id}`} style={[S.meta, { color: t.status === 2 ? extraColors.subtle : extraColors.warning }]}>✅ 任务:{t.title} · {t.status === 2 ? "已完成" : "截止"}</Text>
              ))}
            </View>
          ))}
          {!days.length && <EmptyState>{month} 本月无拜访计划与任务截止</EmptyState>}
          <Text style={S.meta}>口径:拜访按计划时间、任务按截止时间聚合(数据权限随服务端 scope);新计划/任务的创建分别在「签到」与「任务」Tab。</Text>
        </ScrollView>
      )}
    </View>
  );
}

const SCOPES: Record<number, string> = { 1: "本人", 2: "本部门及以下", 3: "全租户" };

interface MeInfo { user_id: string; membership_id: string; realname: string; tenant_id: string; roles: string[]; data_scope: number; is_group: boolean; group_roles: string[]; mfa_enabled?: boolean }

/* ── P51 账号与安全:个人资料 + 改密(强制下线语义)+ 会话管理;
 *  改密/会话管理/MFA 的服务端端点已落(/auth/change-password、/auth/sessions——2026-11-28);
 *  MFA 与隐私同意记录仍随 I8/I9 完整版,页面如实说明。 */

interface SessionRow { sid: string; current: boolean; ua: string; ip: string; login_at: number; last_refreshed: number; expires_in_days: number }

export function AccountScreen() {
  const [me, setMe] = useState<MeInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sessions, setSessions] = useState<SessionRow[]>([]);
  const [pw, setPw] = useState({ old_password: "", new_password: "", confirm: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [mfa, setMfa] = useState<{ secret?: string; code?: string }>({});
  const [recovery, setRecovery] = useState<string[]>([]);
  const [consents, setConsents] = useState<{ consent_type: string; granted: boolean; time: string | null; source: string }[]>([]);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [m2, ss, cs] = await Promise.all([
        apiGet<MeInfo>("/auth/me"), apiGet<SessionRow[]>("/auth/sessions"),
        apiGet<{ items: { consent_type: string; granted: boolean; time: string | null; source: string }[] }>("/auth/consents"),
      ]);
      setMe(m2); setSessions(ss ?? []); setConsents(cs?.items ?? []);
    } catch (e2) { setError(e2 instanceof ApiError ? e2.message : "加载失败"); }
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const changePw = async () => {
    if (pw.new_password !== pw.confirm) { setMsg("两次输入的新密码不一致"); return; }
    try {
      const d = await apiPost<{ changed: boolean; revoked_sessions: string[] }>("/auth/change-password",
        { old_password: pw.old_password, new_password: pw.new_password });
      setMsg(`密码已修改;除当前会话外已强制下线 ${d.revoked_sessions.length} 个会话`);
      setPw({ old_password: "", new_password: "", confirm: "" });
      void load();
    } catch (e2) { setMsg(e2 instanceof ApiError ? e2.message : "改密失败"); }
  };
  const mfaSetup = async () => {
    try {
      const d = await apiPost<{ otpauth_uri: string; secret: string }>("/auth/mfa/setup", {});
      setMfa({ secret: d.secret });
      setMsg("密钥已生成:用认证器扫码/输入后,输入 6 位验证码确认启用");
    } catch (e2) { setMsg(e2 instanceof ApiError ? e2.message : "绑定失败"); }
  };
  const mfaAction = async (action: "enable" | "disable") => {
    try {
      const d = await apiPost<{ recovery_codes?: string[] }>(`/auth/mfa/${action}`, { code: mfa.code ?? "" });
      if (action === "enable") setRecovery(d.recovery_codes ?? []);
      setMsg(action === "enable" ? "MFA 已启用:请离线保存恢复码" : "MFA 已关闭,恢复码已作废");
      setMfa({}); void load();
    } catch (e2) { setMsg(e2 instanceof ApiError ? e2.message : "MFA 操作失败"); }
  };
  const consentAction = async (type: string, action: "grant" | "revoke") => {
    try {
      await apiPost(`/auth/consents/${type}/${action}`, {});
      setMsg("同意状态已留痕");
      void load();
    } catch (e2) { setMsg(e2 instanceof ApiError ? e2.message : "操作失败"); }
  };
  const revoke = async (vars: { sid?: string; all?: boolean }) => {
    try {
      await apiPost(vars.all ? "/auth/sessions/revoke-all" : `/auth/sessions/${vars.sid}/revoke`, {});
      setMsg("已强制下线");
      void load();
    } catch (e2) { setMsg(e2 instanceof ApiError ? e2.message : "下线失败"); }
  };

  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 16 }}>
      {msg && <Text style={[S.notice, { color: msg.includes("已") || msg.includes("密码已") ? extraColors.success : colors.destructive }]}>{msg}</Text>}
      {error && <Text style={[S.notice, { color: colors.destructive, backgroundColor: "#fef2f2" }]}>{error}</Text>}
      {me && (
        <View style={S.card}>
          <Text style={S.cardTitle}>个人资料</Text>
          <Text style={S.meta}>姓名:{me.realname ?? "-"}</Text>
          <Text style={S.meta}>角色:{me.roles.join(" / ") || "-"}</Text>
          <Text style={S.meta}>数据范围:{SCOPES[me.data_scope] ?? me.data_scope}</Text>
        </View>
      )}
      <View style={S.card}>
        <Text style={S.cardTitle}>修改密码(除当前会话外强制下线)</Text>
        <TextInput style={S.input} secureTextEntry placeholder="当前密码" value={pw.old_password} onChangeText={(v) => setPw({ ...pw, old_password: v })} />
        <TextInput style={S.input} secureTextEntry placeholder="新密码(≥8 位含字母数字)" value={pw.new_password} onChangeText={(v) => setPw({ ...pw, new_password: v })} />
        <TextInput style={S.input} secureTextEntry placeholder="确认新密码" value={pw.confirm} onChangeText={(v) => setPw({ ...pw, confirm: v })} />
        <TouchableOpacity
          style={[S.btn, S.btnPrimary, (pw.new_password.length < 8 || !pw.old_password) && { opacity: 0.5 }, { marginTop: 8, alignSelf: "flex-start" }]}
          onPress={changePw}>
          <Text style={{ fontSize: 12, color: extraColors.white }}>修改密码</Text>
        </TouchableOpacity>
      </View>
      <View style={S.card}>
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
          <Text style={S.cardTitle}>登录会话</Text>
          <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => revoke({ all: true })}>
            <Text style={{ fontSize: 11, color: extraColors.dangerStrong }}>下线其他全部</Text>
          </TouchableOpacity>
        </View>
        {sessions.map((s2) => (
          <View key={s2.sid} style={S.timelineRow}>
            <View style={{ flex: 1 }}>
              <Text style={{ fontSize: 12, color: extraColors.foregroundSoft }} numberOfLines={1}>{s2.ua || "-"}</Text>
              <Text style={S.meta}>{s2.ip || "-"} · 剩余 {s2.expires_in_days} 天{s2.current ? " · 当前设备" : ""}</Text>
            </View>
            {!s2.current && (
              <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => revoke({ sid: s2.sid })}>
                <Text style={{ fontSize: 11, color: extraColors.dangerStrong }}>下线</Text>
              </TouchableOpacity>
            )}
          </View>
        ))}
        {!sessions.length && <Text style={S.meta}>暂无会话记录</Text>}
      </View>
      <View style={S.card}>
        <Text style={S.cardTitle}>两步验证(MFA / TOTP)</Text>
        {me?.mfa_enabled ? (
          <>
            <Text style={{ color: extraColors.success, fontSize: 12, marginTop: 4 }}>已启用——登录时需输入认证器验证码。</Text>
            <View style={{ flexDirection: "row", gap: 6, marginTop: 8 }}>
              <TextInput style={S.inlineInput} placeholder="验证码" keyboardType="number-pad" value={mfa.code ?? ""} onChangeText={(v) => setMfa({ ...mfa, code: v })} />
              <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => mfaAction("disable")}><Text style={{ fontSize: 11, color: extraColors.dangerStrong }}>关闭 MFA</Text></TouchableOpacity>
            </View>
          </>
        ) : mfa.secret ? (
          <>
            <Text style={S.meta}>认证器扫码/手动输入密钥后,输入 6 位验证码确认:</Text>
            <Text style={{ fontFamily: "monospace", fontSize: 12, color: colors.foreground, marginTop: 6 }}>{mfa.secret}</Text>
            <View style={{ flexDirection: "row", gap: 6, marginTop: 8, alignItems: "center" }}>
              <TextInput style={S.inlineInput} placeholder="6 位验证码" keyboardType="number-pad" value={mfa.code ?? ""} onChangeText={(v) => setMfa({ ...mfa, code: v })} />
              <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={() => mfaAction("enable")}><Text style={{ fontSize: 11, color: extraColors.white }}>确认启用</Text></TouchableOpacity>
              <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => setMfa({})}><Text style={{ fontSize: 11, color: colors.mutedForeground }}>取消</Text></TouchableOpacity>
            </View>
          </>
        ) : (
          <TouchableOpacity style={[S.btn, S.btnPlain, { alignSelf: "flex-start", marginTop: 4 }]} onPress={mfaSetup}>
            <Text style={{ fontSize: 12, color: colors.primary }}>绑定两步验证</Text>
          </TouchableOpacity>
        )}
      </View>
      {recovery.length > 0 && (
        <View style={[S.card, { borderWidth: 1, borderColor: "#f59e0b" }]}>
          <Text style={[S.cardTitle, { color: extraColors.warning }]}>恢复码(只显示这一次,请离线保存)</Text>
          <Text style={S.meta}>认证器丢失时每个恢复码可登录一次;关闭 MFA 会作废全部恢复码。</Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 8 }}>
            {recovery.map((c) => (
              <Text key={c} style={{ fontFamily: "monospace", fontSize: 12, color: extraColors.canvas,
                                     backgroundColor: colors.foreground, paddingHorizontal: 8, paddingVertical: 4, borderRadius: 4 }}>{c}</Text>
            ))}
          </View>
          <TouchableOpacity style={[S.btn, S.btnPrimary, { alignSelf: "flex-start", marginTop: 8 }]} onPress={() => setRecovery([])}>
            <Text style={{ fontSize: 11, color: extraColors.white }}>我已保存</Text>
          </TouchableOpacity>
        </View>
      )}
      <View style={S.card}>
        <Text style={S.cardTitle}>隐私与同意(撤回即停采集并删除数据,留痕可导出)</Text>
        {consents.map((c) => (
          <View key={c.consent_type} style={S.timelineRow}>
            <Text style={{ flex: 1, fontSize: 12, color: extraColors.foregroundSoft }}>
              {{ track: "行踪轨迹(外勤定位)", ocr: "拍照 OCR", asr: "语音转写", contacts: "通讯录", privacy_policy: "隐私政策" }[c.consent_type] ?? c.consent_type}
            </Text>
            <Text style={{ fontSize: 11, color: c.granted ? extraColors.success : extraColors.subtle }}>{c.granted ? "已同意" : "未同意"}</Text>
            <TouchableOpacity
              style={[S.btn, S.btnPlain, { paddingVertical: 4, paddingHorizontal: 8 }]}
              onPress={() => consentAction(c.consent_type, c.granted ? "revoke" : "grant")}>
              <Text style={{ fontSize: 11, color: c.granted ? extraColors.dangerStrong : colors.primary }}>{c.granted ? "撤回" : "同意"}</Text>
            </TouchableOpacity>
          </View>
        ))}
      </View>
      <View style={S.card}>
        <Text style={S.cardTitle}>安全与隐私</Text>
        <Text style={S.meta}>改密/会话管理/MFA/同意记录已可用;MFA 与同意记录的完整治理面(平台级台账)随 I8/I9。数据密级与 AI 服务商(P52)见「全部功能 → AI 服务商」。</Text>
        <TouchableOpacity
          style={[S.btn, S.btnPlain, { marginTop: 8, alignSelf: "flex-start" }]}
          onPress={() => session.logout()}>
          <Text style={{ fontSize: 12, color: extraColors.dangerStrong }}>退出登录</Text>
        </TouchableOpacity>
      </View>
    </ScrollView>
  );
}

/* ── P52 AI 服务商与端点登记(只读;与 PC AiEndpoints 同源 /ai/gov/endpoints) ── */

interface EndpointRow {
  endpoint_id: string; kind: string; provider: string; ctx_window: number; out_max?: number | null;
  capabilities: string[]; serving: string; data_policy_fit: string; status: string; evidence_tier?: string | null;
}
const FIT_LABEL: Record<string, string> = {
  cloud_allowed: "允许出站(云端)", local_only: "仅本地推理", local_or_cloud: "本地/云均可",
};

export function AiEndpointsScreen() {
  const [rows, setRows] = useState<EndpointRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useFocusEffect(useCallback(() => {
    let alive = true;
    (async () => {
      try {
        const d = await apiGet<{ endpoints: EndpointRow[] }>("/ai/gov/endpoints");
        if (alive) { setRows(d.endpoints ?? []); setError(null); }
      } catch (e2) { if (alive) setError(e2 instanceof ApiError ? e2.message : "加载失败"); }
    })();
    return () => { alive = false; };
  }, []));
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 16 }}>
      {error && <Text style={[S.notice, { color: colors.destructive, backgroundColor: "#fef2f2" }]}>{error}</Text>}
      {(rows ?? []).map((e) => (
        <View key={e.endpoint_id} style={S.card}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            <Text style={S.cardTitle}>{e.endpoint_id}</Text>
            <Text style={[S.badge, { backgroundColor: e.kind === "prod" ? extraColors.successBg : "#fef3c7", color: e.kind === "prod" ? extraColors.success : extraColors.warning }]}>{e.kind === "prod" ? "生产" : "开发档(smoke)"}</Text>
            <Text style={[S.badge, { backgroundColor: e.status === "active" ? extraColors.successBg : colors.secondary, color: e.status === "active" ? extraColors.success : colors.mutedForeground }]}>{e.status}</Text>
          </View>
          <Text style={S.meta}>{e.provider} · {e.ctx_window.toLocaleString()} ctx · 能力 {e.capabilities.join("/")}</Text>
          <Text style={S.meta}>承载 {e.serving} · 数据密级适配 {FIT_LABEL[e.data_policy_fit] ?? e.data_policy_fit} · 证据级 {e.evidence_tier ?? "-"}</Text>
        </View>
      ))}
      {rows && !rows.length && <EmptyState text="登记表为空" />}
      {!rows && !error && <EmptyState text="加载中…" />}
      <AiEndpointOpsPanel />
      <Text style={S.meta}>登记载体 = ai/config/model_endpoints*.yaml(机检权威);新增端点走配置评审(模型侧变更 = 发布事件)。数据密级四档与调用白名单在 ToolSpec(AI_SECURITY §5.3):L4 无条件脱敏、禁入 prompt。</Text>
    </ScrollView>
  );
}

const S = StyleSheet.create({
  badge: { fontSize: 11, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  notice: { fontSize: 12, padding: 10, backgroundColor: extraColors.canvas },
  regBar: { flexDirection: "row", gap: 8, alignItems: "center", padding: 10, backgroundColor: extraColors.white, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  cardTitle: { fontSize: 13, fontWeight: "600", color: colors.sidebarAccent },
  meta: { fontSize: 12, color: extraColors.subtle, marginTop: 3, lineHeight: 17 },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10, fontSize: 13, marginTop: 8 },
  inlineInput: { backgroundColor: extraColors.surfaceAlt, borderRadius: 8, paddingVertical: 7, paddingHorizontal: 10, fontSize: 12 },
  pickerRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 4 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 10, paddingVertical: 5 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  btn: { borderRadius: 8, paddingVertical: 7, paddingHorizontal: 12, alignItems: "center", backgroundColor: extraColors.surfaceAlt },
  btnPlain: { borderRadius: 8, paddingVertical: 7, paddingHorizontal: 12, alignItems: "center", backgroundColor: extraColors.surfaceAlt },
  btnPrimary: { borderRadius: 8, paddingVertical: 7, paddingHorizontal: 12, alignItems: "center", backgroundColor: colors.primary },
  timelineRow: { flexDirection: "row", alignItems: "center", gap: 8, paddingVertical: 6, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.secondary },
});
