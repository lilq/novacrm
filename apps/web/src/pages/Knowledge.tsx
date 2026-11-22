/** P37 知识库管理：文档列表（五空间 Tab）+ 上传（md/txt/pdf 文本层）+ 粘贴文本入库。 */
import { useRef, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";

interface Doc {
  id: string; space_key: string; title: string; doc_type: string;
  doc_version: number; state: string; chunk_count: number; time: string;
}

const SPACES: [string, string][] = [
  ["corp_manual", "企业知识"],
  ["bid_lib", "标书库"],
  ["tech_lib", "技术库"],
  ["competitor", "竞对情报"],
  ["manual_upload", "个人上传"],
];

export default function Knowledge() {
  const qc = useQueryClient();
  const [space, setSpace] = useState("corp_manual");
  const [msg, setMsg] = useState<string | null>(null);
  const [showText, setShowText] = useState(false);
  const [textForm, setTextForm] = useState({ title: "", content: "" });
  const fileRef = useRef<HTMLInputElement>(null);

  const docs = useQuery({
    queryKey: ["kb-docs", space],
    queryFn: () => api.get<Doc[]>(`/kb/documents?space_key=${space}`),
    retry: false,
  });

  const upload = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      form.append("space_key", space);
      const auth = (await import("@/stores/auth")).useAuthStore.getState();
      const resp = await fetch(`/api/v1/kb/documents`, {
        method: "POST",
        headers: { Authorization: `Bearer ${auth.token}`, "X-Tenant-Id": String(auth.tenantId) },
        body: form,
      });
      const json = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        const msg = json?.detail?.errors?.[0] ?? json?.detail?.message ?? json?.code ?? `HTTP ${resp.status}`;
        throw new Error(typeof msg === "string" ? msg : "上传失败");
      }
      return json.data as { chunks: number; duplicate: boolean; title: string };
    },
    onSuccess: () => {
      setMsg(null);
      qc.invalidateQueries({ queryKey: ["kb-docs"] });
    },
    onError: (e) => setMsg(e instanceof Error ? e.message : "上传失败"),
  });

  const createText = useMutation({
    mutationFn: () => api.post<{ chunks: number; duplicate: boolean }>("/kb/documents/text", {
      space_key: space, title: textForm.title, content: textForm.content,
    }),
    onSuccess: () => {
      setMsg(null);
      setTextForm({ title: "", content: "" });
      setShowText(false);
      qc.invalidateQueries({ queryKey: ["kb-docs"] });
    },
    onError: (e) => {
      const d = e instanceof ApiError ? (e.detail as { detail?: { errors?: string[] } } | undefined)?.detail : undefined;
      setMsg(d?.errors?.[0] ?? (e instanceof Error ? e.message : "入库失败"));
    },
  });

  const disabled = docs.error instanceof ApiError && (docs.error as ApiError).code === "KB.DISABLED";

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h2 className="text-lg font-semibold">知识库管理 <span className="text-xs text-gray-400 font-normal">P37</span></h2>
        <div className="flex gap-2">
          <button onClick={() => setShowText(true)} className="border rounded px-3 py-1.5 text-sm hover:bg-gray-50">📝 粘贴文本入库</button>
          <button onClick={() => fileRef.current?.click()} disabled={upload.isPending}
            className="bg-blue-600 text-white rounded px-3 py-1.5 text-sm disabled:opacity-50">
            {upload.isPending ? "解析入库中…" : "📤 上传文档（md/txt/pdf）"}
          </button>
          <input ref={fileRef} type="file" accept=".md,.markdown,.txt,.pdf" className="hidden"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
        </div>
      </div>

      <div className="flex rounded border overflow-hidden text-sm w-fit">
        {SPACES.map(([k, v]) => (
          <button key={k} className={`px-3 py-1.5 ${space === k ? "bg-blue-600 text-white" : "bg-white hover:bg-gray-50"}`}
            onClick={() => setSpace(k)}>{v}</button>
        ))}
      </div>

      {msg && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{msg}</div>}
      {disabled && (
        <div className="text-sm text-amber-700 bg-amber-50 rounded px-3 py-2">
          知识库未开启（ff_rag）：请管理员在设置页开启后刷新
        </div>
      )}

      {!disabled && (
        <div className="bg-white rounded-lg shadow overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500">
              <tr>
                <th className="text-left px-4 py-2.5">标题</th>
                <th className="text-left px-4 py-2.5">类型</th>
                <th className="text-left px-4 py-2.5">版本</th>
                <th className="text-left px-4 py-2.5">分块数</th>
                <th className="text-left px-4 py-2.5">入库时间</th>
              </tr>
            </thead>
            <tbody>
              {(docs.data?.data ?? []).map((d) => (
                <tr key={d.id} className="border-t hover:bg-gray-50">
                  <td className="px-4 py-2.5 font-medium">{d.title}</td>
                  <td className="px-4 py-2.5 text-gray-500 uppercase">{d.doc_type}</td>
                  <td className="px-4 py-2.5 text-gray-500">v{d.doc_version}</td>
                  <td className="px-4 py-2.5 text-gray-500">{d.chunk_count}</td>
                  <td className="px-4 py-2.5 text-gray-500">{fmtTime(d.time)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!docs.isLoading && !docs.data?.data?.length && (
            <div className="p-8 text-sm text-gray-400 text-center">该空间暂无文档（上传 md/txt/pdf 或粘贴文本）</div>
          )}
        </div>
      )}

      {showText && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setShowText(false)}>
          <div className="bg-white rounded-lg p-6 w-[640px] space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium text-sm">粘贴文本入库（{SPACES.find(([k]) => k === space)?.[1]}）</h3>
            <input className="w-full border rounded px-3 py-2 text-sm" placeholder="文档标题 *"
              value={textForm.title} onChange={(e) => setTextForm({ ...textForm, title: e.target.value })} />
            <textarea className="w-full border rounded px-3 py-2 text-sm font-mono" rows={10}
              placeholder="粘贴制度/方案/答问口径文本（支持 Markdown 标题与表格，结构感知切分）…"
              value={textForm.content} onChange={(e) => setTextForm({ ...textForm, content: e.target.value })} />
            {createText.isPending && <div className="text-sm text-gray-400">切分+嵌入中（约 1-3 秒/千字）…</div>}
            <div className="flex justify-end gap-2">
              <button onClick={() => setShowText(false)} className="px-4 py-1.5 text-sm border rounded">取消</button>
              <button disabled={!textForm.title || textForm.content.trim().length < 30 || createText.isPending}
                onClick={() => createText.mutate()}
                className="px-4 py-1.5 text-sm bg-blue-600 text-white rounded disabled:opacity-50">入库</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
