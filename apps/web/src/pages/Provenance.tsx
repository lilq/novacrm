/** P39 出处与失效看板（批次 2）：全空间文档版本/状态/审核留痕 + 问答反馈统计（KB §6.1 被采纳率）。 */
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";

interface Doc {
  id: string; space_key: string; title: string; doc_type: string;
  doc_version: number; state: string; chunk_count: number; time: string; updated: string | null;
  creator_name: string; reviewer_id: string | null; review_note: string | null;
  valid_to: string | null;
}
interface FbSummary {
  adopted: number; rejected: number; adoption_rate: number | null;
  recent_rejections: { comment: string; title: string; time: string }[];
}

const SPACE_LABELS: Record<string, string> = {
  corp_manual: "企业知识", bid_lib: "标书库", tech_lib: "技术库",
  competitor: "竞对情报", manual_upload: "个人上传",
};
const STATE_LABEL: Record<string, string> = {
  active: "已上架", proposed: "待审核", rejected: "已驳回", invalidated: "已失效",
};

export default function Provenance() {
  const docs = useQuery({
    queryKey: ["kb-provenance"],
    queryFn: () => api.get<Doc[]>("/kb/documents?page_size=200"),
    retry: false,
  });
  const fb = useQuery({
    queryKey: ["kb-feedback-summary"],
    queryFn: () => api.get<FbSummary>("/kb/feedback/summary"),
    retry: false,
  });

  const rows = docs.data?.data ?? [];
  const counts = rows.reduce<Record<string, number>>((m, d) => { m[d.state] = (m[d.state] ?? 0) + 1; return m; }, {});
  const s = fb.data?.data;

  return (
    <div className="space-y-5 max-w-5xl">
      <h2 className="text-lg font-semibold">出处与失效看板 <span className="text-xs text-gray-400 font-normal">P39 · 版本 / 状态 / 审核留痕 / 反馈</span></h2>

      <div className="grid grid-cols-4 gap-3 text-sm">
        {Object.entries(STATE_LABEL).map(([k, v]) => (
          <div key={k} className="bg-background rounded-lg shadow px-4 py-3">
            <div className="text-gray-400 text-xs">{v}</div>
            <div className="text-xl font-semibold">{counts[k] ?? 0}</div>
          </div>
        ))}
      </div>

      <div className="bg-background rounded-lg shadow overflow-hidden">
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow>
              <TableHead className="text-left px-4 py-2.5">文档</TableHead>
              <TableHead className="text-left px-4 py-2.5">空间</TableHead>
              <TableHead className="text-left px-4 py-2.5">状态</TableHead>
              <TableHead className="text-left px-4 py-2.5">现行版本</TableHead>
              <TableHead className="text-left px-4 py-2.5">创建人</TableHead>
              <TableHead className="text-left px-4 py-2.5">审核留痕</TableHead>
              <TableHead className="text-left px-4 py-2.5">最近更新</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((d) => (
              <TableRow key={d.id} className="border-t hover:bg-secondary">
                <TableCell className="px-4 py-2.5 font-medium">{d.title}</TableCell>
                <TableCell className="px-4 py-2.5 text-muted-foreground">{SPACE_LABELS[d.space_key] ?? d.space_key}</TableCell>
                <TableCell className="px-4 py-2.5">
                  <span className={`text-xs rounded px-1.5 py-0.5 ${
                    d.state === "active" ? "bg-green-100 text-green-700"
                    : d.state === "proposed" ? "bg-amber-100 text-amber-700"
                    : d.state === "invalidated" ? "bg-secondary text-gray-400" : "bg-red-100 text-red-700"}`}>
                    {STATE_LABEL[d.state] ?? d.state}
                  </span>
                </TableCell>
                <TableCell className="px-4 py-2.5 text-muted-foreground">v{d.doc_version}</TableCell>
                <TableCell className="px-4 py-2.5 text-muted-foreground">{d.creator_name}</TableCell>
                <TableCell className="px-4 py-2.5 text-xs text-muted-foreground">
                  {d.reviewer_id ? `审核人 #${d.reviewer_id}${d.review_note ? `：${d.review_note}` : ""}` : "-"}
                </TableCell>
                <TableCell className="px-4 py-2.5 text-muted-foreground">{d.updated ? fmtTime(d.updated) : fmtTime(d.time)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {!docs.isLoading && !rows.length && (
          <div className="p-8 text-sm text-gray-400 text-center">暂无文档</div>
        )}
      </div>

      <div className="bg-background rounded-lg shadow p-4 space-y-2">
        <div className="text-sm font-medium text-muted-foreground">问答反馈（P40 统计）</div>
        {s ? (
          <>
            <div className="text-sm text-muted-foreground">
              👍 采纳 {s.adopted} · 👎 不准确 {s.rejected}
              {s.adoption_rate != null && <span className="text-green-700"> · 被采纳率 {(s.adoption_rate * 100).toFixed(0)}%</span>}
            </div>
            {s.recent_rejections.length > 0 && (
              <div className="text-xs space-y-1">
                {s.recent_rejections.map((r, i) => (
                  <div key={i} className="text-muted-foreground">《{r.title}》相关回答被标记不准确：{r.comment}（{fmtTime(r.time)}）</div>
                ))}
              </div>
            )}
          </>
        ) : <div className="text-xs text-gray-400">暂无反馈数据（在「问一问」引用卡上点赞/点踩）</div>}
      </div>
    </div>
  );
}
