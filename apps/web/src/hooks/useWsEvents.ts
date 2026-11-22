/** WS 事件接入（TECH §7〔T13〕）：实时刷新 Inbox 未读；断线 5s 重连 + last_event_id 补发。 */
import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAuthStore } from "@/stores/auth";

const LS_KEY = "nova_ws_last_event";

export function useWsEvents() {
  const qc = useQueryClient();
  const { token, tenantId } = useAuthStore();

  useEffect(() => {
    if (!token || !tenantId) return;
    let ws: WebSocket | null = null;
    let closed = false;
    let timer: number | undefined;

    const connect = () => {
      if (closed) return;
      const last = localStorage.getItem(LS_KEY) ?? "";
      ws = new WebSocket(
        `ws://${location.host}/ws?token=${token}&X-Tenant-Id=${tenantId}${last ? `&last_event_id=${encodeURIComponent(last)}` : ""}`,
      );
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.event_id) localStorage.setItem(LS_KEY, String(msg.event_id));
          if (msg.type === "notification") {
            void qc.invalidateQueries({ queryKey: ["inbox-messages"] });
            void qc.invalidateQueries({ queryKey: ["inbox-todos"] });
          }
          // ping 帧忽略（服务端 20s 心跳）
        } catch {
          /* 非 JSON 帧忽略 */
        }
      };
      ws.onclose = () => {
        if (!closed) timer = window.setTimeout(connect, 5000); // 断线 5s 重连
      };
      ws.onerror = () => ws?.close();
    };
    connect();

    return () => {
      closed = true;
      if (timer) window.clearTimeout(timer);
      ws?.close();
    };
  }, [token, tenantId, qc]);
}
