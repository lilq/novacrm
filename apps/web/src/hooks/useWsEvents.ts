/** WS 事件接入（TECH §7〔T13〕）：实时刷新 Inbox 未读；断线 5s 重连 + last_event_id 补发。
 * 重连前主动续期 access token：WS 被 401 拒不会触发 REST 拦截器，旧实现会拿过期 token 无限重连。 */
import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAuthStore } from "@/stores/auth";
import { refreshNow } from "@/api/client";

const LS_KEY = "nova_ws_last_event";

export function useWsEvents() {
  const qc = useQueryClient();
  const { token, tenantId } = useAuthStore();

  useEffect(() => {
    if (!token || !tenantId) return;
    let ws: WebSocket | null = null;
    let closed = false;
    let timer: number | undefined;
    let failBackoff = 5000; // 断线 5s 重连；token 续期失败退 60s

    const connect = () => {
      if (closed) return;
      // 连接时读 store 最新 token（refreshNow 成功后 token 变化 → 本 effect 依赖也会自动重跑）
      const live = useAuthStore.getState().token ?? token;
      if (!live) return;
      const last = localStorage.getItem(LS_KEY) ?? "";
      // 凭据走子协议头而非 URL：URL 会进入 nginx access log 与浏览器历史（AI_SECURITY §3.2）
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(
        `${proto}://${location.host}/ws?X-Tenant-Id=${tenantId}${last ? `&last_event_id=${encodeURIComponent(last)}` : ""}`,
        ["nova.v1", `nova.bearer.${live}`],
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
        if (closed) return;
        // 断线重连前先续期 access token（WS 握手被拒不经过 REST 401 拦截器，旧实现会拿过期 token 5s 高频空转）；
        // 续期失败 → 退到 60s 慢重连（可能是网络抖动，也可能是会话失效——下一发 REST 401 会正常引导回登录）
        timer = window.setTimeout(async () => {
          const ok = await refreshNow();
          failBackoff = ok ? 5000 : 60000;
          connect(); // 被拒则再入 onclose 链，按当前 failBackoff 慢速重试
        }, failBackoff);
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
