/** P37 知识库管理：文档列表（五空间 Tab）+ 上传（md/txt/pdf 文本层）+ 粘贴入库 + 批次 2 生命周期操作（更新/失效）。 */
import { Button, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, Textarea } from "@/components/ui";
import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";

interface Doc {
  id: string; space_key: string; title: string; doc_type: string;
  doc_version: number; state: string; chunk_count: number; time: string;
  creator_id: string; creator_name: string;
  reviewer_id?: string | null; review_note?: string | null;
}
interface DocDetail {
  doc_id: string; title: string; state: string; doc_version: number;
  creator_name: string; source_trust: string;
  chunks: { seq: number; text: string; heading_path: string[]; block_kind: number }[];
}

const SPACES: [string, string][] = [
  ["corp_manual", "企业知识"],
  ["bid_lib", "标书库"],
  ["tech_lib", "技术库"],
  ["policy", "制度库"],
  ["precedent", "先例库"],
  ["competitor", "竞对情报"],
  ["manual_upload", "个人上传"],
];

const STATE_BADGE: Record<string, string> = {
  active: "bg-green-100 text-green-700",
  proposed: "bg-amber-100 text-amber-700",
  rejected: "bg-red-100 text-red-700",
  invalidated: "bg-secondary text-gray-400",
};
const STATE_LABEL: Record<string, string> = {
  active: "已上架", proposed: "待审核", rejected: "已驳回", invalidated: "已失效",
};

export default function Knowledge() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [space, setSpace] = useState("corp_manual");
  const [msg, setMsg] = useState<string | null>(null);
  const [showText, setShowText] = useState(false);
  const [textForm, setTextForm] = useState({ title: "", content: "" });
  const [editDoc, setEditDoc] = useState<Doc | null>(null);
  const [editContent, setEditContent] = useState("");
  const [viewId, setViewId] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  // 文档详情（元数据 + 全文 chunk 序列）：入库前核对内容、版本化更新前看现状
  const detail = useQuery({
    queryKey: ["kb-doc-detail", viewId],
    queryFn: () => api.get<DocDetail>(`/kb/documents/${viewId}`),
    enabled: viewId != null,
  });

  const docs = useQuery({
    queryKey: ["kb-docs", space],
    queryFn: () => api.get<Doc[]>(`/kb/documents?space_key=${space}`),
    retry: false,
  });
  const pendingCount = useQuery({
    queryKey: ["kb-pending-count"],
    queryFn: () => api.get<Doc[]>("/kb/documents?state=proposed&page_size=200"),
    retry: false,
  });

  const upload = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      form.append("space_key", space);
      const auth = (await import("@/stores/auth")).useAuthStore.getState();
      const headers = { Authorization: `Bearer ${auth.token}`, "X-Tenant-Id": String(auth.tenantId) };
      const resp = await fetch(`/api/v1/kb/documents`, { method: "POST", headers, body: form });
      const json = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        const msg = json?.detail?.errors?.[0] ?? json?.detail?.message ?? json?.code ?? `HTTP ${resp.status}`;
        throw new Error(typeof msg === "string" ? msg : "上传失败");
      }
      let data = json.data as { chunks?: number; duplicate?: boolean; title: string; state?: string; async?: boolean; run_key?: string };
      if (data.async && data.run_key) {
        // 异步流水线（>2MB）：轮询状态，把「解析中/嵌入中」真实反馈给上传者
        const deadline = Date.now() + 180_000;
        while (Date.now() < deadline) {
          await new Promise((r) => setTimeout(r, 1500));
          const st = await fetch(`/api/v1/kb/ingest/${data.run_key}`, { headers });
          const sj = await st.json().catch(() => ({}));
          if (!st.ok) throw new Error(sj?.detail?.errors?.[0] ?? `状态查询失败 HTTP ${st.status}`);
          const status = sj?.data?.status as string;
          if (status === "done") {
            const embed = (sj?.data?.nodes ?? []).filter((n: { node: string; status: string }) => n.node === "embed" && n.status === "ok").pop();
            return { ...data, chunks: embed?.output?.chunks, state: embed?.output?.state, duplicate: embed?.output?.duplicate };
          }
          if (status === "failed") throw new Error(sj?.data?.failed?.error ?? "后台解析/嵌入失败");
        }
        throw new Error("后台处理超时（>3 分钟），请到文档列表确认或重试");
      }
      return data;
    },
    onSuccess: (d) => {
      setMsg(d.async
        ? `《${d.title}》已入库（${d.chunks ?? 0} 块${d.state === "proposed" ? "，待审核" : ""}）`
        : (d.state === "proposed" ? "已入待审区（竞对类内容需另一成员审核后才可检索）" : null));
      qc.invalidateQueries({ queryKey: ["kb-docs"] });
      qc.invalidateQueries({ queryKey: ["kb-pending-count"] });
    },
    onError: (e) => setMsg(e instanceof Error ? e.message : "上传失败"),
  });

  const createText = useMutation({
    mutationFn: () => api.post<{ chunks: number; duplicate: boolean; state?: string }>("/kb/documents/text", {
      space_key: space, title: textForm.title, content: textForm.content,
    }),
    onSuccess: (r) => {
      setMsg(r.data?.state === "proposed" ? "已入待审区（competitor 空间强制双人审）" : null);
      setTextForm({ title: "", content: "" });
      setShowText(false);
      qc.invalidateQueries({ queryKey: ["kb-docs"] });
      qc.invalidateQueries({ queryKey: ["kb-pending-count"] });
    },
    onError: (e) => setMsg(e instanceof Error ? e.message : "入库失败"),
  });

  const saveDoc = useMutation({
    mutationFn: () => api.put<{ version: number }>(`/kb/documents/${editDoc!.id}`, { content: editContent }),
    onSuccess: (r) => {
      setMsg(`已更新为 v${r.data?.version}（旧版本仍可回看，但不再参与检索）`);
      setEditDoc(null);
      qc.invalidateQueries({ queryKey: ["kb-docs"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "更新失败"),
  });

  // V3-P2-2：知识图谱重建（确定性抽取；供 Agentic RAG 多跳扩展）
  const graphIndex = useMutation({
    mutationFn: (docId: string) => api.post<{ scanned: number; edges: number }>(`/kb/documents/${docId}/graph/index`, {}),
    onSuccess: (r) => setMsg(`图谱已重建：扫描 ${r.data.scanned} 块，写入 ${r.data.edges} 条边`),
    onError: (e) => setMsg(e instanceof Error ? e.message : "图谱重建失败"),
  });

  const invalidateDoc = useMutation({
    mutationFn: (doc: Doc) => api.del<{ state: string }>(`/kb/documents/${doc.id}`),
    onSuccess: () => {
      setMsg(null);
      qc.invalidateQueries({ queryKey: ["kb-docs"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "失效失败"),
  });

  const disabled = docs.error instanceof ApiError && (docs.error as ApiError).code === "KB.DISABLED";
  const nPending = (pendingCount.data?.data ?? []).length;

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h2 className="text-lg font-semibold">知识库管理 <span className="text-xs text-gray-400 font-normal">P37</span></h2>
        <div className="flex gap-2 items-center">
          <Button onClick={() => navigate("/kb-review")}
            className="border rounded px-3 py-1.5 text-sm hover:bg-secondary relative">
            🔍 待审区
            {nPending > 0 && <span className="absolute -top-1.5 -right-1.5 bg-amber-500 text-white text-[10px] rounded-full px-1.5 py-0.5">{nPending}</span>}
          </Button>
          <Button onClick={() => navigate("/kb-provenance")} className="border rounded px-3 py-1.5 text-sm hover:bg-secondary">🧭 出处与失效</Button>
          <Button onClick={() => setShowText(true)} className="border rounded px-3 py-1.5 text-sm hover:bg-secondary">📝 粘贴文本入库</Button>
          <Button onClick={() => fileRef.current?.click()} disabled={upload.isPending}
            className="bg-primary text-white rounded px-3 py-1.5 text-sm disabled:opacity-50">
            {upload.isPending ? "解析入库中…" : "📤 上传文档（md/txt/pdf/docx）"}
          </Button>
          <Input ref={fileRef} type="file" accept=".md,.markdown,.txt,.pdf,.docx" className="hidden"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
        </div>
      </div>

      <div className="flex rounded border overflow-hidden text-sm w-fit">
        {SPACES.map(([k, v]) => (
          <Button key={k} className={`px-3 py-1.5 ${space === k ? "bg-primary text-white" : "bg-background hover:bg-secondary"}`}
            onClick={() => setSpace(k)}>{v}{k === "competitor" && " ·双人审"}</Button>
        ))}
      </div>

      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}
      {disabled && (
        <div className="text-sm text-amber-700 bg-amber-50 rounded px-3 py-2">
          知识库未开启（ff_rag）：请管理员在设置页开启后刷新
        </div>
      )}

      {!disabled && (
        <div className="bg-background rounded-lg shadow overflow-hidden">
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow>
                <TableHead className="text-left px-4 py-2.5">标题</TableHead>
                <TableHead className="text-left px-4 py-2.5">状态</TableHead>
                <TableHead className="text-left px-4 py-2.5">类型</TableHead>
                <TableHead className="text-left px-4 py-2.5">版本</TableHead>
                <TableHead className="text-left px-4 py-2.5">分块数</TableHead>
                <TableHead className="text-left px-4 py-2.5">入库时间</TableHead>
                <TableHead className="text-left px-4 py-2.5">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(docs.data?.data ?? []).map((d) => (
                <TableRow key={d.id} className="border-t hover:bg-secondary">
                  <TableCell className="px-4 py-2.5 font-medium">
                    {d.title}
                    {d.review_note && d.state === "rejected" && (
                      <div className="text-xs text-destructive font-normal mt-0.5">驳回：{d.review_note}</div>
                    )}
                  </TableCell>
                  <TableCell className="px-4 py-2.5">
                    <span className={`text-xs rounded px-1.5 py-0.5 ${STATE_BADGE[d.state] ?? "bg-secondary text-muted-foreground"}`}>
                      {STATE_LABEL[d.state] ?? d.state}
                    </span>
                  </TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground uppercase">{d.doc_type}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">v{d.doc_version}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{d.chunk_count}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{fmtTime(d.time)}</TableCell>
                  <TableCell className="px-4 py-2.5 space-x-2">
                    {d.state !== "invalidated" && (
                      <>
                        <Button className="text-muted-foreground hover:underline text-xs"
                          onClick={() => setViewId(viewId === d.id ? null : d.id)}>{viewId === d.id ? "收起" : "查看"}</Button>
                        <Button className="text-primary hover:underline text-xs"
                          onClick={() => { setEditDoc(d); setEditContent(""); }}>更新</Button>
                        <Button className="text-indigo-600 hover:underline text-xs" disabled={graphIndex.isPending}
                          onClick={() => graphIndex.mutate(d.id)}>图谱</Button>
                        <Button className="text-destructive hover:underline text-xs" disabled={invalidateDoc.isPending}
                          onClick={() => { if (confirm(`失效「${d.title}」？失效后不可见、不可检索。`)) invalidateDoc.mutate(d); }}>失效</Button>
                      </>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {viewId && (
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
          {!docs.isLoading && !docs.data?.data?.length && (
            <div className="p-8 text-sm text-gray-400 text-center">该空间暂无文档（上传 md/txt/pdf 或粘贴文本）</div>
          )}
        </div>
      )}

      {showText && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setShowText(false)}>
          <div className="bg-background rounded-lg p-6 w-[640px] space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium text-sm">粘贴文本入库（{SPACES.find(([k]) => k === space)?.[1]}）</h3>
            <Input className="w-full border rounded px-3 py-2 text-sm" placeholder="文档标题 *"
              value={textForm.title} onChange={(e) => setTextForm({ ...textForm, title: e.target.value })} />
            <Textarea className="w-full border rounded px-3 py-2 text-sm font-mono" rows={10}
              placeholder="粘贴制度/方案/答问口径文本（支持 Markdown 标题与表格，结构感知切分）…"
              value={textForm.content} onChange={(e) => setTextForm({ ...textForm, content: e.target.value })} />
            {createText.isPending && <div className="text-sm text-gray-400">切分+嵌入中（约 1-3 秒/千字）…</div>}
            <div className="flex justify-end gap-2">
              <Button onClick={() => setShowText(false)} className="px-4 py-1.5 text-sm border rounded">取消</Button>
              <Button disabled={!textForm.title || textForm.content.trim().length < 30 || createText.isPending}
                onClick={() => createText.mutate()}
                className="px-4 py-1.5 text-sm bg-primary text-white rounded disabled:opacity-50">入库</Button>
            </div>
          </div>
        </div>
      )}

      {editDoc && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setEditDoc(null)}>
          <div className="bg-background rounded-lg p-6 w-[640px] space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium text-sm">更新《{editDoc.title}》 → v{editDoc.doc_version + 1}（旧版本可回看、不可检索）</h3>
            <Textarea className="w-full border rounded px-3 py-2 text-sm font-mono" rows={10}
              placeholder="粘贴新版全文（提交即整体替换并重新切分嵌入）…"
              value={editContent} onChange={(e) => setEditContent(e.target.value)} />
            {saveDoc.isPending && <div className="text-sm text-gray-400">切分+嵌入中…</div>}
            <div className="flex justify-end gap-2">
              <Button onClick={() => setEditDoc(null)} className="px-4 py-1.5 text-sm border rounded">取消</Button>
              <Button disabled={editContent.trim().length < 30 || saveDoc.isPending}
                onClick={() => saveDoc.mutate()}
                className="px-4 py-1.5 text-sm bg-primary text-white rounded disabled:opacity-50">保存新版本</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
