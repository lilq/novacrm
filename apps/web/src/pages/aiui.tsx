/** 共享 AI 组件（C-R10）：AI 标识 / 降级提示 / 可撤销卡 / 引用与来源面板——双端 1:1 的 web 侧实现。
 * 口径（设计 v2.2 §6.9）：AI 生成内容 100% 带显式标识（不可自助关闭）；降级显式说明原因；
 * 可撤销卡 = 72h（24h–7d 租户配置）撤销窗口内的 L1 动作。 */
import { Button, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import {
  AI_BADGE_TEXT, formatCitationQuote, formatCitationSource, formatPercent, formatScore,
  normalizeDegradeReason, formatUndoDeadline,
} from "@nova/shared";
import { useState } from "react";

/** 「AI 生成」显式标识（§6.9 /〔R83〕：显式默认开且租户不可自助关闭——组件不提供关闭口）。 */
export function AiBadge({ className = "" }: { className?: string }) {
  return (
    <span
      data-ai-generated="true"
      className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[11px] font-medium bg-indigo-50 text-indigo-700 border border-indigo-200 ${className}`}
      title="本内容由 AI 生成（人工智能生成合成内容标识办法）"
    >
      {AI_BADGE_TEXT}
    </span>
  );
}

/** 降级提示（ADR-033：不静默——说明原因并展示规则/模板结果仍在）。 */
export function DegradedNotice({ reason, fallbackNote }: { reason?: string | null; fallbackNote?: string }) {
  const why = normalizeDegradeReason(reason);
  const note = normalizeDegradeReason(fallbackNote);
  if (!why && !note) return null;
  return (
    <div data-degraded="true" className="flex items-start gap-2 px-3 py-2 rounded bg-amber-50 border border-amber-200 text-amber-800 text-xs">
      <span>⚠</span>
      <div>
        <div className="font-medium">AI 能力降级——以下为规则/模板结果，非模型产出</div>
        {why && <div className="mt-0.5 opacity-80">原因：{why}</div>}
        {note && <div className="mt-0.5 opacity-80">{note}</div>}
      </div>
    </div>
  );
}

/** 可撤销卡（L1 自动动作的 72h 撤销窗口；撤销走 POST /ai/gov/actions/{id}/undo）。 */
export function UndoCard({
  actionId, title, detail, deadline, onUndone,
}: { actionId: string; title: string; detail?: string; deadline?: string; onUndone?: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const undo = async () => {
    setBusy(true);
    setErr("");
    try {
      const { api } = await import("@/api/client");
      await api.post(`/ai/gov/actions/${actionId}/undo`, { confirm: true });
      onUndone?.();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "撤销失败");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div data-undo-card={actionId} className="px-3 py-2 rounded border border-border bg-background text-xs">
      <div className="flex items-center justify-between gap-2">
        <div className="font-medium text-foreground">{title}</div>
        <Button onClick={undo} disabled={busy} className="px-2 py-1 rounded border border-destructive/40 text-destructive hover:bg-red-50 disabled:opacity-50">
          {busy ? "撤销中…" : "撤销"}
        </Button>
      </div>
      {detail && <div className="mt-1 text-muted-foreground">{detail}</div>}
      {formatUndoDeadline(deadline) && <div className="mt-0.5 text-gray-400">撤销窗口截止：{formatUndoDeadline(deadline)}</div>}
      {err && <div className="mt-1 text-destructive">{err}</div>}
    </div>
  );
}

/** 引用 chips（逐字回指的 citations——点开看来源全文）。 */
export function CitationChips({ citations }: { citations: { quote?: string; source?: string; title?: string }[] }) {
  const [open, setOpen] = useState(false);
  if (!citations?.length) return null;
  return (
    <div data-citations className="mt-2 text-xs">
      <Button onClick={() => setOpen(!open)} className="text-indigo-600 hover:underline">
        引用来源（{citations.length}）{open ? "▲" : "▼"}
      </Button>
      {open && (
        <ul className="mt-1 space-y-1 border-l-2 border-indigo-200 pl-2">
          {citations.map((c, i) => (
            <li key={i} className="text-muted-foreground">
              {formatCitationQuote(c.quote)}
              {formatCitationSource(c) && <span className="text-gray-400"> —— {formatCitationSource(c)}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** AG-UI 生成式 UI 渲染器（V3-P1-3）：只渲染白名单组件与纯数据 props。 */
export interface UiComponentSpec {
  type?: string;
  component: string;
  props: Record<string, unknown>;
}

export function AiUiRenderer({ components }: { components?: UiComponentSpec[] | null }) {
  if (!components?.length) return null;
  const str = (v: unknown) => (v == null ? "" : String(v));
  return (
    <div data-testid="ai-ui-renderer" className="space-y-2">
      {components.map((c, idx) => {
        const p = c.props || {};
        if (c.component === "suggestion") {
          return (
            <div key={idx} className="rounded border border-indigo-100 bg-indigo-50/40 p-2 text-sm">
              <div className="font-medium">{str(p.title)}</div>
              {p.conclusion != null && <div className="text-foreground mt-1">{str(p.conclusion)}</div>}
              {p.next_step != null && <div className="text-indigo-600 text-xs mt-1">下一步：{str(p.next_step)}</div>}
            </div>
          );
        }
        if (c.component === "plan") {
          return (
            <div key={idx} className="rounded border border-amber-200 bg-amber-50/50 p-2 text-sm">
              <div className="font-medium">待确认：{str(p.op)}</div>
              <pre className="text-xs mt-1 overflow-auto max-h-32">{JSON.stringify(p.diff ?? {}, null, 2)}</pre>
            </div>
          );
        }
        if (c.component === "table") {
          const headers = Array.isArray(p.headers) ? (p.headers as unknown[]) : [];
          const rows = Array.isArray(p.rows) ? (p.rows as unknown[][]) : [];
          return (
            <div key={idx} className="overflow-auto rounded border">
              <Table className="w-full text-xs">
                <TableHeader><TableRow>{headers.map((h, i) => <TableHead key={i} className="p-1 border-b text-left">{str(h)}</TableHead>)}</TableRow></TableHeader>
                <TableBody>{rows.map((row, ri) => (
                  <TableRow key={ri}>{(Array.isArray(row) ? row : []).map((v, ci) => <TableCell key={ci} className="p-1 border-b">{str(v)}</TableCell>)}</TableRow>
                ))}</TableBody>
              </Table>
            </div>
          );
        }
        if (c.component === "form") {
          const fields = Array.isArray(p.fields) ? (p.fields as Record<string, unknown>[]) : [];
          return (
            <div key={idx} className="rounded border border-border p-2 text-sm">
              {fields.map((f, i) => (
                <div key={i} className="text-xs text-muted-foreground">{str(f.label || f.name)}{f.required ? " *" : ""}</div>
              ))}
            </div>
          );
        }
        if (c.component === "citations") {
          const items = Array.isArray(p.items) ? (p.items as Record<string, unknown>[]) : [];
          return (
            <div key={idx} className="text-xs text-muted-foreground">
              {items.map((it, i) => <div key={i}>「{str(it.quote).slice(0, 80)}」{it.title ? ` —— ${str(it.title)}` : ""}</div>)}
            </div>
          );
        }
        if (c.component === "timeline") {
          const items = Array.isArray(p.items) ? (p.items as Record<string, unknown>[]) : [];
          return (
            <div key={idx} className="text-xs">
              {items.map((it, i) => <div key={i} className="border-l-2 border-indigo-200 pl-2 py-0.5">
                <span className="text-gray-400">{str(it.time)}</span> {str(it.title)} {it.detail ? `· ${str(it.detail)}` : ""}
              </div>)}
            </div>
          );
        }
        return null;
      })}
    </div>
  );
}

/** 记忆关系时间线（V3-P1-2：PC/APP 1:1）。 */
export interface RelationEdge {
  id?: string; from_type: string; from_id: string; relation: string;
  to_type: string; to_id: string; valid_from?: string | null; valid_to?: string | null;
  confidence?: number | null;
}
export function RelationTimeline({ edges }: { edges?: RelationEdge[] | null }) {
  if (!edges?.length) return <div className="text-xs text-gray-400">暂无关系</div>;
  return (
    <div data-testid="relation-timeline" className="space-y-1 text-xs">
      {edges.map((e, i) => (
        <div key={e.id || i} className="rounded border border-border bg-secondary p-2">
          <span className="text-foreground">{e.from_type}:{e.from_id}</span>
          <span className="mx-1 text-indigo-600">--{e.relation}--&gt;</span>
          <span className="text-foreground">{e.to_type}:{e.to_id}</span>
          {(e.valid_from || e.valid_to) && (
            <span className="text-gray-400 ml-2">有效：{e.valid_from?.slice(0, 10) ?? "—"} ~ {e.valid_to?.slice(0, 10) ?? "至今"}</span>
          )}
        </div>
      ))}
    </div>
  );
}

/** 语义层血缘卡（V3-P1-5：指标/维度/术语/依赖视图）。 */
export interface LineageData {
  metric: { name?: string; view?: string; column?: string; formula_sql?: string | null };
  dimensions: { name?: string; column?: string }[];
  terms: { name?: string; synonyms?: string[] }[];
  views: string[];
}
export function MetricLineage({ data }: { data?: LineageData | null }) {
  if (!data) return null;
  return (
    <div data-testid="metric-lineage" className="text-xs space-y-1">
      <div className="font-medium text-foreground">{data.metric.name}（{data.metric.view}.{data.metric.column}）</div>
      {data.metric.formula_sql && <div className="font-mono text-muted-foreground">{data.metric.formula_sql}</div>}
      <div className="text-muted-foreground">维度：{data.dimensions.map((d) => d.name).filter(Boolean).join("、") || "—"}</div>
      <div className="text-muted-foreground">术语：{data.terms.map((t) => `${t.name}(${(t.synonyms || []).join("/")})`).join("、") || "—"}</div>
      <div className="text-gray-400">依赖视图：{data.views.join("、") || "—"}</div>
    </div>
  );
}

/** 成本面板（V3-P2-3：按模型/路由/日聚合）。 */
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
    <div data-testid="cost-panel" className="text-sm space-y-2">
      <div className="text-xs text-gray-400">近 {data.window_days} 天 · 调用 {data.total.calls} 次 · 成本 {data.total.cost} 单位 · tokens {data.total.tokens_in}/{data.total.tokens_out}</div>
      <Table className="w-full text-xs">
        <TableHeader><TableRow className="text-gray-400"><TableHead className="text-left">模型</TableHead><TableHead>调用</TableHead><TableHead>成本</TableHead><TableHead>tokens</TableHead></TableRow></TableHeader>
        <TableBody>{data.by_model.slice(0, 6).map((m) => (
          <TableRow key={m.model}><TableCell>{m.model}</TableCell><TableCell className="text-center">{m.calls}</TableCell><TableCell className="text-center">{m.cost}</TableCell><TableCell className="text-center">{m.tokens_in + m.tokens_out}</TableCell></TableRow>
        ))}</TableBody>
      </Table>
      {data.note && <div className="text-xs text-gray-400">{data.note}</div>}
    </div>
  );
}

/** AI 调查依据（V3-P0-2：记忆/知识工具与来源，置信度前后对比——与 APP 1:1）。 */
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
    <div data-testid="ai-evidence-panel" className="mt-2 text-xs text-muted-foreground">
      <Button onClick={() => setOpen(!open)} className="text-indigo-600 hover:underline">
         AI 调查依据（{sources.length} 条）{open ? "▲" : "▼"}
      </Button>
      {open && (
        <div className="mt-1 space-y-1 rounded border border-border bg-secondary p-2">
          <div className="text-gray-400">
            第 {investigation.rounds ?? 1} 轮 · 置信度 {conf(investigation.confidence_before)} → {conf(investigation.confidence_after)}
            {investigation.used === "second" ? "（采信复评）" : "（保留首轮）"}
          </div>
          {tools.map((t, i) => (
            <div key={i} className={t.ok === false ? "text-destructive" : "text-muted-foreground"}>
              {t.ok === false ? "✕" : "✓"} {t.tool} · {t.n ?? 0} 条
            </div>
          ))}
          {sources.map((s, i) => (
            <div key={i} className="text-muted-foreground">
              · {s.kind}{s.doc_id != null ? ` #${s.doc_id}` : ""}{s.seq != null ? ` chunk ${s.seq}` : ""}{s.id ? ` ${s.id}` : ""}
            </div>
          ))}
          {investigation.degraded && <div className="text-amber-600">调查降级：{investigation.reason ?? "证据不足"}</div>}
        </div>
      )}
    </div>
  );
}

/** Agentic RAG 检索轨迹（V3-P0-1：轮数/子查询/充分性——与 APP 1:1）。 */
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
    <div data-testid="agentic-trace" className="text-xs text-muted-foreground">
      <Button onClick={() => setOpen(!open)} className="text-indigo-600 hover:underline">
        检索过程（{trace.rounds} 轮 · {queries.length} 次查询）{open ? "▲" : "▼"}
      </Button>
      {open && (
        <div className="mt-1 rounded border border-border bg-secondary p-2 space-y-1">
          {trace.spaces && trace.spaces.length > 0 && (
            <div className="text-gray-400">空间：{trace.spaces.join(" / ")}</div>
          )}
          <ul className="list-disc pl-4 text-muted-foreground">
            {queries.map((q, i) => <li key={i}>{q}</li>)}
          </ul>
          {trace.sufficiency && (
            <div className={trace.sufficiency.passed ? "text-green-600" : "text-amber-600"}>
              充分性：{trace.sufficiency.passed ? "通过" : "未通过"}——{trace.sufficiency.reason}
            </div>
          )}
          {(trace.graph?.neighbors?.length ?? 0) > 0 && (
            <div className="text-muted-foreground">
              关系图邻居：{trace.graph!.neighbors!.map((n) => `${n.entity}(${n.relation})`).join("、")}
            </div>
          )}
          {trace.trace_id && <div className="text-muted-foreground">trace：{trace.trace_id}</div>}
        </div>
      )}
    </div>
  );
}

/** 轨迹质量面板（V3-P0-4：运行轮数/工具成功率/降级/证据覆盖——PC 与 APP 1:1）。 */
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
    <div data-testid="trajectory-panel" className="text-sm">
      <div className="text-xs text-gray-400 mb-2">近 {data.window_days} 天 · 轨迹来自 agent_runs.tool_calls</div>
      <Table className="w-full text-sm">
        <TableBody>
          {rows.map(([k, v]) => (
            <TableRow key={k}>
              <TableCell className="py-1 text-muted-foreground w-40">{k}</TableCell>
              <TableCell className="py-1 font-medium">{v}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {data.top_failures.length > 0 && (
        <div className="mt-2">
          <div className="text-xs text-gray-400 mb-1">Top 失败</div>
          <ul className="text-xs text-destructive space-y-0.5">
            {data.top_failures.map((f, i) => (
              <li key={i}>{f.skill || "—"}：{f.error}（{f.n} 次）</li>
            ))}
          </ul>
        </div>
      )}
      {data.note && <div className="mt-2 text-xs text-gray-400">{data.note}</div>}
    </div>
  );
}

/** 来源面板（问数/画像的证据面：审计三件 SMQ+SQL+guard 或事实包键）。 */
export function SourcePanel({ rows }: { rows: { label: string; value: string; ok?: boolean }[] }) {
  const [open, setOpen] = useState(false);
  if (!rows?.length) return null;
  return (
    <div data-source-panel className="mt-2 text-xs">
      <Button onClick={() => setOpen(!open)} className="text-muted-foreground hover:underline">
        来源与判定（{rows.length}）{open ? "▲" : "▼"}
      </Button>
      {open && (
        <div className="mt-1 space-y-1 rounded bg-secondary border border-border p-2">
          {rows.map((r, i) => (
            <div key={i} className="flex items-start gap-2">
              <span className={r.ok === false ? "text-destructive" : r.ok ? "text-green-600" : "text-gray-400"}>
                {r.ok === false ? "✕" : r.ok ? "✓" : "·"}
              </span>
              <span className="text-muted-foreground shrink-0">{r.label}</span>
              <span className="text-foreground break-all font-mono">{r.value.slice(0, 160)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export { ToolCard, PlanCard, QuestionCard, TodoList, DiffView } from "./aiui_cards";
export type { ToolCardData, PlanData, PlanStepData, QuestionData, DiffData } from "./aiui_cards";
