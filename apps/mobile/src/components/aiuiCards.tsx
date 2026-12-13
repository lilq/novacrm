/** CC6/CC7/CC10 卡片组件（移动端）：从 aiui.tsx 拆出，双端导出集合仍由
 * check_component_parity 机检（aiui.tsx re-export）。 */
import React, { useState } from "react";
import { Pressable, Text, TextInput, View } from "react-native";
import { formatCitationQuote } from "@nova/shared";
import { colors, extraColors } from "../theme/tokens";

// ── CC10 工具卡（与 web ToolCard 同构 props；未知工具走兜底）──────────────────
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

const TOOL_PHASE_MOBILE: Record<ToolCardData["phase"], [string, string]> = {
  call: ["调用中", "#4338ca"],
  result: ["已完成", "#15803d"],
  error: ["失败", "#b91c1c"],
  denied: ["已拒绝", "#b45309"],
};

export function ToolCard({ data }: { data: ToolCardData }) {
  const [open, setOpen] = useState(false);
  const [label, color] = TOOL_PHASE_MOBILE[data.phase] ?? TOOL_PHASE_MOBILE.call;
  return (
    <View testID="tool-card" style={{
      borderWidth: 1, borderColor: data.danger ? "#fcd34d" : colors.secondary,
      backgroundColor: data.danger ? "#fffbeb" : extraColors.white,
      borderRadius: 6, padding: 8, marginTop: 4,
    }}>
      <Pressable onPress={() => setOpen(!open)} style={{ flexDirection: "row", alignItems: "center", flexWrap: "wrap" }}>
        <Text style={{ fontSize: 12, fontWeight: "600", color: colors.foreground }}>{data.title}</Text>
        <Text style={{ fontSize: 10, color: extraColors.subtle, marginLeft: 6 }}>{data.tool_id}</Text>
        <Text style={{ fontSize: 10, color, marginLeft: 6 }}>{label}</Text>
        {data.args.length > 0 ? <Text style={{ fontSize: 10, color: "#4f46e5", marginLeft: "auto" }}>{open ? "收起" : "参数"}</Text> : null}
      </Pressable>
      {open ? data.args.map((a) => (
        <Text key={a.key} style={{ fontSize: 11, color: colors.mutedForeground, marginTop: 2 }}>
          {a.key}：{a.value}
        </Text>
      )) : null}
      {data.preview.kind === "text" ? (
        <Text style={{ fontSize: 11, color: colors.mutedForeground, marginTop: 3 }}>{data.preview.text}</Text>
      ) : null}
      {data.preview.kind === "table" ? (
        <View style={{ marginTop: 3 }}>
          <Text style={{ fontSize: 10, color: extraColors.subtle }}>{data.preview.headers.join(" · ")}</Text>
          {data.preview.rows.map((r, i) => (
            <Text key={i} style={{ fontSize: 11, color: colors.foreground, marginTop: 1 }}>{r.join(" · ")}</Text>
          ))}
        </View>
      ) : null}
      {data.preview.kind === "citations" ? data.preview.items.map((c, i) => (
        <Text key={i} style={{ fontSize: 11, color: colors.mutedForeground, marginTop: 2 }}>
          {formatCitationQuote(c.quote)}{c.title ? ` —— ${c.title}` : ""}
        </Text>
      )) : null}
      {data.phase !== "call" && (data.error_code || data.hint) ? (
        <Text style={{ fontSize: 11, color: colors.destructive, marginTop: 3 }}>
          {data.error_code ? `[${data.error_code}] ` : ""}{data.hint ?? "调用失败"}
        </Text>
      ) : null}
    </View>
  );
}

// ── CC6 任务计划卡 / Todo（与 web 同构）──────────────────────────────────────
export interface PlanStepData { seq: number; title: string; tool_ids: string[]; status: string; evidence_key?: string | null }
export interface PlanData {
  plan_id: string; run_id: string; goal: string; status: string;
  plan: { acceptance?: string; rollback?: string; assumptions?: string[] };
  steps: PlanStepData[];
  execute_run_id?: string | null;
}

const STEP_COLOR: Record<string, [string, string]> = {
  pending: ["待执行", extraColors.subtle],
  in_progress: ["进行中", "#b45309"],
  completed: ["已完成", "#15803d"],
  failed: ["失败", colors.destructive],
};

export function TodoList({ steps }: { steps: PlanStepData[] }) {
  if (!steps?.length) return <Text style={{ fontSize: 11, color: extraColors.subtle }}>计划没有步骤</Text>;
  return (
    <View testID="todo-list" style={{ marginTop: 4 }}>
      {steps.map((step) => {
        const [label, color] = STEP_COLOR[step.status] ?? [step.status, extraColors.subtle];
        return (
          <View key={step.seq} style={{ flexDirection: "row", alignItems: "flex-start", marginTop: 2 }}>
            <Text style={{ fontSize: 10, color: extraColors.subtle, width: 18 }}>{step.seq}</Text>
            <Text style={{ fontSize: 11, color: colors.foreground, flexShrink: 1 }}>{step.title}</Text>
            <Text style={{ fontSize: 10, color, marginLeft: 6 }}>{label}</Text>
          </View>
        );
      })}
    </View>
  );
}

export function PlanCard({ data, onApprove, onReject, busy, error }: {
  data: PlanData; onApprove?: () => void; onReject?: () => void; busy?: boolean; error?: string | null;
}) {
  return (
    <View testID="plan-card" style={{
      borderWidth: 1, borderColor: "#c7d2fe", backgroundColor: "#eef2ff",
      borderRadius: 8, padding: 10, marginTop: 6,
    }}>
      <Text style={{ fontSize: 13, fontWeight: "600", color: colors.foreground }}>任务计划：{data.goal}</Text>
      <Text style={{ fontSize: 10, color: "#4338ca", marginTop: 2 }}>{data.status} · run {data.run_id}</Text>
      <TodoList steps={data.steps} />
      {data.plan.acceptance ? <Text style={{ fontSize: 11, color: colors.mutedForeground, marginTop: 3 }}>验收：{data.plan.acceptance}</Text> : null}
      {data.plan.rollback ? <Text style={{ fontSize: 11, color: colors.mutedForeground, marginTop: 2 }}>回滚：{data.plan.rollback}</Text> : null}
      {(data.plan.assumptions ?? []).length > 0 ? (
        <Text style={{ fontSize: 11, color: "#b45309", marginTop: 2 }}>假设：{(data.plan.assumptions ?? []).join("；")}</Text>
      ) : null}
      {error ? <Text style={{ fontSize: 11, color: colors.destructive, marginTop: 2 }}>{error}</Text> : null}
      {data.status === "pending_approval" && (onApprove || onReject) ? (
        <View style={{ flexDirection: "row", justifyContent: "flex-end", marginTop: 6 }}>
          {onReject ? (
            <Pressable disabled={busy} onPress={onReject} style={{ borderWidth: 1, borderColor: colors.secondary, borderRadius: 4, paddingHorizontal: 10, paddingVertical: 4, marginRight: 6 }}>
              <Text style={{ fontSize: 11, color: colors.foreground }}>拒绝</Text>
            </Pressable>
          ) : null}
          {onApprove ? (
            <Pressable disabled={busy} onPress={onApprove} style={{ backgroundColor: "#15803d", borderRadius: 4, paddingHorizontal: 10, paddingVertical: 4, opacity: busy ? 0.5 : 1 }}>
              <Text style={{ fontSize: 11, color: "#ffffff" }}>批准计划</Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}
      {data.execute_run_id ? <Text style={{ fontSize: 11, color: "#15803d", marginTop: 4 }}>已创建执行 run：{data.execute_run_id}</Text> : null}
    </View>
  );
}

// ── CC7 run 内问答卡（与 web 同构）──────────────────────────────────────────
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
    <View testID="question-card" style={{
      borderWidth: 1, borderColor: "#fcd34d", backgroundColor: "#fffbeb",
      borderRadius: 8, padding: 10, marginTop: 6,
    }}>
      <Text style={{ fontSize: 13, color: colors.foreground }}>❓ {data.question}</Text>
      {data.options.length > 0 ? (
        <View style={{ flexDirection: "row", flexWrap: "wrap", marginTop: 4 }}>
          {data.options.map((option, i) => (
            <Pressable key={i} disabled={busy} onPress={() => onAnswer(option, i)}
              style={{ borderWidth: 1, borderColor: "#fcd34d", backgroundColor: extraColors.white, borderRadius: 4, paddingHorizontal: 8, paddingVertical: 4, marginRight: 6, marginTop: 4 }}>
              <Text style={{ fontSize: 11, color: colors.foreground }}>{option}</Text>
            </Pressable>
          ))}
        </View>
      ) : null}
      {data.allow_free_text ? (
        <View style={{ flexDirection: "row", marginTop: 6 }}>
          <TextInput
            style={{ flex: 1, borderWidth: 1, borderColor: colors.secondary, borderRadius: 4, paddingHorizontal: 8, paddingVertical: 4, fontSize: 11, color: colors.foreground }}
            placeholder="补充说明…" placeholderTextColor={extraColors.subtle}
            value={text} onChangeText={setText}
          />
          <Pressable disabled={busy || !text.trim()} onPress={() => onAnswer(text.trim(), null)}
            style={{ backgroundColor: colors.primary, borderRadius: 4, paddingHorizontal: 10, paddingVertical: 4, marginLeft: 6, opacity: busy || !text.trim() ? 0.5 : 1 }}>
            <Text style={{ fontSize: 11, color: "#ffffff" }}>提交</Text>
          </Pressable>
        </View>
      ) : null}
      <Text style={{ fontSize: 10, color: extraColors.subtle, marginTop: 4 }}>等待 {data.timeout_s}s；超时按降级结束并转人工</Text>
      {error ? <Text style={{ fontSize: 11, color: colors.destructive, marginTop: 2 }}>{error}</Text> : null}
    </View>
  );
}

/** 运行回放里的工具判定卡（待办/工具透明面共用；避免各页面重复拼 phase）。 */
export function VerdictToolCard({ toolId, verdict }: { toolId: string; verdict: string }) {
  const phase: "denied" | "error" | "result" =
    ["rejected", "denied"].includes(verdict) ? "denied"
      : verdict === "failed" ? "error" : "result";
  return (
    <ToolCard data={{
      tool_id: toolId, title: toolId, phase, args: [],
      preview: { kind: "text", text: `判定=${verdict}` },
      danger: phase === "denied",
      error_code: phase === "result" ? null : "TOOL.DENIED",
      hint: phase === "result" ? null : "治理拒绝是正确行为，不会重试",
    }} />
  );
}

// ── CC11 草稿逐词 diff（与 web 同构）────────────────────────────────────────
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
  if (!data.hunks.length) return <Text style={{ fontSize: 11, color: extraColors.subtle }}>两版文本一致，无需逐词审阅</Text>;
  const rejectedSet = new Set(rejected);
  return (
    <View testID="diff-view">
      <Text style={{ fontSize: 11, color: colors.mutedForeground, marginBottom: 4 }}>
        共 {data.hunks.length} 处差异 · 相似度 {(data.stats.similarity * 100).toFixed(1)}% · 已拒绝 {rejected.length} 处
      </Text>
      {data.hunks.map((h) => {
        const rejectedHunk = rejectedSet.has(h.id);
        return (
          <View key={h.id} style={{
            borderWidth: 1, borderColor: rejectedHunk ? extraColors.hairline : "#c7d2fe",
            backgroundColor: rejectedHunk ? colors.secondary : "#eef2ff",
            borderRadius: 6, padding: 8, marginTop: 4,
          }}>
            <View style={{ flexDirection: "row", alignItems: "center" }}>
              <Text style={{ fontSize: 10, color: extraColors.subtle }}>#{h.id} · {h.op}</Text>
              <Pressable disabled={busy || !onToggle} onPress={() => onToggle?.(h.id)} style={{ marginLeft: "auto" }}>
                <Text style={{ fontSize: 11, color: "#4f46e5" }}>{rejectedHunk ? "恢复采纳" : "拒绝此段"}</Text>
              </Pressable>
            </View>
            {h.context_before ? <Text style={{ fontSize: 10, color: extraColors.subtle, marginTop: 2 }}>…{h.context_before}</Text> : null}
            <Text style={{ fontSize: 11, color: colors.destructive, textDecorationLine: "line-through", marginTop: 2 }}>{h.old_text || "（无）"}</Text>
            <Text style={{ fontSize: 11, color: rejectedHunk ? extraColors.subtle : extraColors.success, marginTop: 2 }}>{h.new_text || "（删除）"}</Text>
            {h.context_after ? <Text style={{ fontSize: 10, color: extraColors.subtle, marginTop: 2 }}>{h.context_after}…</Text> : null}
          </View>
        );
      })}
    </View>
  );
}
