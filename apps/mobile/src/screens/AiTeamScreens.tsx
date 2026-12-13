/** AI 域四屏(双端 1:1,服务端与 PC 共用):
 *  AiTeamScreen(P41 名册 + P42 运行记录 + P43 Plan 确认/撤销 + P45 用量,单页 5 Tab,与 PC AiTeam 同构)、
 *  AiGovernanceScreen(P44 治理台:止血/AUTO_WRITE/undo_rate 门禁/overlay/observe)、
 *  AiConfigScreen(P50 公海规则与 AI 配置:开关只读 + 静态规则)、AiQualityScreen(P46 质量承诺)。
 *  Plan 裁决/撤销/overlay 的服务端治理(maker-checker、冷却、GATE-2)与 PC 完全同一套。 */

import React, { useCallback, useState } from "react";
import { ScrollView, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet, apiPost } from "../api/client";
import { CostData, CostPanel, TrajectoryData, TrajectoryPanel, VerdictToolCard } from "../components/aiui";
import { AiTeamPlanPanel } from "./AiTeamPlanPanel";
import { colors, extraColors } from "../theme/tokens";
import { AiQualityExtra } from "./AiQualityExtra";
const fmtTime = (s: string | null) => (s ? s.slice(0, 16).replace("T", " ") : "-");

function useErr() {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const wrap = async (fn: () => Promise<void>, fallback: string) => {
    try { await fn(); } catch (e2) { setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : fallback }); }
  };
  return { msg, setMsg, wrap };
}

interface AgentSpec { id: string; name: string; status: string; skills: string[]; tools: string[]; description: string; queue_class: string; max_effect: string; endpoint?: string | null }
interface ToolSpec { id: string; description: string; effect: string; required_permission: string; handler_bound: boolean; available_to_me: boolean; timeout_ms: number }
interface RunRow {
  id: string; agent_id: string; skill: string; skill_version: string; status: number; trigger: string;
  queue_class: string; turns: number; tool_calls: { tool_id: string; verdict: string }[] | null;
  degraded: boolean; degrade_reason: string | null; tokens_in: number; tokens_out: number;
  model: string; latency_ms: number | null; first_token_ms: number | null; error: string | null; time: string;
}
interface PlanRow { id: string; op: string; agent_id: string; status: string; args: Record<string, unknown>; reason: string | null; error: string | null; created_by_name: string | null; confirmed_by_name: string | null; time: string }
interface AutoActionRow { id: string; status: string; diff: Record<string, unknown>; created_by_name: string | null; time: string }
interface UsageRow { day: string; calls: number; tokens_in: number; tokens_out: number }
interface PlanBundle { plans: PlanRow[]; auto_actions: AutoActionRow[] }

// ADR-056/M6：因果瀑布数据面（GET /ai/gov/runs/{id}/trace）——与 PC AiTeam 同构
interface TraceSpan { seq: number; kind: string; ts: string | null; duration_ms: number | null; run_id: number; payload: Record<string, unknown>; children: TraceSpan[] }
interface TraceResp {
  view: { status: string; resume_count: number; event_count: number; degraded: boolean; suspend_reason: string | null };
  trace: { span_count: number; spans: TraceSpan[] };
}

const KIND_LABEL: Record<string, string> = {
  RUN_STARTED: "运行开始", RUN_COMPLETED: "运行完成", RUN_FAILED: "运行失败",
  RUN_INTERRUPTED: "挂起(等人)", RUN_RESUMED: "恢复执行", INTENT_CLASSIFIED: "意图分类",
  INTENT_VERIFIED: "意图裁决", PROPOSAL_CREATED: "提案产出", TOOL_CALLED: "工具调用",
  TOOL_RESULT: "工具结果", PLAN_LIFECYCLE: "Plan 流转", DELEGATION: "委派",
  ARTIFACT_WRITTEN: "产物落盘", EVAL_VERDICT: "结果验收", STATE_DELTA: "状态变更",
};
const TRACE_SPAN_KEYS = ["tool_id", "outcome", "to", "op", "verdict", "reason", "plan_id", "classify_mode", "resumed_by"];

const PLAN_STATUS: Record<string, [string, string, string]> = {
  pending: ["待确认", "#fef3c7", extraColors.warning], executed: ["已执行", extraColors.successBg, extraColors.success],
  execution_failed: ["执行失败", extraColors.dangerBg, extraColors.dangerStrong], accepted: ["已接受", "#dbeafe", colors.accentForeground],
  rejected: ["已拒绝", colors.secondary, colors.mutedForeground], expired: ["已过期", colors.secondary, colors.mutedForeground],
  stale: ["已失效", "#ffedd5", "#c2410c"], modified: ["已修改", "#dbeafe", colors.accentForeground],
};
const RUN_STATUS: Record<number, [string, string, string]> = {
  0: ["运行中", "#dbeafe", colors.accentForeground], 1: ["成功", extraColors.successBg, extraColors.success], 2: ["失败", extraColors.dangerBg, extraColors.dangerStrong],
};

export function AiTeamScreen() {
  const [tab, setTab] = useState<"agents" | "tools" | "runs" | "proposals" | "plans" | "usage">("agents");
  const [agents, setAgents] = useState<AgentSpec[]>([]);
  const [tools, setTools] = useState<ToolSpec[]>([]);
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [plans, setPlans] = useState<PlanBundle | null>(null);
  const [usage, setUsage] = useState<UsageRow[]>([]);
  const [openRun, setOpenRun] = useState<string | null>(null);
  const [trace, setTrace] = useState<TraceResp | null>(null);
  const [traceRun, setTraceRun] = useState<string | null>(null);
  const e = useErr();

  const load = useCallback(async () => {
    try {
      if (tab === "agents") setAgents(await apiGet<AgentSpec[]>("/ai/agents"));
      else if (tab === "tools") setTools(await apiGet<ToolSpec[]>("/ai/tools"));
      else if (tab === "runs") setRuns(await apiGet<RunRow[]>("/ai/runs"));
      else if (tab === "proposals") setPlans(await apiGet<PlanBundle>("/ai/gov/plans"));
      else setUsage(await apiGet<UsageRow[]>("/ai/usage"));
    } catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const decide = (id: string, decision: "accept" | "reject") => e.wrap(async () => {
    await apiPost(`/ai/gov/plans/${id}/${decision}`, { note: decision === "reject" ? "APP 治理拒绝" : null });
    e.setMsg({ ok: true, text: decision === "accept" ? "已确认执行" : "已拒绝" });
    setPlans(await apiGet<PlanBundle>("/ai/gov/plans"));
  }, "操作失败");
  const undo = (id: string) => e.wrap(async () => {
    await apiPost(`/ai/gov/actions/${id}/undo`, { confirm: true });
    e.setMsg({ ok: true, text: "已撤销(回滚目标对象)" });
    setPlans(await apiGet<PlanBundle>("/ai/gov/plans"));
  }, "撤销失败");
  // ADR-056/M6：因果瀑布——ai_run_events 的 1:1 投影（404 = 无事件流，如实提示不伪造）
  const toggleTrace = (id: string) => e.wrap(async () => {
    if (traceRun === id) { setTraceRun(null); setTrace(null); return; }
    setTraceRun(id); setTrace(null);
    setTrace(await apiGet<TraceResp>(`/ai/gov/runs/${id}/trace`));
  }, "该 run 无事件流(off 期间产生;开启 ff_run_event_log 后新 run 可见)");

  const renderSpan = (span: TraceSpan, depth: number): React.ReactNode => (
    <View key={`${span.run_id}-${span.seq}`} style={{ paddingLeft: depth * 14, marginTop: 2 }}>
      <Text style={S.meta}>
        <Text style={[S.badge, { backgroundColor: span.kind === "RUN_FAILED" ? extraColors.dangerBg : span.kind === "RUN_COMPLETED" ? extraColors.successBg : span.kind === "RUN_RESUMED" || span.kind === "RUN_INTERRUPTED" ? "#fef3c7" : colors.secondary, color: span.kind === "RUN_FAILED" ? extraColors.dangerStrong : span.kind === "RUN_COMPLETED" ? extraColors.success : span.kind === "RUN_RESUMED" || span.kind === "RUN_INTERRUPTED" ? extraColors.warning : colors.mutedForeground, overflow: "hidden" }]}>{" "}{KIND_LABEL[span.kind] ?? span.kind}{" "}</Text>
        {" "}{Object.entries(span.payload ?? {}).filter(([k]) => TRACE_SPAN_KEYS.includes(k)).map(([k, v]) => `${k}=${v}`).join(" · ") || "-"}
        {span.duration_ms != null ? ` · +${span.duration_ms}ms` : ""}
      </Text>
      {span.children.map((c) => renderSpan(c, depth + 1))}
    </View>
  );

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <View style={S.tabRowWrap}>
        {([["agents", "数字员工"], ["tools", "工具"], ["runs", "运行记录"], ["proposals", "提案/撤销"], ["plans", "计划/问答"], ["usage", "用量"]] as const).map(([k, label]) => (
          <TouchableOpacity key={k} style={[S.chip, tab === k && S.chipActive]} onPress={() => setTab(k)}>
            <Text style={{ fontSize: 12, color: tab === k ? extraColors.white : extraColors.foregroundSoft }}>{label}</Text>
          </TouchableOpacity>
        ))}
      </View>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {tab === "agents" && agents.map((a) => (
          <View key={a.id} style={[S.card, { opacity: a.status === "active" ? 1 : 0.6 }]}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
              <Text style={S.cardTitle}>{a.name}</Text>
              <Text style={[S.badge, { backgroundColor: a.status === "active" ? "#dbeafe" : colors.secondary, color: a.status === "active" ? colors.accentForeground : colors.mutedForeground }]}>{a.status === "active" ? "在线" : "规划中"}</Text>
            </View>
            <Text style={S.meta}>{a.id} · {a.queue_class} · {a.max_effect}</Text>
            {a.description ? <Text style={S.meta}>{a.description}</Text> : null}
            <Text style={S.meta}>技能 {a.skills.join(" / ") || "-"}</Text>
            <Text style={S.meta}>工具 {a.tools.join(" / ") || "-"}</Text>
            {a.endpoint ? <Text style={S.meta}>端点 {a.endpoint}</Text> : null}
          </View>
        ))}
        {tab === "tools" && tools.map((t) => (
          <View key={t.id} style={S.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <Text style={S.cardTitle}>{t.id}</Text>
              <Text style={[S.badge, { backgroundColor: "#ede9fe", color: "#6d28d9" }]}>{t.effect}</Text>
              <Text style={[S.badge, { backgroundColor: t.available_to_me ? extraColors.successBg : colors.secondary, color: t.available_to_me ? extraColors.success : colors.mutedForeground }]}>{t.available_to_me ? "对我可用" : "无权限"}</Text>
            </View>
            <Text style={S.meta}>{t.description}</Text>
            <Text style={S.meta}>权限 {t.required_permission} · 超时 {Math.round(t.timeout_ms / 1000)}s</Text>
          </View>
        ))}
        {tab === "runs" && runs.map((r) => (
          <View key={r.id} style={S.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <Text style={S.cardTitle}>{r.agent_id}</Text>
              <Text style={[S.badge, { backgroundColor: RUN_STATUS[r.status]?.[1] ?? colors.secondary, color: RUN_STATUS[r.status]?.[2] ?? colors.mutedForeground }]}>{RUN_STATUS[r.status]?.[0] ?? r.status}</Text>
              {r.degraded && <Text style={[S.badge, { backgroundColor: "#fef3c7", color: extraColors.warning }]}>已降级:{r.degrade_reason ?? ""}</Text>}
            </View>
            <Text style={S.meta}>{fmtTime(r.time)} · {r.skill}@{r.skill_version} · {r.trigger} · {r.turns} 轮</Text>
            <Text style={S.meta}>tokens {r.tokens_in}/{r.tokens_out} · {r.model} · {r.latency_ms ?? "-"}ms(首字 {r.first_token_ms ?? "-"})</Text>
            {(r.tool_calls?.length || r.error) && (
              <>
                <TouchableOpacity onPress={() => setOpenRun(openRun === r.id ? null : r.id)}>
                  <Text style={{ fontSize: 12, color: colors.primary, marginTop: 4 }}>回放 ▾</Text>
                </TouchableOpacity>
                {openRun === r.id && (
                  <View style={S.detailBox}>
                    {r.error ? <Text style={S.meta}>错误:{r.error}</Text> : null}
                    {(r.tool_calls ?? []).map((t, i) => (
                      <VerdictToolCard key={i} toolId={t.tool_id} verdict={t.verdict} />
                    ))}
                  </View>
                )}
              </>
            )}
            {/* ADR-056/M6：因果瀑布（与 PC P42 同构） */}
            <TouchableOpacity onPress={() => void toggleTrace(r.id)}>
              <Text style={{ fontSize: 12, color: colors.primary, marginTop: 4 }}>{traceRun === r.id ? "收起因果瀑布 ▴" : "因果瀑布 ▾"}</Text>
            </TouchableOpacity>
            {traceRun === r.id && (
              <View style={S.detailBox}>
                <Text style={S.meta}>事件 {trace?.trace.span_count ?? "-"} 条 · 折叠态 {trace?.view.status ?? "-"} · 恢复 {trace?.view.resume_count ?? 0} 次{trace?.view.suspend_reason ? ` · 挂起:${trace.view.suspend_reason}` : ""}</Text>
                {(trace?.trace.spans ?? []).map((s) => renderSpan(s, 0))}
              </View>
            )}
          </View>
        ))}
        {tab === "runs" && !runs.length && <EmptyState text="暂无运行记录——用工作台的 AI 录入/AI 助手跑一次" />}
        {tab === "proposals" && plans && (
          <>
            {plans.plans.map((p) => {
              const st = PLAN_STATUS[p.status] ?? ["", colors.secondary, colors.mutedForeground];
              return (
                <View key={p.id} style={S.card}>
                  <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <Text style={S.cardTitle}>{p.op}</Text>
                    <Text style={[S.badge, { backgroundColor: st[1], color: st[2] }]}>{st[0]}</Text>
                  </View>
                  <Text style={S.meta}>{p.agent_id} · {fmtTime(p.time)} · 发起 {p.created_by_name ?? "-"} / 确认 {p.confirmed_by_name ?? "-"}</Text>
                  <Text style={S.meta}>args:{JSON.stringify(p.args).slice(0, 200)}</Text>
                  {p.reason ? <Text style={S.meta}>依据:{p.reason}</Text> : null}
                  {p.error ? <Text style={S.meta}>错误:{p.error}</Text> : null}
                  {p.status === "pending" && (
                    <View style={{ flexDirection: "row", gap: 8, marginTop: 6 }}>
                      <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => decide(p.id, "reject")}><Text style={{ fontSize: 12, color: extraColors.dangerStrong }}>拒绝</Text></TouchableOpacity>
                      <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={() => decide(p.id, "accept")}><Text style={{ fontSize: 12, color: extraColors.white }}>确认执行</Text></TouchableOpacity>
                    </View>
                  )}
                </View>
              );
            })}
            <Text style={S.sectionTitle}>自动执行记录(撤销窗口默认 72h)</Text>
            {plans.auto_actions.map((a) => (
              <View key={a.id} style={S.card}>
                <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
                  <Text style={[S.badge, { backgroundColor: a.status === "auto_applied" ? "#dbeafe" : colors.secondary, color: a.status === "auto_applied" ? colors.accentForeground : colors.mutedForeground }]}>{a.status === "auto_applied" ? "自动执行" : "已撤销"}</Text>
                  <Text style={S.meta}>{fmtTime(a.time)} · {a.created_by_name ?? "-"}</Text>
                </View>
                {a.status === "auto_applied" && (
                  <TouchableOpacity style={[S.btn, S.btnPlain, { marginTop: 6, alignSelf: "flex-start" }]} onPress={() => undo(a.id)}>
                    <Text style={{ fontSize: 12, color: extraColors.dangerStrong }}>撤销(72h 窗口内)</Text>
                  </TouchableOpacity>
                )}
              </View>
            ))}
            {!plans.plans.length && !plans.auto_actions.length && <EmptyState text="暂无提案" />}
          </>
        )}
        {tab === "plans" && <AiTeamPlanPanel />}
        {tab === "usage" && (
          <>
            {usage.map((u) => (
              <View key={u.day} style={S.card}>
                <Text style={S.cardTitle}>{u.day}</Text>
                <Text style={S.meta}>调用 {u.calls} · tokens in {u.tokens_in} / out {u.tokens_out}</Text>
              </View>
            ))}
            {!usage.length && <EmptyState text="近 7 天无 AI 调用" />}
          </>
        )}
      </ScrollView>
    </View>
  );
}

/* ── P44 AI 治理台 ───────────────────────────────────────────────────── */

interface GovOverview {
  kill_switch: boolean; auto_write: boolean; plan_counts: Record<string, number>;
  auto_executed: number; undone: number; undo_rate: number; g2_5_threshold: number;
  usage: { tokens_in: number; tokens_out: number; llm_calls: number; agent_runs: number }; time: string;
}
interface OverlayRow { id: string; agent_id: string; skill: string | null; overlay: Record<string, unknown>; state: string; proposed_by: string | null; confirmed_by: string | null; cooling_until: string | null; note: string | null; time: string }
interface ObserveRow { agent_id: string; skill: string; count: number; span_days: number; satisfied: boolean; first_at: string | null; last_at: string | null }
/** 技能注册表（阶段 4.1 动作对齐）：web 的 `/ai/skills/registry` 在移动端此前零引用。
 *  读面对租户管理员开放（只读全局状态），写面（状态迁移）仍仅平台运营。 */
interface SkillRow {
  skill_id: string; version: string; domain: string; agents: string[];
  status: string; gray_tenants: string[]; quarantine_reason: string | null;
  superseded_by: string | null; time: string;
}

export function AiGovernanceScreen() {
  const [ov, setOv] = useState<GovOverview | null>(null);
  const [overlays, setOverlays] = useState<OverlayRow[]>([]);
  const [observe, setObserve] = useState<ObserveRow[]>([]);
  const [skills, setSkills] = useState<SkillRow[]>([]);
  const e = useErr();

  const load = useCallback(async () => {
    try {
      const [o, ol, ob] = await Promise.all([
        apiGet<GovOverview>("/ai/gov/overview"), apiGet<OverlayRow[]>("/ai/gov/overlays"), apiGet<ObserveRow[]>("/ai/gov/observe"),
      ]);
      setOv(o); setOverlays(ol ?? []); setObserve(ob ?? []);
      // 注册表读面需租户管理员；无权限时降级为空，不阻断治理台
      try { setSkills((await apiGet<SkillRow[]>("/ai/skills/registry")) ?? []); } catch { setSkills([]); }
    } catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "治理台加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const toggleAutoWrite = () => e.wrap(async () => {
    if (!ov) return;
    await apiPost("/flags/set", { flag_key: "ff_auto_write", enabled: !ov.auto_write, scope: "tenant" });
    e.setMsg({ ok: true, text: `AUTO_WRITE 已${!ov.auto_write ? "开启" : "关闭"}` });
    await load();
  }, "开关失败(GATE-2 未达成时会被拒)");
  const confirmOverlay = (id: string, decision: "confirm" | "reject") => e.wrap(async () => {
    await apiPost(`/ai/gov/overlays/${id}/confirm`, { decision });
    e.setMsg({ ok: true, text: decision === "confirm" ? "overlay 已生效" : "已拒绝" });
    await load();
  }, "确认失败");

  const rate = ov?.undo_rate;
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      {ov && (
        <View style={[S.card, ov.kill_switch && { borderColor: "#fca5a5", borderWidth: 1 }]}>
          <Text style={S.cardTitle}>全局止血:{ov.kill_switch ? "🔴 止血中(所有 AI 入口暂停)" : "🟢 正常"}</Text>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 8 }}>
            <Text style={S.meta}>AUTO_WRITE:{ov.auto_write ? "开" : "关"}</Text>
            <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={toggleAutoWrite}><Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>{ov.auto_write ? "关闭" : "开启"}</Text></TouchableOpacity>
          </View>
          <Text style={S.meta}>Plan 计数:{Object.entries(ov.plan_counts).map(([k, v]) => `${k}=${v}`).join(" ") || "-"}</Text>
          <Text style={S.meta}>自动执行 {ov.auto_executed} · 撤销 {ov.undone} · 撤销率 {rate != null ? `${Math.round(rate * 100)}%` : "-"}(门禁 ≤{Math.round(ov.g2_5_threshold * 100)}%)</Text>
          {rate != null && rate > ov.g2_5_threshold && <Text style={{ color: colors.destructive, fontSize: 12, marginTop: 4 }}>⚠️ 撤销率超门禁</Text>}
          <Text style={S.meta}>tokens in {ov.usage.tokens_in} / out {ov.usage.tokens_out} · llm {ov.usage.llm_calls} · runs {ov.usage.agent_runs}</Text>
        </View>
      )}
      <Text style={S.sectionTitle}>overlay(双人确认,单管理员 24h 冷却)</Text>
      {overlays.map((o) => (
        <View key={o.id} style={S.card}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            <Text style={S.cardTitle}>{o.agent_id}</Text>
            <Text style={[S.badge, { backgroundColor: o.state === "effective" ? extraColors.successBg : o.state === "pending_confirm" ? "#fef3c7" : colors.secondary, color: o.state === "effective" ? extraColors.success : o.state === "pending_confirm" ? extraColors.warning : colors.mutedForeground }]}>{o.state}</Text>
          </View>
          <Text style={S.meta}>{JSON.stringify(o.overlay)} · {o.note ?? ""} · {fmtTime(o.time)}</Text>
          {o.state === "pending_confirm" && (
            <View style={{ flexDirection: "row", gap: 8, marginTop: 6 }}>
              <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => confirmOverlay(o.id, "reject")}><Text style={{ fontSize: 12, color: extraColors.dangerStrong }}>拒绝</Text></TouchableOpacity>
              <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={() => confirmOverlay(o.id, "confirm")}><Text style={{ fontSize: 12, color: extraColors.white }}>确认</Text></TouchableOpacity>
            </View>
          )}
        </View>
      ))}
      {!overlays.length && <Text style={S.meta}>暂无 overlay</Text>}
      <Text style={S.sectionTitle}>observe 窗口(达成方可配 L1)</Text>
      {observe.map((o) => (
        <View key={`${o.agent_id}-${o.skill}`} style={S.card}>
          <Text style={S.cardTitle}>{o.agent_id} · {o.skill} {o.satisfied ? "✓达成" : "未达成"}</Text>
          <Text style={S.meta}>{o.count} 次 / {o.span_days} 天(需 ≥200 次或 ≥7 天)</Text>
        </View>
      ))}
      {!observe.length && <Text style={S.meta}>暂无 observe 数据</Text>}
      <Text style={S.sectionTitle}>技能注册表（只读；版本迁移由平台运营执行）</Text>
      {skills.map((sk) => (
        <View key={`${sk.skill_id}-${sk.version}`} style={S.card}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            <Text style={S.cardTitle}>{sk.skill_id}@{sk.version}</Text>
            <Text style={[S.badge, {
              backgroundColor: sk.status === "active" ? extraColors.successBg : sk.status === "quarantined" ? "#fee2e2" : sk.status === "gray" ? "#fef3c7" : colors.secondary,
              color: sk.status === "active" ? extraColors.success : sk.status === "quarantined" ? colors.destructive : sk.status === "gray" ? extraColors.warning : colors.mutedForeground,
            }]}>{sk.status}</Text>
          </View>
          <Text style={S.meta}>
            {sk.domain} · {sk.agents.join(" / ") || "-"}
            {sk.gray_tenants.length ? ` · 灰度 ${sk.gray_tenants.length} 租户` : ""}
          </Text>
          {sk.quarantine_reason ? <Text style={{ fontSize: 11, color: colors.destructive, marginTop: 2 }}>熔断：{sk.quarantine_reason}</Text> : null}
        </View>
      ))}
      {!skills.length && <Text style={S.meta}>暂无技能版本（需租户管理员权限）</Text>}
      <Text style={S.meta}>overlay 发起/Plan 裁决的完整表单在 PC 治理台;APP 保留确认面与只读统计。</Text>
    </ScrollView>
  );
}

/* ── P50 AI 配置(公海规则与开关) ────────────────────────────────────── */

const POOL_RULES = [
  "待处理线索 3 天未跟进入公海", "跟进中 15 天未更新入公海", "客户 30 天无跟进(进行中项目豁免)",
  "退池冷却期原负责人 7 天", "在手上限 50 条",
];
const PROTECTED_FIELDS = ["金额", "预计投标时间", "负责人", "决策角色", "客户统一社会信用代码"];
const FLAG_LABELS: Record<string, string> = {
  ff_rag: "知识问答(RAG)", ff_tools: "AI 工具助手", ff_auto_write: "自动执行(AUTO_WRITE)",
  ff_observe_shadow: "影子观察", ff_daily_brief: "每日简报", ff_pool_rules: "公海规则", ff_commerce: "商务域",
};

export function AiConfigScreen() {
  const [flags, setFlags] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  useFocusEffect(useCallback(() => {
    let alive = true;
    (async () => {
      try {
        // 服务端 GET /flags 返回 {flag_key: [{tenant_id, enabled}]}(dict);PC 按数组 [0] 取是已知偏差,APP 直取 dict
        const d = await apiGet<Record<string, { tenant_id: number; enabled: boolean }[]>>("/flags");
        const out: Record<string, boolean> = {};
        for (const [k, rows] of Object.entries(d ?? {})) out[k] = rows?.[0]?.enabled ?? false;
        if (alive) { setFlags(out); setError(null); }
      } catch (e2) { if (alive) setError(e2 instanceof ApiError ? e2.message : "开关加载失败"); }
    })();
    return () => { alive = false; };
  }, []));
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
      {error && <EmptyState text={error} />}
      <View style={S.card}>
        <Text style={S.cardTitle}>AI 能力开关</Text>
        {Object.entries(FLAG_LABELS).map(([k, label]) => (
          <View key={k} style={[S.timelineRow, { justifyContent: "space-between" }]}>
            <Text style={{ fontSize: 13, color: extraColors.foregroundSoft }}>{label} <Text style={S.meta}>({k})</Text></Text>
            <Text style={[S.badge, { backgroundColor: flags[k] ? extraColors.successBg : colors.secondary, color: flags[k] ? extraColors.success : colors.mutedForeground }]}>{flags[k] ? "开启" : "关闭"}</Text>
          </View>
        ))}
        <Text style={S.meta}>AUTO_WRITE 开启需 GATE-2 机检通过(observe 窗口);变更在 PC 设置页/治理台操作。</Text>
      </View>
      <View style={S.card}>
        <Text style={S.cardTitle}>公海规则(变更走 config.write Plan,人工确认生效)</Text>
        {POOL_RULES.map((r, i) => <Text key={i} style={S.meta}>{i + 1}. {r}</Text>)}
      </View>
      <View style={S.card}>
        <Text style={S.cardTitle}>强值保护字段(命中 → AI 写降级建议卡)</Text>
        <Text style={S.meta}>{PROTECTED_FIELDS.join(" · ")}</Text>
      </View>
      <View style={S.card}>
        <Text style={S.cardTitle}>撤销窗口</Text>
        <Text style={S.meta}>默认 72h,租户可配 24h–7d;过期 UNDO.EXPIRED,对象已被改 UNDO.CONFLICT。</Text>
      </View>
    </ScrollView>
  );
}

/* ── P46 AI 质量承诺 ─────────────────────────────────────────────────── */

interface QualityReport {
  period: string;
  availability: { run_total: number; ok_rate: number; degraded_rate: number };
  first_token: { p50_ms: number | null; p95_ms: number | null; sample_count: number; sufficient: boolean } | null;
  adoption: { feedback_total: number; adoption_rate: number | null; override_rate: number | null };
  automation: { auto_applied: number; auto_undone: number; total_executed: number; undo_rate: number | null; plans_executed: number; sample: number; sample_sufficient: boolean };
  derived_coverage: { kinds: number } | null;
  redline?: { hits: number | null; status: "pass" | "fail" | "unavailable"; verdict?: string | null; as_of?: string | null; note?: string } | null;
  cost_units: number;
  note: string | null;
}

interface ImprovementItem {
  id: string; kind: string; trigger: string; skill_id: string | null; status: string;
  baseline_version: string | null; candidate_version: string | null;
  proposed_by: string | null; approved_by: string | null;
  notes: string | null; time: string;
}
const IMPROVEMENT_STATUS: Record<string, string> = {
  proposed: "已提案", approved: "已批准", published: "已发布",
  adopted: "已采用", rejected: "已拒绝", rolled_back: "已回退",
};

export function AiQualityScreen() {
  const [r, setR] = useState<QualityReport | null>(null);
  const [traj, setTraj] = useState<TrajectoryData | null>(null);
  const [cost, setCost] = useState<CostData | null>(null);
  const [improvements, setImprovements] = useState<ImprovementItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useFocusEffect(useCallback(() => {
    let alive = true;
    (async () => {
      try { const d = await apiGet<QualityReport>("/ai/quality/report"); if (alive) { setR(d); setError(null); } }
      catch (e2) { if (alive) setError(e2 instanceof ApiError ? e2.message : "加载失败"); }
      // 轨迹质量失败不阻断质量承诺主面板（显式缺省，不伪造）
      try { const t = await apiGet<TrajectoryData>("/ai/gov/trajectory?days=7"); if (alive) setTraj(t); }
      catch { if (alive) setTraj(null); }
      try { const c = await apiGet<CostData>("/ai/gov/cost?days=7"); if (alive) setCost(c); }
      catch { if (alive) setCost(null); }
      // EV6 改进闭环：失败不阻断质量承诺主面板（显式缺省，不伪造）
      try { const im = await apiGet<{ items: ImprovementItem[] }>("/ai/gov/improvements?limit=10"); if (alive) setImprovements(im?.items ?? []); }
      catch { if (alive) setImprovements(null); }
    })();
    return () => { alive = false; };
  }, []));
  const pct = (v: number | null | undefined, digits = 1) => (v == null ? "-" : `${(v * 100).toFixed(digits)}%`);
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
      {error && <EmptyState text={error} />}
      {r && (
        <>
          <View style={S.card}>
            <Text style={S.cardTitle}>可用性({r.period})</Text>
            <Text style={S.meta}>运行 {r.availability.run_total} · 成功率 {pct(r.availability.ok_rate)} · 降级率 {pct(r.availability.degraded_rate)}</Text>
          </View>
          <View style={S.card}>
            <Text style={S.cardTitle}>红线集(G1 硬门禁)</Text>
            {r.redline == null ? <Text style={S.meta}>—</Text>
              : r.redline.status === "unavailable"
                ? <Text style={S.meta}>未出数:{r.redline.note ?? "尚无 G1 门禁记录(不展示为 0/通过)"}</Text>
                : <Text style={S.meta}>{r.redline.status === "pass" ? "0 命中(通过)" : `${r.redline.hits ?? "?"} 命中(不通过)`}{r.redline.as_of ? ` · 截至 ${r.redline.as_of}` : ""}</Text>}
          </View>
          <View style={S.card}>
            <Text style={S.cardTitle}>首字时延(SLA interactive P95 ≤ 3s)</Text>
            {r.first_token?.sufficient ? (
              <Text style={S.meta}>P50 {r.first_token.p50_ms}ms · P95 {r.first_token.p95_ms}ms(样本 {r.first_token.sample_count})</Text>
            ) : <Text style={S.meta}>样本不足——未出数</Text>}
          </View>
          <View style={S.card}>
            <Text style={S.cardTitle}>采纳率 / 推翻率</Text>
            <Text style={S.meta}>反馈 {r.adoption.feedback_total} · 采纳 {pct(r.adoption.adoption_rate)} · 推翻 {pct(r.adoption.override_rate)}(推翻进 Annotation Queue)</Text>
          </View>
          <View style={S.card}>
            <Text style={S.cardTitle}>自动化与撤销率(门禁 ≤15%)</Text>
            {r.automation.sample_sufficient ? (
              <Text style={S.meta}>自动执行 {r.automation.auto_applied} · 撤销 {r.automation.auto_undone} · 撤销率 {pct(r.automation.undo_rate)} · Plan 执行 {r.automation.plans_executed}</Text>
            ) : <Text style={S.meta}>样本不足——未出数</Text>}
          </View>
          <AiQualityExtra report={r} />
          <View style={S.card}>
            <Text style={S.cardTitle}>轨迹质量(V3-P0-4:评过程)</Text>
          </View>
          <TrajectoryPanel data={traj} />
          <View style={S.card}>
            <Text style={S.cardTitle}>成本与模型档位(V3-P2-3)</Text>
          </View>
          <CostPanel data={cost} />
          <View style={S.card}>
            <Text style={S.cardTitle}>承诺边界</Text>
            <Text style={S.meta}>只报事实与承诺项,不暴露 judge 分/评测用例/trace(评测保密口径 §7.8)。</Text>
          </View>
        </>
      )}
      {!r && !error && <EmptyState text="加载中…" />}
              {/* EV6 改进闭环（方法论改进全链：提案→评测→发布→采用/回退，可审计） */}
          <View style={S.card}>
            <Text style={S.cardTitle}>改进闭环(提案→评测→发布→采用/回退)</Text>
            {improvements == null ? <Text style={S.meta}>—</Text>
              : improvements.length === 0 ? <Text style={S.meta}>暂无改进闭环记录——Skill 修订走人工 PR 时不产生本记录</Text>
                : improvements.map((it) => (
                  <View key={it.id} style={{ paddingVertical: 6, borderBottomWidth: 1, borderBottomColor: extraColors.hairline }}>
                    <Text style={{ fontSize: 13, color: extraColors.foregroundSoft }}>
                      {it.skill_id ?? "—"}({IMPROVEMENT_STATUS[it.status] ?? it.status})
                      {"  "}{it.baseline_version ?? "—"} → {it.candidate_version ?? "—"}
                    </Text>
                    <Text style={{ fontSize: 11, color: extraColors.subtle, marginTop: 2 }}>
                      触发 {it.trigger} · 提案 {it.proposed_by ?? "—"} → 批准 {it.approved_by ?? "—"}
                      {it.notes ? ` · ${String(it.notes).slice(0, 60)}` : ""}
                    </Text>
                  </View>
                ))}
          </View>
        </ScrollView>
  );
}

const S = StyleSheet.create({
  notice: { fontSize: 12, padding: 10, backgroundColor: extraColors.canvas },
  tabRowWrap: { flexDirection: "row", flexWrap: "wrap", gap: 6, padding: 10, backgroundColor: extraColors.white, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  cardTitle: { fontSize: 13, fontWeight: "600", color: colors.sidebarAccent },
  sectionTitle: { fontSize: 13, fontWeight: "600", color: extraColors.foregroundSoft, marginTop: 10, marginBottom: 6 },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 2 },
  badge: { fontSize: 11, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  detailBox: { marginTop: 6, backgroundColor: extraColors.canvas, borderRadius: 8, padding: 8 },
  pickerRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 4 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 10, paddingVertical: 5 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  btn: { borderRadius: 8, paddingVertical: 7, paddingHorizontal: 12, alignItems: "center" },
  btnPlain: { backgroundColor: extraColors.surfaceAlt },
  btnPrimary: { backgroundColor: colors.primary },
  timelineRow: { flexDirection: "row", alignItems: "center", gap: 8, paddingVertical: 6, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.secondary },
});
