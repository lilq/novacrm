/** P66 Inbox：待办/消息两 Tab；消息接 notification（I2 通知中心，30s 轮询 + 服务端 WS 推送兜底）。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "@/api/client";
import { fmtDate, fmtTime } from "@/i18n";
import { AiBadge, AiEvidencePanel, AiUiRenderer, DegradedNotice, InvestigationData,
  UiComponentSpec, UndoCard } from "./aiui";
import { Button } from "@/components/ui/button";
import { StepupConfirm } from "@/components/StepupConfirm";

/** C-R10：B-R06「今日该处理什么」AI 摘要卡（受打扰预算〔E45〕——每日一次摘要，不逐条打扰）。 */
function InboxSummary() {
  const s = useQuery({
    queryKey: ["inbox-summary"],
    queryFn: () => api.get<{ items: { kind: string; count: number }[]; summary: string | null;
                              order?: string[]; reason?: string | null; degraded: boolean }>("/inbox/summary"),
    staleTime: 5 * 60 * 1000, // 打扰预算：摘要 5 分钟内不重复拉取（后端每日语义由缓存承载）
  });
  const d = s.data?.data;
  if (!d) return null;
  return (
    <div data-testid="inbox-summary" className="rounded border border-indigo-100 bg-indigo-50/40 p-3 text-sm space-y-1">
      <div className="flex items-center gap-2"><AiBadge />
        <span className="text-xs text-gray-400">今日该处理什么（每日本摘要，不逐条打扰）</span></div>
      {d.degraded && <DegradedNotice fallbackNote="AI 摘要暂不可用——以下为确定性聚合结果" />}
      <div className="text-foreground">{d.summary ?? "暂无待处理事项"}</div>
      {d.reason && <div className="text-xs text-muted-foreground">排序理由：{d.reason}</div>}
    </div>
  );
}

interface Todo { id: number; title: string; deadline: string | null; status: number; overdue: boolean }
interface MsgAction { label: string; op: string; body?: Record<string, unknown> }
interface MsgRef { obj_type?: string; obj_id?: string; actions?: MsgAction[] }
interface Msg { id: number; category: string; title: string; content: string | null; ref?: MsgRef | null; read: boolean; time: string }

/** V3-P0-3：建议卡（derived = AI 判断；plan = 待确认提案；action = 可撤销自动动作）。 */
interface Suggestion {
  type: "derived" | "plan" | "action";
  id: string;
  obj_type?: string; obj_id?: string; title?: string; kind?: string; skill_id?: string;
  confidence?: number | null; conclusion?: string | null; reason?: string | null;
  next_step?: string | null; investigation?: InvestigationData | null; time?: string;
  ui?: UiComponentSpec | null;
  op?: string; diff?: Record<string, unknown>; status?: string; expires_at?: string;
  target_type?: string; target_id?: string;
  tool_id?: string; undo_payload?: Record<string, unknown>;
}

const CATEGORY_ICON: Record<string, string> = {
  task_assigned: "📋",
  task_completed: "✅",
  pool_recalled: "🌊",
  pool_claimed: "🤝",
  system: "📣",
};

export default function Inbox() {
  const { t } = useTranslation();
  const [tab, setTab] = useState<"todos" | "suggestions" | "messages">("todos");
  const [stepupPlan, setStepupPlan] = useState<string | null>(null); // EV8：待逐笔授权的 plan
  const qc = useQueryClient();
  const todos = useQuery({ queryKey: ["inbox-todos"], queryFn: () => api.get<Todo[]>("/inbox/todos") });
  const msgs = useQuery({
    queryKey: ["inbox-messages"],
    queryFn: () => api.get<Msg[]>("/inbox/messages"),
    refetchInterval: 30_000, // 基础版轮询；WS 实时推送由服务端 Stream 承载，客户端接入随迭代补
  });
  const complete = useMutation({
    mutationFn: (id: number) => api.post(`/tasks/${id}/complete`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inbox-todos"] }),
  });
  const readOne = useMutation({
    mutationFn: (id: number) => api.post(`/inbox/messages/${id}/read`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inbox-messages"] }),
  });
  const readAll = useMutation({
    mutationFn: () => api.post("/inbox/messages/read-all", {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inbox-messages"] }),
  });
  const memoryAction = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) =>
      api.post(`/ai/memory/${id}/suggestion`, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["inbox-messages"] }),
  });
  // V3-P0-3：建议办理闭环
  const sugg = useQuery({
    queryKey: ["inbox-suggestions"],
    queryFn: () => api.get<{ items: Suggestion[] }>("/inbox/suggestions"),
    refetchInterval: 60_000,
  });
  const suggestionTask = useMutation({
    mutationFn: (s: Suggestion) => api.post(`/inbox/suggestions/${s.id}/task`, {
      title: s.next_step || s.conclusion || undefined,
    }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inbox-suggestions"] }),
  });
  const suggestionFeedback = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "accept" | "ignore" }) =>
      api.post(`/inbox/suggestions/${id}/feedback`, { decision }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inbox-suggestions"] }),
  });
  const planAccept = useMutation({
    // EV8 逐笔授权：flag 开启时后端返回 423 STEPUP.*（前端不读 flag，后端为唯一事实源）
    // → 打开授权码对话框（签发绑定该 Plan 的一次性码）→ 携码重提。
    mutationFn: (v: { id: string; stepupCode?: string }) =>
      api.post(`/ai/gov/plans/${v.id}/accept`, v.stepupCode ? { stepup_code: v.stepupCode } : {}),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["inbox-suggestions"] }); setStepupPlan(null); },
    onError: (e, variables) => {
      if (e instanceof ApiError && e.code.startsWith("STEPUP.")) setStepupPlan(variables.id);
    },
  });
  const planReject = useMutation({
    mutationFn: (id: string) => api.post(`/ai/gov/plans/${id}/reject`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inbox-suggestions"] }),
  });
  const suggestions = sugg.data?.data?.items ?? [];
  const unread = (msgs.data as unknown as { unread?: number })?.unread ?? 0;

  return (
    <div className="space-y-4 max-w-3xl">
      <InboxSummary />
      <h2 className="text-lg font-semibold">{t("inbox.title")}</h2>
      <div className="flex gap-2">
        <Button variant={tab === "todos" ? "default" : "outline"} size="sm" onClick={() => setTab("todos")}>
          {t("inbox.todos")}（{todos.data?.data?.length ?? 0}）
        </Button>
        <Button variant={tab === "suggestions" ? "default" : "outline"} size="sm" onClick={() => setTab("suggestions")}>
          AI 建议（{suggestions.length}）
        </Button>
        <Button variant={tab === "messages" ? "default" : "outline"} size="sm" onClick={() => setTab("messages")}>
          {t("inbox.messages")}{unread > 0 && `（${unread}）`}
        </Button>
        {tab === "messages" && unread > 0 && (
          <Button variant="outline" size="sm" onClick={() => readAll.mutate()}>
            {t("inbox.readAll")}
          </Button>
        )}
      </div>
      {tab === "todos" ? (
        <div className="bg-background rounded-lg shadow">
          {(todos.data?.data ?? []).map((td) => (
            <div key={td.id} className="flex items-center justify-between px-4 py-3 border-b last:border-0 text-sm">
              <div className="flex items-center gap-2">
                {td.overdue && <span className="text-destructive text-xs">⚠</span>}
                <span>{td.title}</span>
                <span className="text-xs text-gray-400">{fmtDate(td.deadline) ?? t("common.noDeadline")}</span>
              </div>
              <Button variant="outline" size="sm" onClick={() => complete.mutate(td.id)}>{t("tasks.complete")}</Button>
            </div>
          ))}
          {!todos.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("inbox.allDone")}</div>}
        </div>
      ) : tab === "suggestions" ? (
        <div className="space-y-2">
          {suggestions.map((s) => (
            <div key={`${s.type}-${s.id}`} className="bg-background rounded-lg shadow p-3 text-sm">
              {s.type === "derived" && (
                <>
                  <div className="flex items-center gap-2 flex-wrap">
                    <AiBadge />
                    <span className="font-medium">{s.title || s.obj_type}</span>
                    <span className="text-xs text-gray-400">{s.kind}</span>
                    {s.confidence != null && <span className="text-xs text-gray-400">置信度 {s.confidence.toFixed(2)}</span>}
                  </div>
                  <div className="mt-1"><AiUiRenderer components={s.ui ? [s.ui] : []} /></div>
                  {s.reason && <div className="text-xs text-muted-foreground">理由：{s.reason}</div>}
                  <AiEvidencePanel investigation={s.investigation} />
                  <div className="flex flex-wrap gap-2 mt-2">
                    <Button onClick={() => suggestionTask.mutate(s)} disabled={suggestionTask.isPending}
                      className="text-xs bg-primary text-primary-foreground rounded px-2 py-1 hover:bg-primary/90 disabled:opacity-50">
                      采纳并建任务
                    </Button>
                    <Button onClick={() => suggestionFeedback.mutate({ id: s.id, decision: "accept" })}
                      className="text-xs border rounded px-2 py-1 hover:bg-secondary">采纳</Button>
                    <Button onClick={() => suggestionFeedback.mutate({ id: s.id, decision: "ignore" })}
                      className="text-xs border rounded px-2 py-1 hover:bg-secondary">忽略</Button>
                    <span className="text-xs text-muted-foreground self-center">{fmtTime(s.time)}</span>
                  </div>
                </>
              )}
              {s.type === "plan" && (
                <>
                  <div className="flex items-center gap-2">
                    <span className="text-xs bg-amber-100 text-amber-700 rounded px-1.5 py-0.5">待确认</span>
                    <span className="font-medium">{s.op}</span>
                    <span className="text-xs text-gray-400">{s.target_type}{s.target_id ? `#${s.target_id}` : ""}</span>
                  </div>
                  {s.reason && <div className="text-xs text-muted-foreground mt-1">理由：{s.reason}</div>}
                  <pre className="text-xs bg-secondary rounded p-2 mt-1 overflow-auto max-h-32">{JSON.stringify(s.diff ?? {}, null, 2)}</pre>
                  <div className="flex gap-2 mt-2">
                    <Button onClick={() => planAccept.mutate({ id: s.id })} className="text-xs bg-primary text-primary-foreground rounded px-2 py-1 hover:bg-primary/90">确认执行</Button>
                    <Button onClick={() => planReject.mutate(s.id)} className="text-xs border rounded px-2 py-1 hover:bg-secondary">拒绝</Button>
                  </div>
                </>
              )}
              {s.type === "action" && (
                <UndoCard actionId={s.id} title={s.tool_id || "AI 自动动作"}
                  detail={JSON.stringify(s.undo_payload ?? {}).slice(0, 120)} />
              )}
            </div>
          ))}
          {!suggestions.length && <div className="p-8 text-sm text-gray-400 text-center">今天没有需要 AI 帮你判断的事</div>}
        </div>
      ) : (
        <div className="bg-background rounded-lg shadow">
          {(msgs.data?.data ?? []).map((m) => (
            <div
              key={m.id}
              role="button"
              tabIndex={0}
              onClick={() => !m.read && readOne.mutate(m.id)}
              onKeyDown={(e) => { if (e.key === "Enter" && !m.read) readOne.mutate(m.id); }}
              className={`w-full text-left flex items-start gap-2 px-4 py-3 border-b last:border-0 text-sm cursor-pointer ${m.read ? "" : "bg-blue-50/60"}`}
            >
              <span className="text-base leading-5">{CATEGORY_ICON[m.category] ?? "📣"}</span>
              <span className="flex-1">
                <span className={`block ${m.read ? "text-muted-foreground" : "font-medium"}`}>{m.title}</span>
                {m.content && <span className="block text-xs text-gray-400 mt-0.5">{m.content}</span>}
                {m.ref?.obj_type === "agent_memory" && m.ref.obj_id && (m.ref.actions?.length ?? 0) > 0 && (
                  <span className="flex gap-2 mt-2">
                    {m.ref.actions!.map((a) => (
                      <Button
                        key={a.op + a.label}
                        onClick={(e) => {
                          e.stopPropagation();
                          memoryAction.mutate({ id: String(m.ref?.obj_id), body: a.body ?? {} });
                        }}
                        className="text-xs border rounded px-2 py-0.5 hover:bg-secondary"
                      >
                        {a.label}
                      </Button>
                    ))}
                  </span>
                )}
                <span className="block text-xs text-muted-foreground mt-0.5">{fmtTime(m.time)}</span>
              </span>
              {!m.read && <span className="w-2 h-2 rounded-full bg-blue-500 mt-1.5 shrink-0" />}
            </div>
          ))}
          {!msgs.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("inbox.messagesPlaceholder")}</div>}
        </div>
      )}
      {stepupPlan && (
        <StepupConfirm
          planId={stepupPlan}
          onCancel={() => setStepupPlan(null)}
          onConfirm={(code) => planAccept.mutate({ id: stepupPlan, stepupCode: code })}
        />
      )}
    </div>
  );
}
