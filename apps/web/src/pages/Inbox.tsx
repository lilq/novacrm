/** P66 Inbox：待办/消息两 Tab；消息接 notification（I2 通知中心，30s 轮询 + 服务端 WS 推送兜底）。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtDate, fmtTime } from "@/i18n";
import { AiBadge, DegradedNotice } from "./aiui";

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

const CATEGORY_ICON: Record<string, string> = {
  task_assigned: "📋",
  task_completed: "✅",
  pool_recalled: "🌊",
  pool_claimed: "🤝",
  system: "📣",
};

export default function Inbox() {
  const { t } = useTranslation();
  const [tab, setTab] = useState<"todos" | "messages">("todos");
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
  const unread = (msgs.data as unknown as { unread?: number })?.unread ?? 0;

  return (
    <div className="space-y-4 max-w-3xl">
      <InboxSummary />
      <h2 className="text-lg font-semibold">{t("inbox.title")}</h2>
      <div className="flex gap-2">
        <button onClick={() => setTab("todos")} className={`px-3 py-1.5 text-sm rounded ${tab === "todos" ? "bg-blue-600 text-white" : "bg-white border"}`}>
          {t("inbox.todos")}（{todos.data?.data?.length ?? 0}）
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
