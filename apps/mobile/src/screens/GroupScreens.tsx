/** 集团域十屏(P55-P64,双端 1:1,服务端与 PC 共用同一套 /group/* API 与 SECURITY DEFINER 跨租户内核):
 *  Hub(P55 接入/邀请/子公司/汇总概览)、Approvals(P56 审批投影裁决)、Reports(P57 只读聚合)、
 *  Browse(P58 子公司只读浏览·逐次审计)、Targets(P59 集团目标/分解 Σ下级≥上级)、
 *  Collisions(P60 撞单仲裁 SLA)、Members(P61 成员与管辖)、ApprovalFlows(P62 审批组策略,APP 只读)、
 *  Audit(P63 跨租户审计)、AiGov(P64 集团 AI 治理只汇总)。
 *  权限:is_group(集团账户)、group_roles(group_admin/group_manager/group_approver)与 PC 同源 /auth/me。 */
import React, { useCallback, useState } from "react";
import { Modal, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

const money = (v: number | string | null | undefined) =>
  v == null || v === "" ? "-" : `${Number(v).toLocaleString("zh-CN", { maximumFractionDigits: 2 })} 元`;
const fmtTime = (s: string | null) => (s ? s.slice(0, 16).replace("T", " ") : "-");
const DIM: Record<number, string> = { 1: "合同额", 2: "回款额", 3: "新增立项数" };
const GROUP_ROLE_LABELS: Record<string, string> = { group_admin: "集团账户管理员", group_manager: "集团管理人员", group_approver: "集团审批人" };

interface Me { user_id: string; realname: string; tenant_id: string; roles: string[]; data_scope: number; is_group: boolean; group_roles: string[] }
interface Subsidiary { tenant_id: string; name: string; status: number; joined_at: string }
interface GroupOverview {
  tenants: { tenant_id: string; name: string }[];
  funnel: { tenant_id: string; tenant_name: string; stage_code: string; n: number; amount: number }[];
  ends: { tenant_id: string; end_type: number; n: number; amount: number }[];
  performance: { tenant_id: string; tenant_name: string; owner_name: string; total: number; won: number; won_amount: number }[];
  leads: { tenant_id: string; n: number }[];
  customers: { tenant_id: string; n: number }[];
  empty_reason?: string;
}

function useErr() {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const wrap = async (fn: () => Promise<void>, fallback: string) => {
    try { await fn(); } catch (e2) { setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : fallback }); }
  };
  return { msg, setMsg, wrap };
}
function useGroupMe() {
  const [me, setMe] = useState<Me | null>(null);
  useFocusEffect(useCallback(() => {
    let alive = true;
    (async () => { try { setMe(await apiGet<Me>("/auth/me")); } catch { /* 未登录态由全局处理 */ } })();
    return () => { alive = false; };
  }, []));
  const isGroupAdmin = !!me?.is_group && me.group_roles.includes("group_admin");
  const isGroupManager = !!me?.is_group && (me.group_roles.includes("group_manager") || me.group_roles.includes("group_approver"));
  return { me, isGroupAdmin, isGroupManager };
}

/* ── P55 集团工作台 ───────────────────────────────────────────────────── */

export function GroupHubScreen({ navigation }: { navigation?: { navigate?: (s: string, p?: object) => void } }) {
  const { me, isGroupAdmin, isGroupManager } = useGroupMe();
  const [mine, setMine] = useState<{ group_tenant_id: string; group_name: string } | null>(null);
  const [subs, setSubs] = useState<Subsidiary[]>([]);
  const [overview, setOverview] = useState<GroupOverview | null>(null);
  const [todo, setTodo] = useState<unknown[]>([]);
  const [collisions, setCollisions] = useState<unknown[]>([]);
  const [code, setCode] = useState("");
  const [invite, setInvite] = useState<{ invite_code: string; expires_in_h: number } | null>(null);
  const e = useErr();

  const load = useCallback(async () => {
    try {
      const m = await apiGet<{ group_tenant_id: string; group_name: string } | null>("/group/mine");
      setMine(m);
      if (m) setSubs(await apiGet<Subsidiary[]>("/group/subsidiaries"));
    } catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "集团数据加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => {
    void load();
    if (isGroupManager) {
      (async () => {
        try {
          const [ov, t, c] = await Promise.all([
            apiGet<GroupOverview>("/group/overview"),
            apiGet<unknown[]>("/group/approvals/todo"),
            apiGet<unknown[]>("/group/collisions?status=0"),
          ]);
          setOverview(ov); setTodo(t ?? []); setCollisions(c ?? []);
        } catch { /* 概览加载失败不阻塞 */ }
      })();
    }
  }, [load, isGroupManager]));

  const join = () => e.wrap(async () => {
    await apiPost("/group/join", { code: code.trim() });
    e.setMsg({ ok: true, text: "已接入集团" });
    setCode("");
    await load();
  }, "接入失败");
  const genInvite = () => e.wrap(async () => {
    setInvite(await apiPost<{ invite_code: string; expires_in_h: number }>("/group/invites"));
  }, "邀请码生成失败");

  const sum = (rows: { n: number }[]) => rows.reduce((s, r) => s + (r.n || 0), 0);
  const won = overview?.ends.filter((x) => x.end_type === 1) ?? [];

  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      {me && !me.is_group && !mine && (
        <View style={S.card}>
          <Text style={S.cardTitle}>加入集团</Text>
          <Text style={S.meta}>向集团管理员获取邀请码,接入后本企业成为其子公司(数据与管辖由集团侧控制)。</Text>
          <TextInput style={S.input} placeholder="邀请码" value={code} onChangeText={setCode} />
          <TouchableOpacity style={[S.btn, S.btnPrimary, code.trim().length < 4 && { opacity: 0.5 }, { marginTop: 8 }]} onPress={join}>
            <Text style={{ color: extraColors.white, fontSize: 13 }}>接入</Text>
          </TouchableOpacity>
        </View>
      )}
      {mine && (
        <>
          <View style={S.card}>
            <Text style={S.cardTitle}>所属集团:{mine.group_name}</Text>
            {me?.group_roles.length ? <Text style={S.meta}>集团角色:{me.group_roles.map((r) => GROUP_ROLE_LABELS[r] ?? r).join(" / ")}</Text> : null}
            {isGroupAdmin && (
              <>
                <TouchableOpacity style={[S.btn, S.btnPlain, { marginTop: 8, alignSelf: "flex-start" }]} onPress={genInvite}>
                  <Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>生成子公司邀请码</Text>
                </TouchableOpacity>
                {invite && <Text style={[S.meta, { color: extraColors.success }]}>邀请码 {invite.invite_code}({invite.expires_in_h} 小时内有效,仅显示这一次)</Text>}
              </>
            )}
          </View>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
            {[
              ["子公司", String(subs.length), null],
              ...(isGroupManager ? [
                ["待我审批", String(todo.length), "GroupApprovals"],
                ["待仲裁撞单", String(collisions.length), "GroupCollisions"],
              ] as const : []),
              ...(isGroupManager ? [["管辖内项目", overview ? String(sum(overview.funnel)) : "-", "GroupReports"]] as const : []),
            ].map(([label, val, target]) => (
              <TouchableOpacity
                key={label as string}
                style={S.statCard}
                disabled={!target}
                onPress={() => target && navigation?.navigate?.(target as string)}>
                <Text style={S.meta}>{label as string}</Text>
                <Text style={{ fontSize: 22, fontWeight: "700", color: colors.foreground }}>{val as string}</Text>
              </TouchableOpacity>
            ))}
          </View>
          {isGroupManager && overview && (
            <View style={S.card}>
              <Text style={S.cardTitle}>管辖范围概况(只出汇总,不下钻明细)</Text>
              {overview.empty_reason ? <Text style={S.meta}>{overview.empty_reason}</Text> : (
                <>
                  <Text style={S.meta}>项目 {sum(overview.funnel)} · 中标 {sum(won)} / 中标金额 {money(won.reduce((s, x) => s + (x.amount || 0), 0))}</Text>
                  <Text style={S.meta}>线索 {sum(overview.leads)} · 客户 {sum(overview.customers)}</Text>
                  {overview.performance.slice(0, 8).map((p, i) => (
                    <Text key={i} style={S.meta}>{p.tenant_name} · {p.owner_name}:商机 {p.total} / 中标 {p.won} / 中标额 {money(p.won_amount)}</Text>
                  ))}
                </>
              )}
            </View>
          )}
          <Text style={S.sectionTitle}>已接入子公司</Text>
          {subs.map((s) => (
            <View key={s.tenant_id} style={S.card}>
              <Text style={S.cardTitle}>{s.name}</Text>
              <Text style={S.meta}>接入于 {fmtTime(s.joined_at)} · 状态 {s.status}</Text>
            </View>
          ))}
          {!subs.length && <Text style={S.meta}>尚无子公司</Text>}
          <Text style={S.sectionTitle}>更多</Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
            {([
              ["GroupApprovals", "审批投影"], ["GroupReports", "集团报表"], ["GroupBrowse", "只读浏览"],
              ["GroupTargets", "集团目标"], ["GroupCollisions", "撞单仲裁"], ["GroupMembers", "成员与管辖"],
              ["ApprovalFlows", "审批组策略"], ["GroupAudit", "跨租户审计"], ["GroupAiGov", "集团 AI 治理"],
            ] as const).map(([target, label]) => (
              <TouchableOpacity key={target} style={[S.btn, S.btnPlain]} onPress={() => navigation?.navigate?.(target)}>
                <Text style={{ fontSize: 12, color: colors.primary }}>{label}</Text>
              </TouchableOpacity>
            ))}
          </View>
        </>
      )}
      {!me && <EmptyState text="加载中…" />}
    </ScrollView>
  );
}

/* ── P56 集团审批投影 ─────────────────────────────────────────────────── */

interface ApprovalTodo { task_id: string; instance_id: string; biz_tenant_id: string; biz_tenant_name: string; biz_type: string; biz_type_label: string; biz_id: string; seq: number; overdue: boolean; due_at: string; source_tenant_id: string; time: string }
interface ApprovalProjection { instance_id: string; biz_tenant_id: string; biz_type: string; biz_id: string; status: number; current_seq: number; submitted_at: string; submitter_name: string; document: Record<string, unknown>; attachments: string }

export function GroupApprovalsScreen() {
  const { isGroupManager } = useGroupMe();
  const [todo, setTodo] = useState<ApprovalTodo[]>([]);
  const [proj, setProj] = useState<ApprovalProjection | null>(null);
  const [comment, setComment] = useState("");
  const e = useErr();

  const load = useCallback(async () => {
    try { setTodo(await apiGet<ApprovalTodo[]>("/group/approvals/todo")); }
    catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => { if (isGroupManager) void load(); }, [load, isGroupManager]));

  const decide = async (instance_id: string, decision: "approve" | "reject") => e.wrap(async () => {
    await apiPost(`/group/approvals/${instance_id}/decide`, { decision, comment: comment || null });
    e.setMsg({ ok: true, text: decision === "approve" ? "已通过" : "已拒绝" });
    setProj(null); setComment("");
    await load();
  }, "裁决失败");

  if (!isGroupManager) return <EmptyState text="需要集团管理人员/审批人权限" />;
  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {todo.map((t) => (
          <View key={t.task_id} style={S.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <Text style={S.cardTitle}>{t.biz_type_label}</Text>
              <Text style={[S.badge, { backgroundColor: t.overdue ? extraColors.dangerBg : "#dbeafe", color: t.overdue ? extraColors.dangerStrong : colors.accentForeground }]}>{t.overdue ? "已超时" : `节点 ${t.seq}`}</Text>
            </View>
            <Text style={S.meta}>子公司 {t.biz_tenant_name} · 单据 {t.biz_id} · 截止 {fmtTime(t.due_at)}</Text>
            <TouchableOpacity style={[S.btn, S.btnPlain, { marginTop: 6, alignSelf: "flex-start" }]} onPress={async () => {
              try { setProj(await apiGet<ApprovalProjection>(`/group/approvals/${t.instance_id}`)); }
              catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "投影加载失败" }); }
            }}>
              <Text style={{ fontSize: 12, color: colors.primary }}>查看投影(只读)</Text>
            </TouchableOpacity>
          </View>
        ))}
        {!todo.length && <EmptyState text="暂无待审批投影" />}
      </ScrollView>
      <Modal visible={!!proj} transparent animationType="slide" onRequestClose={() => setProj(null)}>
        <View style={S.modalMask}>
          <ScrollView style={S.modalBoxScroll}>
            <View style={S.modalBoxWide}>
              <Text style={S.modalTitle}>审批投影(业务数据只读,数据库内裁决校验)</Text>
              {proj && Object.entries(proj.document).map(([k, v]) => (
                <Text key={k} style={S.meta}>{k}:{String(v).slice(0, 120)}</Text>
              ))}
              {proj && <Text style={S.meta}>提交人 {proj.submitter_name} · {fmtTime(proj.submitted_at)} · 当前节点 {proj.current_seq}</Text>}
              <TextInput style={S.input} placeholder="审批意见(可选)" value={comment} onChangeText={setComment} />
              <View style={{ flexDirection: "row", gap: 8, marginTop: 10 }}>
                <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => setProj(null)}><Text style={{ color: colors.mutedForeground }}>关闭</Text></TouchableOpacity>
                {proj && (
                  <>
                    <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => decide(proj.instance_id, "reject")}><Text style={{ fontSize: 12, color: extraColors.dangerStrong }}>拒绝</Text></TouchableOpacity>
                    <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={() => decide(proj.instance_id, "approve")}><Text style={{ fontSize: 12, color: extraColors.white }}>通过</Text></TouchableOpacity>
                  </>
                )}
              </View>
            </View>
          </ScrollView>
        </View>
      </Modal>
    </View>
  );
}

/* ── P57 集团视图报表 ─────────────────────────────────────────────────── */

export function GroupReportsScreen() {
  const { isGroupManager } = useGroupMe();
  const [ov, setOv] = useState<GroupOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  useFocusEffect(useCallback(() => {
    let alive = true;
    (async () => {
      try { const d = await apiGet<GroupOverview>("/group/overview"); if (alive) { setOv(d); setError(null); } }
      catch (e2) { if (alive) setError(e2 instanceof ApiError ? e2.message : "报表加载失败"); }
    })();
    return () => { alive = false; };
  }, []));
  if (!isGroupManager) return <EmptyState text="需要集团管理人员权限" />;
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
      {error && <EmptyState text={error} />}
      {ov?.empty_reason && <Text style={S.meta}>{ov.empty_reason}</Text>}
      {ov && (
        <>
          <Text style={S.sectionTitle}>漏斗(按子公司 × 阶段)</Text>
          {ov.funnel.map((f, i) => (
            <View key={i} style={S.card}>
              <Text style={S.cardTitle}>{f.tenant_name} · {f.stage_code}</Text>
              <Text style={S.meta}>{f.n} 个 / {money(f.amount)}</Text>
            </View>
          ))}
          <Text style={S.sectionTitle}>业绩(按负责人)</Text>
          {ov.performance.map((p, i) => (
            <View key={i} style={S.card}>
              <Text style={S.cardTitle}>{p.tenant_name} · {p.owner_name}</Text>
              <Text style={S.meta}>商机 {p.total} / 中标 {p.won} / 中标额 {money(p.won_amount)}</Text>
            </View>
          ))}
          <Text style={S.sectionTitle}>终态与存量</Text>
          {ov.ends.map((x, i) => (
            <Text key={i} style={S.meta}>end_type={x.end_type}:{x.n} 个 / {money(x.amount)}</Text>
          ))}
          <Text style={S.meta}>线索 {sum(ov.leads)} · 客户 {sum(ov.customers)}</Text>
        </>
      )}
      {!ov && !error && <EmptyState text="加载中…" />}
    </ScrollView>
  );
}
const sum = (rows: { n: number }[]) => rows.reduce((s, r) => s + (r.n || 0), 0);

/* ── P58 子公司只读浏览 ───────────────────────────────────────────────── */

interface BrowseRow { id: string; name?: string; customer_name?: string; tenant_name?: string; stage_code?: string; estimate_amount?: number | string; owner_name?: string; collision_status?: boolean; created_at?: string; deal_status?: string | null }
export function GroupBrowseScreen() {
  const { me } = useGroupMe();
  const [kind, setKind] = useState<"opportunity" | "customer">("opportunity");
  const [tenantId, setTenantId] = useState("");
  const [keyword, setKeyword] = useState("");
  const [subs, setSubs] = useState<Subsidiary[]>([]);
  const [rows, setRows] = useState<BrowseRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const allowed = !!me?.is_group;

  const load = useCallback(async () => {
    setError(null);
    try {
      const d = await apiGet<{ rows: BrowseRow[] }>(`/group/browse/${kind}?${tenantId ? `tenant_id=${tenantId}&` : ""}keyword=${encodeURIComponent(keyword)}&page=1&page_size=50`);
      setRows(d.rows ?? []);
    } catch (e2) { setError(e2 instanceof ApiError ? e2.message : "浏览失败"); }
  }, [kind, tenantId, keyword]);
  useFocusEffect(useCallback(() => {
    if (!allowed) return;
    void load();
    (async () => { try { setSubs(await apiGet<Subsidiary[]>("/group/subsidiaries")); } catch { /* */ } })();
  }, [load, allowed]));
  if (!allowed) return <EmptyState text="需要集团账户权限(子公司成员无集团浏览面)" />;
  return (
    <View style={{ flex: 1 }}>
      <View style={S.tabRowWrap}>
        {([["opportunity", "商机"], ["customer", "客户"]] as const).map(([k, label]) => (
          <TouchableOpacity key={k} style={[S.chip, kind === k && S.chipActive]} onPress={() => setKind(k)}>
            <Text style={{ fontSize: 12, color: kind === k ? extraColors.white : extraColors.foregroundSoft }}>{label}</Text>
          </TouchableOpacity>
        ))}
        <TouchableOpacity style={[S.chip, !tenantId && S.chipActive]} onPress={() => setTenantId("")}>
          <Text style={{ fontSize: 12, color: !tenantId ? extraColors.white : extraColors.foregroundSoft }}>全部子公司</Text>
        </TouchableOpacity>
        {subs.map((s) => (
          <TouchableOpacity key={s.tenant_id} style={[S.chip, tenantId === s.tenant_id && S.chipActive]} onPress={() => setTenantId(s.tenant_id)}>
            <Text style={{ fontSize: 12, color: tenantId === s.tenant_id ? extraColors.white : extraColors.foregroundSoft }}>{s.name}</Text>
          </TouchableOpacity>
        ))}
      </View>
      <View style={S.regBar}>
        <TextInput style={[S.inlineInput, { flex: 1 }]} placeholder="关键词搜索" value={keyword} onChangeText={setKeyword} />
        <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={load}><Text style={{ color: extraColors.white, fontSize: 12 }}>搜索</Text></TouchableOpacity>
      </View>
      {error ? <EmptyState text={error} /> : (
        <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
          {rows.map((r) => (
            <View key={r.id} style={S.card}>
              <Text style={S.cardTitle}>{r.name ?? r.customer_name ?? "-"}</Text>
              <Text style={S.meta}>
                {r.tenant_name ?? ""} {kind === "opportunity" ? `· 阶段 ${r.stage_code ?? "-"} · ${r.estimate_amount ? money(r.estimate_amount) : "-"}` : `· 成交 ${r.deal_status ?? "-"}`} · {r.owner_name ?? "-"}
                {kind === "opportunity" && r.collision_status ? " · ⚠️ 待仲裁" : ""} · {fmtTime(r.created_at ?? null)}
              </Text>
            </View>
          ))}
          {!rows.length && <EmptyState text="无数据" />}
        </ScrollView>
      )}
    </View>
  );
}

/* ── P59 集团目标 ─────────────────────────────────────────────────────── */

interface TargetNode {
  id: string; parent_target_id: string | null; owner_name: string; owner_type_label: string;
  period: string; dimension: number; dimension_label: string; amount: string;
  children_sum: string | null; children_count: number; status: number; status_label: string;
}
export function GroupTargetsScreen() {
  const { isGroupManager } = useGroupMe();
  const [period, setPeriod] = useState(String(new Date().getFullYear()));
  const [nodes, setNodes] = useState<TargetNode[]>([]);
  const [subs, setSubs] = useState<Subsidiary[]>([]);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ dimension: 1, amount: "", note: "" });
  const [parent, setParent] = useState<TargetNode | null>(null);
  const [items, setItems] = useState<Record<string, string>>({});
  const e = useErr();

  const load = useCallback(async () => {
    try {
      const [t, s] = await Promise.all([apiGet<TargetNode[]>(`/group/targets?period=${period}`), apiGet<Subsidiary[]>("/group/subsidiaries")]);
      setNodes(t ?? []); setSubs(s ?? []);
    } catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "目标加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [period]);
  useFocusEffect(useCallback(() => { if (isGroupManager) void load(); }, [load, isGroupManager]));

  const create = () => e.wrap(async () => {
    await apiPost("/group/targets", { period, dimension: form.dimension, amount: Number(form.amount), note: form.note || null });
    setShowNew(false); setForm({ dimension: 1, amount: "", note: "" });
    e.setMsg({ ok: true, text: "集团目标已创建" });
    await load();
  }, "创建失败");
  const dispatch = () => e.wrap(async () => {
    if (!parent) return;
    const payload = Object.entries(items).filter(([, v]) => Number(v) > 0).map(([target_tenant_id, amount]) => ({ target_tenant_id, amount }));
    const d = await apiPost<{ dispatched: number; children_sum: string }>(`/group/targets/${parent.id}/dispatch`, { items: payload });
    e.setMsg({ ok: true, text: `已分解到 ${d.dispatched} 家子公司(下级合计 ${d.children_sum})` });
    setParent(null); setItems({});
    await load();
  }, "分解失败(Σ下级须 ≥ 上级)");

  if (!isGroupManager) return <EmptyState text="需要集团管理人员权限" />;
  const dispatchSum = Object.values(items).reduce((s, v) => s + (Number(v) || 0), 0);
  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <View style={S.regBar}>
        <TextInput style={[S.inlineInput, { flex: 1 }]} placeholder="周期(年份)" value={period} onChangeText={setPeriod} />
        <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={() => setShowNew(true)}><Text style={{ color: extraColors.white, fontSize: 12 }}>制定集团目标</Text></TouchableOpacity>
      </View>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {nodes.map((n) => (
          <View key={n.id} style={S.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <Text style={S.cardTitle}>{n.owner_name}</Text>
              <Text style={S.meta}>{n.owner_type_label}</Text>
              <Text style={[S.badge, { backgroundColor: n.status === 2 ? extraColors.successBg : colors.secondary, color: n.status === 2 ? extraColors.success : colors.mutedForeground }]}>{n.status_label}</Text>
            </View>
            <Text style={S.meta}>{n.dimension_label} 目标 {money(n.amount)} · 下级合计 {n.children_sum ?? "-"}</Text>
            {n.status === 2 && (
              <TouchableOpacity style={[S.btn, S.btnPlain, { marginTop: 6, alignSelf: "flex-start" }]} onPress={() => { setParent(n); setItems({}); }}>
                <Text style={{ fontSize: 12, color: colors.primary }}>分解到子公司</Text>
              </TouchableOpacity>
            )}
          </View>
        ))}
        {!nodes.length && <EmptyState>{period} 暂无集团目标</EmptyState>}
      </ScrollView>
      <Modal visible={showNew || !!parent} transparent animationType="slide" onRequestClose={() => { setShowNew(false); setParent(null); }}>
        <View style={S.modalMask}>
          <ScrollView style={S.modalBoxScroll}>
            <View style={S.modalBoxWide}>
              <Text style={S.modalTitle}>{parent ? `分解目标:${parent.owner_name} · ${money(parent.amount)}` : "制定集团目标"}</Text>
              {parent ? (
                <>
                  {subs.map((s) => (
                    <View key={s.tenant_id} style={[S.timelineRow, { justifyContent: "space-between" }]}>
                      <Text style={{ fontSize: 13, color: extraColors.foregroundSoft }}>{s.name}</Text>
                      <TextInput style={[S.inlineInput, { width: 110 }]} placeholder="金额" keyboardType="decimal-pad" value={items[s.tenant_id] ?? ""} onChangeText={(v) => setItems({ ...items, [s.tenant_id]: v })} />
                    </View>
                  ))}
                  <Text style={S.meta}>分解合计 {money(dispatchSum)}(须 ≥ 上级目标 {money(parent.amount)},服务端强制)</Text>
                </>
              ) : (
                <>
                  <View style={S.pickerRow}>
                    {[1, 2, 3].map((d) => (
                      <TouchableOpacity key={d} style={[S.chip, form.dimension === d && S.chipActive]} onPress={() => setForm({ ...form, dimension: d })}>
                        <Text style={{ fontSize: 12, color: form.dimension === d ? extraColors.white : extraColors.foregroundSoft }}>{DIM[d]}</Text>
                      </TouchableOpacity>
                    ))}
                  </View>
                  <TextInput style={S.input} placeholder="目标金额" keyboardType="decimal-pad" value={form.amount} onChangeText={(v) => setForm({ ...form, amount: v })} />
                  <TextInput style={S.input} placeholder="备注(可选)" value={form.note} onChangeText={(v) => setForm({ ...form, note: v })} />
                </>
              )}
              <View style={{ flexDirection: "row", gap: 8, marginTop: 10 }}>
                <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => { setShowNew(false); setParent(null); }}><Text style={{ color: colors.mutedForeground }}>取消</Text></TouchableOpacity>
                <TouchableOpacity
                  style={[S.btn, S.btnPrimary, (parent ? dispatchSum <= 0 : (!form.amount || Number(form.amount) <= 0)) && { opacity: 0.5 }]}
                  onPress={parent ? dispatch : create}>
                  <Text style={{ color: extraColors.white }}>{parent ? "提交分解" : "创建"}</Text>
                </TouchableOpacity>
              </View>
            </View>
          </ScrollView>
        </View>
      </Modal>
    </View>
  );
}

/* ── P60 撞单仲裁 ─────────────────────────────────────────────────────── */

interface GroupCollision {
  id: string; requester_tenant_name: string; target_tenant_name: string; project_name: string; tender_code: string | null;
  reason: string | null; urgent: boolean; status: number; status_label: string; decision_note: string | null;
  arbiter_name: string | null; sla_due_at: string; escalated_at: string | null; decided_at: string | null; sla_hours_left: number | null; time: string;
}
const DECISIONS: { v: number; label: string; desc: string }[] = [
  { v: 1, label: "归申请方", desc: "申请方继续跟进;被申请方的商机按「失标 / 竞对原因」由系统关闭" },
  { v: 2, label: "归原跟进方", desc: "被申请方继续跟进;申请方的商机按「失标 / 竞对原因」由系统关闭" },
  { v: 3, label: "允许并存", desc: "双方均可继续跟进(如联合体投标),待仲裁状态解除" },
];
export function GroupCollisionsScreen() {
  const { isGroupManager } = useGroupMe();
  const [status, setStatus] = useState<number | "">("");
  const [rows, setRows] = useState<GroupCollision[]>([]);
  const [cur, setCur] = useState<GroupCollision | null>(null);
  const [decision, setDecision] = useState(2);
  const [note, setNote] = useState("");
  const e = useErr();

  const load = useCallback(async () => {
    try { setRows(await apiGet<GroupCollision[]>(`/group/collisions${status === "" ? "" : `?status=${status}`}`)); }
    catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);
  useFocusEffect(useCallback(() => { if (isGroupManager) void load(); }, [load, isGroupManager]));

  const decide = () => e.wrap(async () => {
    if (!cur) return;
    await apiPost(`/group/collisions/${cur.id}/decide`, { decision, note: note || null });
    e.setMsg({ ok: true, text: `已裁决(${DECISIONS.find((d) => d.v === decision)?.label})` });
    setCur(null); setNote("");
    await load();
  }, "裁决失败");

  if (!isGroupManager) return <EmptyState text="需要集团管理人员权限" />;
  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <View style={S.tabRowWrap}>
        {([["", "全部"], [0, "待仲裁"], [1, "归申请方"], [2, "归原跟进方"], [3, "允许并存"]] as const).map(([v, label]) => (
          <TouchableOpacity key={String(v)} style={[S.chip, status === v && S.chipActive]} onPress={() => setStatus(v as number | "")}>
            <Text style={{ fontSize: 11, color: status === v ? extraColors.white : extraColors.foregroundSoft }}>{label}</Text>
          </TouchableOpacity>
        ))}
      </View>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {rows.map((c) => (
          <View key={c.id} style={S.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <Text style={S.cardTitle}>{c.project_name}</Text>
              <Text style={[S.badge, { backgroundColor: c.status === 0 ? "#fef3c7" : extraColors.successBg, color: c.status === 0 ? extraColors.warning : extraColors.success }]}>{c.status_label}</Text>
              {c.urgent && <Text style={[S.badge, { backgroundColor: extraColors.dangerBg, color: extraColors.dangerStrong }]}>加急</Text>}
            </View>
            <Text style={S.meta}>{c.requester_tenant_name} ↔ {c.target_tenant_name} · SLA {fmtTime(c.sla_due_at)}{c.sla_hours_left != null && c.status === 0 ? `(剩 ${c.sla_hours_left}h)` : ""}</Text>
            <Text style={S.meta}>{c.decision_note ?? c.reason ?? "-"}{c.arbiter_name ? `(${c.arbiter_name})` : ""}</Text>
            {c.status === 0 && (
              <TouchableOpacity style={[S.btn, S.btnPrimary, { marginTop: 6, alignSelf: "flex-start" }]} onPress={() => { setCur(c); setDecision(2); setNote(""); }}>
                <Text style={{ fontSize: 12, color: extraColors.white }}>裁决</Text>
              </TouchableOpacity>
            )}
          </View>
        ))}
        {!rows.length && <EmptyState text="暂无撞单申请" />}
      </ScrollView>
      <Modal visible={!!cur} transparent animationType="slide" onRequestClose={() => setCur(null)}>
        <View style={S.modalMask}>
          <ScrollView style={S.modalBoxScroll}>
            <View style={S.modalBoxWide}>
              <Text style={S.modalTitle}>仲裁:{cur?.requester_tenant_name} ↔ {cur?.target_tenant_name} · {cur?.project_name}</Text>
              {DECISIONS.map((d) => (
                <TouchableOpacity key={d.v} style={[S.card, { borderWidth: 1, borderColor: decision === d.v ? colors.primary : extraColors.hairline, marginBottom: 6 }]} onPress={() => setDecision(d.v)}>
                  <Text style={{ fontSize: 13, fontWeight: "600", color: colors.sidebarAccent }}>{d.label}</Text>
                  <Text style={S.meta}>{d.desc}</Text>
                </TouchableOpacity>
              ))}
              <TextInput style={S.input} placeholder="裁决说明(可选)" multiline value={note} onChangeText={setNote} />
              <View style={{ flexDirection: "row", gap: 8, marginTop: 10 }}>
                <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => setCur(null)}><Text style={{ color: colors.mutedForeground }}>取消</Text></TouchableOpacity>
                <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={decide}><Text style={{ color: extraColors.white }}>提交裁决</Text></TouchableOpacity>
              </View>
            </View>
          </ScrollView>
        </View>
      </Modal>
    </View>
  );
}

/* ── P61 集团成员与管辖 ───────────────────────────────────────────────── */

interface GroupMember { membership_id: string; email: string; realname: string | null; roles: string[] }
export function GroupMembersScreen() {
  const { isGroupAdmin } = useGroupMe();
  const [members, setMembers] = useState<GroupMember[]>([]);
  const [subs, setSubs] = useState<Subsidiary[]>([]);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ email: "", realname: "", password: "", roles: "group_manager" });
  const e = useErr();

  const load = useCallback(async () => {
    try {
      const [m, s] = await Promise.all([apiGet<GroupMember[]>("/group/members"), apiGet<Subsidiary[]>("/group/subsidiaries")]);
      setMembers(m ?? []); setSubs(s ?? []);
    } catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const create = () => e.wrap(async () => {
    await apiPost("/group/members", { email: form.email.trim(), realname: form.realname.trim(), password: form.password || null, role_codes: form.roles.split(",").map((s2) => s2.trim()).filter(Boolean) });
    setShowNew(false); setForm({ email: "", realname: "", password: "", roles: "group_manager" });
    e.setMsg({ ok: true, text: "集团成员已创建" });
    await load();
  }, "创建失败");

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      {isGroupAdmin && (
        <TouchableOpacity style={S.primaryBar} onPress={() => setShowNew(true)}>
          <Text style={{ color: extraColors.white, fontSize: 13, fontWeight: "600" }}>+ 新增集团成员</Text>
        </TouchableOpacity>
      )}
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        <Text style={S.sectionTitle}>集团成员</Text>
        {members.map((m) => (
          <View key={m.membership_id} style={S.card}>
            <Text style={S.cardTitle}>{m.realname ?? "-"} <Text style={S.meta}>{m.email}</Text></Text>
            <Text style={S.meta}>{m.roles.map((r) => GROUP_ROLE_LABELS[r] ?? r).join(" / ") || "无角色"}</Text>
          </View>
        ))}
        <Text style={S.sectionTitle}>子公司(管辖范围由服务端计算,默认空)</Text>
        {subs.map((s) => (
          <View key={s.tenant_id} style={S.card}>
            <Text style={S.cardTitle}>{s.name}</Text>
            <Text style={S.meta}>接入于 {fmtTime(s.joined_at)}</Text>
          </View>
        ))}
      </ScrollView>
      <Modal visible={showNew} transparent animationType="slide" onRequestClose={() => setShowNew(false)}>
        <View style={S.modalMask}>
          <View style={S.modalBox}>
            <Text style={S.modalTitle}>新增集团成员</Text>
            <TextInput style={S.input} placeholder="邮箱" autoCapitalize="none" value={form.email} onChangeText={(v) => setForm({ ...form, email: v })} />
            <TextInput style={S.input} placeholder="姓名" value={form.realname} onChangeText={(v) => setForm({ ...form, realname: v })} />
            <TextInput style={S.input} placeholder="初始密码(可选)" secureTextEntry value={form.password} onChangeText={(v) => setForm({ ...form, password: v })} />
            <TextInput style={S.input} placeholder="角色编码(group_admin/group_manager/group_approver,逗号分隔)" value={form.roles} onChangeText={(v) => setForm({ ...form, roles: v })} />
            <View style={{ flexDirection: "row", gap: 8, marginTop: 10 }}>
              <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => setShowNew(false)}><Text style={{ color: colors.mutedForeground }}>取消</Text></TouchableOpacity>
              <TouchableOpacity style={[S.btn, S.btnPrimary, (!form.email || form.password.length >= 1 && form.password.length < 8) && { opacity: 0.5 }]} onPress={create}>
                <Text style={{ color: extraColors.white }}>创建</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

/* ── P62 审批组策略(APP 只读,节点编辑器在 PC) ───────────────────────── */

interface FlowNode { seq: number; node_type: string; resolver: Record<string, unknown>; sla_hours: number | null }
interface Flow { flow_id: string; biz_type: string; biz_label: string; status: number; version: number; nodes: FlowNode[] }

export function ApprovalFlowsScreen() {
  const [flows, setFlows] = useState<Flow[]>([]);
  const [error, setError] = useState<string | null>(null);
  useFocusEffect(useCallback(() => {
    let alive = true;
    (async () => {
      try { const d = await apiGet<Flow[]>("/approvals/flows"); if (alive) { setFlows(d ?? []); setError(null); } }
      catch (e2) { if (alive) setError(e2 instanceof ApiError ? e2.message : "加载失败"); }
    })();
    return () => { alive = false; };
  }, []));
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
      {error && <EmptyState text={error} />}
      {flows.map((f) => (
        <View key={f.flow_id} style={S.card}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            <Text style={S.cardTitle}>{f.biz_label}</Text>
            <Text style={[S.badge, { backgroundColor: f.status === 1 ? extraColors.successBg : colors.secondary, color: f.status === 1 ? extraColors.success : colors.mutedForeground }]}>{f.status === 1 ? "启用" : "停用"} · v{f.version}</Text>
          </View>
          {f.nodes.map((n) => (
            <Text key={n.seq} style={S.meta}>节点 {n.seq}:{n.node_type} · SLA {n.sla_hours ?? "-"}h · {JSON.stringify(n.resolver).slice(0, 100)}</Text>
          ))}
        </View>
      ))}
      {!flows.length && !error && <EmptyState text="暂无审批流配置" />}
      <Text style={S.meta}>节点编辑与排序的完整配置器在 PC 端「审批组策略」;在途单据已解析节点不受变更影响。</Text>
    </ScrollView>
  );
}

/* ── P63 跨租户审计 ───────────────────────────────────────────────────── */

interface GroupAuditRow { id: string; actor_name: string; actor_type: number; action: string; target_type: string; target_id: string; detail: Record<string, unknown> | null; time: string }
const AUDIT_CATEGORIES = ["GROUP", "AI", "APPROVAL", "REPORT", "KB", "FILE"];
export function GroupAuditScreen() {
  const { me } = useGroupMe();
  const [category, setCategory] = useState("GROUP");
  const [rows, setRows] = useState<GroupAuditRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const allowed = !!me?.is_group && (me.group_roles.includes("group_admin") || me.group_roles.includes("group_manager"));
  useFocusEffect(useCallback(() => {
    if (!allowed) return;
    let alive = true;
    (async () => {
      try { const d = await apiGet<GroupAuditRow[]>(`/group/audit?category=${category}&page_size=300`); if (alive) { setRows(d ?? []); setError(null); } }
      catch (e2) { if (alive) setError(e2 instanceof ApiError ? e2.message : "审计加载失败"); }
    })();
    return () => { alive = false; };
  }, [category, allowed]));
  if (!allowed) return <EmptyState text="需要集团管理员/管理人员权限(双侧审计留痕)" />;
  return (
    <View style={{ flex: 1 }}>
      <View style={S.tabRowWrap}>
        {AUDIT_CATEGORIES.map((c) => (
          <TouchableOpacity key={c} style={[S.chip, category === c && S.chipActive]} onPress={() => setCategory(c)}>
            <Text style={{ fontSize: 11, color: category === c ? extraColors.white : extraColors.foregroundSoft }}>{c === "GROUP" ? "集团(跨租户)" : c}</Text>
          </TouchableOpacity>
        ))}
      </View>
      {error ? <EmptyState text={error} /> : (
        <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
          {rows.map((r) => (
            <View key={r.id} style={S.card}>
              <Text style={S.cardTitle}>{r.action} <Text style={S.meta}>{r.actor_type === 1 ? "用户" : "系统"}</Text></Text>
              <Text style={S.meta}>{r.actor_name} → {r.target_type}#{r.target_id} · {fmtTime(r.time)}</Text>
              {r.detail && <Text style={S.meta}>{JSON.stringify(r.detail).slice(0, 140)}</Text>}
            </View>
          ))}
          {!rows.length && <EmptyState text="暂无审计记录" />}
        </ScrollView>
      )}
    </View>
  );
}

/* ── P64 集团 AI 治理(只汇总) ────────────────────────────────────────── */

interface GroupAiGovData {
  tenants: { tenant_id: string; name: string }[];
  usage: { tenant_id: string; runs: number; failed: number; degraded: number; tokens_in: number; tokens_out: number; cost: number; last_run_at: string | null }[];
  flags: { tenant_id: string; flag_key: string; enabled: boolean }[];
  totals: { runs: number; failed: number; degraded: number; tokens_in: number; tokens_out: number; cost: number } | null;
  window_days: number;
  flag_keys: string[];
  empty_reason?: string;
}
const GFLAG_LABELS: Record<string, string> = {
  ff_auto_write: "自动执行", ff_kill_switch: "全局止血", ff_memory: "记忆", ff_nl2sql: "AI 问数", ff_tools: "AI 工具助手", ff_local_only: "仅本地推理",
};
export function GroupAiGovScreen() {
  const { isGroupManager } = useGroupMe();
  const [d, setD] = useState<GroupAiGovData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useFocusEffect(useCallback(() => {
    if (!isGroupManager) return;
    let alive = true;
    (async () => {
      try { const r = await apiGet<GroupAiGovData>("/group/ai-governance"); if (alive) { setD(r); setError(null); } }
      catch (e2) { if (alive) setError(e2 instanceof ApiError ? e2.message : "加载失败"); }
    })();
    return () => { alive = false; };
  }, [isGroupManager]));
  if (!isGroupManager) return <EmptyState text="需要集团管理人员权限" />;
  const tenantName = (id: string) => d?.tenants.find((t) => t.tenant_id === id)?.name ?? id;
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
      {error && <EmptyState text={error} />}
      {d?.empty_reason && <Text style={S.meta}>{d.empty_reason}</Text>}
      {d?.totals && (
        <View style={S.card}>
          <Text style={S.cardTitle}>集团合计(近 {d.window_days} 天)</Text>
          <Text style={S.meta}>runs {d.totals.runs} · 失败 {d.totals.failed} · 降级 {d.totals.degraded}</Text>
          <Text style={S.meta}>tokens in {d.totals.tokens_in} / out {d.totals.tokens_out} · cost {d.totals.cost}</Text>
        </View>
      )}
      <Text style={S.sectionTitle}>各子公司用量(只汇总,不下钻明细、不读记忆)</Text>
      {d?.usage.map((u) => (
        <View key={u.tenant_id} style={S.card}>
          <Text style={S.cardTitle}>{tenantName(u.tenant_id)}</Text>
          <Text style={S.meta}>runs {u.runs} · 失败 {u.failed} · 降级 {u.degraded} · tokens {u.tokens_in}/{u.tokens_out} · cost {u.cost} · 最近 {fmtTime(u.last_run_at)}</Text>
          <Text style={S.meta}>开关:{d.flags.filter((f) => f.tenant_id === u.tenant_id && f.enabled).map((f) => GFLAG_LABELS[f.flag_key] ?? f.flag_key).join(" / ") || "无"}</Text>
        </View>
      ))}
      {!d?.usage.length && d && <EmptyState text="暂无用量数据" />}
    </ScrollView>
  );
}

const S = StyleSheet.create({
  notice: { fontSize: 12, padding: 10, backgroundColor: extraColors.canvas },
  primaryBar: { backgroundColor: colors.primary, margin: 12, padding: 10, borderRadius: 10, alignItems: "center" },
  regBar: { flexDirection: "row", gap: 8, alignItems: "center", padding: 10, backgroundColor: extraColors.white, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  tabRowWrap: { flexDirection: "row", flexWrap: "wrap", gap: 6, padding: 10, backgroundColor: extraColors.white, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  statCard: { backgroundColor: extraColors.white, borderRadius: 12, padding: 14, flexGrow: 1, minWidth: "30%", marginBottom: 8 },
  cardTitle: { fontSize: 13, fontWeight: "600", color: colors.sidebarAccent },
  sectionTitle: { fontSize: 13, fontWeight: "600", color: extraColors.foregroundSoft, marginTop: 12, marginBottom: 6 },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 2 },
  badge: { fontSize: 11, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 20 },
  modalBox: { backgroundColor: extraColors.white, borderRadius: 12, padding: 16 },
  modalBoxScroll: { maxHeight: "85%", flexGrow: 0 },
  modalBoxWide: { backgroundColor: extraColors.white, borderRadius: 12, padding: 16 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 10, color: colors.foreground },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10, fontSize: 13, marginTop: 8 },
  inlineInput: { backgroundColor: extraColors.surfaceAlt, borderRadius: 8, paddingVertical: 6, paddingHorizontal: 10, fontSize: 12, minWidth: 90 },
  pickerRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 4 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 10, paddingVertical: 5, maxWidth: 240 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  btn: { borderRadius: 8, paddingVertical: 7, paddingHorizontal: 12, alignItems: "center" },
  btnPlain: { backgroundColor: extraColors.surfaceAlt },
  btnPrimary: { backgroundColor: colors.primary },
  timelineRow: { flexDirection: "row", alignItems: "center", gap: 8, paddingVertical: 6 },
});
