/** 绩效域三屏(双端 1:1,服务端与 PC 共用):
 *  TargetTreeScreen(P23 目标树:制定/修改/删除/提交审核,Σ下级≥上级由服务端强制〔R25〕)、
 *  TargetBoardScreen(P24 达成看板:只读,聚合生效根目标按维度求和)、
 *  AssessmentsScreen(P25 考核表:新建(权重合计=100)/自评/经理评分/归档,加权总分服务端计算)。 */

import React, { useCallback, useState } from "react";
import { Modal, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiDelete, apiGet, apiPatch, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

const money = (v: number | string | null | undefined) =>
  v == null || v === "" ? "-" : `${Number(v).toLocaleString("zh-CN", { maximumFractionDigits: 2 })} 元`;
const fmtVal = (dim: number, v: string | number | null | undefined) => (v == null || v === "" ? "-" : dim === 3 ? String(v) : money(v));
const DIM: Record<number, string> = { 1: "合同额", 2: "回款额", 3: "新增立项数" };
const OWNER_T: Record<number, string> = { 2: "子公司", 3: "事业部", 4: "部门", 5: "个人" };
const TSTATUS: Record<number, [string, string, string]> = {
  0: ["草稿", colors.secondary, colors.mutedForeground], 1: ["审批中", "#dbeafe", colors.accentForeground], 2: ["生效", extraColors.successBg, extraColors.success], 3: ["已驳回", extraColors.dangerBg, extraColors.dangerStrong],
};
const ASTATUS: Record<number, [string, string, string]> = {
  0: ["待自评", "#fef3c7", extraColors.warning], 1: ["自评完成", "#dbeafe", colors.accentForeground], 2: ["经理已评", "#dbeafe", colors.accentForeground], 3: ["已归档", extraColors.successBg, extraColors.success],
};

interface TargetNode {
  id: string; parent_target_id: string | null; owner_type: number; owner_type_label: string;
  owner_id: string; owner_name: string; target_tenant_id: string | null; readonly: boolean;
  period: string; dimension: number; dimension_label: string; amount: string; status: number;
  status_label: string; children_sum: string; children_count: number; actual: string | null;
  achievement_rate: number | null; gap: string | null; note: string | null;
}
interface AssessmentRow {
  id: string; period: string; user_id: number; user_name: string; manager_name: string | null;
  self_total: string | null; manager_total: string | null; status: number; status_label: string;
  comment: string | null; can_self: boolean; can_score: boolean; can_archive: boolean; time: string;
}
interface AssessmentItem { id: string; name: string; weight: string; self_score: string | null; manager_score: string | null; note: string | null }
interface AssessmentDetail extends AssessmentRow { items: AssessmentItem[] }
interface OrgMember { membership_id: number; user_id: number; email: string; realname: string | null; status: number }

function useErr() {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const wrap = async (fn: () => Promise<void>, fallback: string) => {
    try { await fn(); } catch (e2) { setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : fallback }); }
  };
  return { msg, setMsg, wrap };
}
function Badge2({ map, v }: { map: Record<number, [string, string, string]>; v: number }) {
  const st = map[v] ?? ["未知", colors.secondary, colors.mutedForeground];
  return <Text style={[S.badge, { backgroundColor: st[1], color: st[2] }]}>{st[0]}</Text>;
}
function RateBar({ rate }: { rate: number | null }) {
  if (rate == null) return <Text style={S.meta}>-</Text>;
  const color = rate >= 100 ? extraColors.successSolid : rate >= 60 ? colors.primary : "#d97706";
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
      <View style={{ width: 60, height: 6, backgroundColor: extraColors.hairline, borderRadius: 3 }}>
        <View style={{ width: Math.min(100, rate), height: 6, backgroundColor: color, borderRadius: 3 }} />
      </View>
      <Text style={{ fontSize: 11, color }}>{rate}%</Text>
    </View>
  );
}

/* ── P23 目标树 ───────────────────────────────────────────────────────── */

export function TargetTreeScreen() {
  const [period, setPeriod] = useState(String(new Date().getFullYear()));
  const [nodes, setNodes] = useState<TargetNode[]>([]);
  const [members, setMembers] = useState<OrgMember[]>([]);
  const [showNew, setShowNew] = useState(false);
  const [editId, setEditId] = useState<string | null>(null);
  const [form, setForm] = useState({ owner_type: 5, owner_id: "", parent_target_id: "", dimension: 1, amount: "", note: "" });
  const e = useErr();

  const load = useCallback(async () => {
    const [t, mem] = await Promise.all([apiGet<TargetNode[]>(`/targets/tree?period=${period}`), apiGet<OrgMember[]>("/org/members")]);
    setNodes(t ?? []); setMembers(mem ?? []);
  }, [period]);
  useFocusEffect(useCallback(() => { e.wrap(load, "目标加载失败").then(() => {}); }, [load])); // eslint-disable-line

  const depth = (n: TargetNode): number => {
    let d = 0; let p = n.parent_target_id;
    while (p) { const parent = nodes.find((x) => x.id === p); if (!parent) break; p = parent.parent_target_id; d++; }
    return d;
  };
  const canManage = nodes.some((n) => !n.readonly); // 粗判:存在可管理目标即展示入口;服务端仍按权限拦截

  const save = () => e.wrap(async () => {
    if (editId) {
      await apiPatch(`/targets/${editId}`, { amount: Number(form.amount), note: form.note || undefined });
      setEditId(null);
    } else {
      await apiPost("/targets", {
        owner_type: form.owner_type, owner_id: Number(form.owner_id), period, dimension: form.dimension,
        amount: Number(form.amount), parent_target_id: form.parent_target_id || undefined, note: form.note || undefined,
      });
      setShowNew(false);
    }
    setForm({ owner_type: 5, owner_id: "", parent_target_id: "", dimension: 1, amount: "", note: "" });
    e.setMsg({ ok: true, text: "已保存(新建/修改重置为草稿)" });
    await load();
  }, "保存失败");
  const submit = (n: TargetNode) => e.wrap(async () => {
    await apiPost(`/targets/${n.id}/submit`, {});
    e.setMsg({ ok: true, text: "已提交审核" });
    await load();
  }, "提交失败");
  const del = (n: TargetNode) => e.wrap(async () => {
    await apiDelete(`/targets/${n.id}`);
    e.setMsg({ ok: true, text: "已删除" });
    await load();
  }, "删除失败");

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <View style={S.regBar}>
        <TextInput style={[S.inlineInput, { flex: 1 }]} placeholder="周期(YYYY / YYYY-Qn / YYYY-MM)" value={period} onChangeText={setPeriod} />
        {canManage && (
          <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={() => { setShowNew(true); setEditId(null); }}>
            <Text style={{ color: extraColors.white, fontSize: 12 }}>制定目标</Text>
          </TouchableOpacity>
        )}
      </View>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {nodes.map((n) => (
          <View key={n.id} style={[S.card, { marginLeft: depth(n) * 16 }]}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <Text style={S.cardTitle}>{n.owner_name}</Text>
              <Text style={S.meta}>{n.owner_type_label}</Text>
              {Badge2({ map: TSTATUS, v: n.status })}
              {n.readonly && <Text style={[S.badge, { backgroundColor: colors.secondary, color: colors.mutedForeground }]}>集团下发 · 只读</Text>}
            </View>
            <View style={{ flexDirection: "row", gap: 12, marginTop: 4, flexWrap: "wrap" }}>
              <Text style={S.meta}>{n.dimension_label} 目标 {fmtVal(n.dimension, n.amount)}</Text>
              <Text style={S.meta}>下级合计 {fmtVal(n.dimension, n.children_sum)}</Text>
              <Text style={S.meta}>实际 {fmtVal(n.dimension, n.actual)}</Text>
              <Text style={S.meta}>差额 {fmtVal(n.dimension, n.gap)}</Text>
            </View>
            <View style={{ marginTop: 4 }}><RateBar rate={n.achievement_rate} /></View>
            {!n.readonly && (
              <View style={{ flexDirection: "row", gap: 8, marginTop: 6, flexWrap: "wrap" }}>
                {n.status === 0 && (
                  <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => submit(n)}><Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>提交审核</Text></TouchableOpacity>
                )}
                {(n.status === 0 || n.status === 3) && (
                  <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => { setEditId(n.id); setForm({ ...form, amount: n.amount, note: n.note ?? "" }); }}>
                    <Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>修改</Text>
                  </TouchableOpacity>
                )}
                {n.status === 0 && n.children_count === 0 && (
                  <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => del(n)}><Text style={{ fontSize: 12, color: extraColors.dangerStrong }}>删除</Text></TouchableOpacity>
                )}
              </View>
            )}
          </View>
        ))}
        {!nodes.length && <EmptyState>{period} 暂无目标</EmptyState>}
      </ScrollView>
      <Modal visible={showNew || editId != null} transparent animationType="slide" onRequestClose={() => { setShowNew(false); setEditId(null); }}>
        <View style={S.modalMask}>
          <View style={S.modalBox}>
            <Text style={S.modalTitle}>{editId ? "修改目标(金额/备注)" : "制定目标"}</Text>
            {!editId && (
              <>
                <View style={S.pickerRow}>
                  {[2, 3, 4, 5].map((t) => (
                    <TouchableOpacity key={t} style={[S.chip, form.owner_type === t && S.chipActive]} onPress={() => setForm({ ...form, owner_type: t, owner_id: "" })}>
                      <Text style={{ fontSize: 12, color: form.owner_type === t ? extraColors.white : extraColors.foregroundSoft }}>{OWNER_T[t]}</Text>
                    </TouchableOpacity>
                  ))}
                </View>
                {form.owner_type === 5 && (
                  <View style={S.pickerRow}>
                    {members.map((mem) => (
                      <TouchableOpacity key={mem.membership_id} style={[S.chip, form.owner_id === String(mem.user_id) && S.chipActive]} onPress={() => setForm({ ...form, owner_id: String(mem.user_id) })}>
                        <Text style={{ fontSize: 11, color: form.owner_id === String(mem.user_id) ? extraColors.white : extraColors.foregroundSoft }}>{mem.realname ?? mem.email}</Text>
                      </TouchableOpacity>
                    ))}
                  </View>
                )}
                <View style={S.pickerRow}>
                  {[1, 2, 3].map((d) => (
                    <TouchableOpacity key={d} style={[S.chip, form.dimension === d && S.chipActive]} onPress={() => setForm({ ...form, dimension: d })}>
                      <Text style={{ fontSize: 12, color: form.dimension === d ? extraColors.white : extraColors.foregroundSoft }}>{DIM[d]}</Text>
                    </TouchableOpacity>
                  ))}
                </View>
                <View style={S.pickerRow}>
                  {nodes.filter((n) => n.status !== 3).map((n) => (
                    <TouchableOpacity key={n.id} style={[S.chip, form.parent_target_id === n.id && S.chipActive]} onPress={() => setForm({ ...form, parent_target_id: n.id })}>
                      <Text style={{ fontSize: 11, color: form.parent_target_id === n.id ? extraColors.white : extraColors.foregroundSoft }}>上级:{n.owner_name}·{n.dimension_label}</Text>
                    </TouchableOpacity>
                  ))}
                </View>
              </>
            )}
            <TextInput style={S.input} placeholder="目标金额(>0;维度 3 为数量)" keyboardType="decimal-pad" value={form.amount} onChangeText={(v) => setForm({ ...form, amount: v })} />
            <TextInput style={S.input} placeholder="备注(可选)" value={form.note} onChangeText={(v) => setForm({ ...form, note: v })} />
            <View style={{ flexDirection: "row", gap: 8, marginTop: 10 }}>
              <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => { setShowNew(false); setEditId(null); }}><Text style={{ color: colors.mutedForeground }}>取消</Text></TouchableOpacity>
              <TouchableOpacity style={[S.btn, S.btnPrimary, (!form.amount || Number(form.amount) <= 0 || (!editId && form.owner_type === 5 && !form.owner_id)) && { opacity: 0.5 }]} onPress={save}>
                <Text style={{ color: extraColors.white }}>保存</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

/* ── P24 达成看板 ─────────────────────────────────────────────────────── */

export function TargetBoardScreen() {
  const [period, setPeriod] = useState(String(new Date().getFullYear()));
  const [nodes, setNodes] = useState<TargetNode[]>([]);
  const [error, setError] = useState<string | null>(null);
  useFocusEffect(useCallback(() => {
    let alive = true;
    (async () => {
      try {
        const t = await apiGet<TargetNode[]>(`/targets/tree?period=${period}`);
        if (alive) { setNodes(t ?? []); setError(null); }
      } catch (e2) { if (alive) setError(e2 instanceof ApiError ? e2.message : "加载失败"); }
    })();
    return () => { alive = false; };
  }, [period]));
  const roots = nodes.filter((n) => !n.parent_target_id);
  const sumFor = (dim: number) => {
    const rs = roots.filter((n) => n.status === 2 && n.dimension === dim);
    const amount = rs.reduce((s, n) => s + Number(n.amount || 0), 0);
    const actual = rs.reduce((s, n) => s + Number(n.actual ?? 0), 0);
    return { amount, actual, count: rs.length, rate: amount ? Math.round((actual / amount) * 1000) / 10 : null };
  };
  return (
    <View style={{ flex: 1 }}>
      <View style={S.regBar}>
        <TextInput style={[S.inlineInput, { flex: 1 }]} placeholder="周期" value={period} onChangeText={setPeriod} />
      </View>
      {error ? <EmptyState text={error} /> : (
        <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
          {[1, 2, 3].map((d) => {
            const s = sumFor(d);
            return (
              <View key={d} style={S.card}>
                <Text style={S.cardTitle}>{DIM[d]}</Text>
                <Text style={{ fontSize: 22, fontWeight: "700", color: colors.foreground, marginTop: 4 }}>{fmtVal(d, s.actual)}</Text>
                <Text style={S.meta}>目标 {fmtVal(d, s.amount)} · {s.count} 项</Text>
                <View style={{ marginTop: 6 }}><RateBar rate={s.rate} /></View>
              </View>
            );
          })}
          <Text style={S.sectionTitle}>全部根目标</Text>
          {roots.map((n) => (
            <View key={n.id} style={S.card}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <Text style={S.cardTitle}>{n.owner_name}</Text>
                {Badge2({ map: TSTATUS, v: n.status })}
              </View>
              <View style={{ flexDirection: "row", gap: 12, marginTop: 4, flexWrap: "wrap" }}>
                <Text style={S.meta}>{n.dimension_label} 目标 {fmtVal(n.dimension, n.amount)}</Text>
                <Text style={S.meta}>实际 {fmtVal(n.dimension, n.actual)}</Text>
                <Text style={S.meta}>差额 {fmtVal(n.dimension, n.gap)}</Text>
              </View>
            </View>
          ))}
          {!roots.length && <EmptyState>{period} 暂无目标,先在目标树制定</EmptyState>}
        </ScrollView>
      )}
    </View>
  );
}

/* ── P25 考核表 ───────────────────────────────────────────────────────── */

export function AssessmentsScreen() {
  const [period, setPeriod] = useState(`${new Date().getFullYear()}-${String(new Date().getMonth() + 1).padStart(2, "0")}`);
  const [rows, setRows] = useState<AssessmentRow[]>([]);
  const [detail, setDetail] = useState<AssessmentDetail | null>(null);
  const [scores, setScores] = useState<Record<string, string>>({});
  const [comment, setComment] = useState("");
  const [showNew, setShowNew] = useState(false);
  const [members, setMembers] = useState<OrgMember[]>([]);
  const [items, setItems] = useState<{ name: string; weight: string }[]>([{ name: "", weight: "" }]);
  const [form, setForm] = useState({ user_id: "", period });
  const e = useErr();

  const load = useCallback(async () => {
    const [r, mem] = await Promise.all([apiGet<AssessmentRow[]>(`/assessments?period=${period}`), apiGet<OrgMember[]>("/org/members")]);
    setRows(r ?? []); setMembers(mem ?? []);
  }, [period]);
  useFocusEffect(useCallback(() => { e.wrap(load, "考核表加载失败").then(() => {}); }, [load])); // eslint-disable-line

  const weightSum = items.reduce((s, i) => s + (Number(i.weight) || 0), 0);
  const openDetail = async (row: AssessmentRow) => {
    try {
      const d = await apiGet<AssessmentDetail>(`/assessments/${row.id}`);
      setDetail(d); setScores({}); setComment(d.comment ?? "");
    } catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "详情加载失败" }); }
  };
  const submitScores = (kind: "self" | "score") => e.wrap(async () => {
    if (!detail) return;
    const payload = { scores: Object.fromEntries(Object.entries(scores).map(([k, v]) => [k, Number(v)])), ...(kind === "score" ? { comment: comment || undefined } : {}) };
    await apiPost(`/assessments/${detail.id}/${kind}`, payload);
    e.setMsg({ ok: true, text: kind === "self" ? "自评已提交" : "经理评分已提交" });
    setDetail(null);
    await load();
  }, "提交失败");
  const archive = () => e.wrap(async () => {
    if (!detail) return;
    await apiPost(`/assessments/${detail.id}/archive`, {});
    e.setMsg({ ok: true, text: "已归档" });
    setDetail(null);
    await load();
  }, "归档失败");
  const create = () => e.wrap(async () => {
    await apiPost("/assessments", { period: form.period, user_id: Number(form.user_id), items: items.map((i) => ({ name: i.name, weight: Number(i.weight) })) });
    setShowNew(false); setItems([{ name: "", weight: "" }]);
    e.setMsg({ ok: true, text: "考核表已创建(待自评)" });
    await load();
  }, "创建失败");

  const filled = detail ? detail.items.every((i) => scores[i.id] !== undefined && scores[i.id] !== "") : false;

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <View style={S.regBar}>
        <TextInput style={[S.inlineInput, { flex: 1 }]} placeholder="周期 YYYY-MM" value={period} onChangeText={setPeriod} />
        <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={() => { setShowNew(true); setForm({ user_id: "", period }); }}>
          <Text style={{ color: extraColors.white, fontSize: 12 }}>新建考核表</Text>
        </TouchableOpacity>
      </View>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {rows.map((r) => (
          <View key={r.id} style={S.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
              <Text style={S.cardTitle}>{r.user_name}</Text>
              {Badge2({ map: ASTATUS, v: r.status })}
            </View>
            <Text style={S.meta}>经理 {r.manager_name ?? "-"} · 自评 {r.self_total ?? "-"} / 经理评分 {r.manager_total ?? "-"} · {r.period}</Text>
            <TouchableOpacity style={[S.btn, S.btnPlain, { marginTop: 6, alignSelf: "flex-start" }]} onPress={() => openDetail(r)}>
              <Text style={{ fontSize: 12, color: colors.primary }}>查看/评分</Text>
            </TouchableOpacity>
          </View>
        ))}
        {!rows.length && <EmptyState>{period} 暂无考核表</EmptyState>}
      </ScrollView>

      <Modal visible={!!detail} transparent animationType="slide" onRequestClose={() => setDetail(null)}>
        <View style={S.modalMask}>
          <ScrollView style={S.modalBoxScroll}>
            <View style={S.modalBoxWide}>
              <Text style={S.modalTitle}>考核表 · {detail?.user_name}(权重合计 100)</Text>
              {detail?.items.map((i) => (
                <View key={i.id} style={S.timelineRow}>
                  <Text style={{ flex: 1, fontSize: 12, color: extraColors.foregroundSoft }}>{i.name} <Text style={S.meta}>权重 {i.weight}%</Text></Text>
                  {detail.can_self && (
                    <TextInput style={S.inlineInput} placeholder="自评" keyboardType="number-pad" value={scores[i.id] ?? ""} onChangeText={(v) => setScores({ ...scores, [i.id]: v })} />
                  )}
                  {detail.can_score && (
                    <TextInput style={S.inlineInput} placeholder="经理评分" keyboardType="number-pad" value={scores[i.id] ?? ""} onChangeText={(v) => setScores({ ...scores, [i.id]: v })} />
                  )}
                  {!detail.can_self && !detail.can_score && <Text style={S.meta}>自 {i.self_score ?? "-"} / 经理 {i.manager_score ?? "-"}</Text>}
                </View>
              ))}
              {detail?.can_score && <TextInput style={S.input} placeholder="经理评语(可选)" value={comment} onChangeText={setComment} />}
              <View style={{ flexDirection: "row", gap: 8, marginTop: 12, flexWrap: "wrap" }}>
                {detail?.can_self && (
                  <TouchableOpacity style={[S.btn, S.btnPrimary, !filled && { opacity: 0.5 }]} onPress={() => submitScores("self")}><Text style={{ color: extraColors.white, fontSize: 12 }}>提交自评</Text></TouchableOpacity>
                )}
                {detail?.can_score && (
                  <TouchableOpacity style={[S.btn, S.btnPrimary, !filled && { opacity: 0.5 }]} onPress={() => submitScores("score")}><Text style={{ color: extraColors.white, fontSize: 12 }}>提交经理评分</Text></TouchableOpacity>
                )}
                {detail?.can_archive && (
                  <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={archive}><Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>归档</Text></TouchableOpacity>
                )}
                <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => setDetail(null)}><Text style={{ fontSize: 12, color: colors.mutedForeground }}>关闭</Text></TouchableOpacity>
              </View>
            </View>
          </ScrollView>
        </View>
      </Modal>

      <Modal visible={showNew} transparent animationType="slide" onRequestClose={() => setShowNew(false)}>
        <View style={S.modalMask}>
          <ScrollView style={S.modalBoxScroll}>
            <View style={S.modalBoxWide}>
              <Text style={S.modalTitle}>新建考核表(权重合计必须 = 100)</Text>
              <TextInput style={S.input} placeholder="周期 YYYY-MM" value={form.period} onChangeText={(v) => setForm({ ...form, period: v })} />
              <View style={S.pickerRow}>
                {members.map((mem) => (
                  <TouchableOpacity key={mem.membership_id} style={[S.chip, form.user_id === String(mem.user_id) && S.chipActive]} onPress={() => setForm({ ...form, user_id: String(mem.user_id) })}>
                    <Text style={{ fontSize: 11, color: form.user_id === String(mem.user_id) ? extraColors.white : extraColors.foregroundSoft }}>{mem.realname ?? mem.email}</Text>
                  </TouchableOpacity>
                ))}
              </View>
              {items.map((i, idx) => (
                <View key={idx} style={{ flexDirection: "row", gap: 6, marginTop: 8 }}>
                  <TextInput style={[S.inlineInput, { flex: 1 }]} placeholder="指标名称" value={i.name} onChangeText={(v) => setItems(items.map((x, j) => (j === idx ? { ...x, name: v } : x)))} />
                  <TextInput style={S.inlineInput} placeholder="权重" keyboardType="decimal-pad" value={i.weight} onChangeText={(v) => setItems(items.map((x, j) => (j === idx ? { ...x, weight: v } : x)))} />
                  {items.length > 1 && (
                    <TouchableOpacity style={S.chip} onPress={() => setItems(items.filter((_, j) => j !== idx))}><Text style={{ fontSize: 12, color: extraColors.dangerStrong }}>删</Text></TouchableOpacity>
                  )}
                </View>
              ))}
              <Text style={{ fontSize: 12, color: weightSum === 100 ? extraColors.success : colors.destructive, marginTop: 6 }}>权重合计:{weightSum}{items.length < 20 && " "}</Text>
              {items.length < 20 && (
                <TouchableOpacity style={[S.btn, S.btnPlain, { marginTop: 8 }]} onPress={() => setItems([...items, { name: "", weight: "" }])}>
                  <Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>+ 加指标项</Text>
                </TouchableOpacity>
              )}
              <View style={{ flexDirection: "row", gap: 8, marginTop: 12 }}>
                <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => setShowNew(false)}><Text style={{ color: colors.mutedForeground }}>取消</Text></TouchableOpacity>
                <TouchableOpacity
                  style={[S.btn, S.btnPrimary, (!form.user_id || weightSum !== 100 || items.some((i) => !i.name.trim())) && { opacity: 0.5 }]}
                  onPress={create}>
                  <Text style={{ color: extraColors.white }}>创建</Text>
                </TouchableOpacity>
              </View>
            </View>
          </ScrollView>
        </View>
      </Modal>
    </View>
  );
}

const S = StyleSheet.create({
  notice: { fontSize: 12, padding: 10, backgroundColor: extraColors.canvas },
  regBar: { flexDirection: "row", gap: 8, alignItems: "center", padding: 10, backgroundColor: extraColors.white, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  cardTitle: { fontSize: 13, fontWeight: "600", color: colors.sidebarAccent },
  sectionTitle: { fontSize: 14, fontWeight: "600", color: extraColors.foregroundSoft, marginTop: 12, marginBottom: 8 },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 2 },
  badge: { fontSize: 11, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 20 },
  modalBox: { backgroundColor: extraColors.white, borderRadius: 12, padding: 16 },
  modalBoxScroll: { maxHeight: "85%", flexGrow: 0 },
  modalBoxWide: { backgroundColor: extraColors.white, borderRadius: 12, padding: 16 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 10, color: colors.foreground },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10, fontSize: 13, marginTop: 8 },
  inlineInput: { backgroundColor: extraColors.surfaceAlt, borderRadius: 8, paddingVertical: 6, paddingHorizontal: 10, fontSize: 12, width: 84 },
  pickerRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 8 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 10, paddingVertical: 5, maxWidth: 220 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  btn: { borderRadius: 8, paddingVertical: 7, paddingHorizontal: 12, alignItems: "center" },
  btnPlain: { backgroundColor: extraColors.surfaceAlt },
  btnPrimary: { backgroundColor: colors.primary },
  timelineRow: { flexDirection: "row", alignItems: "center", gap: 8, paddingVertical: 7, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.secondary },
});
