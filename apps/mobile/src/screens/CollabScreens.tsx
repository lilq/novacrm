/** 报表与协作域(双端 1:1,服务端与 PC 共用):
 *  ReportsScreen(P35 报表中心:6 张内置报表,周期切换;Excel 导出留在 PC——PRD §6 双端差异)、
 *  MergeCustomersScreen(P10 客户合并:预览 diff/搬运清单 → 确认合并,仅租户管理员)、
 *  CollisionsScreen(P14 撞单申请:集团查重(脱敏)→ 仲裁申请;裁决在集团侧 P60)、
 *  LeadImportScreen(P06 导入向导:粘贴 CSV → 服务端查重跳过 → 确认导入;文件上传预览留在 PC)。 */

import React, { useCallback, useState } from "react";
import { Modal, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet, apiPost } from "../api/client";
import { leadImportRowSchema } from "@nova/shared/schemas";
import { colors, extraColors } from "../theme/tokens";
import { AiReportsPanel } from "./AiReportsPanel";

const money = (v: number | string | null | undefined) =>
  v == null || v === "" ? "-" : `${Number(v).toLocaleString("zh-CN", { maximumFractionDigits: 2 })} 元`;
const fmtTime = (s: string | null) => (s ? s.slice(0, 16).replace("T", " ") : "-");

interface Me { user_id: string; membership_id: string; realname: string; tenant_id: string; roles: string[]; data_scope: number; is_group: boolean; group_roles: string[]; managed_tenant_ids: string[] }
const isTenantAdmin = (me?: Me | null) => !!me && (me.data_scope === 3 || me.roles.includes("tenant_admin"));

function useErr() {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const wrap = async (fn: () => Promise<void>, fallback: string) => {
    try { await fn(); } catch (e2) { setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : fallback }); }
  };
  return { msg, setMsg, wrap };
}

/* ── P35 报表中心 ─────────────────────────────────────────────────────── */

interface ReportMeta { key: string; name: string }
interface ReportData { key: string; columns: [string, string][]; rows: Record<string, unknown>[]; truncated: boolean; summary: Record<string, unknown> | null; time: string }
const SUMMARY_LABELS: Record<string, string> = {
  from: "起点", to: "终点", total: "合计", amount: "金额", won: "中标数", won_amount: "中标金额", win_rate_of_closed: "已结束项目赢单率",
};
const cellText = (col: string, v: unknown) => {
  if (v === null || v === undefined) return "-";
  if (typeof v === "number" || (typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v) && !/^\d{4}-/.test(String(v)))) {
    if (/amount|planned|actual|won_amount|money/i.test(col)) return money(v);
    return String(v);
  }
  return String(v);
};

export function ReportsScreen() {
  const [reports, setReports] = useState<ReportMeta[]>([]);
  const [current, setCurrent] = useState<string>("funnel");
  const [data, setData] = useState<ReportData | null>(null);
  const [period, setPeriod] = useState(String(new Date().getFullYear()));
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<"builtin" | "ai">("builtin");

  const loadReport = useCallback(async (key: string, p: string) => {
    setError(null);
    try { setData(await apiGet<ReportData>(`/reports/${key}?period=${p}`)); }
    catch (e2) { setError(e2 instanceof ApiError ? e2.message : "报表加载失败"); setData(null); }
  }, []);
  useFocusEffect(useCallback(() => {
    let alive = true;
    (async () => {
      try {
        const r = await apiGet<ReportMeta[]>("/reports");
        if (!alive) return;
        setReports(r ?? []);
        await loadReport(current, period);
      } catch (e2) { if (alive) setError(e2 instanceof ApiError ? e2.message : "报表清单加载失败"); }
    })();
    return () => { alive = false; };
  }, [loadReport, current, period]));

  return (
    <View style={{ flex: 1 }}>
      <View style={S.regBar}>
        <TouchableOpacity style={[S.chip, mode === "builtin" && S.chipActive]} onPress={() => setMode("builtin")}>
          <Text style={{ fontSize: 11, color: mode === "builtin" ? extraColors.white : extraColors.foregroundSoft }}>内置报表</Text>
        </TouchableOpacity>
        <TouchableOpacity style={[S.chip, mode === "ai" && S.chipActive]} onPress={() => setMode("ai")}>
          <Text style={{ fontSize: 11, color: mode === "ai" ? extraColors.white : extraColors.foregroundSoft }}>AI 周报</Text>
        </TouchableOpacity>
        {mode === "builtin" && (
          <>
            <TextInput style={[S.inlineInput, { flex: 1 }]} placeholder="周期(YYYY / YYYY-Qn / YYYY-MM)" value={period} onChangeText={setPeriod} />
            <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={() => loadReport(current, period)}><Text style={{ color: extraColors.white, fontSize: 12 }}>查询</Text></TouchableOpacity>
          </>
        )}
      </View>
      {mode === "ai" ? <AiReportsPanel /> : (
      <>
      <View style={S.tabRowWrap}>
        {reports.map((r) => (
          <TouchableOpacity key={r.key} style={[S.chip, current === r.key && S.chipActive]} onPress={() => { setCurrent(r.key); loadReport(r.key, period); }}>
            <Text style={{ fontSize: 11, color: current === r.key ? extraColors.white : extraColors.foregroundSoft }}>{r.name}</Text>
          </TouchableOpacity>
        ))}
      </View>
      {error ? <EmptyState text={error} /> : (
        <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
          {data && (
            <>
              <View style={S.card}>
                {data.columns.map(([col, label]) => (
                  <View key={col} style={[S.timelineRow, { borderTopWidth: 0 }]}>
                    <Text style={{ width: 110, fontSize: 12, color: colors.mutedForeground }}>{label}</Text>
                    {data.rows.map((row, i) => (
                      <Text key={i} style={{ fontSize: 12, color: extraColors.foregroundSoft, minWidth: 84 }}>{cellText(col, row[col])}</Text>
                    ))}
                  </View>
                ))}
              </View>
              {data.rows.length === 0 && <EmptyState text="查询结果为空" />}
              {data.summary && (
                <View style={S.card}>
                  <Text style={S.cardTitle}>汇总</Text>
                  <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12, marginTop: 6 }}>
                    {Object.entries(data.summary).map(([k, v]) => (
                      <Text key={k} style={S.meta}>{SUMMARY_LABELS[k] ?? k}:{typeof v === "number" && /amount/i.test(k) ? money(v) : String(v ?? "-")}</Text>
                    ))}
                  </View>
                </View>
              )}
              {data.truncated && <Text style={S.meta}>结果已截断(达上限),请收窄周期</Text>}
              <Text style={S.meta}>Excel 导出请使用 PC 端报表中心(P35,导出有权限与 200 行上限)。</Text>
            </>
          )}
        </ScrollView>
      )}
      </>
      )}
    </View>
  );
}

/* ── P10 客户合并 ─────────────────────────────────────────────────────── */

interface CustomerLite { id: string; customer_code: string; customer_name: string; owner_user_id: string | null; mobile_mask: string | null }
interface MergePreview {
  source: { id: string; name: string; code: string; mobile_mask: string | null; created_at: string };
  target: { id: string; name: string; code: string; mobile_mask: string | null; created_at: string };
  diff: { field: string; source: string | null; target: string | null; action: string }[];
  moving: Record<string, number>;
  staying: Record<string, number>;
}
const FIELD_LABELS: Record<string, string> = {
  customer_name: "客户名称", customer_code: "客户编码", mobile: "手机", address: "地址", region: "地区",
  social_credit_code: "统一社会信用代码", owner_user_id: "负责人", industry: "行业", level: "客户等级",
};
const OBJ_LABELS: Record<string, string> = {
  contacts: "联系人", opportunities: "商机", contracts: "合同", visits: "拜访", activities: "跟进", tasks: "任务",
};

export function MergeCustomersScreen() {
  const [me, setMe] = useState<Me | null>(null);
  const [keyword, setKeyword] = useState("");
  const [customers, setCustomers] = useState<CustomerLite[]>([]);
  const [sourceId, setSourceId] = useState("");
  const [targetId, setTargetId] = useState("");
  const [preview, setPreview] = useState<MergePreview | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const e = useErr();

  const load = useCallback(async (kw: string) => {
    try {
      const [c, m] = await Promise.all([apiGet<CustomerLite[]>(`/customers?keyword=${encodeURIComponent(kw)}&page_size=200`), apiGet<Me>("/auth/me")]);
      setCustomers(c ?? []); setMe(m);
    } catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => { void load(keyword); }, [load, keyword]));

  const loadPreview = async (s: string, t: string) => {
    setPreview(null); setConfirmed(false);
    if (!s || !t || s === t) return;
    try { setPreview(await apiGet<MergePreview>(`/customers/merge/preview?source_id=${s}&target_id=${t}`)); }
    catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "预览失败" }); }
  };
  const merge = () => e.wrap(async () => {
    const d = await apiPost<MergePreview & { filled_fields: string[] }>("/customers/merge", { source_id: sourceId, target_id: targetId });
    e.setMsg({ ok: true, text: `合并完成:${d.filled_fields.length} 个字段已补齐,来源客户已进回收站(可恢复)` });
    setSourceId(""); setTargetId(""); setPreview(null); setConfirmed(false);
    void load(keyword);
  }, "合并失败");

  const admin = isTenantAdmin(me);
  const name = (id: string) => customers.find((c) => c.id === id)?.customer_name ?? id;

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      {me && !admin && <Text style={S.notice}>仅租户管理员可执行客户合并(数据范围=全租户或 tenant_admin 角色)。</Text>}
      <View style={S.regBar}>
        <TextInput style={[S.inlineInput, { flex: 1 }]} placeholder="按名称筛选" value={keyword} onChangeText={(v) => { setKeyword(v); void load(v); }} />
      </View>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        <Text style={S.sectionTitle}>来源客户(被合并)</Text>
        <View style={S.pickerRow}>
          {customers.filter((c) => c.id !== targetId).map((c) => (
            <TouchableOpacity key={c.id} style={[S.chip, sourceId === c.id && S.chipActive]} onPress={() => { setSourceId(c.id); setConfirmed(false); void loadPreview(c.id, targetId); }}>
              <Text style={{ fontSize: 11, color: sourceId === c.id ? extraColors.white : extraColors.foregroundSoft }}>{c.customer_name} · {c.customer_code}</Text>
            </TouchableOpacity>
          ))}
        </View>
        <Text style={S.sectionTitle}>保留客户</Text>
        <View style={S.pickerRow}>
          {customers.filter((c) => c.id !== sourceId).map((c) => (
            <TouchableOpacity key={c.id} style={[S.chip, targetId === c.id && S.chipActive]} onPress={() => { setTargetId(c.id); setConfirmed(false); void loadPreview(sourceId, c.id); }}>
              <Text style={{ fontSize: 11, color: targetId === c.id ? extraColors.white : extraColors.foregroundSoft }}>{c.customer_name} · {c.customer_code}</Text>
            </TouchableOpacity>
          ))}
        </View>
        {preview && (
          <>
            <Text style={S.sectionTitle}>合并预览</Text>
            <View style={S.card}>
              {preview.diff.map((d2, i) => (
                <Text key={i} style={S.meta}>{FIELD_LABELS[d2.field] ?? d2.field}:来源「{d2.source ?? "-"}」→ 保留「{d2.target ?? "-"}」({d2.action})</Text>
              ))}
              {Object.entries(preview.moving).map(([k, v]) => (
                <Text key={k} style={S.meta}>改挂到保留客户:{OBJ_LABELS[k] ?? k} × {v}</Text>
              ))}
              {Object.entries(preview.staying).map(([k, v]) => (
                <Text key={k} style={S.meta}>保留不动:{OBJ_LABELS[k] ?? k} × {v}</Text>
              ))}
            </View>
            <TouchableOpacity
              style={[S.btn, admin ? S.btnPrimary : S.btnPlain, { marginTop: 8 }]}
              onPress={() => (confirmed ? merge() : setConfirmed(true))}>
              <Text style={{ color: admin ? (confirmed ? extraColors.white : colors.primary) : extraColors.subtle, fontSize: 13 }}>
                {confirmed ? "⚠️ 确认执行合并(不可自动撤销)" : "已核对预览,允许合并"}
              </Text>
            </TouchableOpacity>
          </>
        )}
        {sourceId && targetId && !preview && <Text style={S.meta}>加载预览中…</Text>}
        {!customers.length && <EmptyState text="暂无客户" />}
      </ScrollView>
    </View>
  );
}

/* ── P14 撞单申请 ─────────────────────────────────────────────────────── */

interface CollisionHit { target_tenant_id: string; target_opp_id: string; tenant_name: string; project_name_mask: string; stage_code: string; hit_by: string }
interface MyRequest {
  id: string; my_role: string; my_opp_id: string; peer_tenant_id: string; peer_tenant_name: string; peer_opp_id: string;
  project_name: string; tender_code: string | null; reason: string | null; urgent: boolean; status: number;
  decision_note: string | null; sla_due_at: string; escalated_at: string | null; decided_at: string | null; created_at: string;
}
const HIT_BY: Record<string, string> = { name: "项目名相似", code: "招标编号相同" };
const CROLE: Record<string, string> = { requester: "申请方", target: "被申请方" };
const CSTATUS: Record<number, string> = { 0: "待仲裁", 1: "已裁决 · 归申请方", 2: "已裁决 · 归原跟进方", 3: "已裁决 · 允许并存" };

export function CollisionsScreen() {
  const [mine, setMine] = useState<MyRequest[]>([]);
  const [joined, setJoined] = useState<boolean | null>(null);
  const [form, setForm] = useState({ project_name: "", tender_code: "" });
  const [hits, setHits] = useState<CollisionHit[] | null>(null);
  const [hit, setHit] = useState<CollisionHit | null>(null);
  const [oppKw, setOppKw] = useState("");
  const [opps, setOpps] = useState<{ id: string; project_name: string }[]>([]);
  const [req, setReq] = useState({ opp_id: "", reason: "" });
  const e = useErr();

  const load = useCallback(async () => {
    try {
      const m = await apiGet<{ group_tenant_id: string; group_name: string } | null>("/group/mine");
      setJoined(!!m);
      setMine(await apiGet<MyRequest[]>("/collisions/requests"));
    } catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const check = () => e.wrap(async () => {
    const d = await apiPost<{ hits: CollisionHit[]; hit: boolean }>("/collisions/check", {
      project_name: form.project_name || null, tender_code: form.tender_code || null,
    });
    setHits(d.hits ?? []);
  }, "查重失败");
  const submit = () => e.wrap(async () => {
    if (!hit) return;
    await apiPost("/collisions/requests", {
      opp_id: req.opp_id, target_tenant_id: hit.target_tenant_id, target_opp_id: hit.target_opp_id, reason: req.reason || null,
    });
    e.setMsg({ ok: true, text: "仲裁申请已提交:裁决前双方商机的投标申请均不可提交" });
    setHit(null); setReq({ opp_id: "", reason: "" });
    await load();
  }, "提交失败");

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      {joined === false && <Text style={S.notice}>本企业尚未接入集团——集团查重只在同一集团的子公司之间进行,请先在集团工作台接入。</Text>}
      <View style={{ padding: 12 }}>
        <TextInput style={S.input} placeholder="项目名称" value={form.project_name} onChangeText={(v) => setForm({ ...form, project_name: v })} />
        <TextInput style={S.input} placeholder="招标编号(精确匹配)" value={form.tender_code} onChangeText={(v) => setForm({ ...form, tender_code: v })} />
        <TouchableOpacity
          style={[S.btn, S.btnPrimary, (!form.project_name && !form.tender_code) || joined === false ? { opacity: 0.5 } : {}]}
          onPress={check}>
          <Text style={{ color: extraColors.white, fontSize: 13 }}>集团查重</Text>
        </TouchableOpacity>
      </View>
      {hits && (
        <ScrollView style={{ maxHeight: 200 }} contentContainerStyle={{ paddingHorizontal: 12 }}>
          {hits.length === 0 && <Text style={S.meta}>集团内没有重复跟进的项目</Text>}
          {hits.map((h) => (
            <View key={h.target_opp_id} style={S.card}>
              <Text style={S.cardTitle}>{h.tenant_name} · {h.project_name_mask}(阶段 {h.stage_code})</Text>
              <Text style={S.meta}>命中依据:{HIT_BY[h.hit_by] ?? h.hit_by}</Text>
              <TouchableOpacity style={[S.btn, S.btnPlain, { marginTop: 6, alignSelf: "flex-start" }]} onPress={() => { setHit(h); void apiGet<{ id: string; project_name: string }[]>(`/opportunities?keyword=${encodeURIComponent(oppKw)}&page_size=200`).then(setOpps); }}>
                <Text style={{ fontSize: 12, color: colors.primary }}>申请仲裁</Text>
              </TouchableOpacity>
            </View>
          ))}
        </ScrollView>
      )}
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        <Text style={S.sectionTitle}>我发起的 / 涉及我的仲裁申请</Text>
        {mine.map((r) => (
          <View key={r.id} style={S.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <Text style={S.cardTitle}>{r.project_name}</Text>
              <Text style={[S.badge, { backgroundColor: r.status === 0 ? "#fef3c7" : extraColors.successBg, color: r.status === 0 ? extraColors.warning : extraColors.success }]}>{CSTATUS[r.status] ?? r.status}</Text>
              {r.escalated_at && <Text style={[S.badge, { backgroundColor: extraColors.dangerBg, color: extraColors.dangerStrong }]}>已升级</Text>}
            </View>
            <Text style={S.meta}>我的角色 {CROLE[r.my_role] ?? r.my_role} · 对方 {r.peer_tenant_name} · SLA {fmtTime(r.sla_due_at)}</Text>
            <Text style={S.meta}>{r.decision_note ?? r.reason ?? "-"}</Text>
          </View>
        ))}
        {!mine.length && <Text style={S.meta}>暂无仲裁申请</Text>}
      </ScrollView>
      <Modal visible={!!hit} transparent animationType="slide" onRequestClose={() => setHit(null)}>
        <View style={S.modalMask}>
          <ScrollView style={S.modalBoxScroll}>
            <View style={S.modalBoxWide}>
              <Text style={S.modalTitle}>申请仲裁:{hit?.tenant_name} · {hit?.project_name_mask}</Text>
              <Text style={S.meta}>选择我方跟进该项目的商机。提交后双方商机进入「待仲裁」,裁决前均不可提交投标申请。</Text>
              <TextInput style={S.input} placeholder="按项目名筛选我的商机" value={oppKw} onChangeText={(v) => {
                setOppKw(v);
                void apiGet<{ id: string; project_name: string }[]>(`/opportunities?keyword=${encodeURIComponent(v)}&page_size=200`).then(setOpps);
              }} />
              <View style={S.pickerRow}>
                {opps.map((o) => (
                  <TouchableOpacity key={o.id} style={[S.chip, req.opp_id === o.id && S.chipActive]} onPress={() => setReq({ ...req, opp_id: o.id })}>
                    <Text style={{ fontSize: 11, color: req.opp_id === o.id ? extraColors.white : extraColors.foregroundSoft }} numberOfLines={1}>{o.project_name}</Text>
                  </TouchableOpacity>
                ))}
              </View>
              <TextInput style={S.input} placeholder="申请理由(同一招标项目的依据)" multiline value={req.reason} onChangeText={(v) => setReq({ ...req, reason: v })} />
              <View style={{ flexDirection: "row", gap: 8, marginTop: 10 }}>
                <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => setHit(null)}><Text style={{ color: colors.mutedForeground }}>取消</Text></TouchableOpacity>
                <TouchableOpacity style={[S.btn, S.btnPrimary, !req.opp_id && { opacity: 0.5 }]} onPress={submit}><Text style={{ color: extraColors.white }}>提交申请</Text></TouchableOpacity>
              </View>
            </View>
          </ScrollView>
        </View>
      </Modal>
    </View>
  );
}

/* ── P06 线索导入向导 ─────────────────────────────────────────────────── */

interface ConfirmResult { created: number; skipped: { reason: string }[] }
/** 粘贴 CSV 行(每行:项目名称,联系人,手机,招标编号,金额)→ 确认导入;服务端查重跳过并回执。
 *  XLSX/CSV 文件上传预览(逐行 duplicate 标记)留在 PC 端(PRD §6 APP 简化复杂编辑类)。 */
export function LeadImportScreen() {
  const [csv, setCsv] = useState("");
  const [result, setResult] = useState<ConfirmResult | null>(null);
  const [busy, setBusy] = useState(false);
  const e = useErr();

  const parse = () => {
    const rows = csv.trim().split("\n").filter(Boolean).map((line) => {
      const cells = line.split(",").map((s) => s.trim());
      return {
        project_name: cells[0] ?? "", contact_name: cells[1] ?? "", contact_mobile: cells[2] ?? "",
        tender_code: cells[3] ?? "", intent_amount: cells[4] && !isNaN(Number(cells[4])) ? Number(cells[4]) : null,
      };
    }).filter((r) => r.project_name);
    return rows;
  };
  const confirm = async () => {
    const rows = parse();
    if (!rows.length) { e.setMsg({ ok: false, text: "没有可导入的行(第一列为项目名称)" }); return; }
    // 阶段 4.4：提交前用**双端同一份** schema 兜底（与 web 的导入向导、服务端 LeadCreate 同口径）。
    // 不引 RHF：RN 侧只做 safeParse，避免把表单库拖进 Metro。
    for (const r of rows) {
      const parsed = leadImportRowSchema.safeParse({
        project_name: r.project_name, contact_mobile: r.contact_mobile,
      });
      if (!parsed.success) {
        e.setMsg({ ok: false, text: `「${r.project_name || "空行"}」：${parsed.error.issues[0]?.message ?? "校验失败"}` });
        return;
      }
    }
    setBusy(true);
    try {
      const d = await apiPost<ConfirmResult>("/leads/import/confirm", { rows });
      setResult(d);
      e.setMsg({ ok: true, text: `导入完成:新建 ${d.created} 条${d.skipped.length ? `,跳过 ${d.skipped.length} 条` : ""}` });
    } catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "导入失败" }); }
    finally { setBusy(false); }
  };

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        <Text style={S.meta}>每行一条线索,字段顺序:项目名称,联系人,手机,招标编号,金额(仅项目名称必填)。查重口径:招标编号精确 / 项目名前 12 字相似,重复行由服务端跳过并回执〔R20〕。XLSX/CSV 文件上传与逐行预览在 PC 端导入向导。</Text>
        <TextInput
          style={[S.input, { height: 160, textAlignVertical: "top" }]}
          placeholder={"示例:\n幕墙幕墙项目,张三,13800000001,TB-2026-001,500000"}
          value={csv} multiline onChangeText={setCsv} />
        <TouchableOpacity style={[S.btn, S.btnPrimary, busy && { opacity: 0.5 }, { marginTop: 10 }]} onPress={confirm} disabled={busy}>
          <Text style={{ color: extraColors.white, fontSize: 13 }}>{busy ? "导入中…" : "确认导入"}</Text>
        </TouchableOpacity>
        {result && (
          <View style={S.card}>
            <Text style={S.cardTitle}>导入结果:新建 {result.created} 条</Text>
            {result.skipped.map((s2, i) => <Text key={i} style={S.meta}>跳过:{s2.reason}</Text>)}
          </View>
        )}
      </ScrollView>
    </View>
  );
}

const S = StyleSheet.create({
  notice: { fontSize: 12, padding: 10, backgroundColor: "#fffbeb", color: extraColors.warning },
  regBar: { flexDirection: "row", gap: 8, alignItems: "center", padding: 10, backgroundColor: extraColors.white, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  tabRowWrap: { flexDirection: "row", flexWrap: "wrap", gap: 6, padding: 10 },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  cardTitle: { fontSize: 13, fontWeight: "600", color: colors.sidebarAccent },
  sectionTitle: { fontSize: 13, fontWeight: "600", color: extraColors.foregroundSoft, marginTop: 10, marginBottom: 6 },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 2 },
  badge: { fontSize: 11, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10, fontSize: 13, marginTop: 8 },
  inlineInput: { backgroundColor: extraColors.surfaceAlt, borderRadius: 8, paddingVertical: 6, paddingHorizontal: 10, fontSize: 12, minWidth: 90 },
  pickerRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 4 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 10, paddingVertical: 5, maxWidth: 240 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  btn: { borderRadius: 8, paddingVertical: 8, paddingHorizontal: 14, alignItems: "center" },
  btnPlain: { backgroundColor: extraColors.surfaceAlt },
  btnPrimary: { backgroundColor: colors.primary },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 20 },
  modalBoxScroll: { maxHeight: "85%", flexGrow: 0 },
  modalBoxWide: { backgroundColor: extraColors.white, borderRadius: 12, padding: 16 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 10, color: colors.foreground },
  timelineRow: { flexDirection: "row", alignItems: "center", gap: 4, paddingVertical: 7 },
});
