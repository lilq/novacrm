/** AI 流式直答（C-R10；A-05 WS ai.stream.* 帧——AG-UI 事件语义，传输不变〔T12〕）。
 * POST /ai/chat 202 受理 → WS 推 ai.stream.begin/meta/delta/end（run_id 关联）→ 打字流渲染。
 * 断线不重放历史帧（24h Valkey 回放留待需要时接）——delta 只驱动当前可见会话。 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { useAuthStore } from "@/stores/auth";
import { buildWsUrl, EventDeduper, parseWsFrame } from "@nova/shared";

export type StreamState = {
  runId: string | null;
  text: string;
  status: "idle" | "pending" | "streaming" | "done" | "error";
  error?: string;
  firstTokenMs?: number;
};

export function useAiStream() {
  const { token, tenantId } = useAuthStore();
  const [state, setState] = useState<StreamState>({ runId: null, text: "", status: "idle" });
  const runRef = useRef<string | null>(null);
  const lastSeqRef = useRef<number>(-1);
  const seqDeduper = useRef(new EventDeduper());

  // 独立 WS：与 useWsEvents（notification）分开，生命周期跟随一次直答会话
  const wsRef = useRef<WebSocket | null>(null);
  const closeWs = useCallback(() => {
    wsRef.current?.close();
    wsRef.current = null;
  }, []);

  useEffect(() => closeWs, [closeWs]);

  const ask = useCallback(
    async (message: string) => {
      if (!message.trim()) return;
      if (!token || tenantId == null) {
        setState({ runId: null, text: "", status: "error", error: "未登录" });
        return;
      }
      setState({ runId: null, text: "", status: "pending" });
      lastSeqRef.current = -1;
      seqDeduper.current.reset(); // 跨 run 复用同一 hook 时不能带着上一轮序号
      // 先开 WS 再受理（避免 202 后首帧早于订阅）；run_id 以服务端 ai.stream.begin 帧为准
      // 复用共享 buildWsUrl（凭据走子协议头，不进 URL）
      const ws = new WebSocket(
        buildWsUrl({ secure: location.protocol === "https:", host: location.host, tenantId }),
        ["nova.v1", `nova.bearer.${token}`],
      );
      wsRef.current = ws;
      ws.onmessage = (ev) => {
        const m = parseWsFrame(ev.data);
        if (!m) return; // 非 JSON / 非对象帧忽略
        if (m.type === "ai.stream.begin") {
          runRef.current = String(m.run_id ?? "");
          setState((s) => ({ ...s, runId: m.run_id as string, status: "streaming" }));
        } else if (m.type === "ai.stream.delta" && (!runRef.current || m.run_id === runRef.current)) {
          const seq = (m as { seq?: number }).seq;
          if (typeof seq === "number") {
            if (!seqDeduper.current.accept(seq)) return; // 补发去重（规则与 RN 共用）
            lastSeqRef.current = seq;
          }
          setState((s) => ({ ...s, text: s.text + String(m.delta ?? ""), status: "streaming" }));
        } else if (m.type === "ai.stream.end" && (!runRef.current || m.run_id === runRef.current)) {
          setState((s) => ({ ...s, status: m.status === "ok" ? "done" : "error", error: m.error as string }));
          closeWs();
        }
      };
      ws.onerror = () => setState((s) => (s.status === "done" ? s : { ...s, status: "error", error: "WS 断开" }));
      try {
        await api.post("/ai/copilot/chat", { text: message });
      } catch (e) {
        setState({ runId: null, text: "", status: "error", error: e instanceof Error ? e.message : "受理失败" });
        closeWs();
      }
    },
    [token, tenantId, closeWs],
  );

  return { state, ask, reset: () => setState({ runId: null, text: "", status: "idle" }) };
}
