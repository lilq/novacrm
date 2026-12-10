/**
 * WS 帧解析与重连 URL（W1.5 双端共享）：纯函数，不依赖 DOM/RN 运行时。
 *
 * 双端 1:1 的传输约定：帧为 JSON 对象；重连 URL 由 `buildWsUrl` 统一构造
 * （令牌走子协议头，不进 URL；URL 会进 nginx access log / 浏览器历史）。
 */

export type WsFrame = { type?: string; event_id?: string | number; [k: string]: unknown };

/** 解析一帧 WS 文本；非 JSON 或非对象返回 null（调用方忽略即可）。 */
export function parseWsFrame(raw: unknown): WsFrame | null {
  if (typeof raw !== "string") return null;
  try {
    const v = JSON.parse(raw);
    return v && typeof v === "object" && !Array.isArray(v) ? (v as WsFrame) : null;
  } catch {
    return null;
  }
}

/** 构造 `/ws` 连接 URL：凭据不写 URL，仅带租户与可选 last_event_id 补发游标。 */
export function buildWsUrl(opts: {
  secure: boolean;
  host: string;
  tenantId: string | number;
  lastEventId?: string | null;
}): string {
  const proto = opts.secure ? "wss" : "ws";
  const last = opts.lastEventId ? `&last_event_id=${encodeURIComponent(opts.lastEventId)}` : "";
  return `${proto}://${opts.host}/ws?X-Tenant-Id=${opts.tenantId}${last}`;
}
