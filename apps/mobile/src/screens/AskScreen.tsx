/** 问一问（P02，双端 1:1）：知识库混合检索 + 拒答 + chunk 级引用（点开回原文，再鉴权）+ 反馈（P40）。 */

import { EmptyState } from "../components/ui";
import React, { useRef, useState } from "react";
import { View, Text, ScrollView, TextInput, TouchableOpacity, StyleSheet, KeyboardAvoidingView, Platform, Switch } from "react-native";
import { apiGet, apiPost, ApiError, session } from "../api/client";
import { AgenticTrace, AgenticTraceData, AiBadge, CitationList, DegradedNotice, SourcePanel } from "../components/aiui";
import { colors, extraColors } from "../theme/tokens";

interface Hit {
  chunk_id: string; doc_id: string; doc_version: number; seq: number;
  title: string; space_key: string; heading_path: string[] | null;
  block_kind: number;
  quote: string; cosine: number | null; fused?: number;
}
interface Citation {
  n: number; chunk_id: string | null; title: string | null;
  space_key: string | null; quote?: string | null; score?: number | null;
}
interface AskResp {
  refused: boolean; refuse_reason: string | null; hits: Hit[];
  top_cosine: number | null; vector_enabled: boolean; latency_ms: number;
  rerank_degraded?: boolean; cache_hit?: boolean;
  // B-R01 答案层（/kb/ask，双端 1:1）：带引用答案 + 独立充分性判定 + 降级显式标记
  answer?: string | null;
  citations?: Citation[];
  answer_refused?: boolean;
  answer_refuse_reason?: string | null;
  answer_degraded?: boolean;
  answer_degraded_reason?: string | null;
  answer_model?: string | null;
  // V3-P0-1：深度检索轨迹
  agentic?: AgenticTraceData | null;
}
interface ChunkFull {
  doc_id: string; title: string; doc_version: number; current_version: number;
  seq: number; text: string; heading_path: string[] | null; block_kind: number;
  state: string; stale_note: string | null;
}
interface Turn { q: string; resp: AskResp | null; error?: string }

const SPACE_LABELS: Record<string, string> = {
  corp_manual: "企业知识", bid_lib: "标书库", tech_lib: "技术库",
  policy: "制度库", precedent: "先例库",
  competitor: "竞对情报", manual_upload: "个人上传",
};

type StreamFrame = {
  type?: string; run_id?: string; delta?: string; seq?: number;
  status?: string; error?: string; event_id?: string;
};

export default function AskScreen() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  // C-R10 直答流式（双端 1:1）：POST /ai/copilot/chat 202 受理 + WS ai.stream.* 帧（AG-UI 语义，传输不变〔T12〕）
  const [mode, setMode] = useState<"kb" | "direct">("kb");
  const [deep, setDeep] = useState(true); // V3-P0-1：深度检索（默认开）
  const [stream, setStream] = useState<{ status: string; text: string; error?: string }>({ status: "idle", text: "" });
  const wsRef = useRef<WebSocket | null>(null);
  const runRef = useRef<string | null>(null);

  const askDirect = async (query: string) => {
    setStream({ status: "pending", text: "" });
    runRef.current = null;
    session.resetWsDedupe();
    const ws = new WebSocket(session.wsUrl(), session.wsProtocols());
    wsRef.current = ws;
    ws.onmessage = (ev) => {
      // 阶段 4.2：解析/去重/游标统一走共享会话（重复帧与补发重放在这里被丢弃）
      const m = session.acceptFrame(ev.data) as StreamFrame | null;
      if (!m) return;
      if (m.type === "ai.stream.begin") {
        runRef.current = String(m.run_id ?? "");
        setStream({ status: "streaming", text: "" });
      } else if (m.type === "ai.stream.delta" && (!runRef.current || String(m.run_id) === runRef.current)) {
        setStream((prev) => ({ status: "streaming", text: prev.text + (m.delta ?? "") }));
      } else if (m.type === "ai.stream.end" && (!runRef.current || String(m.run_id) === runRef.current)) {
        setStream({ status: m.status === "ok" ? "done" : "error", text: "", error: m.error });
        ws.close();
      }
    };
    ws.onerror = () => setStream((s) => (s.status === "done" ? s : { status: "error", text: "", error: "WS 断开" }));
    try {
      await apiPost("/ai/copilot/chat", { text: query });
    } catch (e) {
      setStream({ status: "error", text: "", error: e instanceof Error ? e.message : "受理失败" });
      ws.close();
    }
  };
  const [openHit, setOpenHit] = useState<string | null>(null);
  const [fullChunk, setFullChunk] = useState<Record<string, ChunkFull | "loading">>({});
  const [fbDone, setFbDone] = useState<Record<string, boolean>>({});
  const [kbDisabled, setKbDisabled] = useState(false);

  const ask = async () => {
    const query = q.trim();
    if (query.length < 2 || busy) return;
    setQ("");
    if (mode === "direct") {
      setBusy(true);
      await askDirect(query);
      setBusy(false);
      return;
    }
    setBusy(true);
    let turn: Turn = { q: query, resp: null };
    try {
      // B-R01 答案层（双端 1:1，与 PC Ask.tsx 同构）：/kb/ask = 检索 + 带引用答案；
      // 模型不可用时服务端降级 answer=null + answer_degraded（用户仍拿到检索列表，不静默）
      const resp = await apiPost<AskResp>("/kb/ask", { query, mode: deep ? "agentic" : "single" });
      turn.resp = resp;
      setKbDisabled(false);
    } catch (e) {
      if (e instanceof ApiError && e.code === "KB.DISABLED") setKbDisabled(true);
      turn.error = e instanceof ApiError ? e.message : "检索失败";
    } finally {
      setBusy(false);
      setTurns((t) => [...t, turn]);
    }
  };

  // 引用回原文：展开时拉全文（服务端再鉴权；旧版本带 [已过期] 标注）
  const toggleHit = async (h: Hit) => {
    if (openHit === h.chunk_id) { setOpenHit(null); return; }
    setOpenHit(h.chunk_id);
    if (fullChunk[h.chunk_id]) return;
    setFullChunk((m) => ({ ...m, [h.chunk_id]: "loading" }));
    try {
      const full = await apiGet<ChunkFull>(`/kb/documents/${h.doc_id}/chunks/${h.seq}?doc_version=${h.doc_version}`);
      setFullChunk((m) => ({ ...m, [h.chunk_id]: full }));
    } catch {
      setFullChunk((m) => { const cp = { ...m }; delete cp[h.chunk_id]; return cp; });
    }
  };

  const sendFeedback = async (turnQ: string, h: Hit, useful: boolean) => {
    try {
      await apiPost("/kb/feedback", {
        query: turnQ, chunk_id: h.chunk_id, doc_id: h.doc_id, doc_version: h.doc_version, useful,
      });
      setFbDone((m) => ({ ...m, [h.chunk_id]: true }));
    } catch { /* 反馈失败不打断问答 */ }
  };

  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <View style={{ flex: 1 }}>
        {kbDisabled && (
          <View style={styles.disabledBar}><Text style={{ color: extraColors.warning, fontSize: 12 }}>知识问答未开启（ff_rag）：请到「设置」开启</Text></View>
        )}
        <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 16 }}>
          <View style={{ flexDirection: "row", marginBottom: 12 }}>
            {(["kb", "direct"] as const).map((m) => (
              <TouchableOpacity
                key={m}
                onPress={() => setMode(m)}
                style={[styles.modeBtn, mode === m && styles.modeBtnActive]}>
                <Text style={[styles.modeBtnText, mode === m && styles.modeBtnTextActive]}>{m === "kb" ? "知识问答" : "AI 直答"}</Text>
              </TouchableOpacity>
            ))}
          </View>
          {mode === "kb" && (
            <View style={{ flexDirection: "row", alignItems: "center", marginBottom: 10 }}>
              <Text style={{ fontSize: 12, color: "#4b5563", marginRight: 8 }}>深度检索（多跳）</Text>
              <Switch value={deep} onValueChange={setDeep} />
            </View>
          )}
          {mode === "direct" && (stream.status !== "idle" || stream.text) && (
            <View testID="ai-stream" style={{ marginBottom: 14 }}>
              <View style={styles.answerCard}>
                <View style={{ flexDirection: "row", alignItems: "center", marginBottom: 6 }}><AiBadge /></View>
                {stream.status === "error" ? (
                  <Text style={{ color: colors.destructive, fontSize: 13 }}>{stream.error ?? "直答失败"}</Text>
                ) : (
                  <Text style={{ fontSize: 13, color: colors.sidebarAccent, lineHeight: 20 }}>
                    {stream.text || (stream.status === "pending" ? "受理中…" : "")}
                    {stream.status === "streaming" ? "▍" : ""}
                  </Text>
                )}
                <DegradedNotice reason={stream.status === "error" ? stream.error : null} />
              </View>
            </View>
          )}
          {mode === "kb" && !turns.length && (
            <EmptyState>向知识库提问，答案带原文引用；没有依据的问题会被拒答（不编造）。{"\n\n"}例：「幕墙龙骨装好后要做哪些试验？」</EmptyState>
          )}
          {mode === "kb" && turns.map((t, i) => (
            <View key={i} style={{ marginBottom: 14 }}>
              <View style={styles.qBubble}>
                <Text style={{ color: extraColors.white, fontSize: 14 }}>{t.q}</Text>
              </View>
              {t.error ? (
                <View style={styles.errBox}><Text style={styles.errText}>{t.error}</Text></View>
              ) : t.resp && (
                <View style={{ marginTop: 8 }}>
                  {t.resp.refused ? (
                    <View style={styles.refuseBox}>
                      <Text style={{ color: extraColors.warning, fontSize: 13, lineHeight: 19 }}>⚠️ {t.resp.refuse_reason}</Text>
                    </View>
                  ) : (
                    <>
                    {t.resp.answer_refused ? (
                      <View style={styles.refuseBox}>
                        <Text style={{ color: extraColors.warning, fontSize: 13, lineHeight: 19 }}>
                          ⚠️ 资料不足以作答：{t.resp.answer_refuse_reason ?? "未找到与问题相关的依据"}（下方为最相关片段）
                        </Text>
                      </View>
                    ) : t.resp.answer ? (
                      <View style={styles.answerCard}>
                        <View style={{ flexDirection: "row", alignItems: "center", marginBottom: 6 }}>
                          <Text style={styles.aiBadge}>AI 生成</Text>
                          {t.resp.answer_degraded ? (
                            <Text style={styles.degradeBadge}>答案降级：{t.resp.answer_degraded_reason ?? "模型暂不可用"}</Text>
                          ) : null}
                        </View>
                        <Text style={{ fontSize: 13, color: colors.sidebarAccent, lineHeight: 20 }}>{t.resp.answer}</Text>
                        {/* C-R10/P1-05：引用列表走共享组件（逐字回指；命中片段交互保留在下方 hits 区 */}
                        <CitationList
                          citations={(t.resp.citations ?? []).map((c) => {
                            const hit = t.resp!.hits.find((h) => h.chunk_id === c.chunk_id);
                            return { quote: hit?.quote ?? "", source: c.title ?? hit?.title ?? "未命名" };
                          })}
                        />
                        {/* 来源与判定面（与 web SourcePanel 1:1）：检索/重排/缓存/耗时如实展示 */}
                        <SourcePanel rows={[
                          { label: "检索向量", value: t.resp.vector_enabled ? "已启用" : "未启用（词面保底）", ok: t.resp.vector_enabled },
                          { label: "重排", value: t.resp.rerank_degraded ? "降级（rerank 端点不可用）" : "正常", ok: !t.resp.rerank_degraded },
                          { label: "相似度", value: `top_cosine=${t.resp.top_cosine ?? "-"}` },
                          { label: "耗时", value: `${t.resp.latency_ms} ms` },
                        ]} />
                      </View>
                    ) : null}
                    {t.resp.agentic?.enabled && (
                      <View style={{ marginBottom: 8 }}>
                        {t.resp.agentic.degraded && (
                          <DegradedNotice reason={t.resp.agentic.degraded_reason}
                            fallbackNote="已退回可用的单轮检索结果" />
                        )}
                        <AgenticTrace trace={t.resp.agentic} />
                      </View>
                    )}
                    {t.resp.hits.map((h) => (
                      <View key={h.chunk_id} style={styles.hitCard}>
                        <TouchableOpacity onPress={() => toggleHit(h)}>
                          <Text style={styles.hitTitle}>
                            [{SPACE_LABELS[h.space_key] ?? h.space_key}] {h.title}
                          </Text>
                          {h.heading_path && h.heading_path.length > 0 && (
                            <Text style={styles.hitPath}>{h.heading_path.join(" › ")}</Text>
                          )}
                          <Text style={styles.hitQuote} numberOfLines={openHit === h.chunk_id ? undefined : 2}>{h.quote}</Text>
                        </TouchableOpacity>
                        {openHit === h.chunk_id && (
                          <>
                            <Text style={styles.hitRef}>
                              引用：{h.title} · v{h.doc_version} · chunk#{h.seq}
                              {h.block_kind === 2 ? " · 表格" : ""}{h.fused != null ? ` · 融合分 ${h.fused}` : ""}
                            </Text>
                            {fullChunk[h.chunk_id] === "loading" && <Text style={styles.meta}>加载原文…</Text>}
                            {fullChunk[h.chunk_id] && fullChunk[h.chunk_id] !== "loading" && (
                              <>
                                {(fullChunk[h.chunk_id] as ChunkFull).stale_note && (
                                  <Text style={{ color: extraColors.warning, fontSize: 11, marginTop: 4 }}>{(fullChunk[h.chunk_id] as ChunkFull).stale_note}</Text>
                                )}
                                <Text style={{ fontSize: 12, color: extraColors.foregroundSoft, marginTop: 6, lineHeight: 19 }}>
                                  {(fullChunk[h.chunk_id] as ChunkFull).text}
                                </Text>
                              </>
                            )}
                            <View style={{ flexDirection: "row", gap: 10, marginTop: 8 }}>
                              {fbDone[h.chunk_id] ? (
                                <Text style={{ color: extraColors.subtle, fontSize: 12 }}>已反馈 ✓</Text>
                              ) : (
                                <>
                                  <TouchableOpacity style={styles.fbBtn} onPress={() => sendFeedback(t.q, h, true)}>
                                    <Text style={{ fontSize: 12, color: extraColors.success }}>👍 有用</Text>
                                  </TouchableOpacity>
                                  <TouchableOpacity style={styles.fbBtn} onPress={() => sendFeedback(t.q, h, false)}>
                                    <Text style={{ fontSize: 12, color: extraColors.dangerStrong }}>👎 不准确</Text>
                                  </TouchableOpacity>
                                </>
                              )}
                            </View>
                          </>
                        )}
                      </View>
                    ))}
                    </>
                  )}
                  <Text style={styles.meta}>
                    {t.resp.vector_enabled ? "向量+关键词混合" : "仅关键词"} · {t.resp.latency_ms}ms · top1 相似 {t.resp.top_cosine ?? "-"}
                    {t.resp.cache_hit ? " · 缓存" : ""}{t.resp.rerank_degraded ? " · rerank 降级" : ""}
                  </Text>
                </View>
              )}
            </View>
          ))}
        </ScrollView>
        <View style={styles.inputRow}>
          <TextInput
            style={styles.input}
            placeholder="向知识库提问…"
            value={q}
            onChangeText={setQ}
            onSubmitEditing={ask}
          />
          <TouchableOpacity style={[styles.askBtn, (busy || q.trim().length < 2) && { opacity: 0.5 }]} onPress={ask} disabled={busy}>
            <Text style={{ color: extraColors.white, fontWeight: "600", fontSize: 14 }}>{busy ? "…" : "提问"}</Text>
          </TouchableOpacity>
        </View>
      </View>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  modeBtn: { paddingVertical: 5, paddingHorizontal: 12, borderWidth: 1, borderColor: extraColors.hairline, backgroundColor: extraColors.white },
  modeBtnActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  modeBtnText: { color: colors.mutedForeground, fontSize: 12 },
  modeBtnTextActive: { color: extraColors.white, fontWeight: "600" },
  answerCard: { backgroundColor: "#eff6ff", borderColor: "#bfdbfe", borderWidth: 1, borderRadius: 10, padding: 12, marginBottom: 8 },
  aiBadge: { color: extraColors.white, backgroundColor: colors.primary, fontSize: 10, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  degradeBadge: { color: extraColors.warning, backgroundColor: "#fffbeb", borderColor: "#fde68a", borderWidth: 1, fontSize: 10, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, marginLeft: 6, overflow: "hidden" },
  citeBtn: { backgroundColor: extraColors.white, borderColor: "#93c5fd", borderWidth: 1, borderRadius: 6, paddingHorizontal: 6, paddingVertical: 3 },
  disabledBar: { backgroundColor: "#fffbeb", borderBottomWidth: 1, borderBottomColor: "#fcd34d", padding: 10 },
  qBubble: { alignSelf: "flex-end", backgroundColor: colors.primary, borderRadius: 14, borderTopRightRadius: 4, paddingHorizontal: 12, paddingVertical: 8, maxWidth: "85%" },
  errBox: { backgroundColor: "#fef2f2", borderRadius: 10, padding: 10, marginTop: 8 },
  errText: { color: colors.destructive, fontSize: 13 },
  refuseBox: { backgroundColor: "#fffbeb", borderWidth: 1, borderColor: "#fcd34d", borderRadius: 10, padding: 10, marginTop: 8 },
  hitCard: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  hitTitle: { fontSize: 13, fontWeight: "600", color: extraColors.foregroundSoft },
  hitPath: { fontSize: 11, color: colors.ring, marginTop: 2 },
  hitQuote: { fontSize: 12, color: colors.mutedForeground, marginTop: 4, lineHeight: 18 },
  hitRef: { fontSize: 11, color: extraColors.subtle, marginTop: 6, backgroundColor: extraColors.surfaceAlt, padding: 6, borderRadius: 6 },
  fbBtn: { borderWidth: 1, borderColor: colors.border, borderRadius: 8, paddingHorizontal: 10, paddingVertical: 5 },
  meta: { fontSize: 10, color: colors.border, textAlign: "right", marginTop: 2 },
  inputRow: { flexDirection: "row", gap: 8, padding: 12, backgroundColor: extraColors.white, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: extraColors.hairline },
  input: { flex: 1, backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 12, fontSize: 14 },
  askBtn: { backgroundColor: colors.primary, borderRadius: 10, paddingHorizontal: 16, justifyContent: "center" },
});
