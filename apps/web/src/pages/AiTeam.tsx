/** P41 数字员工名册 / P41+ 工具透明面 / P42 Agent 运行记录（tool_calls 可回放）/ P43 提案记录 / P45 AI 用量。
 * I4 补齐：P43 提案列表（跨会话找回未处理提案，可直接确认/拒绝）；P42 行展开显示 effect_declared/decided 双记。 */
import { Button, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";
import { ToolCard } from "./aiui";
import { AiPlanPanel } from "./AiPlanPanel";
import { AiEcosystemPanel } from "@/components/AiEcosystemPanel";

interface Agent { id: string; name: string; status: string; skills?: string[]; tools?: string[]; endpoint?: string }
interface ToolSpec { id: string; description: string; effect: string; timeout_ms: number; required_permission: string; available_to_me: boolean }
interface ToolCall { tool_id: string; verdict: string; effect_declared?: string; effect_decided?: string; reason?: string; args_hash?: string }
interface Run {
  id: string; agent_id: string; skill: string; skill_version: string; status: number;
  trigger: string; queue_class: string; turns: number;
  tool_calls: ToolCall[] | null; degraded: boolean; degrade_reason: string | null; error: string | null;
  tokens_in: number; tokens_out: number; model: string; endpoint_id: string | null;
  latency_ms: number; first_token_ms: number; time: string;
}
interface AiAction {
  id: string; kind: string; status: string;
  diff: { tool_call?: { tool_id: string; args: Record<string, unknown> }; create_lead?: Record<string, unknown> } | null;
  evidence: Record<string, unknown> | null;
  proposed_by: number; confirmed_by: number | null; time: string;
}
interface PlanRow {
  id: string; agent_id: string; op: string; status: string;
  diff: { tool_call?: { tool_id: string; args: Record<string, unknown> } };
  reason: string | null; error: string | null; proposed_name: string | null;
  confirmed_by: string | null; expires_at: string; executed_at: string | null; time: string;
}
interface AutoAction { id: string; tool_id: string | null; status: string; args: Record<string, unknown> | null; undo_payload: Record<string, unknown> | null; time: string }
interface PlansResp { plans: PlanRow[]; auto_actions: AutoAction[] }
const PLAN_STATUS: Record<string, [string, string]> = {
  pending: ["待确认", "bg-amber-100 text-amber-700"], executed: ["已执行", "bg-green-100 text-green-700"],
  execution_failed: ["执行失败", "bg-red-100 text-red-700"], rejected: ["已拒绝", "bg-secondary text-muted-foreground"],
  expired: ["已过期", "bg-secondary text-gray-400"], stale: ["已失效", "bg-orange-100 text-orange-700"],
  accepted: ["已接受", "bg-blue-100 text-blue-700"],
}
const ACTION_STATUS: Record<string, [string, string]> = {
  auto_applied: ["自动执行", "bg-blue-100 text-blue-700"], undone: ["已撤销", "bg-secondary text-muted-foreground"],
}
interface Usage { day: string; calls: number; tokens_in: number; tokens_out: number }

// ADR-056/M6：因果瀑布数据面（GET /ai/gov/runs/{id}/trace）
interface TraceSpan { seq: number; kind: string; ts: string | null; duration_ms: number | null; run_id: number; payload: Record<string, unknown>; children: TraceSpan[] }
interface TraceResp {
  view: { status: string; resume_count: number; event_count: number; degraded: boolean; suspend_reason: string | null };
  trace: { span_count: number; spans: TraceSpan[] };
}

const KIND_LABEL: Record<string, string> = {
  RUN_STARTED: "运行开始", RUN_COMPLETED: "运行完成", RUN_FAILED: "运行失败",
  RUN_INTERRUPTED: "挂起（等人）", RUN_RESUMED: "恢复执行", INTENT_CLASSIFIED: "意图分类",
  INTENT_VERIFIED: "意图裁决", PROPOSAL_CREATED: "提案产出", TOOL_CALLED: "工具调用",
  TOOL_RESULT: "工具结果", PLAN_LIFECYCLE: "Plan 流转", DELEGATION: "委派",
  ARTIFACT_WRITTEN: "产物落盘", EVAL_VERDICT: "结果验收", STATE_DELTA: "状态变更",
};

function TraceSpanRow({ span, depth }: { span: TraceSpan; depth: number }) {
  return (
    <div className="flex items-center gap-2 py-0.5" style={{ paddingLeft: depth * 16 }}>
      <span className="font-mono text-[10px] text-gray-400 w-8 text-right">{span.seq}</span>
      <span className={`text-[11px] rounded px-1.5 py-0.5 ${span.kind === "RUN_FAILED" ? "bg-red-100 text-red-700" : span.kind === "RUN_COMPLETED" ? "bg-green-100 text-green-700" : span.kind === "RUN_RESUMED" || span.kind === "RUN_INTERRUPTED" ? "bg-amber-100 text-amber-700" : "bg-secondary text-muted-foreground"}`}>
        {KIND_LABEL[span.kind] ?? span.kind}
      </span>
      <span className="font-mono text-[10px] text-gray-400 truncate max-w-[420px]" title={JSON.stringify(span.payload)}>
        {Object.entries(span.payload).filter(([k]) => ["tool_id", "outcome", "to", "op", "verdict", "reason", "plan_id", "classify_mode", "resumed_by"].includes(k)).map(([k, v]) => `${k}=${v}`).join(" · ") || "-"}
      </span>
      {span.duration_ms != null && <span className="text-[10px] text-gray-400 whitespace-nowrap">+{span.duration_ms}ms</span>}
      {span.children.map((c) => <TraceSpanRow key={`${span.seq}-${c.seq}`} span={c} depth={depth + 1} />)}
    </div>
  );
}


const STATUS_RUN: Record<number, string> = { 0: "运行中", 1: "成功", 2: "失败" };

export default function AiTeam() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<"agents" | "tools" | "runs" | "proposals" | "plans" | "ecosystem" | "usage">("agents");
  const [openRun, setOpenRun] = useState<string | null>(null);
  const [traceRun, setTraceRun] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const agents = useQuery({ queryKey: ["ai-agents"], queryFn: () => api.get<Agent[]>("/ai/agents"), enabled: tab === "agents" });
  const tools = useQuery({ queryKey: ["ai-tools"], queryFn: () => api.get<ToolSpec[]>("/ai/tools"), enabled: tab === "tools" });
  const runs = useQuery({ queryKey: ["ai-runs"], queryFn: () => api.get<Run[]>("/ai/runs"), enabled: tab === "runs" });
  const proposals = useQuery({ queryKey: ["gov-plans"], queryFn: () => api.get<PlansResp>("/ai/gov/plans"), enabled: tab === "proposals" });
  const legacyCards = useQuery({ queryKey: ["ai-actions"], queryFn: () => api.get<AiAction[]>("/ai/actions"), enabled: tab === "proposals" });
  const usage = useQuery({ queryKey: ["ai-usage"], queryFn: () => api.get<Usage[]>("/ai/usage"), enabled: tab === "usage" });
  // ADR-056/M6：因果瀑布——ai_run_events 的 1:1 投影（404 = 无事件流，如实提示不伪造）
  const trace = useQuery({
    queryKey: ["ai-run-trace", traceRun],
    queryFn: () => api.get<TraceResp>(`/ai/gov/runs/${traceRun}/trace`),
    enabled: traceRun !== null,
  });
  const decidePlan = useMutation({
    mutationFn: ({ id, action }: { id: string; action: string }) =>
      api.post<{ status: string }>(`/ai/gov/plans/${id}/${action}`, { note: null }),
    onSuccess: () => { setMsg(null); void qc.invalidateQueries({ queryKey: ["gov-plans"] }); void qc.invalidateQueries({ queryKey: ["tasks"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "操作失败"),
  });
  const undoAuto = useMutation({
    mutationFn: (id: string) => api.post(`/ai/gov/actions/${id}/undo`, { confirm: true }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["gov-plans"] }); void qc.invalidateQueries({ queryKey: ["tasks"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "撤销失败"),
  });
  const decide = useMutation({
    mutationFn: ({ id, confirm }: { id: string; confirm: boolean }) =>
      api.post<{ status: string }>(`/ai/actions/${id}/confirm`, { confirm }),
    onSuccess: (_r, vars) => {
      setMsg(vars.confirm ? "提案已执行" : "提案已拒绝");
      void qc.invalidateQueries({ queryKey: ["ai-actions"] });
      void qc.invalidateQueries({ queryKey: ["tasks"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "操作失败"),
  });

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">AI 团队（数字员工）</h2>
      <div className="flex gap-2 flex-wrap">
        {[["agents", "数字员工名册（P41）"], ["tools", "工具透明面"], ["runs", "运行记录（P42）"], ["proposals", "提案记录（P43）"], ["plans", "计划与问答"], ["ecosystem", "生态与运维"], ["usage", "AI 用量（P45）"]].map(([k, label]) => (
          <Button key={k} onClick={() => setTab(k as typeof tab)} className={`px-3 py-1.5 text-sm rounded ${tab === k ? "bg-primary text-white" : "bg-background border"}`}>{label}</Button>
        ))}
      </div>
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}

      {tab === "agents" && (
        <div className="grid grid-cols-3 gap-3">
          {(agents.data?.data ?? []).map((a) => (
            <div key={a.id} className={`bg-background rounded-lg shadow p-4 ${a.status === "active" ? "border-l-4 border-blue-500" : "opacity-60"}`}>
              <div className="flex justify-between items-center">
                <span className="font-medium">{a.name}</span>
                <span className={`text-xs px-2 py-0.5 rounded ${a.status === "active" ? "bg-blue-50 text-primary" : "bg-secondary text-gray-400"}`}>{a.status === "active" ? "在线" : "规划中"}</span>
              </div>
              <div className="text-xs text-gray-400 mt-1 font-mono">{a.id}</div>
              {a.skills && <div className="text-xs mt-2">技能：{a.skills.join("、")}</div>}
              {a.tools && <div className="text-xs text-muted-foreground">工具：{a.tools.join("、")}</div>}
              {a.endpoint && <div className="text-xs text-gray-400 mt-1">端点：{a.endpoint}</div>}
            </div>
          ))}
        </div>
      )}

      {tab === "tools" && (
        <div className="bg-background rounded-lg shadow overflow-hidden">
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow>
                <TableHead className="text-left px-4 py-2.5">工具 ID</TableHead>
                <TableHead className="text-left px-4 py-2.5">说明</TableHead>
                <TableHead className="text-left px-4 py-2.5">效果档</TableHead>
                <TableHead className="text-left px-4 py-2.5">超时</TableHead>
                <TableHead className="text-left px-4 py-2.5">所需权限</TableHead>
                <TableHead className="text-left px-4 py-2.5">对我可用</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(tools.data?.data ?? []).map((t) => (
                <TableRow key={t.id} className="border-t hover:bg-secondary">
                  <TableCell className="px-4 py-2.5 font-mono text-xs">{t.id}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{t.description}</TableCell>
                  <TableCell className="px-4 py-2.5"><span className="text-xs rounded px-1.5 py-0.5 bg-purple-50 text-purple-700">{t.effect}</span></TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{t.timeout_ms / 1000}s</TableCell>
                  <TableCell className="px-4 py-2.5 font-mono text-xs text-muted-foreground">{t.required_permission || "-"}</TableCell>
                  <TableCell className="px-4 py-2.5">{t.available_to_me
                    ? <span className="text-green-700 text-xs">✓ 可用</span>
                    : <span className="text-gray-400 text-xs">无权限</span>}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      {tab === "runs" && (
        <div className="bg-background rounded-lg shadow overflow-hidden">
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow>
                <TableHead className="text-left px-4 py-2.5">时间</TableHead>
                <TableHead className="text-left px-4 py-2.5">Agent</TableHead>
                <TableHead className="text-left px-4 py-2.5">Skill</TableHead>
                <TableHead className="text-left px-4 py-2.5">状态</TableHead>
                <TableHead className="text-left px-4 py-2.5">工具调用</TableHead>
                <TableHead className="text-left px-4 py-2.5">tokens (in/out)</TableHead>
                <TableHead className="text-left px-4 py-2.5">耗时</TableHead>
                <TableHead className="text-left px-4 py-2.5"></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(runs.data?.data ?? []).map((r) => (
                <TableRow key={r.id} className="border-t hover:bg-secondary align-top">
                  <TableCell className="px-4 py-2.5 text-muted-foreground whitespace-nowrap">{fmtTime(r.time)}</TableCell>
                  <TableCell className="px-4 py-2.5">{r.agent_id}<div className="text-[10px] text-gray-400">{r.trigger}</div></TableCell>
                  <TableCell className="px-4 py-2.5 font-mono text-xs">{r.skill}@{r.skill_version}</TableCell>
                  <TableCell className="px-4 py-2.5">
                    <span className={`text-xs rounded px-1.5 py-0.5 ${r.status === 1 ? "bg-green-100 text-green-700" : r.status === 2 ? "bg-red-100 text-red-700" : "bg-blue-100 text-blue-700"}`}>
                      {STATUS_RUN[r.status] ?? r.status}
                    </span>
                    {r.degraded && <div className="text-[10px] text-amber-600 mt-0.5">已降级{r.degrade_reason ? `：${r.degrade_reason}` : ""}</div>}
                  </TableCell>
                  <TableCell className="px-4 py-2.5 text-xs">
                    {(r.tool_calls ?? []).length > 0
                      ? <span className="font-mono">{(r.tool_calls ?? []).map((tc) => `${tc.tool_id}(${tc.verdict})`).join("、")}</span>
                      : <span className="text-muted-foreground">-</span>}
                  </TableCell>
                  <TableCell className="px-4 py-2.5 font-mono text-xs">{r.tokens_in} / {r.tokens_out}</TableCell>
                  <TableCell className="px-4 py-2.5">{r.latency_ms}ms{r.first_token_ms ? `（首字 ${r.first_token_ms}ms）` : ""}</TableCell>
                  <TableCell className="px-4 py-2.5">
                    {(r.tool_calls ?? []).length > 0 || r.error ? (
                      <Button variant="link" className="text-xs" onClick={() => setOpenRun(openRun === r.id ? null : r.id)}>
                        {openRun === r.id ? "收起" : "回放"}
                      </Button>
                    ) : null}
                    <Button variant="link" className="text-xs" onClick={() => setTraceRun(traceRun === r.id ? null : r.id)}>
                      {traceRun === r.id ? "收起瀑布" : "因果瀑布"}
                    </Button>
                    <Button variant="link" className="text-xs" onClick={() => { void api.post<{ skill_id: string }>("/ai/skills/mine", { run_id: r.id }).then((x) => setMsg(`技能草案：${x.data.skill_id}（待人工审核）`)).catch((e) => setMsg(e instanceof ApiError ? e.message : "技能草案生成失败")); }}>存为技能</Button>
                    {r.error && <div className="text-[10px] text-destructive mt-1 max-w-[220px] truncate" title={r.error}>{r.error}</div>}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {openRun && (() => {
            const r = (runs.data?.data ?? []).find((x) => x.id === openRun);
            if (!r) return null;
            return (
              <div className="border-t bg-secondary px-4 py-3 text-xs space-y-1">
                <div className="text-muted-foreground font-medium">运行回放：{r.id}（queue={r.queue_class} · turns={r.turns} · endpoint={r.endpoint_id ?? "-"}）</div>
                {r.error && <div className="text-destructive">失败原因：{r.error}</div>}
                {(r.tool_calls ?? []).map((tc, i) => {
                  const phase: "denied" | "error" | "result" =
                    ["rejected", "denied"].includes(tc.verdict) ? "denied"
                      : tc.verdict === "failed" ? "error" : "result";
                  return (
                    <ToolCard key={i} data={{
                      tool_id: tc.tool_id, title: tc.tool_id, phase, args: [],
                      preview: { kind: "text", text: `判定=${tc.verdict}${tc.effect_decided ? ` · effect=${tc.effect_decided}` : ""}` },
                      danger: phase === "denied",
                      error_code: phase === "result" ? null : (tc.reason ? "TOOL.DENIED" : null),
                      hint: tc.reason ?? null,
                    }} />
                  );
                })}
              </div>
            );
          })()}
          {traceRun && (() => {
            const t = trace.data?.data;
            return (
              <div className="border-t bg-secondary px-4 py-3 text-xs space-y-1">
                <div className="text-muted-foreground font-medium">
                  因果瀑布：{traceRun}（事件 {t?.trace.span_count ?? "-"} 条 · 折叠态 {t?.view.status ?? "-"} · 恢复 {t?.view.resume_count ?? 0} 次）
                  {t?.view.suspend_reason ? ` · 挂起原因：${t.view.suspend_reason}` : ""}
                </div>
                {trace.isLoading && <div className="text-gray-400">加载事件流…</div>}
                {trace.isError && <div className="text-amber-600">该 run 无事件流（ff_run_event_log off 期间产生；开启后新 run 可见）</div>}
                {(t?.trace.spans ?? []).map((s) => <TraceSpanRow key={s.seq} span={s} depth={0} />)}
              </div>
            );
          })()}
          {!runs.isLoading && !runs.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">暂无运行记录（用工作台的「AI 录入 / AI 助手」跑一次）</div>}
        </div>
      )}

      {tab === "proposals" && (
        <div className="space-y-2">
          {(proposals.data?.data?.plans ?? []).map((p) => {
            const st = PLAN_STATUS[p.status] ?? [p.status, "bg-secondary text-muted-foreground"];
            const tc = p.diff?.tool_call;
            return (
              <div key={p.id} className="bg-background rounded-lg shadow p-3 text-sm space-y-1.5">
                <div className="flex items-center gap-2">
                  <span className="font-medium text-foreground">{tc ? (tc.tool_id ?? p.op) : p.op}</span>
                  <span className="font-mono text-[10px] text-gray-400">{p.op} · {p.agent_id}</span>
                  <span className={`text-xs rounded px-1.5 py-0.5 ${st[1]}`}>{st[0]}</span>
                  <span className="text-[10px] text-muted-foreground ml-auto">{fmtTime(p.time)} · 发起 {p.proposed_name ?? "-"}{p.confirmed_by ? ` · 确认人 #${p.confirmed_by}` : ""}</span>
                </div>
                {tc && <pre className="bg-secondary rounded p-2 text-xs whitespace-pre-wrap">{JSON.stringify(tc.args, null, 2)}</pre>}
                {p.reason && <div className="text-xs text-green-700">依据：「{p.reason}」</div>}
                {p.error && <div className="text-xs text-destructive">{p.error}</div>}
                {p.status === "pending" && (
                  <div className="flex gap-2 justify-end">
                    <Button className="px-3 py-1.5 text-xs border rounded hover:bg-secondary" disabled={decidePlan.isPending}
                      onClick={() => decidePlan.mutate({ id: p.id, action: "reject" })}>拒绝</Button>
                    <Button className="px-3 py-1.5 text-xs bg-green-600 text-white rounded disabled:opacity-50" disabled={decidePlan.isPending}
                      onClick={() => decidePlan.mutate({ id: p.id, action: "accept" })}>✅ 确认执行</Button>
                  </div>
                )}
              </div>
            );
          })}
          {(proposals.data?.data?.auto_actions ?? []).map((a) => {
            const st = ACTION_STATUS[a.status] ?? [a.status, "bg-secondary text-muted-foreground"];
            return (
              <div key={a.id} className="bg-background rounded-lg shadow p-3 text-sm space-y-1.5">
                <div className="flex items-center gap-2">
                  <span className="font-medium text-foreground">{a.tool_id}</span>
                  <span className={`text-xs rounded px-1.5 py-0.5 ${st[1]}`}>{st[0]}</span>
                  <span className="text-[10px] text-muted-foreground ml-auto">{fmtTime(a.time)}</span>
                  {a.status === "auto_applied" && (
                    <Button className="px-3 py-1.5 text-xs border rounded text-destructive" disabled={undoAuto.isPending}
                      onClick={() => undoAuto.mutate(a.id)}>撤销（72h 窗口）</Button>
                  )}
                </div>
                {a.args && <pre className="bg-secondary rounded p-2 text-xs whitespace-pre-wrap">{JSON.stringify(a.args, null, 2)}</pre>}
              </div>
            );
          })}
          {(legacyCards.data?.data ?? []).filter((a) => a.kind === "capture").map((a) => (
            <div key={a.id} className="bg-background rounded-lg shadow p-3 text-sm space-y-1.5 opacity-80">
              <div className="flex items-center gap-2">
                <span className="font-medium text-foreground">AI 录入（建线索）</span>
                <span className={`text-xs rounded px-1.5 py-0.5 ${a.status === "proposed" ? "bg-amber-100 text-amber-700" : "bg-secondary text-muted-foreground"}`}>{a.status}</span>
                <span className="text-[10px] text-muted-foreground ml-auto">{fmtTime(a.time)}</span>
              </div>
              {a.diff?.create_lead && (
                <div className="text-xs text-muted-foreground">线索：{String((a.diff.create_lead as { project_name?: string }).project_name ?? "-")}</div>
              )}
              {a.status === "proposed" && (
                <div className="flex gap-2 justify-end">
                  <Button className="px-3 py-1.5 text-xs border rounded hover:bg-secondary" disabled={decide.isPending}
                    onClick={() => decide.mutate({ id: a.id, confirm: false })}>拒绝</Button>
                  <Button className="px-3 py-1.5 text-xs bg-green-600 text-white rounded disabled:opacity-50" disabled={decide.isPending}
                    onClick={() => decide.mutate({ id: a.id, confirm: true })}>✅ 确认执行</Button>
                </div>
              )}
            </div>
          ))}
          {!proposals.isLoading && !(proposals.data?.data?.plans ?? []).length && !(proposals.data?.data?.auto_actions ?? []).length && !(legacyCards.data?.data ?? []).filter((a) => a.kind === "capture").length && (
            <div className="p-8 text-sm text-gray-400 text-center bg-background rounded-lg">暂无提案（用工作台「AI 助手」或商机详情发起）</div>
          )}
        </div>
      )}

      {tab === "plans" && <AiPlanPanel />}

      {tab === "ecosystem" && <AiEcosystemPanel />}

      {tab === "usage" && (
        <div className="bg-background rounded-lg shadow overflow-hidden">
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow>
                <TableHead className="text-left px-4 py-2.5">日期</TableHead>
                <TableHead className="text-left px-4 py-2.5">调用次数</TableHead>
                <TableHead className="text-left px-4 py-2.5">tokens in</TableHead>
                <TableHead className="text-left px-4 py-2.5">tokens out</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(usage.data?.data ?? []).map((u) => (
                <TableRow key={u.day} className="border-t">
                  <TableCell className="px-4 py-2.5">{u.day}</TableCell>
                  <TableCell className="px-4 py-2.5">{u.calls}</TableCell>
                  <TableCell className="px-4 py-2.5 font-mono text-xs">{u.tokens_in}</TableCell>
                  <TableCell className="px-4 py-2.5 font-mono text-xs">{u.tokens_out}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {!usage.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">近 7 天无 AI 调用</div>}
        </div>
      )}
    </div>
  );
}
