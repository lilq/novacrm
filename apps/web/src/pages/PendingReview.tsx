/** P38 待审区（批次 2）：proposed 文档审核（maker-checker：创建人不可自审，KB §12）；已驳回反例回流视图。 */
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

      <div className="bg-white rounded-lg shadow overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr>
              <th className="text-left px-4 py-2.5">标题</th>
              <th className="text-left px-4 py-2.5">空间</th>
              <th className="text-left px-4 py-2.5">创建人</th>
              <th className="text-left px-4 py-2.5">分块</th>
              <th className="text-left px-4 py-2.5">提交时间</th>
              <th className="text-left px-4 py-2.5">SLA（3 工作日）</th>
              <th className="text-left px-4 py-2.5">操作</th>
            </tr>
          </thead>
          <tbody>
            {items.map((d) => {
              const overdue = Date.now() - new Date(d.time).getTime() > 3 * 86400_000;
              return (
                <tr key={d.id} className="border-t hover:bg-gray-50">
                  <td className="px-4 py-2.5 font-medium">{d.title}</td>
                  <td className="px-4 py-2.5 text-gray-500">{SPACE_LABELS[d.space_key] ?? d.space_key}</td>
                  <td className="px-4 py-2.5 text-gray-500">{d.creator_name}{d.creator_name === me && <span className="text-amber-600 text-xs">（本人）</span>}</td>
                  <td className="px-4 py-2.5 text-gray-500">{d.chunk_count}</td>
                  <td className="px-4 py-2.5 text-gray-500">{fmtTime(d.time)}</td>
                  <td className="px-4 py-2.5">{overdue ? <span className="text-xs text-red-600">已超时</span> : <span className="text-xs text-gray-400">在时限内</span>}</td>
                  <td className="px-4 py-2.5 space-x-2">
                    <button className="text-blue-700 border border-blue-300 rounded px-2 py-1 text-xs hover:bg-blue-50"
                      onClick={() => { setPreviewId(previewId === d.id ? null : d.id); setMsg(null); }}>
                      {previewId === d.id ? "收起" : "看内容"}</button>
                    <button className="text-green-700 border border-green-300 rounded px-2 py-1 text-xs hover:bg-green-50 disabled:opacity-40"
                      disabled={review.isPending}
                      onClick={() => review.mutate({ id: d.id, decision: "approve" })}>批准</button>
                    <button className="text-red-600 border border-red-300 rounded px-2 py-1 text-xs hover:bg-red-50"
                      onClick={() => { setRejecting(d); setMsg(null); }}>驳回</button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {previewId && (
          <div className="border-t bg-gray-50 px-4 py-3 text-sm space-y-2 max-h-96 overflow-y-auto">
            {detail.isLoading && <div className="text-gray-400">加载中…</div>}
            {detail.error && <div className="text-red-600">内容加载失败（可能无权查看）</div>}
            {detail.data?.data?.chunks.map((c) => (
              <div key={c.seq} className="rounded bg-white border px-3 py-2">
                <div className="text-xs text-gray-400 mb-1">
                  #{c.seq}{c.heading_path.length > 0 && ` · ${c.heading_path.join(" › ")}`}
                  {c.block_kind === 2 && " · 表格"}
                </div>
                <div className="whitespace-pre-wrap text-gray-700">{c.text}</div>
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

      {rejectedItems.length > 0 && (
        <div className="bg-white rounded-lg shadow">
          <div className="px-4 py-2.5 text-sm font-medium text-gray-600 border-b">已驳回（反例回流）</div>
          <div className="divide-y">
            {rejectedItems.map((d) => (
              <div key={d.id} className="px-4 py-2.5 text-sm flex gap-3 items-center">
                <span className="font-medium text-gray-700">{d.title}</span>
                <span className="text-xs text-red-500">{d.review_note}</span>
                <span className="ml-auto text-xs text-gray-400">审核人：{d.reviewer_id ?? "-"} · {d.reviewed_at ? fmtTime(d.reviewed_at) : ""}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {rejecting && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setRejecting(null)}>
          <div className="bg-white rounded-lg p-6 w-[480px] space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium text-sm">驳回《{rejecting.title}》（必须附理由）</h3>
            <textarea className="w-full border rounded px-3 py-2 text-sm" rows={4} placeholder="驳回理由：来源不明 / 内容失实 / 需要补充…"
              value={note} onChange={(e) => setNote(e.target.value)} />
            <div className="flex justify-end gap-2">
              <button onClick={() => setRejecting(null)} className="px-4 py-1.5 text-sm border rounded">取消</button>
              <button disabled={note.trim().length < 2 || review.isPending}
                onClick={() => review.mutate({ id: rejecting.id, decision: "reject", reviewNote: note.trim() })}
                className="px-4 py-1.5 text-sm bg-red-600 text-white rounded disabled:opacity-50">确认驳回</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
