/** CC6/CC7/CC10 卡片组件（ToolCard/PlanCard/QuestionCard/TodoList）：从 aiui.tsx 拆出，
 * 双端导出集合与使用点仍由 check_component_parity 机检（aiui.tsx re-export）。 */
import { Button, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { formatCitationQuote } from "@nova/shared";
import { useState } from "react";

// ── CC10 工具呈现契约（ToolSpec.ui 驱动；PC/App 同构 props）─────────────────
export interface ToolCardData {
  tool_id: string;
  title: string;
  icon?: string;
  phase: "call" | "result" | "error" | "denied";
  args: { key: string; value: string }[];
  preview:
    | { kind: "text"; text: string }
    | { kind: "table"; headers: string[]; rows: string[][] }
    | { kind: "citations"; items: { title: string; quote: string }[] }
    | { kind: "diff"; operations: unknown[] }
    | { kind: "none" };
  danger?: boolean;
  error_code?: string | null;
  hint?: string | null;
}

const TOOL_PHASE_LABEL: Record<ToolCardData["phase"], [string, string]> = {
  call: ["调用中", "bg-blue-50 text-primary"],
  result: ["已完成", "bg-green-100 text-green-700"],
  error: ["失败", "bg-red-100 text-red-700"],
  denied: ["已拒绝", "bg-amber-100 text-amber-700"],
};

/** 工具卡：标题/参数摘要/结果预览/错误与拒绝原因（未知工具走兜底，不改前端）。 */
export function ToolCard({ data }: { data: ToolCardData }) {
  const [open, setOpen] = useState(false);
  const [label, tone] = TOOL_PHASE_LABEL[data.phase] ?? TOOL_PHASE_LABEL.call;
  return (
    <div data-testid="tool-card" data-tool-id={data.tool_id}
      className={`rounded border px-2.5 py-2 text-xs space-y-1 ${data.danger ? "border-amber-300 bg-amber-50/40" : "border-border bg-background"}`}>
      <div className="flex items-center gap-2 flex-wrap">
        <span className="font-medium text-foreground">{data.title}</span>
        <span className="font-mono text-[10px] text-gray-400">{data.tool_id}</span>
        <span className={`rounded px-1.5 py-0.5 ${tone}`}>{label}</span>
        {data.args.length > 0 && (
          <Button variant="link" className="text-[11px] ml-auto" onClick={() => setOpen(!open)}>
            {open ? "收起参数" : "查看参数"}
          </Button>
        )}
      </div>
      {open && (
        <div className="space-y-0.5">
          {data.args.map((a) => (
            <div key={a.key} className="flex gap-2">
              <span className="text-muted-foreground shrink-0">{a.key}</span>
              <span className="font-mono break-all">{a.value}</span>
            </div>
          ))}
        </div>
      )}
      {data.preview.kind === "text" && <div className="text-muted-foreground whitespace-pre-wrap break-all">{data.preview.text}</div>}
      {data.preview.kind === "table" && (
        <Table className="w-full text-[11px]">
          <TableHeader><TableRow>{data.preview.headers.map((h) => <TableHead key={h} className="text-left">{h}</TableHead>)}</TableRow></TableHeader>
          <TableBody>{data.preview.rows.map((r, i) => <TableRow key={i}>{r.map((c, j) => <TableCell key={j}>{c}</TableCell>)}</TableRow>)}</TableBody>
        </Table>
      )}
      {data.preview.kind === "citations" && (
        <div className="space-y-0.5">
          {data.preview.items.map((c, i) => (
            <div key={i} className="text-muted-foreground">{formatCitationQuote(c.quote)}{c.title ? ` —— ${c.title}` : ""}</div>
          ))}
        </div>
      )}
      {data.phase !== "call" && (data.error_code || data.hint) && (
        <div className="text-[11px] text-destructive">
          {data.error_code ? `[${data.error_code}] ` : ""}{data.hint ?? "调用失败"}
        </div>
      )}
    </div>
  );
}

// ── CC6 任务计划卡 / Todo ───────────────────────────────────────────────────
export interface PlanStepData { seq: number; title: string; tool_ids: string[]; status: string; evidence_key?: string | null }
export interface PlanData {
  plan_id: string; run_id: string; goal: string; status: string;
  plan: { acceptance?: string; rollback?: string; assumptions?: string[] };
  steps: PlanStepData[];
  execute_run_id?: string | null;
}

const STEP_LABEL: Record<string, [string, string]> = {
  pending: ["待执行", "text-gray-400"],
  in_progress: ["进行中", "text-amber-700"],
  completed: ["已完成", "text-green-700"],
  failed: ["失败", "text-destructive"],
};

export function TodoList({ steps }: { steps: PlanStepData[] }) {
  if (!steps?.length) return <div className="text-xs text-gray-400">计划没有步骤</div>;
  return (
    <ol data-testid="todo-list" className="space-y-1">
      {steps.map((s) => {
        const [label, tone] = STEP_LABEL[s.status] ?? [s.status, "text-gray-400"];
        return (
          <li key={s.seq} className="flex items-start gap-2 text-xs">
            <span className="font-mono text-[10px] text-gray-400 w-5 text-right">{s.seq}</span>
            <span className="text-foreground">{s.title}</span>
            <span className={`${tone}`}>{label}</span>
            <span className="text-gray-400 font-mono text-[10px]">{s.tool_ids.join("、")}</span>
          </li>
        );
      })}
    </ol>
  );
}

export function PlanCard({ data, onApprove, onReject, busy, error }: {
  data: PlanData; onApprove?: () => void; onReject?: () => void; busy?: boolean; error?: string | null;
}) {
  return (
    <div data-testid="plan-card" data-plan-id={data.plan_id} className="rounded-lg border border-indigo-200 bg-indigo-50/30 p-3 text-sm space-y-2">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="font-medium text-foreground">任务计划：{data.goal}</span>
        <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[11px] text-indigo-700">{data.status}</span>
        <span className="font-mono text-[10px] text-gray-400 ml-auto">run {data.run_id}</span>
      </div>
      <TodoList steps={data.steps} />
      {data.plan.acceptance && <div className="text-xs text-muted-foreground">验收：{data.plan.acceptance}</div>}
      {data.plan.rollback && <div className="text-xs text-muted-foreground">回滚：{data.plan.rollback}</div>}
      {(data.plan.assumptions ?? []).length > 0 && (
        <div className="text-xs text-amber-800">假设：{(data.plan.assumptions ?? []).join("；")}</div>
      )}
      {error && <div className="text-xs text-destructive">{error}</div>}
      {data.status === "pending_approval" && (onApprove || onReject) && (
        <div className="flex gap-2 justify-end">
          {onReject && <Button className="rounded border px-3 py-1.5 text-xs" disabled={busy} onClick={onReject}>拒绝</Button>}
          {onApprove && <Button className="rounded bg-green-600 px-3 py-1.5 text-xs text-white disabled:opacity-50" disabled={busy} onClick={onApprove}>批准计划</Button>}
        </div>
      )}
      {data.execute_run_id && <div className="text-xs text-green-700">已创建执行 run：{data.execute_run_id}（写操作仍逐笔确认）</div>}
    </div>
  );
}

// ── CC7 run 内问答卡 ────────────────────────────────────────────────────────
export interface QuestionData {
  question: string; options: string[]; allow_free_text: boolean; timeout_s: number;
  deadline?: string | null;
}

export function QuestionCard({ data, onAnswer, busy, error }: {
  data: QuestionData;
  onAnswer: (answer: string, optionIndex: number | null) => void;
  busy?: boolean; error?: string | null;
}) {
  const [text, setText] = useState("");
  return (
    <div data-testid="question-card" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm space-y-2">
      <div className="text-foreground">❓ {data.question}</div>
      {data.options.length > 0 && (
        <div className="flex gap-2 flex-wrap">
          {data.options.map((o, i) => (
            <Button key={i} className="rounded border bg-background px-3 py-1.5 text-xs" disabled={busy}
              onClick={() => onAnswer(o, i)}>{o}</Button>
          ))}
        </div>
      )}
      {data.allow_free_text && (
        <div className="flex gap-2">
          <Input className="flex-1 rounded border px-2 py-1.5 text-xs" placeholder="补充说明…"
            value={text} onChange={(e) => setText(e.target.value)} />
          <Button className="rounded bg-primary px-3 py-1.5 text-xs text-white disabled:opacity-50"
            disabled={busy || !text.trim()} onClick={() => onAnswer(text.trim(), null)}>提交</Button>
        </div>
      )}
      <div className="text-[10px] text-muted-foreground">等待 {data.timeout_s}s；超时按降级结束并转人工</div>
      {error && <div className="text-xs text-destructive">{error}</div>}
    </div>
  );
}

// ── CC11 草稿逐词 diff（共享组件；hunk 级采纳/拒绝）──────────────────────────
export interface DiffHunk {
  id: number; op: string; old_text: string; new_text: string;
  context_before?: string; context_after?: string;
}
export interface DiffData {
  hunks: DiffHunk[];
  stats: { hunks: number; similarity: number; edit_distance: number; equal_tokens: number };
}

export function DiffView({ data, rejected, onToggle, busy }: {
  data: DiffData;
  rejected: number[];
  onToggle?: (id: number) => void;
  busy?: boolean;
}) {
  if (!data.hunks.length) return <div className="text-xs text-gray-400">两版文本一致，无需逐词审阅</div>;
  const rejectedSet = new Set(rejected);
  return (
    <div data-testid="diff-view" className="space-y-2">
      <div className="text-xs text-muted-foreground">
        共 {data.hunks.length} 处差异 · 相似度 {(data.stats.similarity * 100).toFixed(1)}% · 已拒绝 {rejected.length} 处
      </div>
      {data.hunks.map((h) => {
        const rejectedHunk = rejectedSet.has(h.id);
        return (
          <div key={h.id} className={`rounded border px-2.5 py-2 text-xs ${rejectedHunk ? "border-border bg-secondary" : "border-indigo-200 bg-indigo-50/30"}`}>
            <div className="flex items-center gap-2">
              <span className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[10px]">#{h.id} · {h.op}</span>
              {h.context_before ? <span className="text-gray-400">…{h.context_before}</span> : null}
              <Button variant="link" className="text-[11px] ml-auto" disabled={busy || !onToggle}
                onClick={() => onToggle?.(h.id)}>{rejectedHunk ? "恢复采纳" : "拒绝此段"}</Button>
            </div>
            <div className="mt-1 space-y-0.5">
              <div className="text-red-700 line-through break-all">{h.old_text || "（无）"}</div>
              <div className={`break-all ${rejectedHunk ? "text-gray-400" : "text-green-700"}`}>{h.new_text || "（删除）"}</div>
            </div>
            {h.context_after ? <div className="text-gray-400 mt-0.5">{h.context_after}…</div> : null}
          </div>
        );
      })}
    </div>
  );
}
