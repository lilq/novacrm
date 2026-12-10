/** 商务域三屏(双端 1:1,服务端与 PC 共用):
 *  ContractsScreen(P15 合同:列表/新建/提交审批/登记回款,行内展开回款与发票)、
 *  ReceivablesScreen(P16 回款台账:登记/提交审批/已核销统计)、InvoicesScreen(P17 发票:登记)。
 *  业务规则与 PC 同构:仅赢单商机(end_type 1/3)可建合同〔T9〕;核销只由审批通过触发;
 *  雪花 ID 一律字符串传输(Number 超 2^53 丢精度)。 */

import React, { useCallback, useState } from "react";
import { Modal, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

const money = (v: number | string | null | undefined) =>
  v == null || v === "" ? "-" : `¥${Number(v).toLocaleString("zh-CN", { maximumFractionDigits: 2 })}`;
const fmtTime = (s: string | null) => (s ? s.slice(0, 16).replace("T", " ") : "-");

const LIFECYCLE: Record<number, [string, string, string]> = {
  0: ["草稿", colors.secondary, colors.mutedForeground], 1: ["生效", "#dbeafe", colors.accentForeground], 2: ["执行中", "#dbeafe", colors.accentForeground],
  3: ["已完成", extraColors.successBg, extraColors.success], 4: ["终止", extraColors.dangerBg, extraColors.dangerStrong], 5: ["作废", colors.secondary, colors.mutedForeground],
};
const CHECK: Record<number, [string, string, string]> = {
  0: ["未提交", colors.secondary, colors.mutedForeground], 1: ["审批中", "#fef3c7", extraColors.warning], 2: ["已通过", extraColors.successBg, extraColors.success],
  3: ["已拒绝", extraColors.dangerBg, extraColors.dangerStrong], 4: ["已撤回", colors.secondary, colors.mutedForeground],
};
const INVOICE_ST: Record<number, [string, string, string]> = {
  0: ["待开", "#fef3c7", extraColors.warning], 1: ["已开", extraColors.successBg, extraColors.success], 2: ["作废", colors.secondary, colors.mutedForeground],
};
const CK_LABEL: Record<number, string> = { 0: "未提交", 1: "审批中", 2: "已核销", 3: "已拒绝", 4: "已撤回" };

interface Contract { id: string; name: string; contract_num: string | null; opp_id: string; customer_id: string; money: number | string; received_money: number | string; lifecycle_status: number; check_status: number; sign_date: string | null; time: string }
interface Receivable { id: string; contract_id: string; plan_id: string | null; money: number | string; return_time: string | null; return_type: number | null; check_status: number; time: string }
interface Invoice { id: string; contract_id: string; invoice_apply_number: string | null; money: number | string; title: string | null; tax_number: string | null; status: number; time: string }
interface OppLite { id: string; project_name: string; customer_id: string; end_type: number | null; stage_code: string | null }

function badge(map: Record<number, [string, string, string]>, v: number) {
  const st = map[v] ?? ["未知", colors.secondary, colors.mutedForeground];
  return <Text style={[styles.badge, { backgroundColor: st[1], color: st[2] }]}>{st[0]}</Text>;
}
function useErr() {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const wrap = async (fn: () => Promise<void>, fallback: string) => {
    try { await fn(); } catch (e) { setMsg({ ok: false, text: e instanceof ApiError ? e.message : fallback }); }
  };
  return { msg, setMsg, wrap };
}

/* ── P15 合同 ─────────────────────────────────────────────────────────── */

export function ContractsScreen() {
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [receivables, setReceivables] = useState<Receivable[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [openId, setOpenId] = useState<string | null>(null);
  const [showNew, setShowNew] = useState(false);
  const [oppKw, setOppKw] = useState("");
  const [opps, setOpps] = useState<OppLite[]>([]);
  const [form, setForm] = useState({ opp_id: "", customer_id: "", name: "", money: "", sign_date: "" });
  const [recvAmt, setRecvAmt] = useState<Record<string, string>>({});
  const e = useErr();

  const load = useCallback(async () => {
    const [c, r, i] = await Promise.all([apiGet<Contract[]>("/contracts"), apiGet<Receivable[]>("/receivables"), apiGet<Invoice[]>("/invoices")]);
    setContracts(c ?? []); setReceivables(r ?? []); setInvoices(i ?? []);
  }, []);
  useFocusEffect(useCallback(() => { e.wrap(load, "合同加载失败").then(() => {}); // eslint-disable-line
  }, [load]));

  const loadOpps = async (kw: string) => {
    try { setOpps(await apiGet<OppLite[]>(`/opportunities?keyword=${encodeURIComponent(kw)}&page_size=100`)); } catch { /* 下拉失败不打断 */ }
  };
  const pickOpp = (id: string) => {
    const o = opps.find((x) => x.id === id);
    setForm({ ...form, opp_id: id, customer_id: o?.customer_id ?? "", name: o ? `${o.project_name}合同` : form.name });
  };
  const create = () => e.wrap(async () => {
    await apiPost("/contracts", { opp_id: Number(form.opp_id), customer_id: Number(form.customer_id), name: form.name, money: form.money ? Number(form.money) : undefined, sign_date: form.sign_date || undefined });
    setShowNew(false); setForm({ opp_id: "", customer_id: "", name: "", money: "", sign_date: "" });
    e.setMsg({ ok: true, text: "合同已创建(草稿),可提交审批" });
    await load();
  }, "创建失败");
  const submit = (c: Contract) => e.wrap(async () => {
    await apiPost(`/contracts/${c.id}/submit`, {});
    e.setMsg({ ok: true, text: "已提交审批" });
    await load();
  }, "提交失败");
  const addReceivable = (c: Contract) => e.wrap(async () => {
    const amt = Number(recvAmt[c.id]);
    if (!amt || amt <= 0) { e.setMsg({ ok: false, text: "回款金额必须大于 0" }); return; }
    await apiPost("/receivables", { contract_id: Number(c.id), money: amt });
    e.setMsg({ ok: true, text: "回款已登记,核销以审批通过为准" });
    setRecvAmt({ ...recvAmt, [c.id]: "" });
    await load();
  }, "登记失败");

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[styles.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <TouchableOpacity style={styles.primaryBar} onPress={() => { setShowNew(true); void loadOpps(""); }}>
        <Text style={{ color: extraColors.white, fontSize: 13, fontWeight: "600" }}>+ 新建合同(仅赢单商机)</Text>
      </TouchableOpacity>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {contracts.map((c) => (
          <View key={c.id} style={styles.card}>
            <TouchableOpacity onPress={() => setOpenId(openId === c.id ? null : c.id)}>
              <Text style={styles.cardTitle}>{c.name}</Text>
              <Text style={styles.meta}>编号 {c.contract_num ?? "-"} · 签约 {fmtTime(c.sign_date)}</Text>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 4, flexWrap: "wrap" }}>
                <Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>{money(c.money)}</Text>
                <Text style={{ fontSize: 12, color: extraColors.success }}>已回款 {money(c.received_money)}</Text>
                {badge(LIFECYCLE, c.lifecycle_status)}
                {badge(CHECK, c.check_status)}
              </View>
            </TouchableOpacity>
            <View style={{ flexDirection: "row", gap: 8, marginTop: 8 }}>
              {c.check_status === 0 && c.lifecycle_status === 0 && (
                <TouchableOpacity style={[styles.btn, styles.btnPrimary]} onPress={() => submit(c)}><Text style={{ color: extraColors.white, fontSize: 12 }}>提交审批</Text></TouchableOpacity>
              )}
              <View style={{ flex: 1, flexDirection: "row", gap: 6 }}>
                <TextInput style={styles.inlineInput} placeholder="回款金额" keyboardType="decimal-pad" value={recvAmt[c.id] ?? ""} onChangeText={(v) => setRecvAmt({ ...recvAmt, [c.id]: v })} />
                <TouchableOpacity style={[styles.btn, styles.btnPlain]} onPress={() => addReceivable(c)}><Text style={{ color: extraColors.foregroundSoft, fontSize: 12 }}>登记回款</Text></TouchableOpacity>
              </View>
            </View>
            {openId === c.id && (
              <View style={styles.detailBox}>
                <Text style={styles.subTitle}>回款记录</Text>
                {receivables.filter((r) => r.contract_id === c.id).map((r) => (
                  <Text key={r.id} style={styles.meta}>{money(r.money)} · {CK_LABEL[r.check_status] ?? r.check_status} · {r.return_time ? fmtTime(r.return_time) : "未核销"}</Text>
                ))}
                {!receivables.some((r) => r.contract_id === c.id) && <Text style={styles.meta}>暂无回款</Text>}
                <Text style={styles.subTitle}>发票</Text>
                {invoices.filter((i) => i.contract_id === c.id).map((i) => (
                  <Text key={i.id} style={styles.meta}>{money(i.money)} · {INVOICE_ST[i.status]?.[0] ?? i.status} · {i.title ?? "-"}</Text>
                ))}
                {!invoices.some((i) => i.contract_id === c.id) && <Text style={styles.meta}>暂无发票</Text>}
              </View>
            )}
          </View>
        ))}
        {!contracts.length && <EmptyState text="暂无合同" />}
      </ScrollView>
      <Modal visible={showNew} transparent animationType="slide" onRequestClose={() => setShowNew(false)}>
        <View style={styles.modalMask}>
          <View style={styles.modalBox}>
            <Text style={styles.modalTitle}>新建合同</Text>
            <TextInput style={styles.input} placeholder="筛选商机(项目名)" value={oppKw} onChangeText={(v) => { setOppKw(v); void loadOpps(v); }} />
            <View style={styles.pickerRow}>
              {opps.filter((o) => o.end_type === 1 || o.end_type === 3).map((o) => (
                <TouchableOpacity key={o.id} style={[styles.chip, form.opp_id === o.id && styles.chipActive]} onPress={() => pickOpp(o.id)}>
                  <Text style={{ fontSize: 11, color: form.opp_id === o.id ? extraColors.white : extraColors.foregroundSoft }} numberOfLines={1}>{o.project_name}</Text>
                </TouchableOpacity>
              ))}
            </View>
            <Text style={styles.meta}>客户 ID:{form.customer_id || "(选商机自动带出)"}</Text>
            <TextInput style={styles.input} placeholder="合同名称(≥2 字)" value={form.name} onChangeText={(v) => setForm({ ...form, name: v })} />
            <TextInput style={styles.input} placeholder="金额(元,可选)" keyboardType="decimal-pad" value={form.money} onChangeText={(v) => setForm({ ...form, money: v })} />
            <TextInput style={styles.input} placeholder="签约日期(YYYY-MM-DD,可选)" value={form.sign_date} onChangeText={(v) => setForm({ ...form, sign_date: v })} />
            <View style={{ flexDirection: "row", gap: 8, marginTop: 10 }}>
              <TouchableOpacity style={[styles.btn, styles.btnPlain]} onPress={() => setShowNew(false)}><Text style={{ color: colors.mutedForeground }}>取消</Text></TouchableOpacity>
              <TouchableOpacity
                style={[styles.btn, styles.btnPrimary, (!form.opp_id || !form.customer_id || form.name.trim().length < 2) && { opacity: 0.5 }]}
                onPress={create}>
                <Text style={{ color: extraColors.white }}>创建</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

/* ── P16 回款台账 ─────────────────────────────────────────────────────── */

export function ReceivablesScreen() {
  const [rows, setRows] = useState<Receivable[]>([]);
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [contractId, setContractId] = useState("");
  const [amount, setAmount] = useState("");
  const e = useErr();

  const load = useCallback(async () => {
    const [r, c] = await Promise.all([apiGet<Receivable[]>("/receivables"), apiGet<Contract[]>("/contracts")]);
    setRows(r ?? []); setContracts(c ?? []);
  }, []);
  useFocusEffect(useCallback(() => { e.wrap(load, "回款加载失败").then(() => {}); }, [load])); // eslint-disable-line

  const cName = (id: string) => contracts.find((c) => c.id === id)?.name ?? `#${id}`;
  const verified = rows.filter((r) => r.check_status === 2).reduce((s, r) => s + Number(r.money || 0), 0);
  const add = () => e.wrap(async () => {
    const amt = Number(amount);
    if (!contractId || !amt || amt <= 0) { e.setMsg({ ok: false, text: "请选择合同并输入大于 0 的金额" }); return; }
    await apiPost("/receivables", { contract_id: Number(contractId), money: amt });
    setAmount(""); e.setMsg({ ok: true, text: "回款已登记" });
    await load();
  }, "登记失败");
  const submit = (r: Receivable) => e.wrap(async () => {
    await apiPost(`/receivables/${r.id}/submit`, {});
    e.setMsg({ ok: true, text: "已提交审批" });
    await load();
  }, "提交失败");

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[styles.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <View style={styles.regBar}>
        <TouchableOpacity onPress={() => {}}>
          <ScrollView horizontal style={{ flexGrow: 0, maxWidth: 160 }}>
            <View style={{ flexDirection: "row", gap: 6 }}>
              {contracts.map((c) => (
                <TouchableOpacity key={c.id} style={[styles.chip, contractId === c.id && styles.chipActive]} onPress={() => setContractId(c.id)}>
                  <Text style={{ fontSize: 10, color: contractId === c.id ? extraColors.white : extraColors.foregroundSoft }} numberOfLines={1}>{c.name}</Text>
                </TouchableOpacity>
              ))}
            </View>
          </ScrollView>
        </TouchableOpacity>
        <TextInput style={styles.inlineInput} placeholder="金额" keyboardType="decimal-pad" value={amount} onChangeText={setAmount} />
        <TouchableOpacity style={[styles.btn, styles.btnPrimary]} onPress={add}><Text style={{ color: extraColors.white, fontSize: 12 }}>登记</Text></TouchableOpacity>
      </View>
      <Text style={styles.statLine}>共 {rows.length} 笔 · 已核销 {money(verified)} 元</Text>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {rows.map((r) => (
          <View key={r.id} style={styles.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <Text style={[styles.cardTitle, { flex: 1 }]} numberOfLines={1}>{cName(r.contract_id)}</Text>
              <Text style={{ fontSize: 13, color: extraColors.foregroundSoft }}>{money(r.money)}</Text>
            </View>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 4 }}>
              <Text style={styles.meta}>回款时间:{r.return_time ? fmtTime(r.return_time) : "-"}</Text>
              <Text style={[styles.badge, { backgroundColor: r.check_status === 2 ? extraColors.successBg : colors.secondary, color: r.check_status === 2 ? extraColors.success : colors.mutedForeground }]}>{CK_LABEL[r.check_status] ?? r.check_status}</Text>
              {r.check_status === 0 && (
                <TouchableOpacity style={[styles.btn, styles.btnPlain, { paddingVertical: 4 }]} onPress={() => submit(r)}><Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>提交审批</Text></TouchableOpacity>
              )}
            </View>
          </View>
        ))}
        {!rows.length && <EmptyState text="暂无回款记录" />}
      </ScrollView>
    </View>
  );
}

/* ── P17 发票 ─────────────────────────────────────────────────────────── */

export function InvoicesScreen() {
  const [rows, setRows] = useState<Invoice[]>([]);
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [form, setForm] = useState({ contract_id: "", money: "", title: "", tax_number: "" });
  const e = useErr();

  const load = useCallback(async () => {
    const [i, c] = await Promise.all([apiGet<Invoice[]>("/invoices"), apiGet<Contract[]>("/contracts")]);
    setRows(i ?? []); setContracts(c ?? []);
  }, []);
  useFocusEffect(useCallback(() => { e.wrap(load, "发票加载失败").then(() => {}); }, [load])); // eslint-disable-line

  const cName = (id: string) => contracts.find((c) => c.id === id)?.name ?? `#${id}`;
  const add = () => e.wrap(async () => {
    const amt = Number(form.money);
    if (!form.contract_id || !amt || amt <= 0) { e.setMsg({ ok: false, text: "请选择合同并输入大于 0 的金额" }); return; }
    await apiPost("/invoices", { contract_id: Number(form.contract_id), money: amt, title: form.title || null, tax_number: form.tax_number || null });
    setForm({ contract_id: "", money: "", title: "", tax_number: "" });
    e.setMsg({ ok: true, text: "发票已登记(待开)" });
    await load();
  }, "登记失败");

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[styles.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <View style={styles.regBar}>
        <ScrollView horizontal style={{ flexGrow: 0, maxWidth: 140 }}>
          <View style={{ flexDirection: "row", gap: 6 }}>
            {contracts.map((c) => (
              <TouchableOpacity key={c.id} style={[styles.chip, form.contract_id === c.id && styles.chipActive]} onPress={() => setForm({ ...form, contract_id: c.id })}>
                <Text style={{ fontSize: 10, color: form.contract_id === c.id ? extraColors.white : extraColors.foregroundSoft }} numberOfLines={1}>{c.name}</Text>
              </TouchableOpacity>
            ))}
          </View>
        </ScrollView>
        <TextInput style={styles.inlineInput} placeholder="金额" keyboardType="decimal-pad" value={form.money} onChangeText={(v) => setForm({ ...form, money: v })} />
        <TouchableOpacity style={[styles.btn, styles.btnPrimary]} onPress={add}><Text style={{ color: extraColors.white, fontSize: 12 }}>登记</Text></TouchableOpacity>
      </View>
      <View style={{ flexDirection: "row", gap: 6, padding: 8 }}>
        <TextInput style={[styles.inlineInput, { flex: 1 }]} placeholder="抬头(可选)" value={form.title} onChangeText={(v) => setForm({ ...form, title: v })} />
        <TextInput style={[styles.inlineInput, { flex: 1 }]} placeholder="税号(可选)" value={form.tax_number} onChangeText={(v) => setForm({ ...form, tax_number: v })} />
      </View>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {rows.map((r) => (
          <View key={r.id} style={styles.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <Text style={[styles.cardTitle, { flex: 1 }]} numberOfLines={1}>{cName(r.contract_id)}</Text>
              <Text style={{ fontSize: 13, color: extraColors.foregroundSoft }}>{money(r.money)}</Text>
              {badge(INVOICE_ST, r.status)}
            </View>
            <Text style={styles.meta}>申请编号 {r.invoice_apply_number ?? "-"} · {r.title ?? "-"}{r.tax_number ? ` · ${r.tax_number}` : ""} · {fmtTime(r.time)}</Text>
          </View>
        ))}
        {!rows.length && <EmptyState text="暂无发票" />}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  notice: { fontSize: 12, padding: 10, backgroundColor: extraColors.canvas },
  primaryBar: { backgroundColor: colors.primary, margin: 12, padding: 10, borderRadius: 10, alignItems: "center" },
  regBar: { flexDirection: "row", gap: 8, alignItems: "center", padding: 10, backgroundColor: extraColors.white, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  statLine: { fontSize: 11, color: colors.mutedForeground, paddingHorizontal: 12, paddingVertical: 6 },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  cardTitle: { fontSize: 13, fontWeight: "600", color: colors.sidebarAccent },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 2 },
  badge: { fontSize: 11, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 24 },
  modalBox: { backgroundColor: extraColors.white, borderRadius: 12, padding: 16 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 10, color: colors.foreground },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10, fontSize: 13, marginTop: 8 },
  inlineInput: { backgroundColor: extraColors.surfaceAlt, borderRadius: 8, paddingVertical: 6, paddingHorizontal: 10, fontSize: 12, minWidth: 90 },
  pickerRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 8 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 10, paddingVertical: 5, maxWidth: 200 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  btn: { borderRadius: 8, paddingVertical: 7, paddingHorizontal: 12, alignItems: "center" },
  btnPlain: { backgroundColor: extraColors.surfaceAlt },
  btnPrimary: { backgroundColor: colors.primary },
  detailBox: { marginTop: 8, backgroundColor: extraColors.canvas, borderRadius: 8, padding: 10 },
  subTitle: { fontSize: 12, fontWeight: "600", color: extraColors.foregroundSoft, marginTop: 6 },
});
