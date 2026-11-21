/** P19 任务列表（I4 加 AI 建任务）。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";

interface Task { id: number; title: string; deadline: string | null; status: number; owner_user_id: number; complete_note: string | null }
const STATUS = ["待办", "完成", "逾期"];

export default function Tasks() {
  const [status, setStatus] = useState<number | "">("");
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["tasks", status], queryFn: () => api.get<Task[]>(`/tasks?status=${status}`) });
  const complete = useMutation({
    mutationFn: (id: number) => api.post(`/tasks/${id}/complete`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tasks"] }),
  });
  const create = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.post("/tasks", payload),
    onSuccess: () => { setShowNew(false); qc.invalidateQueries({ queryKey: ["tasks"] }); },
  });
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ title: "", deadline: "" });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex gap-2">
          {[["", "全部"], ["0", "待办"], ["2", "逾期"], ["1", "完成"]].map(([k, label]) => (
            <button key={k} onClick={() => setStatus(k === "" ? "" : Number(k))}
              className={`px-3 py-1.5 text-sm rounded ${status === (k === "" ? "" : Number(k)) ? "bg-blue-600 text-white" : "bg-white border hover:bg-gray-50"}`}>
              {label}
            </button>
          ))}
        </div>
        <button onClick={() => setShowNew(true)} className="bg-blue-600 text-white rounded px-4 py-1.5 text-sm">+ 新建任务</button>
      </div>
      <div className="bg-white rounded-lg shadow">
        {(data?.data ?? []).map((t) => (
          <div key={t.id} className="flex items-center justify-between px-4 py-3 border-b last:border-0">
            <div className="flex items-center gap-3 text-sm">
              <span className={`w-1.5 h-1.5 rounded-full ${t.status === 2 ? "bg-red-500" : t.status === 1 ? "bg-green-500" : "bg-gray-300"}`} />
              <span className={t.status === 1 ? "line-through text-gray-400" : ""}>{t.title}</span>
              <span className={`text-xs ${t.status === 2 ? "text-red-500" : "text-gray-400"}`}>
                {STATUS[t.status]} · {t.deadline?.slice(0, 16).replace("T", " ") ?? "无期限"}
              </span>
            </div>
            {t.status !== 1 && (
              <button onClick={() => complete.mutate(t.id)} className="text-sm border rounded px-3 py-1 hover:bg-gray-50">完成</button>
            )}
          </div>
        ))}
        {!data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">暂无任务</div>}
      </div>

      {showNew && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setShowNew(false)}>
          <div className="bg-white rounded-lg p-6 w-96 space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium">新建任务</h3>
            <input className="w-full border rounded px-3 py-2 text-sm" placeholder="任务标题 *" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
            <input className="w-full border rounded px-3 py-2 text-sm" type="datetime-local" value={form.deadline} onChange={(e) => setForm({ ...form, deadline: e.target.value })} />
            <div className="flex justify-end gap-2">
              <button onClick={() => setShowNew(false)} className="px-4 py-1.5 text-sm border rounded">取消</button>
              <button disabled={!form.title} onClick={() => create.mutate({ ...form, deadline: form.deadline ? new Date(form.deadline).toISOString() : null })}
                className="px-4 py-1.5 text-sm bg-blue-600 text-white rounded disabled:opacity-50">创建</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
