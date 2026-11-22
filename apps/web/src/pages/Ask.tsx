/** P02 问一问（⌘K 会话入口）：知识库混合检索 + 拒答 + chunk 级引用（可展开原文）。 */
import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";

interface Hit {
  chunk_id: string; doc_id: string; doc_version: number; seq: number;
  title: string; space_key: string; heading_path: string[];
  block_kind: number;
  quote: string; cosine: number | null; score_kw: number; score_vec: number;
}
interface AskResp {
  refused: boolean; refuse_reason: string | null; hits: Hit[];
  top_cosine: number | null; vector_enabled: boolean; latency_ms: number;
}
interface Turn { q: string; resp: AskResp | null; error?: string; time: string }

const SPACE_LABELS: Record<string, string> = {
  corp_manual: "企业知识", bid_lib: "标书库", tech_lib: "技术库",
  competitor: "竞对情报", manual_upload: "个人上传",
};

export default function Ask() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState("");
  const [space, setSpace] = useState<string>("");
  const [openHit, setOpenHit] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  const ask = useMutation({
    mutationFn: async (query: string) => {
      const resp = await api.post<AskResp>("/kb/search", { query, space_key: space || null });
      return resp.data;
    },
    onSuccess: (resp, query) => {
      setTurns((t) => [...t, { q: query, resp, time: new Date().toISOString() }]);
      setQ("");
      setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: "smooth" }), 60);
    },
    onError: (e, query) => {
      setTurns((t) => [...t, { q: query, resp: null, error: e instanceof ApiError ? e.message : "检索失败", time: new Date().toISOString() }]);
    },
  });

  const submit = () => {
    if (q.trim().length < 2 || ask.isPending) return;
    ask.mutate(q.trim());
  };

  return (
    <div className="max-w-3xl mx-auto flex flex-col h-[calc(100vh-8rem)]">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-lg font-semibold">问一问 <span className="text-xs text-gray-400 font-normal">P02 · 知识库问答（引用可溯源，无据拒答）</span></h2>
        <select className="text-sm border rounded px-2 py-1" value={space} onChange={(e) => setSpace(e.target.value)}>
          <option value="">全部空间</option>
          {Object.entries(SPACE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      <div className="flex-1 overflow-auto space-y-4 pb-4">
        {!turns.length && (
          <div className="text-sm text-gray-400 text-center pt-20">
            试试：「幕墙工程的投标三要素是什么？」、「中标分析报告要填哪些维度？」
          </div>
        )}
        {turns.map((turn, i) => (
          <div key={i} className="space-y-2">
            <div className="flex justify-end">
              <div className="bg-blue-600 text-white rounded-lg px-3 py-2 text-sm max-w-[80%]">{turn.q}</div>
            </div>
            {turn.error && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{turn.error}</div>}
            {turn.resp && (
              <div className="space-y-2">
                {turn.resp.refused ? (
                  <div className="bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 text-sm text-amber-800">
                    ⚠️ {turn.resp.refuse_reason}
                  </div>
                ) : (
                  <div className="bg-white rounded-lg shadow border divide-y">
                    {turn.resp.hits.map((h) => (
                      <div key={h.chunk_id} className="px-3 py-2 text-sm">
                        <button className="w-full text-left" onClick={() => setOpenHit(openHit === h.chunk_id ? null : h.chunk_id)}>
                          <div className="flex items-center gap-2">
                            <span className="text-xs text-gray-400">[{SPACE_LABELS[h.space_key] ?? h.space_key}]</span>
                            <span className="font-medium text-gray-700 truncate">{h.title}</span>
                            {h.heading_path.length > 0 && <span className="text-xs text-blue-500 truncate">{h.heading_path.join(" › ")}</span>}
                            <span className="ml-auto text-xs text-gray-300">{h.cosine != null ? `相似 ${h.cosine}` : `关键词 ${h.score_kw > 0 ? "命中" : "-"}`}</span>
                          </div>
                          <div className="text-gray-500 mt-1 line-clamp-2">{h.quote}</div>
                        </button>
                        {openHit === h.chunk_id && (
                          <div className="mt-2 bg-gray-50 rounded p-2 text-xs text-gray-600 whitespace-pre-wrap border">
                            <div className="text-gray-400 mb-1">
                              引用：{h.title} · v{h.doc_version} · chunk#{h.seq}
                              {h.block_kind === 2 && " · 表格"}
                            </div>
                            {h.quote}…
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
                <div className="text-[10px] text-gray-300 text-right">
                  {turn.resp.vector_enabled ? "向量+关键词混合" : "仅关键词（向量载体不可用）"} · {turn.resp.latency_ms}ms · top1 相似 {turn.resp.top_cosine ?? "-"}
                </div>
              </div>
            )}
          </div>
        ))}
        <div ref={bottomRef} />
      </div>
      <div className="flex gap-2 pt-2">
        <input
          className="flex-1 border rounded px-3 py-2 text-sm"
          placeholder="向知识库提问…（Enter 发送）"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && submit()}
        />
        <button onClick={submit} disabled={q.trim().length < 2 || ask.isPending}
          className="bg-blue-600 text-white rounded px-4 py-2 text-sm disabled:opacity-50">
          {ask.isPending ? "检索中…" : "提问"}
        </button>
      </div>
    </div>
  );
}
