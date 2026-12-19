/** AI 经营周报制品（AI_INSIGHT_GOVERNANCE_DESIGN §4.1）：报告列表 / 版本正文 / 复核项 / 批准 / 发布。
 * 挂在 P35 报表中心内，不新增路由（双端页面矩阵不变）；生成/批准/发布仅租户管理员。
 */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { api } from "@/api/client";
import { CARD, Notice, errMsg, useMsg } from "./i7ui";

interface AiReportMeta {
  report_id: string; title: string; period_start: string; period_end: string;
  status: string; current_revision: number | null; degraded: boolean | null;
  degraded_reason: string | null; generated_by: string | null;
}
interface AiReportDetail extends AiReportMeta { content_md: string; review_batch_id?: string }
interface ReviewItem {
  item_key: string; item_type: string; summary: string; decision: string;
  risk: string | null; score: number | null;
}
interface ReviewBatch { batch_id: string; status: string; total: number; items: ReviewItem[] }

const STATUS_LABEL: Record<string, string> = {
  draft: "草稿", in_review: "待复核", approved: "已批准", published: "已发布",
  archived: "已归档", superseded: "已被替代", discarded: "已废弃",
};

export default function AiReportsSection({ canManage }: { canManage: boolean }) {
  const qc = useQueryClient();
  const m = useMsg();
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const list = useQuery({
    queryKey: ["insight-reports"],
    queryFn: () => api.get<AiReportMeta[]>("/insight-reports"),
    retry: false,
  });
  const detail = useQuery({
    queryKey: ["insight-report", selectedId],
    queryFn: () => api.get<AiReportDetail>(`/insight-reports/${selectedId}`),
    enabled: !!selectedId,
    retry: false,
  });
  const batch = useQuery({
    queryKey: ["insight-report-review", detail.data?.data.review_batch_id],
    queryFn: () => api.get<ReviewBatch>(`/reviews/batches/${detail.data!.data.review_batch_id}`),
    enabled: !!detail.data?.data.review_batch_id,
    retry: false,
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["insight-reports"] });
    qc.invalidateQueries({ queryKey: ["insight-report"] });
    qc.invalidateQueries({ queryKey: ["insight-report-review"] });
  };
  const generate = useMutation({
    mutationFn: () => api.post<{ report_id: string; workspace?: { run_id?: string } }>("/insight-reports/weekly/generate", { period: "last_week" }),
    onSuccess: (r) => {
      m.ok(r.data.workspace?.run_id
        ? `已生成 AI 经营周报（待复核）；草稿已写入工作区 run ${r.data.workspace.run_id}`
        : "已生成 AI 经营周报（待复核）");
      setSelectedId(r.data.report_id);
      refresh();
    },
    onError: (e) => m.err(e, "生成失败（确认 ff_report_artifact 已开启）"),
  });
  const approve = useMutation({
    mutationFn: (id: string) => api.post(`/insight-reports/${id}/approve`, {}),
    onSuccess: () => { m.ok("报告已批准"); refresh(); },
    onError: (e) => m.err(e, "批准失败"),
  });
  const publish = useMutation({
    mutationFn: (id: string) => api.post<{ published_artifact?: { storage_key?: string } }>(
      `/insight-reports/${id}/publish`, { channels: ["inbox"] }),
    onSuccess: (r) => {
      m.ok(r.data.published_artifact
        ? "已发布到站内渠道；工作区草稿已提升为正式工件"
        : "已发布到站内渠道");
      refresh();
    },
    onError: (e) => m.err(e, "发布失败"),
  });
  const decide = useMutation({
    mutationFn: ({ batchId, itemKey, decision }: { batchId: string; itemKey: string; decision: string }) =>
      api.post(`/reviews/batches/${batchId}/decide`, { items: [{ item_key: itemKey, decision }] }),
    onSuccess: () => refresh(),
    onError: (e) => m.err(e, "复核决策失败"),
  });
  const commit = useMutation({
    mutationFn: (batchId: string) => api.post(`/reviews/batches/${batchId}/commit`, {}),
    onSuccess: () => { m.ok("已提交复核项"); refresh(); },
    onError: (e) => m.err(e, "提交复核失败"),
  });

  const d = detail.data?.data;
  const b = batch.data?.data;
  const reports = list.data?.data ?? [];

  return (
    <div className="space-y-3">
      <Notice msg={m.msg} />
      <div className="flex items-center justify-between">
        <div className="text-sm text-muted-foreground">
          报告制品：事实包 + 版本 + 复核 + 发布台账。缺数据会显式降级，不把“无数据”写成“零业务”。
        </div>
        {canManage && <Button onClick={() => generate.mutate()} disabled={generate.isPending}>生成本周报告</Button>}
      </div>
      {list.isError && (
        <div className="text-sm text-amber-700 bg-amber-50 rounded px-3 py-2">
          {errMsg(list.error, "AI 周报未开启或加载失败（需租户管理员开启 ff_report_artifact）")}
        </div>
      )}
      <div className="flex gap-4 items-start">
        <div className={`${CARD} p-2 w-64 shrink-0 space-y-1`}>
          {reports.map((r) => (
            <Button key={r.report_id} onClick={() => setSelectedId(r.report_id)}
              className={`w-full text-left px-3 py-2 rounded text-sm ${selectedId === r.report_id ? "bg-primary text-white" : "hover:bg-secondary"}`}>
              <span className="block">{r.period_start} ~ {r.period_end}</span>
              <span className="block text-xs opacity-80">{STATUS_LABEL[r.status] ?? r.status}
                {r.degraded ? " · 已降级" : ""}</span>
            </Button>
          ))}
          {!reports.length && !list.isLoading && <div className="p-3 text-xs text-muted-foreground">暂无报告；管理员可点击“生成本周报告”。</div>}
        </div>
        <div className="flex-1 min-w-0 space-y-3">
          {d && (
            <>
              <div className={`${CARD} p-4 space-y-2`}>
                <div className="flex items-center justify-between">
                  <div className="font-medium">{d.title}</div>
                  <div className="text-xs text-muted-foreground">
                    {STATUS_LABEL[d.status] ?? d.status} · v{d.current_revision ?? "-"} · {d.generated_by ?? "-"}
                  </div>
                </div>
                {d.degraded && (
                  <div className="text-xs text-amber-700 bg-amber-50 rounded px-2 py-1">
                    数据降级：{d.degraded_reason ?? "部分数据缺失"}（不要将缺失数据视为零业务）
                  </div>
                )}
                {canManage && (
                  <div className="flex gap-2">
                    {d.status === "in_review" && <Button onClick={() => approve.mutate(d.report_id)}>批准报告</Button>}
                    {d.status === "approved" && <Button onClick={() => publish.mutate(d.report_id)}>发布到站内</Button>}
                  </div>
                )}
                <pre className="whitespace-pre-wrap text-sm leading-6 font-sans">{d.content_md}</pre>
              </div>
              {b && (
                <div className={`${CARD} overflow-hidden`}>
                  <div className="flex items-center justify-between px-4 py-3 border-b text-sm">
                    <span>复核项（{b.items.filter((i) => i.decision === "pending").length} 待决 / {b.total}）</span>
                    {canManage && <Button onClick={() => commit.mutate(b.batch_id)}>提交已批准项</Button>}
                  </div>
                  <Table className="w-full text-sm">
                    <TableHeader className="bg-secondary text-muted-foreground">
                      <TableRow>
                        <TableHead className="text-left px-4 py-2">类型</TableHead>
                        <TableHead className="text-left px-4 py-2">内容</TableHead>
                        <TableHead className="text-left px-4 py-2">决策</TableHead>
                        <TableHead className="text-left px-4 py-2">操作</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {b.items.map((i) => (
                        <TableRow key={i.item_key} className="border-t">
                          <TableCell className="px-4 py-2 text-muted-foreground">{i.item_type}</TableCell>
                          <TableCell className="px-4 py-2">{i.summary}</TableCell>
                          <TableCell className="px-4 py-2">{i.decision}</TableCell>
                          <TableCell className="px-4 py-2 space-x-2">
                            {canManage && i.decision === "pending" && (
                              <>
                                <Button className="text-xs" onClick={() => decide.mutate({ batchId: b.batch_id, itemKey: i.item_key, decision: "approve" })}>通过</Button>
                                <Button className="text-xs" onClick={() => decide.mutate({ batchId: b.batch_id, itemKey: i.item_key, decision: "reject" })}>拒绝</Button>
                              </>
                            )}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                  {!b.items.length && <div className="p-6 text-sm text-muted-foreground text-center">本报告没有复核项</div>}
                </div>
              )}
              {detail.isError && <div className="text-sm text-red-600">{errMsg(detail.error, "报告加载失败")}</div>}
            </>
          )}
          {!d && <div className={`${CARD} p-8 text-sm text-muted-foreground text-center`}>选择左侧报告查看正文与复核项</div>}
        </div>
      </div>
    </div>
  );
}
