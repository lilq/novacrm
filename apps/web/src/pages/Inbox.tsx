/** P66 Inbox：待办/消息两 Tab；消息接 notification（I2 通知中心，30s 轮询 + 服务端 WS 推送兜底）。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtDate, fmtTime } from "@/i18n";
import { AiBadge, AiEvidencePanel, AiUiRenderer, DegradedNotice, InvestigationData,
  UiComponentSpec, UndoCard } from "./aiui";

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
      <div className="text-gray-800">{d.summary ?? "暂无待处理事项"}</div>
      {d.reason && <div className="text-xs text-gray-500">排序理由：{d.reason}</div>}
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
    mutationFn: (id: string) => api.post(`/ai/gov/plans/${id}/accept`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inbox-suggestions"] }),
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
        <button onClick={() => setTab("todos")} className={`px-3 py-1.5 text-sm rounded ${tab === "todos" ? "bg-blue-600 text-white" : "bg-white border"}`}>
          {t("inbox.todos")}（{todos.data?.data?.length ?? 0}）
        </button>
        <button onClick={() => setTab("suggestions")} className={`px-3 py-1.5 text-sm rounded ${tab === "suggestions" ? "bg-blue-600 text-white" : "bg-white border"}`}>
          AI 建议（{suggestions.length}）
        </button>
        <button onClick={() => setTab("messages")} className={`px-3 py-1.5 text-sm rounded ${tab === "messages" ? "bg-blue-600 text-white" : "bg-white border"}`}>
          {t("inbox.messages")}{unread > 0 && `（${unread}）`}
        </button>
        {tab === "messages" && unread > 0 && (
          <button onClick={() => readAll.mutate()} className="px-3 py-1.5 text-sm border rounded hover:bg-gray-50">
            {t("inbox.readAll")}
          </button>
        )}
      </div>
      {tab === "todos" ? (
        <div className="bg-white rounded-lg shadow">
          {(todos.data?.data ?? []).map((td) => (
            <div key={td.id} className="flex items-center justify-between px-4 py-3 border-b last:border-0 text-sm">
              <div className="flex items-center gap-2">
                {td.overdue && <span className="text-red-500 text-xs">⚠</span>}
                <span>{td.title}</span>
                <span className="text-xs text-gray-400">{fmtDate(td.deadline) ?? t("common.noDeadline")}</span>
              </div>
              <button onClick={() => complete.mutate(td.id)} className="text-sm border rounded px-3 py-1 hover:bg-gray-50">{t("tasks.complete")}</button>
            </div>
          ))}
          {!todos.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("inbox.allDone")}</div>}
        </div>
      ) : tab === "suggestions" ? (
        <div className="space-y-2">
          {suggestions.map((s) => (
            <div key={`${s.type}-${s.id}`} className="bg-white rounded-lg shadow p-3 text-sm">
              {s.type === "derived" && (
                <>
                  <div className="flex items-center gap-2 flex-wrap">
                    <AiBadge />
                    <span className="font-medium">{s.title || s.obj_type}</span>
                    <span className="text-xs text-gray-400">{s.kind}</span>
                    {s.confidence != null && <span className="text-xs text-gray-400">置信度 {s.confidence.toFixed(2)}</span>}
                  </div>
                  <div className="mt-1"><AiUiRenderer components={s.ui ? [s.ui] : []} /></div>
                  {s.reason && <div className="text-xs text-gray-500">理由：{s.reason}</div>}
                  <AiEvidencePanel investigation={s.investigation} />
                  <div className="flex flex-wrap gap-2 mt-2">
                    <button onClick={() => suggestionTask.mutate(s)} disabled={suggestionTask.isPending}
                      className="text-xs bg-blue-600 text-white rounded px-2 py-1 hover:bg-blue-700 disabled:opacity-50">
                      采纳并建任务
                    </button>
                    <button onClick={() => suggestionFeedback.mutate({ id: s.id, decision: "accept" })}
                      className="text-xs border rounded px-2 py-1 hover:bg-gray-50">采纳</button>
                    <button onClick={() => suggestionFeedback.mutate({ id: s.id, decision: "ignore" })}
                      className="text-xs border rounded px-2 py-1 hover:bg-gray-50">忽略</button>
                    <span className="text-xs text-gray-300 self-center">{fmtTime(s.time)}</span>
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
                  {s.reason && <div className="text-xs text-gray-500 mt-1">理由：{s.reason}</div>}
                  <pre className="text-xs bg-gray-50 rounded p-2 mt-1 overflow-auto max-h-32">{JSON.stringify(s.diff ?? {}, null, 2)}</pre>
                  <div className="flex gap-2 mt-2">
                    <button onClick={() => planAccept.mutate(s.id)} className="text-xs bg-blue-600 text-white rounded px-2 py-1 hover:bg-blue-700">确认执行</button>
                    <button onClick={() => planReject.mutate(s.id)} className="text-xs border rounded px-2 py-1 hover:bg-gray-50">拒绝</button>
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
        <div className="bg-white rounded-lg shadow">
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
                <span className={`block ${m.read ? "text-gray-600" : "font-medium"}`}>{m.title}</span>
                {m.content && <span className="block text-xs text-gray-400 mt-0.5">{m.content}</span>}
                {m.ref?.obj_type === "agent_memory" && m.ref.obj_id && (m.ref.actions?.length ?? 0) > 0 && (
                  <span className="flex gap-2 mt-2">
                    {m.ref.actions!.map((a) => (
                      <button
                        key={a.op + a.label}
                        onClick={(e) => {
                          e.stopPropagation();
                          memoryAction.mutate({ id: String(m.ref?.obj_id), body: a.body ?? {} });
                        }}
                        className="text-xs border rounded px-2 py-0.5 hover:bg-gray-50"
                      >
                        {a.label}
                      </button>
                    ))}
                  </span>
                )}
                <span className="block text-xs text-gray-300 mt-0.5">{fmtTime(m.time)}</span>
              </span>
              {!m.read && <span className="w-2 h-2 rounded-full bg-blue-500 mt-1.5 shrink-0" />}
            </div>
          ))}
          {!msgs.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("inbox.messagesPlaceholder")}</div>}
        </div>
      )}
    </div>
  );
}
