/** P18 审批中心（I5）：待我审批 / 我发起 / 已处理 三视图；同意/拒绝（拒绝必填理由）/ 撤回。
 * 审批时间线与 AI 预审面板（A6 建议）随迭代完整版；单据锁定：审批中字段不可改（服务端拦）。 */
import { Button, Textarea } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";

interface TodoItem {
  task_id: string; instance_id: string; biz_type: string;
  biz: { name?: string; money?: number; check_status?: number };
  submitter_id: string; submitter_name?: string; due_at: string | null; time: string;
}
interface MineItem {
  instance_id: string; biz_type: string; status: number;
  biz: { name?: string; money?: number }; time: string;
}
interface DoneItem {
  task_id: string; instance_id: string; biz_type: string; task_status: number;
  comment: string | null; decided_at: string | null; instance_status: number;
  biz: { name?: string; money?: number };
}
const BIZ_LABEL: Record<string, string> = { contract: "合同", receivables: "回款", contract_void: "合同作废" };
const INST_STATUS: Record<number, [string, string]> = {
  0: ["进行中", "bg-blue-100 text-blue-700"], 1: ["已通过", "bg-green-100 text-green-700"],
  2: ["已拒绝", "bg-red-100 text-red-700"], 3: ["已撤回", "bg-secondary text-muted-foreground"],
};
const TASK_STATUS: Record<number, string> = { 1: "同意", 2: "拒绝", 3: "转交", 4: "已改派" };

export default function Approval() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<"todo" | "mine" | "done">("todo");
  const [msg, setMsg] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState<{ instanceId: string } | null>(null);
  const [comment, setComment] = useState("");

  const todo = useQuery({ queryKey: ["ap-todo"], queryFn: () => api.get<TodoItem[]>("/approvals/todo") });
  const mine = useQuery({ queryKey: ["ap-mine"], queryFn: () => api.get<MineItem[]>("/approvals/mine") });
  const done = useQuery({ queryKey: ["ap-done"], queryFn: () => api.get<DoneItem[]>("/approvals/done") });

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["ap-todo"] });
    void qc.invalidateQueries({ queryKey: ["ap-mine"] });
    void qc.invalidateQueries({ queryKey: ["ap-done"] });
    void qc.invalidateQueries({ queryKey: ["contracts"] });
    void qc.invalidateQueries({ queryKey: ["receivables"] });
  };

  const decide = useMutation({
    mutationFn: ({ instanceId, decision, comment }: { instanceId: string; decision: string; comment?: string }) =>
      api.post(`/approvals/${instanceId}/decide`, { decision, comment: comment ?? null }),
    onSuccess: (_r, v) => { setMsg(v.decision === "approve" ? "已同意" : "已拒绝"); setRejecting(null); setComment(""); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "操作失败"),
  });
  const withdraw = useMutation({
    mutationFn: (instanceId: string) => api.post(`/approvals/${instanceId}/withdraw`),
    onSuccess: () => { setMsg("已撤回"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "撤回失败"),
  });

  const money = (n?: number) => (n != null ? `${n.toLocaleString()} 元` : "-");

  return (
    <div className="space-y-4 max-w-4xl">
      <h2 className="text-lg font-semibold">审批中心 <span className="text-xs text-gray-400 font-normal">P18 · 待我审批 / 我发起 / 已处理</span></h2>
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}
      <div className="flex gap-2">
        {[["todo", `待我审批（${todo.data?.data?.length ?? 0}）`], ["mine", "我发起"], ["done", "已处理"]].map(([k, label]) => (
          <Button key={k} onClick={() => setTab(k as typeof tab)}
            className={`px-3 py-1.5 text-sm rounded ${tab === k ? "bg-primary text-white" : "bg-background border"}`}>{label}</Button>
        ))}
      </div>

      {tab === "todo" && (
        <div className="space-y-2">
          {(todo.data?.data ?? []).map((t) => (
            <div key={t.task_id} className="bg-background rounded-lg shadow p-3 text-sm flex items-center gap-3">
              <div className="flex-1 min-w-0">
                <div className="font-medium">{BIZ_LABEL[t.biz_type] ?? t.biz_type}
                  {t.biz.name && ` · ${t.biz.name}`}{t.biz.money != null && ` · ${money(t.biz.money)}`}</div>
                <div className="text-xs text-gray-400 mt-0.5">
                  发起人 {t.submitter_name ?? `#${t.submitter_id}`} · 提交 {fmtTime(t.time)}{t.due_at && ` · SLA ${fmtTime(t.due_at)}`}
                </div>
              </div>
              <Button className="text-green-700 border border-green-300 rounded px-3 py-1.5 text-xs hover:bg-green-50"
                disabled={decide.isPending}
                onClick={() => decide.mutate({ instanceId: t.instance_id, decision: "approve" })}>同意</Button>
              <Button className="text-destructive border border-destructive/40 rounded px-3 py-1.5 text-xs hover:bg-red-50"
                onClick={() => { setRejecting({ instanceId: t.instance_id }); setComment(""); }}>拒绝</Button>
            </div>
          ))}
          {!todo.isLoading && !todo.data?.data?.length && (
            <div className="p-8 text-sm text-gray-400 text-center bg-background rounded-lg">暂无待审批单据</div>
          )}
        </div>
      )}

      {tab === "mine" && (
        <div className="bg-background rounded-lg shadow divide-y">
          {(mine.data?.data ?? []).map((i) => {
            const st = INST_STATUS[i.status] ?? ["?", "bg-secondary"];
            return (
              <div key={i.instance_id} className="px-4 py-2.5 text-sm flex items-center gap-3">
                <div className="flex-1">
                  <span className="font-medium">{BIZ_LABEL[i.biz_type] ?? i.biz_type}</span>
                  {i.biz.name && ` · ${i.biz.name}`}{i.biz.money != null && ` · ${money(i.biz.money)}`}
                  <div className="text-xs text-gray-400">{fmtTime(i.time)}</div>
                </div>
                <span className={`text-xs rounded px-1.5 py-0.5 ${st[1]}`}>{st[0]}</span>
                {i.status === 0 && (
                  <Button className="text-muted-foreground border rounded px-2 py-1 text-xs hover:bg-secondary"
                    disabled={withdraw.isPending} onClick={() => withdraw.mutate(i.instance_id)}>撤回</Button>
                )}
              </div>
            );
          })}
          {!mine.isLoading && !mine.data?.data?.length && (
            <div className="p-8 text-sm text-gray-400 text-center">暂无发起记录（合同/回款提交审批后在这里跟踪）</div>
          )}
        </div>
      )}

      {tab === "done" && (
        <div className="bg-background rounded-lg shadow divide-y">
          {(done.data?.data ?? []).map((t) => (
            <div key={t.task_id} className="px-4 py-2.5 text-sm">
              <div className="flex items-center gap-2">
                <span className={`text-xs rounded px-1.5 py-0.5 ${t.task_status === 1 ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"}`}>
                  {TASK_STATUS[t.task_status] ?? t.task_status}
                </span>
                <span className="font-medium">{BIZ_LABEL[t.biz_type] ?? t.biz_type}</span>
                {t.biz.name && <span className="text-muted-foreground">· {t.biz.name}</span>}
                <span className="ml-auto text-xs text-gray-400">{t.decided_at ? fmtTime(t.decided_at) : ""}</span>
              </div>
              {t.comment && <div className="text-xs text-muted-foreground mt-1">批注：{t.comment}</div>}
            </div>
          ))}
          {!done.isLoading && !done.data?.data?.length && (
            <div className="p-8 text-sm text-gray-400 text-center">暂无已处理记录</div>
          )}
        </div>
      )}

      {rejecting && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setRejecting(null)}>
          <div className="bg-background rounded-lg p-6 w-[460px] space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium text-sm">拒绝审批（必须附理由）</h3>
            <Textarea className="w-full border rounded px-3 py-2 text-sm" rows={4} placeholder="拒绝理由：金额不符 / 材料缺失…"
              value={comment} onChange={(e) => setComment(e.target.value)} />
            <div className="flex justify-end gap-2">
              <Button className="px-4 py-1.5 text-sm border rounded" onClick={() => setRejecting(null)}>取消</Button>
              <Button disabled={comment.trim().length < 2 || decide.isPending}
                onClick={() => decide.mutate({ instanceId: rejecting.instanceId, decision: "reject", comment: comment.trim() })}
                className="px-4 py-1.5 text-sm bg-red-600 text-white rounded disabled:opacity-50">确认拒绝</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
