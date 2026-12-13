/** CC17 技能草案审核（治理台）：列表 → 批准/拒绝 → 导出 PR 工件。
 * 服务端只落草案与审核结论，不写 Git；导出工件由人提交 PR 走 G1/EV1/灰度。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";

interface DraftRow {
  draft_id: string; skill_id: string; intent: string; source_kind: string;
  trace_run_id: string | null; status: string; rationale: string;
  golden_cases: number; time: string | null;
}

const STATUS_LABEL: Record<string, [string, string]> = {
  draft: ["待审核", "bg-amber-100 text-amber-700"],
  submitted: ["已提交", "bg-blue-100 text-blue-700"],
  approved: ["已批准", "bg-green-100 text-green-700"],
  rejected: ["已拒绝", "bg-secondary text-muted-foreground"],
  superseded: ["已取代", "bg-secondary text-gray-400"],
};

export function AiSkillDraftsPanel() {
  const qc = useQueryClient();
  const [status, setStatus] = useState("");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [payload, setPayload] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["skill-drafts", status],
    queryFn: () => api.get<{ drafts: DraftRow[] }>(`/ai/skills/drafts?limit=20${status ? `&status=${status}` : ""}`),
    retry: false,
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["skill-drafts"] });
  const review = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "approve" | "reject" }) =>
      api.post(`/ai/skills/drafts/${id}/review`, { decision, note: note || null }),
    onSuccess: (_r, v) => { setMsg(v.decision === "approve" ? "草案已批准（可导出 PR 工件）" : "草案已拒绝"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "审核失败"),
  });
  const exportPr = useMutation({
    mutationFn: (id: string) => api.get<Record<string, unknown>>(`/ai/skills/drafts/${id}/export`),
    onSuccess: (r) => setPayload(JSON.stringify(r.data, null, 2)),
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "导出失败（需先批准）"),
  });
  if (list.isError) return null;  // 非管理员不展示
  const rows = list.data?.data.drafts ?? [];
  return (
    <div className="bg-background rounded-lg shadow p-4 space-y-3 text-sm">
      <div className="flex items-center gap-2">
        <span className="font-medium">技能草案（CC17 从成功轨迹沉淀）</span>
        <NativeSelect className="border rounded px-2 py-1 text-xs ml-auto" value={status}
          onChange={(e) => setStatus(e.target.value)}>
          <option value="">全部状态</option>
          <option value="draft">待审核</option>
          <option value="approved">已批准</option>
          <option value="rejected">已拒绝</option>
        </NativeSelect>
      </div>
      <div className="flex gap-2 items-center">
        <Input className="border rounded px-2 py-1 text-xs flex-1" placeholder="审核备注（可选）"
          value={note} onChange={(e) => setNote(e.target.value)} />
      </div>
      <Table className="w-full text-sm">
        <TableHeader className="bg-secondary text-muted-foreground"><TableRow>
          <TableHead className="text-left px-3 py-2">技能</TableHead>
          <TableHead className="text-left px-3 py-2">来源</TableHead>
          <TableHead className="text-left px-3 py-2">golden</TableHead>
          <TableHead className="text-left px-3 py-2">状态</TableHead>
          <TableHead className="text-left px-3 py-2">时间</TableHead>
          <TableHead className="text-left px-3 py-2"></TableHead>
        </TableRow></TableHeader>
        <TableBody>
          {rows.map((d) => {
            const st = STATUS_LABEL[d.status] ?? [d.status, "bg-secondary text-muted-foreground"];
            return (
              <TableRow key={d.draft_id} className="border-t">
                <TableCell className="px-3 py-2">
                  <div className="font-mono text-xs">{d.skill_id}</div>
                  <div className="text-[10px] text-gray-400">{d.intent}{d.trace_run_id ? ` · run ${d.trace_run_id}` : ""}</div>
                </TableCell>
                <TableCell className="px-3 py-2 text-xs">{d.source_kind}</TableCell>
                <TableCell className="px-3 py-2 text-xs">{d.golden_cases}</TableCell>
                <TableCell className="px-3 py-2"><span className={`text-xs rounded px-1.5 py-0.5 ${st[1]}`}>{st[0]}</span></TableCell>
                <TableCell className="px-3 py-2 text-xs text-muted-foreground">{d.time ? fmtTime(d.time) : "-"}</TableCell>
                <TableCell className="px-3 py-2 text-right space-x-2">
                  {(d.status === "draft" || d.status === "submitted") && <>
                    <Button className="text-xs rounded border px-2 py-0.5" disabled={review.isPending}
                      onClick={() => review.mutate({ id: d.draft_id, decision: "approve" })}>批准</Button>
                    <Button className="text-xs rounded border px-2 py-0.5 text-destructive" disabled={review.isPending}
                      onClick={() => review.mutate({ id: d.draft_id, decision: "reject" })}>拒绝</Button>
                  </>}
                  {d.status === "approved" && (
                    <Button className="text-xs rounded border px-2 py-0.5" disabled={exportPr.isPending}
                      onClick={() => exportPr.mutate(d.draft_id)}>导出 PR 工件</Button>
                  )}
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
      {!rows.length && <div className="text-xs text-gray-400">暂无草案（运行记录页「存为技能」生成）</div>}
      {msg && <div className="text-xs text-muted-foreground">{msg}</div>}
      {payload && <pre className="bg-secondary rounded p-2 text-xs whitespace-pre-wrap max-h-64 overflow-auto">{payload}</pre>}
    </div>
  );
}
