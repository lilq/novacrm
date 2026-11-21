/** P66 Inbox 骨架（待办/消息两 Tab）；消息 I2 接 notification。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";

interface Todo { id: number; title: string; deadline: string | null; status: number; overdue: boolean }

export default function Inbox() {
  const [tab, setTab] = useState<"todos" | "messages">("todos");
  const qc = useQueryClient();
  const todos = useQuery({ queryKey: ["inbox-todos"], queryFn: () => api.get<Todo[]>("/inbox/todos") });
  const complete = useMutation({
    mutationFn: (id: number) => api.post(`/tasks/${id}/complete`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inbox-todos"] }),
  });

  return (
    <div className="space-y-4 max-w-3xl">
      <h2 className="text-lg font-semibold">Inbox</h2>
      <div className="flex gap-2">
        <button onClick={() => setTab("todos")} className={`px-3 py-1.5 text-sm rounded ${tab === "todos" ? "bg-blue-600 text-white" : "bg-white border"}`}>
          待办（{todos.data?.data?.length ?? 0}）
        </button>
        <button onClick={() => setTab("messages")} className={`px-3 py-1.5 text-sm rounded ${tab === "messages" ? "bg-blue-600 text-white" : "bg-white border"}`}>
          消息（I2）
        </button>
      </div>
      {tab === "todos" ? (
        <div className="bg-white rounded-lg shadow">
          {(todos.data?.data ?? []).map((t) => (
            <div key={t.id} className="flex items-center justify-between px-4 py-3 border-b last:border-0 text-sm">
              <div className="flex items-center gap-2">
                {t.overdue && <span className="text-red-500 text-xs">逾期</span>}
                <span>{t.title}</span>
                <span className="text-xs text-gray-400">{t.deadline?.slice(0, 16).replace("T", " ") ?? "无期限"}</span>
              </div>
              <button onClick={() => complete.mutate(t.id)} className="text-sm border rounded px-3 py-1 hover:bg-gray-50">完成</button>
            </div>
          ))}
          {!todos.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">🎉 没有待办</div>}
        </div>
      ) : (
        <div className="bg-white rounded-lg shadow p-8 text-sm text-gray-400 text-center">
          消息中心随 I2 落地（notification 表 + WS 实时事件：card.pending / approval.todo / notification.new）。
        </div>
      )}
    </div>
  );
}
