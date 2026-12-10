/** P38 待审区（批次 2）：proposed 文档审核（maker-checker：创建人不可自审，KB §12）；已驳回反例回流视图。 */
import { Button, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, Textarea } from "@/components/ui";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";
import { useAuthStore } from "@/stores/auth";

interface Doc {
  id: string; space_key: string; title: string; doc_type: string;
  doc_version: number; state: string; chunk_count: number; time: string;
  creator_id: string; creator_name: string;
  reviewer_id?: string | null; review_note?: string | null; reviewed_at?: string | null;
}

interface DocDetail {
  doc_id: string; title: string; state: string; doc_version: number;
  creator_name: string; source_trust: string;
  chunks: { seq: number; text: string; heading_path: string[]; block_kind: number }[];
}

interface Advice {
  deterministic: {
    data_class_current: number; data_class_detected: number; data_class_suggested: number;
    data_class_label: string; data_class_reasons: string[];
    sensitive: { category: string; level: number; count: number; samples: string[] }[];
    duplicates: { doc_id: string; title: string; space_key: string; state: string; reason: string; score: number }[];
    chunk_count: number; chars: number;
  };
  ai: {
    summary: string; key_points: string[]; risk_flags: string[];
    suggested_space?: string | null; suggested_data_class?: number | null;
    confidence?: number | null; ai_generated: boolean;
  } | null;
  degraded: boolean; degraded_reason?: string | null; model?: string | null;
}

const SPACE_LABELS: Record<string, string> = {
  corp_manual: "企业知识", bid_lib: "标书库", tech_lib: "技术库",
  competitor: "竞对情报", manual_upload: "个人上传",
};

export default function PendingReview() {
  const qc = useQueryClient();
  const me = useAuthStore((s) => s.realname);
  const [msg, setMsg] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState<Doc | null>(null);
  const [note, setNote] = useState("");
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [advice, setAdvice] = useState<{ doc: Doc; data: Advice | null; loading: boolean; error?: string } | null>(null);

  const loadAdvice = async (d: Doc) => {
    if (advice?.doc.id === d.id && !advice.error) { setAdvice(null); return; }  // 再点收起
    setAdvice({ doc: d, data: null, loading: true });
    try {
      const r = await api.post<Advice>(`/kb/documents/${d.id}/review-advice`, {});
      setAdvice({ doc: d, data: r.data, loading: false });
    } catch (e) {
      setAdvice({ doc: d, data: null, loading: false, error: e instanceof ApiError ? e.message : "AI 建议生成失败" });
    }
  };

  // 审核决策要有内容依据（maker-checker 不是只看标题）：展开即拉取全文 chunk 序列
  const detail = useQuery({
    queryKey: ["kb-doc-detail", previewId],
    queryFn: () => api.get<DocDetail>(`/kb/documents/${previewId}`),
    enabled: previewId != null,
  });

  const proposed = useQuery({
    queryKey: ["kb-pending"],
    queryFn: () => api.get<Doc[]>("/kb/documents?state=proposed&page_size=200"),
  });
  const rejected = useQuery({
    queryKey: ["kb-rejected"],
    queryFn: () => api.get<Doc[]>("/kb/documents?state=rejected&page_size=50"),
  });

  const review = useMutation({
    mutationFn: ({ id, decision, reviewNote }: { id: string; decision: "approve" | "reject"; reviewNote?: string }) =>
      api.post<{ state: string }>(`/kb/documents/${id}/review`, { decision, note: reviewNote ?? null }),
    onSuccess: (r) => {
      setMsg(r.data?.state === "active" ? "已通过：文档进入检索面" : "已驳回：作者修订后将重回待审");
      setRejecting(null);
      setNote("");
      qc.invalidateQueries({ queryKey: ["kb-pending"] });
      qc.invalidateQueries({ queryKey: ["kb-rejected"] });
      qc.invalidateQueries({ queryKey: ["kb-docs"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "审核操作失败"),
  });

  const items = proposed.data?.data ?? [];
  const rejectedItems = rejected.data?.data ?? [];

  return (
    <div className="space-y-5 max-w-4xl">
      <h2 className="text-lg font-semibold">待审区 <span className="text-xs text-gray-400 font-normal">P38 · maker-checker：审核人 ≠ 创建人（KB §12）</span></h2>
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}

      <div className="bg-background rounded-lg shadow overflow-hidden">
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow>
              <TableHead className="text-left px-4 py-2.5">标题</TableHead>
              <TableHead className="text-left px-4 py-2.5">空间</TableHead>
              <TableHead className="text-left px-4 py-2.5">创建人</TableHead>
              <TableHead className="text-left px-4 py-2.5">分块</TableHead>
              <TableHead className="text-left px-4 py-2.5">提交时间</TableHead>
              <TableHead className="text-left px-4 py-2.5">SLA（3 工作日）</TableHead>
              <TableHead className="text-left px-4 py-2.5">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((d) => {
              const overdue = Date.now() - new Date(d.time).getTime() > 3 * 86400_000;
              return (
                <TableRow key={d.id} className="border-t hover:bg-secondary">
                  <TableCell className="px-4 py-2.5 font-medium">{d.title}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{SPACE_LABELS[d.space_key] ?? d.space_key}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{d.creator_name}{d.creator_name === me && <span className="text-amber-600 text-xs">（本人）</span>}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{d.chunk_count}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{fmtTime(d.time)}</TableCell>
                  <TableCell className="px-4 py-2.5">{overdue ? <span className="text-xs text-destructive">已超时</span> : <span className="text-xs text-gray-400">在时限内</span>}</TableCell>
                  <TableCell className="px-4 py-2.5 space-x-2">
                    <Button className="text-blue-700 border border-blue-300 rounded px-2 py-1 text-xs hover:bg-blue-50"
                      onClick={() => { setPreviewId(previewId === d.id ? null : d.id); setMsg(null); }}>
                      {previewId === d.id ? "收起" : "看内容"}</Button>
                    <Button className="text-purple-700 border border-purple-300 rounded px-2 py-1 text-xs hover:bg-purple-50"
                      onClick={() => loadAdvice(d)}>AI 建议</Button>
                    <Button className="text-green-700 border border-green-300 rounded px-2 py-1 text-xs hover:bg-green-50 disabled:opacity-40"
                      disabled={review.isPending}
                      onClick={() => review.mutate({ id: d.id, decision: "approve" })}>批准</Button>
                    <Button className="text-destructive border border-destructive/40 rounded px-2 py-1 text-xs hover:bg-red-50"
                      onClick={() => { setRejecting(d); setMsg(null); }}>驳回</Button>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
        {previewId && (
          <div className="border-t bg-secondary px-4 py-3 text-sm space-y-2 max-h-96 overflow-y-auto">
            {detail.isLoading && <div className="text-gray-400">加载中…</div>}
            {detail.error && <div className="text-destructive">内容加载失败（可能无权查看）</div>}
            {detail.data?.data?.chunks.map((c) => (
              <div key={c.seq} className="rounded bg-background border px-3 py-2">
                <div className="text-xs text-gray-400 mb-1">
                  #{c.seq}{c.heading_path.length > 0 && ` · ${c.heading_path.join(" › ")}`}
                  {c.block_kind === 2 && " · 表格"}
                </div>
                <div className="whitespace-pre-wrap text-foreground">{c.text}</div>
              </div>
            ))}
            {!detail.isLoading && detail.data?.data && detail.data.data.chunks.length === 0 && (
              <div className="text-gray-400">无可见内容块</div>
            )}
          </div>
        )}
        {!proposed.isLoading && !items.length && (
          <div className="p-8 text-sm text-gray-400 text-center">没有待审文档（competitor/policy 空间入库会到这里）</div>
        )}
      </div>

      {advice && (
        <div className="bg-purple-50 border border-purple-200 rounded-lg p-4 text-sm space-y-2">
          <div className="flex items-center justify-between">
            <div className="font-medium text-purple-900">
              AI 审核建议《{advice.doc.title}》<span className="text-xs font-normal text-purple-500 ml-2">仅辅助，不改变状态（maker-checker 不变）</span>
            </div>
            <Button className="text-xs text-purple-500 hover:underline" onClick={() => setAdvice(null)}>收起</Button>
          </div>
          {advice.loading && <div className="text-purple-700">生成中（本地模型）…</div>}
          {advice.error && <div className="text-destructive">{advice.error}</div>}
          {advice.data && (
            <>
              {advice.data.degraded && (
                <div className="text-xs text-amber-700 bg-amber-50 rounded px-2 py-1">
                  {advice.data.degraded_reason ?? "模型不可用，仅确定性建议"}
                </div>
              )}
              {advice.data.ai && (
                <div className="space-y-1">
                  <div className="text-foreground">{advice.data.ai.summary}</div>
                  {advice.data.ai.key_points.length > 0 && (
                    <div className="text-xs text-muted-foreground">要点：{advice.data.ai.key_points.join("；")}</div>
                  )}
                  {advice.data.ai.risk_flags.length > 0 && (
                    <div className="text-xs text-destructive">风险：{advice.data.ai.risk_flags.join("；")}</div>
                  )}
                  {advice.data.ai.suggested_space && (
                    <div className="text-xs text-muted-foreground">建议空间：{SPACE_LABELS[advice.data.ai.suggested_space] ?? advice.data.ai.suggested_space}
                      {advice.data.ai.suggested_data_class ? ` · 建议密级 L${advice.data.ai.suggested_data_class}` : ""}</div>
                  )}
                  {advice.data.ai.ai_generated && <div className="text-[11px] text-gray-400">摘要由 AI 生成，请以正文为准</div>}
                </div>
              )}
              <div className="text-xs text-muted-foreground">
                密级：当前 L{advice.data.deterministic.data_class_current} · 检测 L{advice.data.deterministic.data_class_detected} ·
                建议 <span className="font-medium">{advice.data.deterministic.data_class_label}</span>
                {advice.data.deterministic.data_class_reasons.length > 0 && `（${advice.data.deterministic.data_class_reasons.join("、")}）`}
                <span className="text-gray-400 ml-2">正文 {advice.data.deterministic.chars} 字 · {advice.data.deterministic.chunk_count} 块</span>
              </div>
              {advice.data.deterministic.sensitive.length > 0 ? (
                <div className="text-xs text-destructive">
                  疑似敏感：{advice.data.deterministic.sensitive.map((s) => `${s.category} ×${s.count}（${s.samples.join("、")}）`).join("；")}
                </div>
              ) : <div className="text-xs text-green-700">未命中敏感信息词表</div>}
              {advice.data.deterministic.duplicates.length > 0 && (
                <div className="text-xs text-amber-700">
                  疑似重复：{advice.data.deterministic.duplicates.map((x) => `${x.title}（${x.reason}）`).join("；")}
                </div>
              )}
            </>
          )}
        </div>
      )}

      {rejectedItems.length > 0 && (
        <div className="bg-background rounded-lg shadow">
          <div className="px-4 py-2.5 text-sm font-medium text-muted-foreground border-b">已驳回（反例回流）</div>
          <div className="divide-y">
            {rejectedItems.map((d) => (
              <div key={d.id} className="px-4 py-2.5 text-sm flex gap-3 items-center">
                <span className="font-medium text-foreground">{d.title}</span>
                <span className="text-xs text-destructive">{d.review_note}</span>
                <span className="ml-auto text-xs text-gray-400">审核人：{d.reviewer_id ?? "-"} · {d.reviewed_at ? fmtTime(d.reviewed_at) : ""}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {rejecting && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setRejecting(null)}>
          <div className="bg-background rounded-lg p-6 w-[480px] space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium text-sm">驳回《{rejecting.title}》（必须附理由）</h3>
            <Textarea className="w-full border rounded px-3 py-2 text-sm" rows={4} placeholder="驳回理由：来源不明 / 内容失实 / 需要补充…"
              value={note} onChange={(e) => setNote(e.target.value)} />
            <div className="flex justify-end gap-2">
              <Button onClick={() => setRejecting(null)} className="px-4 py-1.5 text-sm border rounded">取消</Button>
              <Button disabled={note.trim().length < 2 || review.isPending}
                onClick={() => review.mutate({ id: rejecting.id, decision: "reject", reviewNote: note.trim() })}
                className="px-4 py-1.5 text-sm bg-red-600 text-white rounded disabled:opacity-50">确认驳回</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
