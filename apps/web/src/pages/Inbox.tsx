/** P66 Inbox 骨架（待办/消息两 Tab）；消息 I2 接 notification。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtDate } from "@/i18n";

interface Todo { id: number; title: string; deadline: string | null; status: number; overdue: boolean }

export default function Inbox() {
  const { t } = useTranslation();
  const [tab, setTab] = useState<"todos" | "messages">("todos");
  const qc = useQueryClient();
  const todos = useQuery({ queryKey: ["inbox-todos"], queryFn: () => api.get<Todo[]>("/inbox/todos") });
  const complete = useMutation({
    mutationFn: (id: number) => api.post(`/tasks/${id}/complete`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inbox-todos"] }),
  });

  return (
    <div className="space-y-4 max-w-3xl">
      <h2 className="text-lg font-semibold">{t("inbox.title")}</h2>
      <div className="flex gap-2">
        <button onClick={() => setTab("todos")} className={`px-3 py-1.5 text-sm rounded ${tab === "todos" ? "bg-blue-600 text-white" : "bg-white border"}`}>
          {t("inbox.todos")}（{todos.data?.data?.length ?? 0}）
        </button>
        <button onClick={() => setTab("messages")} className={`px-3 py-1.5 text-sm rounded ${tab === "messages" ? "bg-blue-600 text-white" : "bg-white border"}`}>
          {t("inbox.messages")}
        </button>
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
        <div className="bg-white rounded-lg shadow p-8 text-sm text-gray-400 text-center">
          {t("inbox.messagesPlaceholder")}
        </div>
      )}
    </div>
  );
}
