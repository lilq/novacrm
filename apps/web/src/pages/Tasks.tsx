/** P19 任务列表（I4 加 AI 建任务）。 */
import { Button, Input, NativeSelect } from "@/components/ui";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";

interface Task { id: number; title: string; deadline: string | null; status: number; owner_user_id: number; complete_note: string | null; related: { obj_type: string; obj_id: number } | null }
const TASK_STATUS_KEYS = ["todo", "done", "overdue"];

export default function Tasks() {
  const { t } = useTranslation();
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
  const [related, setRelated] = useState({ type: "", customer_id: "", opp_id: "", lead_id: "" });
  const relCustomers = useQuery({ queryKey: ["rel-customers"], queryFn: () => api.get<{ id: number; customer_name: string }[]>("/customers?page_size=200"), enabled: showNew && related.type === "customer" });
  const relOpps = useQuery({ queryKey: ["rel-opps"], queryFn: () => api.get<{ id: number; project_name: string }[]>("/opportunities?page_size=200"), enabled: showNew && related.type === "opportunity" });
  const relLeads = useQuery({ queryKey: ["rel-leads"], queryFn: () => api.get<{ id: number; project_name: string }[]>("/leads?page_size=200"), enabled: showNew && related.type === "lead" });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex gap-2">
          {[["", "tasks.status.all"], ["0", "tasks.status.todo"], ["2", "tasks.status.overdue"], ["1", "tasks.status.done"]].map(([k, key]) => (
            <Button key={k} onClick={() => setStatus(k === "" ? "" : Number(k))}
              className={`px-3 py-1.5 text-sm rounded ${status === (k === "" ? "" : Number(k)) ? "bg-primary text-white" : "bg-background border hover:bg-secondary"}`}>
              {t(key)}
            </Button>
          ))}
        </div>
        <Button onClick={() => setShowNew(true)} className="bg-primary text-white rounded px-4 py-1.5 text-sm">{t("tasks.new")}</Button>
      </div>
      <div className="bg-background rounded-lg shadow">
        {(data?.data ?? []).map((tk) => (
          <div key={tk.id} className="flex items-center justify-between px-4 py-3 border-b last:border-0">
            <div className="flex items-center gap-3 text-sm">
              <span className={`w-1.5 h-1.5 rounded-full ${tk.status === 2 ? "bg-red-500" : tk.status === 1 ? "bg-green-500" : "bg-input"}`} />
              <span className={tk.status === 1 ? "line-through text-gray-400" : ""}>{tk.title}</span>
              <span className={`text-xs ${tk.status === 2 ? "text-destructive" : "text-gray-400"}`}>
                {t(`tasks.status.${TASK_STATUS_KEYS[tk.status]}`)} · {fmtTime(tk.deadline, false) !== "-" ? fmtTime(tk.deadline) : t("common.noDeadline")}
              </span>
              {tk.related && <span className="text-xs text-primary">↳ {tk.related.obj_type}</span>}
            </div>
            {tk.status !== 1 && (
              <Button onClick={() => complete.mutate(tk.id)} className="text-sm border rounded px-3 py-1 hover:bg-secondary">{t("tasks.complete")}</Button>
            )}
          </div>
        ))}
        {!data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("common.empty")}</div>}
      </div>

      {showNew && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setShowNew(false)}>
          <div className="bg-background rounded-lg p-6 w-96 space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium">{t("tasks.new")}</h3>
            <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("tasks.form.title")} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
            <Input className="w-full border rounded px-3 py-2 text-sm" type="datetime-local" value={form.deadline} onChange={(e) => setForm({ ...form, deadline: e.target.value })} />
            <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={related.type} onChange={(e) => setRelated({ type: e.target.value, customer_id: "", opp_id: "", lead_id: "" })}>
              <option value="">关联业务对象（可选：客户/商机/线索）</option>
              <option value="customer">关联客户</option>
              <option value="opportunity">关联商机</option>
              <option value="lead">关联线索</option>
            </NativeSelect>
            {related.type === "customer" && (
              <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={related.customer_id} onChange={(e) => setRelated({ ...related, customer_id: e.target.value })}>
                <option value="">选择客户…</option>
                {(relCustomers.data?.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.customer_name}</option>)}
              </NativeSelect>
            )}
            {related.type === "opportunity" && (
              <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={related.opp_id} onChange={(e) => setRelated({ ...related, opp_id: e.target.value })}>
                <option value="">选择商机…</option>
                {(relOpps.data?.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.project_name}</option>)}
              </NativeSelect>
            )}
            {related.type === "lead" && (
              <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={related.lead_id} onChange={(e) => setRelated({ ...related, lead_id: e.target.value })}>
                <option value="">选择线索…</option>
                {(relLeads.data?.data ?? []).map((l) => <option key={l.id} value={l.id}>{l.project_name}</option>)}
              </NativeSelect>
            )}
            <div className="flex justify-end gap-2">
              <Button onClick={() => setShowNew(false)} className="px-4 py-1.5 text-sm border rounded">{t("common.cancel")}</Button>
              <Button disabled={!form.title} onClick={() => create.mutate({ ...form, deadline: form.deadline ? new Date(form.deadline).toISOString() : null })}
                className="px-4 py-1.5 text-sm bg-primary text-white rounded disabled:opacity-50">{t("common.create")}</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
