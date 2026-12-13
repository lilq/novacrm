/** 共享 AI 组件（C-R10 mobile 侧；与 web src/pages/aiui.tsx 1:1 对齐——集合一致性由
 * server/scripts/check_component_parity.py 机检）：AI 标识 / 降级提示 / 引用 chips /
 * 可撤销卡 / 来源面板。
 * 口径（设计 v2.2 §6.9）：AI 生成内容 100% 带显式标识（不可自助关闭）；降级显式说明原因；
 * 可撤销卡 = 72h（24h–7d 租户配置）撤销窗口内的 L1 动作（P1-05：移动端补齐，双端 1:1 成立）。 */
import React, { useState } from "react";
import {
  AI_BADGE_TEXT, formatCitationQuote, formatCitationSource, formatPercent, formatScore,
} from "@nova/shared";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { colors, extraColors } from "../theme/tokens";

/** 「AI 生成」显式标识。 */
export function AiBadge() {
  return (
    <View testID="ai-badge" style={s.badge}>
      <Text style={s.badgeText}>{AI_BADGE_TEXT}</Text>
    </View>
  );
}

/** 降级提示（ADR-033 不静默）。 */
export function DegradedNotice({ reason, fallbackNote }: { reason?: string | null; fallbackNote?: string }) {
  if (!reason && !fallbackNote) return null;
  return (
    <View testID="ai-degraded" style={s.degraded}>
      <Text style={s.degradedTitle}>⚠ AI 能力降级——以下为规则/模板结果，非模型产出</Text>
      {reason ? <Text style={s.degradedLine}>原因：{reason}</Text> : null}
      {fallbackNote ? <Text style={s.degradedLine}>{fallbackNote}</Text> : null}
    </View>
  );
}

/** 引用列表（逐字回指；折叠态显示条数）。 */
export function CitationList({ citations }: { citations: { quote?: string; source?: string }[] }) {
  if (!citations?.length) return null;
  return (
    <View testID="ai-citations" style={s.citations}>
      <Text style={s.citationsHead}>引用来源（{citations.length}）：</Text>
      {citations.slice(0, 5).map((c, i) => (
        <Text key={i} style={s.citationsLine}>
          {formatCitationQuote(c.quote)}
          {formatCitationSource(c) ? ` —— ${formatCitationSource(c)}` : ""}
        </Text>
      ))}
    </View>
  );
}

/** 可撤销卡（L1 自动动作的 72h 撤销窗口；撤销走 POST /ai/gov/actions/{id}/undo——与 web 同接口）。 */
export function UndoCard({ actionId, title, detail, deadline, onUndone }: {
  actionId: string; title: string; detail?: string; deadline?: string; onUndone?: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [done, setDone] = useState(false);
  const undo = async () => {
    setBusy(true);
    setErr("");
    try {
      const { apiPost } = await import("../api/client");
      await apiPost(`/ai/gov/actions/${actionId}/undo`, { confirm: true });
      setDone(true);
      onUndone?.();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "撤销失败");
    } finally {
      setBusy(false);
    }
  };
  if (done) {
    return (
      <View testID={`undo-card-done-${actionId}`} style={s.undoDone}>
        <Text style={s.undoDoneText}>已撤销（回滚完成）</Text>
      </View>
    );
  }
  return (
    <View testID={`undo-card-${actionId}`} style={s.undoCard}>
      <View style={s.undoHead}>
        <Text style={s.undoTitle} numberOfLines={1}>{title}</Text>
        <Pressable testID={`undo-btn-${actionId}`} onPress={undo} disabled={busy} style={s.undoBtn}>
          <Text style={s.undoBtnText}>{busy ? "撤销中…" : "撤销"}</Text>
        </Pressable>
      </View>
      {detail ? <Text style={s.undoDetail}>{detail.slice(0, 120)}</Text> : null}
      {deadline ? <Text style={s.undoDeadline}>撤销窗口截止：{deadline}</Text> : null}
      {err ? <Text style={s.undoErr}>{err}</Text> : null}
    </View>
  );
}

/** 来源面板（问数/画像的证据面：审计三件 SMQ+SQL+guard 或事实包键——与 web SourcePanel 1:1）。 */
export function SourcePanel({ rows }: { rows: { label: string; value: string; ok?: boolean }[] }) {
  const [open, setOpen] = useState(false);
  if (!rows?.length) return null;
  return (
    <View testID="ai-source-panel" style={s.sourcePanel}>
      <Pressable onPress={() => setOpen(!open)}>
        <Text style={s.sourceToggle}>
          来源与判定（{rows.length}）{open ? "▲" : "▼"}
        </Text>
      </Pressable>
      {open && (
        <View style={s.sourceBody}>
          {rows.map((r, i) => (
            <View key={i} style={s.sourceRow}>
              <Text style={[s.sourceMark, { color: r.ok === false ? colors.destructive : r.ok ? extraColors.successSolid : extraColors.subtle }]}>
                {r.ok === false ? "✕" : r.ok ? "✓" : "·"}
              </Text>
              <Text style={s.sourceLabel}>{r.label}</Text>
              <Text style={s.sourceValue} numberOfLines={2}>{r.value.slice(0, 160)}</Text>
            </View>
          ))}
        </View>
      )}
    </View>
  );
}

/** AI 调查依据（V3-P0-2：与 web AiEvidencePanel 1:1）。 */
export interface InvestigationData {
  rounds?: number;
  tools?: { tool: string; ok?: boolean; n?: number }[];
  sources?: { kind: string; doc_id?: number; seq?: number; id?: string }[];
  confidence_before?: number | null;
  confidence_after?: number | null;
  used?: string;
  degraded?: boolean;
  reason?: string | null;
}

export function AiEvidencePanel({ investigation }: { investigation?: InvestigationData | null }) {
  const [open, setOpen] = useState(false);
  if (!investigation) return null;
  const tools = investigation.tools ?? [];
  const sources = investigation.sources ?? [];
  if (!tools.length && !sources.length) return null;
  const conf = formatScore;
  return (
    <View testID="ai-evidence-panel" style={{ marginTop: 4 }}>
      <Pressable onPress={() => setOpen(!open)}>
        <Text style={s.agenticToggle}>AI 调查依据（{sources.length} 条）{open ? "▲" : "▼"}</Text>
      </Pressable>
      {open && (
        <View style={s.agenticBody}>
          <Text style={s.trajHint}>
            第 {investigation.rounds ?? 1} 轮 · 置信度 {conf(investigation.confidence_before)} → {conf(investigation.confidence_after)}
            {investigation.used === "second" ? "（采信复评）" : "（保留首轮）"}
          </Text>
          {tools.map((t, i) => (
            <Text key={i} style={[s.agenticQuery, { color: t.ok === false ? colors.destructive : "#4b5563" }]}>
              {t.ok === false ? "✕" : "✓"} {t.tool} · {t.n ?? 0} 条
            </Text>
          ))}
          {sources.map((src, i) => (
            <Text key={i} style={s.agenticQuery}>
              · {src.kind}{src.doc_id != null ? ` #${src.doc_id}` : ""}{src.seq != null ? ` chunk ${src.seq}` : ""}{src.id ? ` ${src.id}` : ""}
            </Text>
          ))}
          {investigation.degraded ? (
            <Text style={{ color: extraColors.warning, fontSize: 11 }}>调查降级：{investigation.reason ?? "证据不足"}</Text>
          ) : null}
        </View>
      )}
    </View>
  );
}

/** Agentic RAG 检索轨迹（V3-P0-1：与 web AgenticTrace 1:1）。 */
export interface AgenticTraceData {
  enabled: boolean;
  rounds: number;
  queries?: string[];
  subqueries?: string[];
  spaces?: string[];
  sufficiency?: { passed: boolean; reason: string };
  graph?: { neighbors?: { entity: string; relation: string; weight?: number }[] };
  degraded?: boolean;
  degraded_reason?: string | null;
  trace_id?: string;
}

export function AgenticTrace({ trace }: { trace?: AgenticTraceData | null }) {
  const [open, setOpen] = useState(false);
  if (!trace?.enabled) return null;
  const queries = trace.queries ?? trace.subqueries ?? [];
  return (
    <View testID="agentic-trace" style={{ marginTop: 4 }}>
      <Pressable onPress={() => setOpen(!open)}>
        <Text style={s.agenticToggle}>检索过程（{trace.rounds} 轮 · {queries.length} 次查询）{open ? "▲" : "▼"}</Text>
      </Pressable>
      {open && (
        <View style={s.agenticBody}>
          {trace.spaces && trace.spaces.length > 0 && (
            <Text style={s.trajHint}>空间：{trace.spaces.join(" / ")}</Text>
          )}
          {queries.map((q, i) => (
            <Text key={i} style={s.agenticQuery}>• {q}</Text>
          ))}
          {trace.sufficiency && (
            <Text style={[s.agenticQuery, { color: trace.sufficiency.passed ? extraColors.successSolid : extraColors.warning }]}>
              充分性：{trace.sufficiency.passed ? "通过" : "未通过"}——{trace.sufficiency.reason}
            </Text>
          )}
          {(trace.graph?.neighbors?.length ?? 0) > 0 && (
            <Text style={s.trajHint}>关系图邻居：{trace.graph!.neighbors!.map((n) => `${n.entity}(${n.relation})`).join("、")}</Text>
          )}
          {trace.trace_id ? <Text style={s.trajHint}>trace：{trace.trace_id}</Text> : null}
        </View>
      )}
    </View>
  );
}

/** AG-UI 生成式 UI 渲染器（V3-P1-3：与 web AiUiRenderer 1:1，白名单组件）。 */
export interface UiComponentSpec {
  type?: string;
  component: string;
  props: Record<string, unknown>;
}

export function AiUiRenderer({ components }: { components?: UiComponentSpec[] | null }) {
  if (!components?.length) return null;
  const str = (v: unknown) => (v == null ? "" : String(v));
  return (
    <View testID="ai-ui-renderer" style={{ gap: 6 }}>
      {components.map((c, idx) => {
        const p = c.props || {};
        if (c.component === "suggestion") {
          return (
            <View key={idx} style={s.uiCard}>
              <Text style={s.uiTitle}>{str(p.title)}</Text>
              {p.conclusion != null ? <Text style={s.uiText}>{str(p.conclusion)}</Text> : null}
              {p.next_step != null ? <Text style={s.uiLink}>下一步：{str(p.next_step)}</Text> : null}
            </View>
          );
        }
        if (c.component === "plan") {
          return (
            <View key={idx} style={s.uiCard}>
              <Text style={s.uiTitle}>待确认：{str(p.op)}</Text>
              <Text style={s.uiText} numberOfLines={4}>{JSON.stringify(p.diff ?? {})}</Text>
            </View>
          );
        }
        if (c.component === "table") {
          const headers = Array.isArray(p.headers) ? (p.headers as unknown[]) : [];
          const rows = Array.isArray(p.rows) ? (p.rows as unknown[][]) : [];
          return (
            <View key={idx} style={s.uiCard}>
              <Text style={s.uiTitle} numberOfLines={2}>{headers.map(str).join(" | ")}</Text>
              {rows.slice(0, 10).map((row, ri) => (
                <Text key={ri} style={s.uiText} numberOfLines={2}>{(Array.isArray(row) ? row : []).map(str).join(" | ")}</Text>
              ))}
            </View>
          );
        }
        if (c.component === "form") {
          const fields = Array.isArray(p.fields) ? (p.fields as Record<string, unknown>[]) : [];
          return (
            <View key={idx} style={s.uiCard}>
              {fields.map((f, i) => <Text key={i} style={s.uiText}>{str(f.label || f.name)}{f.required ? " *" : ""}</Text>)}
            </View>
          );
        }
        if (c.component === "citations") {
          const items = Array.isArray(p.items) ? (p.items as Record<string, unknown>[]) : [];
          return (
            <View key={idx}>
              {items.map((it, i) => <Text key={i} style={s.trajHint}>「{str(it.quote).slice(0, 80)}」{it.title ? ` —— ${str(it.title)}` : ""}</Text>)}
            </View>
          );
        }
        if (c.component === "timeline") {
          const items = Array.isArray(p.items) ? (p.items as Record<string, unknown>[]) : [];
          return (
            <View key={idx}>
              {items.map((it, i) => <Text key={i} style={s.trajHint}>{str(it.time)} {str(it.title)} {str(it.detail)}</Text>)}
            </View>
          );
        }
        return null;
      })}
    </View>
  );
}

/** 记忆关系时间线（V3-P1-2：与 web RelationTimeline 1:1）。 */
export interface RelationEdge {
  id?: string; from_type: string; from_id: string; relation: string;
  to_type: string; to_id: string; valid_from?: string | null; valid_to?: string | null;
  confidence?: number | null;
}
export function RelationTimeline({ edges }: { edges?: RelationEdge[] | null }) {
  if (!edges?.length) return <Text style={s.trajHint}>暂无关系</Text>;
  return (
    <View testID="relation-timeline">
      {edges.map((e, i) => (
        <View key={e.id || i} style={s.uiCard}>
          <Text style={s.uiText}>{e.from_type}:{e.from_id} --{e.relation}--→ {e.to_type}:{e.to_id}</Text>
          {(e.valid_from || e.valid_to) ? (
            <Text style={s.trajHint}>有效：{e.valid_from?.slice(0, 10) ?? "—"} ~ {e.valid_to?.slice(0, 10) ?? "至今"}</Text>
          ) : null}
        </View>
      ))}
    </View>
  );
}

/** 语义层血缘卡（V3-P1-5：与 web MetricLineage 1:1）。 */
export interface LineageData {
  metric: { name?: string; view?: string; column?: string; formula_sql?: string | null };
  dimensions: { name?: string; column?: string }[];
  terms: { name?: string; synonyms?: string[] }[];
  views: string[];
}
export function MetricLineage({ data }: { data?: LineageData | null }) {
  if (!data) return null;
  return (
    <View testID="metric-lineage" style={s.uiCard}>
      <Text style={s.uiTitle}>{data.metric.name}（{data.metric.view}.{data.metric.column}）</Text>
      {data.metric.formula_sql ? <Text style={s.trajHint}>{data.metric.formula_sql}</Text> : null}
      <Text style={s.uiText}>维度：{data.dimensions.map((d) => d.name).filter(Boolean).join("、") || "—"}</Text>
      <Text style={s.uiText}>术语：{data.terms.map((t) => `${t.name}(${(t.synonyms || []).join("/")})`).join("、") || "—"}</Text>
      <Text style={s.trajHint}>依赖视图：{data.views.join("、") || "—"}</Text>
    </View>
  );
}

/** 成本面板（V3-P2-3：与 web CostPanel 1:1）。 */
export interface CostData {
  window_days: number;
  total: { calls: number; cost: number; tokens_in: number; tokens_out: number };
  by_model: { model: string; calls: number; cost: number; tokens_in: number; tokens_out: number }[];
  by_route: { route_key: string; calls: number; cost: number }[];
  note?: string;
}
export function CostPanel({ data }: { data?: CostData | null }) {
  if (!data) return null;
  return (
    <View testID="cost-panel" style={s.uiCard}>
      <Text style={s.trajHint}>近 {data.window_days} 天 · 调用 {data.total.calls} 次 · 成本 {data.total.cost} 单位</Text>
      {data.by_model.slice(0, 6).map((m) => (
        <Text key={m.model} style={s.uiText}>{m.model} · {m.calls} 次 · {m.cost} · tokens {m.tokens_in + m.tokens_out}</Text>
      ))}
      {data.note ? <Text style={s.trajHint}>{data.note}</Text> : null}
    </View>
  );
}

/** 轨迹质量面板（V3-P0-4：与 web TrajectoryPanel 1:1）。 */
export interface TrajectoryData {
  window_days: number;
  runs: number;
  turns_avg: number | null;
  tool_calls: { total: number; ok: number; failed: number; success_rate: number | null };
  degraded_rate: number | null;
  evidence_coverage: number | null;
  trace_consistency: number | null;
  confidence_avg: number | null;
  latency_p95_ms: number | null;
  top_failures: { skill: string; error: string; n: number }[];
  recent_failures: { run_id: string; skill: string | null; error: string; trace_id: string | null; time: string }[];
  note?: string;
}

const pctOrDash = formatPercent;

export function TrajectoryPanel({ data }: { data?: TrajectoryData | null }) {
  if (!data) return null;
  const rows: [string, string][] = [
    ["运行数 / 平均轮数", `${data.runs} / ${data.turns_avg ?? "—"}`],
    ["工具成功率", data.tool_calls.success_rate == null
      ? "样本不足" : `${pctOrDash(data.tool_calls.success_rate)}（${data.tool_calls.ok}/${data.tool_calls.total}）`],
    ["降级率", pctOrDash(data.degraded_rate)],
    ["证据覆盖率", pctOrDash(data.evidence_coverage)],
    ["trace 一致率", pctOrDash(data.trace_consistency)],
    ["运行延迟 P95", data.latency_p95_ms == null ? "—" : `${data.latency_p95_ms} ms`],
  ];
  return (
    <View testID="trajectory-panel" style={s.trajPanel}>
      <Text style={s.trajHint}>近 {data.window_days} 天 · 轨迹来自 agent_runs.tool_calls</Text>
      {rows.map(([k, v]) => (
        <View key={k} style={s.trajRow}>
          <Text style={s.trajKey}>{k}</Text>
          <Text style={s.trajVal}>{v}</Text>
        </View>
      ))}
      {data.top_failures.length > 0 && (
        <View style={{ marginTop: 6 }}>
          <Text style={s.trajHint}>Top 失败</Text>
          {data.top_failures.map((f, i) => (
            <Text key={i} style={s.trajFail}>{f.skill || "—"}：{f.error}（{f.n} 次）</Text>
          ))}
        </View>
      )}
      {data.note ? <Text style={s.trajHint}>{data.note}</Text> : null}
    </View>
  );
}

const s = StyleSheet.create({
  uiCard: { backgroundColor: extraColors.canvas, borderColor: "#eef2ff", borderWidth: 1, borderRadius: 8, padding: 8 },
  uiTitle: { color: colors.sidebarAccent, fontSize: 13, fontWeight: "600" },
  uiText: { color: "#4b5563", fontSize: 12, marginTop: 2 },
  uiLink: { color: "#4f46e5", fontSize: 12, marginTop: 2 },
  agenticToggle: { color: "#4f46e5", fontSize: 11 },
  agenticBody: { backgroundColor: extraColors.canvas, borderColor: colors.secondary, borderWidth: 1, borderRadius: 6, padding: 8, marginTop: 3 },
  agenticQuery: { color: "#4b5563", fontSize: 11, marginTop: 2 },
  trajPanel: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  trajHint: { fontSize: 11, color: extraColors.subtle, marginTop: 2 },
  trajRow: { flexDirection: "row", justifyContent: "space-between", paddingVertical: 3 },
  trajKey: { fontSize: 12, color: colors.mutedForeground },
  trajVal: { fontSize: 12, color: colors.foreground, fontWeight: "600" },
  trajFail: { fontSize: 11, color: colors.destructive, marginTop: 2 },
  badge: {
    alignSelf: "flex-start", backgroundColor: "#eef2ff", borderColor: "#c7d2fe", borderWidth: 1,
    borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2,
  },
  badgeText: { color: "#4338ca", fontSize: 10, fontWeight: "600" },
  degraded: { backgroundColor: "#fffbeb", borderColor: "#fde68a", borderWidth: 1, borderRadius: 6, padding: 8 },
  degradedTitle: { color: "#92400e", fontSize: 11, fontWeight: "600" },
  degradedLine: { color: extraColors.warning, fontSize: 11, marginTop: 2 },
  citations: { marginTop: 6, borderLeftWidth: 2, borderLeftColor: "#c7d2fe", paddingLeft: 8 },
  citationsHead: { color: "#4f46e5", fontSize: 11 },
  citationsLine: { color: colors.mutedForeground, fontSize: 11, marginTop: 2 },
  undoCard: { backgroundColor: extraColors.white, borderColor: extraColors.hairline, borderWidth: 1, borderRadius: 6, padding: 8, marginTop: 4 },
  undoHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  undoTitle: { color: extraColors.foregroundSoft, fontSize: 12, fontWeight: "600", flexShrink: 1 },
  undoBtn: { borderColor: "#fca5a5", borderWidth: 1, borderRadius: 4, paddingHorizontal: 8, paddingVertical: 3, backgroundColor: "#fef2f2" },
  undoBtnText: { color: colors.destructive, fontSize: 11 },
  undoDetail: { color: colors.mutedForeground, fontSize: 11, marginTop: 3 },
  undoDeadline: { color: extraColors.subtle, fontSize: 10, marginTop: 2 },
  undoErr: { color: colors.destructive, fontSize: 11, marginTop: 3 },
  undoDone: { backgroundColor: colors.secondary, borderRadius: 6, padding: 8, marginTop: 4 },
  undoDoneText: { color: colors.mutedForeground, fontSize: 11 },
  sourcePanel: { marginTop: 6 },
  sourceToggle: { color: colors.mutedForeground, fontSize: 11 },
  sourceBody: { backgroundColor: extraColors.canvas, borderColor: colors.secondary, borderWidth: 1, borderRadius: 6, padding: 8, marginTop: 3 },
  sourceRow: { flexDirection: "row", alignItems: "flex-start", marginTop: 2 },
  sourceMark: { fontSize: 11, width: 14 },
  sourceLabel: { color: colors.mutedForeground, fontSize: 11, width: 88 },
  sourceValue: { color: extraColors.foregroundSoft, fontSize: 11, flex: 1, fontFamily: "monospace" },
});

export { ToolCard, PlanCard, QuestionCard, TodoList, VerdictToolCard, DiffView } from "./aiuiCards";
export type { ToolCardData, PlanData, PlanStepData, QuestionData, DiffData } from "./aiuiCards";
