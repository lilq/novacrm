/** 管理域三屏(双端 1:1,服务端与 PC 共用):
 *  OrgScreen(P48 组织与角色:部门/角色/成员 + 新建)、FieldsFlowScreen(P49 字段与流程:只读)、
 *  AuditScreen(P54 日志与回收站:审计 + 恢复)。 */

import React, { useCallback, useState } from "react";
import { Modal, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

const fmtTime = (s: string | null) => (s ? s.slice(0, 16).replace("T", " ") : "-");
const SCOPES: Record<number, string> = { 1: "本人", 2: "本部门及以下", 3: "全租户" };
const ACTOR_TYPES: Record<number, string> = { 1: "用户", 2: "系统", 3: "AI" };

interface Dept { id: number; parent_id: number | null; name: string; path: string; leader_user_id: number | null }
interface Role { id: number; code: string; name: string; builtin: number; data_scope: number }
interface Member { membership_id: number; user_id: number; email: string; realname: string | null; status: number; dept_id: number | null; roles: { code: string; name: string; data_scope: number }[] }
interface AuditLog { id: number; category: string; actor_type: number; actor_name: string | null; action: string; target_type: string | null; target_id: string | null; time: string }
interface RecycleItem { obj_type: string; obj_type_id: number; obj_id: string; title: string; code: string; deleted_at: string; expired: boolean }

function useMsg() {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);
  return { msg, setOk: (t: string) => setMsg({ ok: true, text: t }), setErr: (t: string) => setMsg({ ok: false, text: t }), errText };
}

export function OrgScreen() {
  const [tab, setTab] = useState<"depts" | "roles" | "members">("depts");
  const [depts, setDepts] = useState<Dept[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [members, setMembers] = useState<Member[]>([]);
  const [modal, setModal] = useState<"dept" | "role" | "member" | null>(null);
  const [deptName, setDeptName] = useState("");
  const [roleForm, setRoleForm] = useState({ base_code: "", code: "", name: "", data_scope: 3 });
  const [memberForm, setMemberForm] = useState({ email: "", realname: "", password: "", role_codes: "" });
  const m = useMsg();

  const load = useCallback(async () => {
    try {
      const [d, r, mem] = await Promise.all([apiGet<Dept[]>("/org/depts"), apiGet<Role[]>("/org/roles"), apiGet<Member[]>("/org/members")]);
      setDepts(d ?? []); setRoles(r ?? []); setMembers(mem ?? []);
    } catch (e) { m.setErr(m.errText(e, "组织数据加载失败")); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const create = async () => {
    try {
      if (modal === "dept") await apiPost("/org/depts", { name: deptName.trim() });
      else if (modal === "role") await apiPost("/org/roles", roleForm);
      else await apiPost("/org/members", { ...memberForm, role_codes: memberForm.role_codes.split(",").map((s) => s.trim()).filter(Boolean) });
      setModal(null); setDeptName(""); setRoleForm({ base_code: "", code: "", name: "", data_scope: 3 }); setMemberForm({ email: "", realname: "", password: "", role_codes: "" });
      m.setOk("已创建"); void load();
    } catch (e) { m.setErr(m.errText(e, "创建失败")); }
  };

  return (
    <View style={{ flex: 1 }}>
      {m.msg && <Text style={[styles.notice, { color: m.msg.ok ? extraColors.success : colors.destructive }]}>{m.msg.text}</Text>}
      <View style={styles.tabRow}>
        {([["depts", "部门"], ["roles", "角色"], ["members", "成员"]] as const).map(([k, label]) => (
          <TouchableOpacity key={k} style={[styles.tab, tab === k && styles.tabActive]} onPress={() => setTab(k)}>
            <Text style={[styles.tabText, tab === k && { color: extraColors.white }]}>{label}</Text>
          </TouchableOpacity>
        ))}
        <TouchableOpacity style={[styles.tab, styles.tabAdd]} onPress={() => setModal(tab === "depts" ? "dept" : tab === "roles" ? "role" : "member")}>
          <Text style={[styles.tabText, { color: colors.primary }]}>+ 新建{tab === "depts" ? "部门" : tab === "roles" ? "角色" : "成员"}</Text>
        </TouchableOpacity>
      </View>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {tab === "depts" && depts.map((d) => (
          <View key={d.id} style={styles.card}>
            <Text style={styles.cardTitle}>{d.name}</Text>
            <Text style={styles.meta}>路径 {d.path}</Text>
          </View>
        ))}
        {tab === "roles" && roles.map((r) => (
          <View key={r.id} style={styles.card}>
            <Text style={styles.cardTitle}>{r.name} <Text style={styles.meta}>{r.builtin ? "内置" : "自定义"} · {r.code}</Text></Text>
            <Text style={styles.meta}>数据范围:{SCOPES[r.data_scope] ?? r.data_scope}</Text>
          </View>
        ))}
        {tab === "members" && members.map((mem) => (
          <View key={mem.membership_id} style={styles.card}>
            <Text style={styles.cardTitle}>{mem.realname ?? "-"} <Text style={styles.meta}>{mem.email}</Text></Text>
            <Text style={styles.meta}>{mem.roles.map((r) => r.name).join(" / ") || "无角色"} · {mem.status === 1 ? "在职" : "待激活"}</Text>
          </View>
        ))}
      </ScrollView>
      <Modal visible={modal != null} transparent animationType="slide" onRequestClose={() => setModal(null)}>
        <View style={styles.modalMask}>
          <View style={styles.modalBox}>
            <Text style={styles.modalTitle}>{modal === "dept" ? "新建部门" : modal === "role" ? "新建角色(复制内置)" : "新增成员"}</Text>
            {modal === "dept" && <TextInput style={styles.input} placeholder="部门名称" value={deptName} onChangeText={setDeptName} />}
            {modal === "role" && (
              <>
                <View style={styles.pickerRow}>
                  {roles.filter((r) => r.builtin).map((r) => (
                    <TouchableOpacity key={r.code} style={[styles.chip, roleForm.base_code === r.code && styles.chipActive]} onPress={() => setRoleForm({ ...roleForm, base_code: r.code })}>
                      <Text style={{ fontSize: 12, color: roleForm.base_code === r.code ? extraColors.white : extraColors.foregroundSoft }}>{r.name}</Text>
                    </TouchableOpacity>
                  ))}
                </View>
                <TextInput style={styles.input} placeholder="新角色编码" value={roleForm.code} onChangeText={(v) => setRoleForm({ ...roleForm, code: v })} />
                <TextInput style={styles.input} placeholder="新角色名称" value={roleForm.name} onChangeText={(v) => setRoleForm({ ...roleForm, name: v })} />
                <View style={styles.pickerRow}>
                  {[1, 2, 3].map((s) => (
                    <TouchableOpacity key={s} style={[styles.chip, roleForm.data_scope === s && styles.chipActive]} onPress={() => setRoleForm({ ...roleForm, data_scope: s })}>
                      <Text style={{ fontSize: 12, color: roleForm.data_scope === s ? extraColors.white : extraColors.foregroundSoft }}>{SCOPES[s]}</Text>
                    </TouchableOpacity>
                  ))}
                </View>
              </>
            )}
            {modal === "member" && (
              <>
                <TextInput style={styles.input} placeholder="邮箱" autoCapitalize="none" value={memberForm.email} onChangeText={(v) => setMemberForm({ ...memberForm, email: v })} />
                <TextInput style={styles.input} placeholder="姓名" value={memberForm.realname} onChangeText={(v) => setMemberForm({ ...memberForm, realname: v })} />
                <TextInput style={styles.input} placeholder="初始密码(≥8 位,含字母和数字)" secureTextEntry value={memberForm.password} onChangeText={(v) => setMemberForm({ ...memberForm, password: v })} />
                <TextInput style={styles.input} placeholder="角色编码(逗号分隔,如 tenant_admin)" value={memberForm.role_codes} onChangeText={(v) => setMemberForm({ ...memberForm, role_codes: v })} />
              </>
            )}
            <View style={{ flexDirection: "row", gap: 8, marginTop: 10 }}>
              <TouchableOpacity style={[styles.btn, styles.btnPlain]} onPress={() => setModal(null)}><Text style={{ color: colors.mutedForeground }}>取消</Text></TouchableOpacity>
              <TouchableOpacity
                style={[styles.btn, styles.btnPrimary, (modal === "dept" ? !deptName.trim() : modal === "role" ? (!roleForm.code || !roleForm.name) : (!memberForm.email || memberForm.password.length < 8)) && { opacity: 0.5 }]}
                onPress={create}>
                <Text style={{ color: extraColors.white }}>提交</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

interface Stage { id: number; code: string; name: string; rate: number; order_num: number; is_terminal: boolean; end_type: number | null }
interface FlowTemplate { id: number; code: string; name: string; source: string }

export function FieldsFlowScreen() {
  const [template, setTemplate] = useState<FlowTemplate | null>(null);
  const [stages, setStages] = useState<Stage[]>([]);
  const [error, setError] = useState<string | null>(null);
  useFocusEffect(useCallback(() => {
    let alive = true;
    (async () => {
      try {
        const [t, s] = await Promise.all([apiGet<FlowTemplate>("/fields-flow/template"), apiGet<Stage[]>("/fields-flow/stages")]);
        if (alive) { setTemplate(t); setStages(s ?? []); setError(null); }
      } catch (e) { if (alive) setError(e instanceof ApiError ? e.message : "加载失败"); }
    })();
    return () => { alive = false; };
  }, []));
  if (error) return <EmptyState text={error} />;
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 16 }}>
      <Text style={styles.cardTitle}>商机阶段模板</Text>
      <View style={styles.card}>
        <Text style={styles.cardTitle}>{template?.name ?? "-"} <Text style={styles.meta}>{template?.code} · 来源 {template?.source === "platform" ? "平台" : "租户"}</Text></Text>
        {stages.map((s) => (
          <View key={s.id} style={styles.timelineRow}>
            <Text style={{ flex: 1, fontSize: 13, color: extraColors.foregroundSoft }}>
              {s.order_num}. {s.name} <Text style={styles.meta}>({s.code}){s.is_terminal ? ` · 终态(${s.end_type === 1 ? "赢" : "输"})` : ""}</Text>
            </Text>
            <Text style={{ fontSize: 12, color: colors.primary }}>赢率 {s.rate}%</Text>
          </View>
        ))}
      </View>
      <Text style={styles.meta}>阶段推进的准入闸门(必填字段/顺序)由服务端强制;字段四态策略与流程配置的完整编辑在 PC 端。</Text>
    </ScrollView>
  );
}

export function AuditScreen() {
  const [tab, setTab] = useState<"logs" | "recycle">("logs");
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [recycle, setRecycle] = useState<RecycleItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const m = useMsg();

  const load = useCallback(async (t: "logs" | "recycle") => {
    setError(null);
    try {
      if (t === "logs") setLogs(await apiGet<AuditLog[]>("/audit/logs?page_size=100"));
      else setRecycle(await apiGet<RecycleItem[]>("/recycle"));
    } catch (e) { setError(e instanceof ApiError ? e.message : "加载失败"); }
  }, []);
  useFocusEffect(useCallback(() => { void load(tab); }, [load, tab]));

  const restore = async (item: RecycleItem) => {
    try {
      await apiPost(`/recycle/${item.obj_type_id}/${item.obj_id}/restore`, {});
      m.setOk(`已恢复:${item.title}`);
      void load("recycle");
    } catch (e) { m.setErr(m.errText(e, "恢复失败")); }
  };

  return (
    <View style={{ flex: 1 }}>
      {m.msg && <Text style={[styles.notice, { color: m.msg.ok ? extraColors.success : colors.destructive }]}>{m.msg.text}</Text>}
      <View style={styles.tabRow}>
        {([["logs", "审计日志"], ["recycle", "回收站"]] as const).map(([k, label]) => (
          <TouchableOpacity key={k} style={[styles.tab, tab === k && styles.tabActive]} onPress={() => setTab(k)}>
            <Text style={[styles.tabText, tab === k && { color: extraColors.white }]}>{label}</Text>
          </TouchableOpacity>
        ))}
      </View>
      {error ? <EmptyState text={error} /> : (
        <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
          {tab === "logs" && logs.map((l) => (
            <View key={l.id} style={styles.card}>
              <Text style={styles.cardTitle}>{l.action} <Text style={styles.meta}>{l.category} · {ACTOR_TYPES[l.actor_type] ?? l.actor_type}</Text></Text>
              <Text style={styles.meta}>{l.actor_name ?? "-"} → {l.target_type ?? "-"}#{l.target_id ?? "-"} · {fmtTime(l.time)}</Text>
            </View>
          ))}
          {tab === "logs" && !logs.length && <EmptyState text="暂无日志" />}
          {tab === "recycle" && recycle.map((r) => (
            <View key={`${r.obj_type_id}-${r.obj_id}`} style={styles.card}>
              <Text style={styles.cardTitle}>{r.title || r.code} <Text style={styles.meta}>{r.obj_type}</Text></Text>
              <Text style={styles.meta}>删除于 {fmtTime(r.deleted_at)}{r.expired ? " · 已过期(不可恢复)" : ""}</Text>
              {!r.expired && (
                <TouchableOpacity style={[styles.btn, styles.btnPrimary, { marginTop: 8, alignSelf: "flex-start" }]} onPress={() => restore(r)}>
                  <Text style={{ color: extraColors.white, fontSize: 13 }}>恢复</Text>
                </TouchableOpacity>
              )}
            </View>
          ))}
          {tab === "recycle" && !recycle.length && <EmptyState text="回收站为空" />}
        </ScrollView>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  notice: { fontSize: 12, padding: 10, backgroundColor: extraColors.canvas },
  tabRow: { flexDirection: "row", gap: 8, padding: 10, backgroundColor: extraColors.white, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  tab: { paddingVertical: 5, paddingHorizontal: 12, borderRadius: 6, backgroundColor: extraColors.surfaceAlt },
  tabActive: { backgroundColor: colors.primary },
  tabAdd: { marginLeft: "auto", borderWidth: 1, borderColor: "#bfdbfe", backgroundColor: "#eff6ff" },
  tabText: { fontSize: 12, color: colors.mutedForeground },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  cardTitle: { fontSize: 13, fontWeight: "600", color: colors.sidebarAccent },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 2 },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 24 },
  modalBox: { backgroundColor: extraColors.white, borderRadius: 12, padding: 16 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 10, color: colors.foreground },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10, fontSize: 13, marginTop: 8 },
  pickerRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 8 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 10, paddingVertical: 5 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  btn: { borderRadius: 10, paddingVertical: 8, paddingHorizontal: 16, alignItems: "center", flex: 1 },
  btnPlain: { backgroundColor: extraColors.surfaceAlt },
  btnPrimary: { backgroundColor: colors.primary },
  timelineRow: { flexDirection: "row", alignItems: "center", paddingVertical: 7, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.secondary },
});
