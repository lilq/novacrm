/** WS 事件接入（TECH §7〔T13〕）：实时刷新 Inbox 未读；断线 5s 重连 + last_event_id 补发。
 *
 * 阶段 4.2：连接/重连/游标/去重全部下沉到 `@nova/shared` 的 `WsSession`，本文件只保留
 * **业务语义**（哪些帧要刷新哪些 query）。附带收益：web 侧首次获得帧去重——此前补发重放
 * 会重复触发 invalidate。
 */
import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { createWsSession, type WsLike } from "@nova/shared";
import { useAuthStore } from "@/stores/auth";
import { refreshNow } from "@/api/client";

const LS_KEY = "nova_ws_last_event";

export function useWsEvents() {
  const qc = useQueryClient();
  const { token, tenantId } = useAuthStore();

  useEffect(() => {
    if (!token || !tenantId) return;
    const session = createWsSession({
      tenantId,
      secure: location.protocol === "https:",
      host: location.host,
      // 每次重连读 store 最新 token：refreshNow 成功后 token 变化，本 effect 依赖也会重跑
      protocols: () => {
        const live = useAuthStore.getState().token ?? token;
        return ["nova.v1", `nova.bearer.${live}`];
      },
      connect: (url, protocols) => new WebSocket(url, protocols) as unknown as WsLike,
      readCursor: () => localStorage.getItem(LS_KEY),
      writeCursor: (id) => localStorage.setItem(LS_KEY, id),
      schedule: (fn, ms) => window.setTimeout(fn, ms),
      cancel: (h) => window.clearTimeout(h as number),
      // 断线重连前续期 access token：WS 握手被拒不经过 REST 401 拦截器
      refresh: refreshNow,
      onFrame: (msg) => {
        if (msg.type === "notification") {
          void qc.invalidateQueries({ queryKey: ["inbox-messages"] });
          void qc.invalidateQueries({ queryKey: ["inbox-todos"] });
        }
        // ping 帧忽略（服务端 20s 心跳）
      },
    });
    session.start();
    return () => session.stop();
  }, [token, tenantId, qc]);
}
