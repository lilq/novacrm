/** P02 问一问（⌘K 会话入口）：知识库混合检索 + 拒答 + chunk 级引用（点开回原文，再鉴权）+ 反馈（P40 采纳面）。 */
import { Button, Input, NativeSelect } from "@/components/ui";
import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { AgenticTrace, AgenticTraceData, AiBadge, DegradedNotice } from "@/pages/aiui";
import { useAiStream } from "@/hooks/useAiStream";

interface Hit {
  chunk_id: string; doc_id: string; doc_version: number; seq: number;
  title: string; space_key: string; heading_path: string[];
  block_kind: number;
  quote: string; cosine: number | null; score_kw: number; score_vec: number;
  fused?: number;
}
interface Citation {
  n: number; chunk_id: string | null; title: string | null;
  space_key: string | null; quote?: string | null; score?: number | null;
}
interface AskResp {
  refused: boolean; refuse_reason: string | null; hits: Hit[];
  top_cosine: number | null; vector_enabled: boolean; latency_ms: number;
  rerank_degraded?: boolean; cache_hit?: boolean;
  // B-R01 答案层（/kb/ask）：带引用答案 + 独立充分性判定 + 降级显式标记
  answer?: string | null;
  citations?: Citation[];
  answer_refused?: boolean;
  answer_refuse_reason?: string | null;
  answer_degraded?: boolean;
  answer_degraded_reason?: string | null;
  answer_model?: string | null;
  // V3-P0-1：深度检索轨迹（mode=agentic 时返回）
  agentic?: AgenticTraceData | null;
}
interface ChunkFull {
  doc_id: string; title: string; doc_version: number; current_version: number;
  seq: number; text: string; heading_path: string[]; block_kind: number;
  state: string; stale_note: string | null;
}
interface Turn { q: string; resp: AskResp | null; error?: string; time: string }

const SPACE_LABELS: Record<string, string> = {
  corp_manual: "企业知识", bid_lib: "标书库", tech_lib: "技术库",
  policy: "制度库", precedent: "先例库",
  competitor: "竞对情报", manual_upload: "个人上传",
};

export default function Ask() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [mode, setMode] = useState<"kb" | "direct">("kb"); // C-R10：直答流式 tab（M0 问答 vs 知识检索）
  const aiStream = useAiStream();
  const [q, setQ] = useState("");
  const [space, setSpace] = useState<string>("");
  const [deep, setDeep] = useState(true); // V3-P0-1：深度检索（默认开；关闭走单轮）
  const [openHit, setOpenHit] = useState<string | null>(null);
  const [fullChunk, setFullChunk] = useState<Record<string, ChunkFull | "loading">>({});
  const [fbDone, setFbDone] = useState<Record<string, boolean>>({});
  const [kbDisabled, setKbDisabled] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  const ask = useMutation({
    mutationFn: async (v: { query: string; deep: boolean }) => {
      // B-R01 答案层 + V3-P0-1：/kb/ask = 检索（/search 同构返回）+ 带引用答案；
      // mode=agentic 时服务端做有界多跳并在 agentic 字段返回轨迹；失败自动退回单轮（显式降级）
      const resp = await api.post<AskResp>("/kb/ask", {
        query: v.query, space_key: space || null, mode: v.deep ? "agentic" : "single",
      });
      return resp.data;
    },
    onSuccess: (resp, v) => {
      setKbDisabled(false);
      setTurns((t) => [...t, { q: v.query, resp, time: new Date().toISOString() }]);
      setQ("");
      setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: "smooth" }), 60);
    },
    onError: (e, v) => {
      if (e instanceof ApiError && e.code === "KB.DISABLED") setKbDisabled(true);
      setTurns((t) => [...t, { q: v.query, resp: null, error: e instanceof ApiError ? e.message : "检索失败", time: new Date().toISOString() }]);
    },
  });

  const submit = () => {
    if (q.trim().length < 2 || ask.isPending) return;
    if (mode === "direct") {
      const query = q.trim();
      setQ("");
      aiStream.ask(query);
      return;
    }
    ask.mutate({ query: q.trim(), deep });
  };

  // 引用回原文：展开时按 (doc_id, seq, version) 拉全文（服务端再鉴权；旧版带 [已过期] 标注）
  const toggleHit = async (h: Hit) => {
    if (openHit === h.chunk_id) { setOpenHit(null); return; }
    setOpenHit(h.chunk_id);
    if (fullChunk[h.chunk_id]) return;
    setFullChunk((m) => ({ ...m, [h.chunk_id]: "loading" }));
    try {
      const r = await api.get<ChunkFull>(`/kb/documents/${h.doc_id}/chunks/${h.seq}?doc_version=${h.doc_version}`);
      setFullChunk((m) => ({ ...m, [h.chunk_id]: r.data }));
    } catch {
      setFullChunk((m) => { const { [h.chunk_id]: _, ...rest } = m; return rest; });
    }
  };

  const sendFeedback = async (turnQ: string, h: Hit, useful: boolean) => {
    try {
      await api.post("/kb/feedback", {
        query: turnQ, chunk_id: h.chunk_id, doc_id: h.doc_id, doc_version: h.doc_version, useful,
      });
      setFbDone((m) => ({ ...m, [h.chunk_id]: true }));
    } catch { /* 反馈失败不打断问答 */ }
  };

  return (
    <div className="max-w-3xl mx-auto flex flex-col h-[calc(100vh-8rem)]">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-lg font-semibold">问一问 <span className="text-xs text-gray-400 font-normal">P02 · 引用可溯源，无据拒答</span></h2>
        <div className="flex items-center gap-2">
          <div className="flex text-xs rounded border overflow-hidden">
            <Button onClick={() => setMode("kb")} className={`px-2 py-1 ${mode === "kb" ? "bg-primary text-white" : "bg-background text-muted-foreground"}`}>知识问答</Button>
            <Button onClick={() => setMode("direct")} className={`px-2 py-1 ${mode === "direct" ? "bg-primary text-white" : "bg-background text-muted-foreground"}`}>AI 直答</Button>
          </div>
          {mode === "kb" && (
            <NativeSelect className="text-sm border rounded px-2 py-1" value={space} onChange={(e) => setSpace(e.target.value)}>
              <option value="">全部空间</option>
              {Object.entries(SPACE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </NativeSelect>
          )}
          {mode === "kb" && (
            <label className="flex items-center gap-1 text-xs text-muted-foreground" title="多跳检索：问题分解→多次检索→充分性判定">
              <Input type="checkbox" checked={deep} onChange={(e) => setDeep(e.target.checked)} />
              深度检索
            </label>
          )}
        </div>
      </div>

      {kbDisabled && (
        <div className="text-sm text-amber-700 bg-amber-50 rounded px-3 py-2 mb-3">
          知识问答未开启（ff_rag）：请管理员在设置页开启
        </div>
      )}

      <div className="flex-1 overflow-auto space-y-4 pb-4">
        {mode === "direct" && (aiStream.state.status !== "idle" || aiStream.state.text) && (
          <div data-testid="ai-stream" className="space-y-1">
            <div className="flex justify-end">
              <div className="bg-primary text-white rounded-lg px-3 py-2 text-sm max-w-[80%]">{q || "（已发送）"}</div>
            </div>
            <div className="bg-blue-50 border border-blue-200 rounded-lg px-3 py-3 text-sm">
              <div className="flex items-center gap-2 mb-1.5"><AiBadge /></div>
              {aiStream.state.status === "error" ? (
                <div className="text-destructive">{aiStream.state.error ?? "直答失败"}</div>
              ) : (
                <div className="whitespace-pre-wrap text-foreground">
                  {aiStream.state.text || (aiStream.state.status === "pending" ? "受理中…" : "")}
                  {aiStream.state.status === "streaming" && <span className="animate-pulse">▍</span>}
                </div>
              )}
              <DegradedNotice reason={aiStream.state.status === "error" ? aiStream.state.error : null} />
            </div>
          </div>
        )}
        {mode === "kb" && !turns.length && (
          <div className="text-sm text-gray-400 text-center pt-20">
            试试：「幕墙工程的投标三要素是什么？」、「中标分析报告要填哪些维度？」
          </div>
        )}
        {mode === "kb" && turns.map((turn, i) => (
          <div key={i} className="space-y-2">
            <div className="flex justify-end">
              <div className="bg-primary text-white rounded-lg px-3 py-2 text-sm max-w-[80%]">{turn.q}</div>
            </div>
            {turn.error && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{turn.error}</div>}
            {turn.resp && (
              <div className="space-y-2">
                {turn.resp.refused ? (
                  <div className="bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 text-sm text-amber-800">
                    ⚠️ {turn.resp.refuse_reason}
                  </div>
                ) : (
                  <>
                    {turn.resp.answer_refused ? (
                      <div className="bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 text-sm text-amber-800">
                        ⚠️ 资料不足以作答：{turn.resp.answer_refuse_reason ?? "未找到与问题相关的依据"}（下方为检索到的最相关片段，可自行判断）
                      </div>
                    ) : turn.resp.answer ? (
                      <div className="bg-blue-50 border border-blue-200 rounded-lg px-3 py-3 text-sm">
                        <div className="flex items-center gap-2 mb-1.5">
                          <span className="text-[10px] bg-primary text-white rounded px-1.5 py-0.5">AI 生成</span>
                          {turn.resp.answer_degraded && (
                            <span className="text-[10px] text-amber-700 bg-amber-50 border border-amber-200 rounded px-1.5 py-0.5">
                              答案降级：{turn.resp.answer_degraded_reason ?? "模型暂不可用"}
                            </span>
                          )}
                        </div>
                        <div className="whitespace-pre-wrap text-foreground">{turn.resp.answer}</div>
                        {(turn.resp.citations ?? []).length > 0 && (
                          <div className="flex flex-wrap gap-1.5 mt-2">
                            {(turn.resp.citations ?? []).map((c) => {
                              const hit = turn.resp!.hits.find((h) => h.chunk_id === c.chunk_id);
                              return hit ? (
                                <Button key={c.n} onClick={() => toggleHit(hit)}
                                  className="text-[11px] bg-background border border-blue-300 text-blue-700 rounded px-1.5 py-0.5 hover:bg-blue-100">
                                  [{c.n}] {c.title ?? "未命名"}
                                </Button>
                              ) : (
                                <span key={c.n} className="text-[11px] bg-background border border-border text-muted-foreground rounded px-1.5 py-0.5">
                                  [{c.n}] {c.title ?? "未命名"}
                                </span>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    ) : null}
                    {turn.resp.agentic?.enabled && (
                      <div className="space-y-1">
                        {turn.resp.agentic.degraded && (
                          <DegradedNotice reason={turn.resp.agentic.degraded_reason}
                            fallbackNote="已退回可用的单轮检索结果" />
                        )}
                        <AgenticTrace trace={turn.resp.agentic} />
                      </div>
                    )}
                    <div className="bg-background rounded-lg shadow border divide-y">

                  <div className="bg-background rounded-lg shadow border divide-y">
                    {turn.resp.hits.map((h) => (
                      <div key={h.chunk_id} className="px-3 py-2 text-sm">
                        <Button className="w-full text-left" onClick={() => toggleHit(h)}>
                          <div className="flex items-center gap-2">
                            <span className="text-xs text-gray-400">[{SPACE_LABELS[h.space_key] ?? h.space_key}]</span>
                            <span className="font-medium text-foreground truncate">{h.title}</span>
                            {h.heading_path.length > 0 && <span className="text-xs text-blue-500 truncate">{h.heading_path.join(" › ")}</span>}
                            <span className="ml-auto text-xs text-muted-foreground">{h.cosine != null ? `相似 ${h.cosine}` : `关键词 ${h.score_kw > 0 ? "命中" : "-"}`}</span>
                          </div>
                          <div className="text-muted-foreground mt-1 line-clamp-2">{h.quote}</div>
                        </Button>
                        {openHit === h.chunk_id && (
                          <div className="mt-2 bg-secondary rounded p-2 text-xs text-muted-foreground whitespace-pre-wrap border">
                            <div className="text-gray-400 mb-1">
                              引用：{h.title} · v{h.doc_version} · chunk#{h.seq}
                              {h.block_kind === 2 && " · 表格"}
                              {h.fused != null && ` · 融合分 ${h.fused}`}
                            </div>
                            {fullChunk[h.chunk_id] === "loading" && "加载原文…"}
                            {fullChunk[h.chunk_id] && fullChunk[h.chunk_id] !== "loading" && (
                              <>
                                {(fullChunk[h.chunk_id] as ChunkFull).stale_note && (
                                  <div className="text-amber-700 mb-1">{(fullChunk[h.chunk_id] as ChunkFull).stale_note}</div>
                                )}
                                {(fullChunk[h.chunk_id] as ChunkFull).text}
                              </>
                            )}
                            {!fullChunk[h.chunk_id] && <>{h.quote}…</>}
                            <div className="flex gap-2 mt-2">
                              {fbDone[h.chunk_id] ? (
                                <span className="text-gray-400">已反馈 ✓</span>
                              ) : (
                                <>
                                  <Button className="border rounded px-2 py-0.5 hover:bg-green-50" onClick={() => sendFeedback(turn.q, h, true)}>👍 有用</Button>
                                  <Button className="border rounded px-2 py-0.5 hover:bg-red-50" onClick={() => sendFeedback(turn.q, h, false)}>👎 不准确</Button>
                                </>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                    </div>
                  </>
                )}
                <div className="text-[10px] text-muted-foreground text-right">
                  {turn.resp.vector_enabled ? "向量+关键词混合" : "仅关键词（向量载体不可用）"} · {turn.resp.latency_ms}ms · top1 相似 {turn.resp.top_cosine ?? "-"}
                  {turn.resp.cache_hit ? " · 缓存" : ""}{turn.resp.rerank_degraded ? " · rerank 降级" : ""}
                </div>
              </div>
            )}
          </div>
        ))}
        <div ref={bottomRef} />
      </div>
      <div className="flex gap-2 pt-2">
        <Input
          className="flex-1 border rounded px-3 py-2 text-sm"
          placeholder={mode === "direct" ? "问点什么…（AI 直答，流式输出）" : "向知识库提问…（Enter 发送）"}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && submit()}
        />
        <Button onClick={submit} disabled={q.trim().length < 2 || ask.isPending}
          className="bg-primary text-white rounded px-4 py-2 text-sm disabled:opacity-50">
          {ask.isPending ? "检索中…" : "提问"}
        </Button>
      </div>
    </div>
  );
}
