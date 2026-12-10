/** APP API 客户端：共享实现见 packages/api-client；本文件只注入内存会话与 RN 回调。
 * 与 PC 同源契约：access 15min + refresh 一次性；401 → 自动 refresh → 重试一次。 */

import { createApiClient, ApiError, readableMessage, wsProtocols } from "@nova/api-client";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { buildWsUrl, EventDeduper, parseWsFrame, type WsFrame } from "@nova/shared";
import { API_HOST } from "./host";

const BASE_URL = `http://${API_HOST}/api/v1`; // iOS 模拟器 :8000；Android adb reverse :18080（见 ./host）

let token: string | null = null;
let refreshToken: string | null = null;
// 租户 id 是 18 位雪花 ID：按字符串保存（JS 数值一过 2^53 即丢精度）
let tenantId: string | null = null;
// W2.3：WS 补发游标（内存 + AsyncStorage 持久化）
const LAST_EVENT_KEY = "nova_ws_last_event";
// 阶段 4.2：帧去重与 web 共用同一套规则（单调序号必须更大；uuid 走有界集合）
let wsDeduper = new EventDeduper();
let lastEventId: string | null = null;
let onAuthLost: (() => void) | null = null;
let onMfaRequired: (() => void) | null = null;

const client = createApiClient({
  baseUrl: BASE_URL,
  getState: () => ({ token, tenantId, refreshToken }),
  setRefreshed: (access, refresh) => {
    token = access;
    refreshToken = refresh;
  },
  onAuthLost: () => onAuthLost?.(),
  onMfaRequired: () => onMfaRequired?.(),
  formatMessage: (code, _status, detail) => {
    const msg = readableMessage(detail);
    return msg ? `${msg}（${code}）` : code;
  },
});

export { ApiError };

export const session = {
  set(t: string, tid: string | null, rt?: string | null) {
    token = t;
    tenantId = tid;
    refreshToken = rt ?? null;
    void session.hydrateLastEventId();
  },
  /** WS 连接等需要直接读凭证的场景（TECH §7〔T13〕） */
  auth(): { token: string | null; tenantId: string | null } {
    return { token, tenantId };
  },
  wsUrl(): string {
    // 凭据不进 URL（会落 nginx access log）——由 wsProtocols() 走子协议头。
    // 复用共享 buildWsUrl；带 last_event_id 供断线重连补发。
    if (!tenantId) return `ws://${API_HOST}/ws`;
    return buildWsUrl({ secure: false, host: API_HOST, tenantId, lastEventId });
  },
  /** WS 子协议：nova.v1 为协议名，nova.bearer.<jwt> 承载凭据（AI_SECURITY §3.2）。 */
  wsProtocols(): string[] {
    return wsProtocols(token);
  },
  /** W2.3：记录 WS event_id（内存 + 异步持久化），供重连带 last_event_id 补发。 */
  noteEventId(id?: string | number | null): void {
    if (id === undefined || id === null || id === "") return;
    lastEventId = String(id);
    void AsyncStorage.setItem(LAST_EVENT_KEY, lastEventId).catch(() => undefined);
  },
  /** 帧去重 + 游标落库：返回 null 表示非 JSON / 重复帧，调用方直接忽略。 */
  acceptFrame(raw: unknown): WsFrame | null {
    const frame = parseWsFrame(raw);
    if (!frame) return null;
    if (!wsDeduper.accept(frame.event_id)) return null;
    session.noteEventId(frame.event_id);
    return frame;
  },
  /** 新会话（AI 流式每轮、重连后）重置去重窗口。 */
  resetWsDedupe(): void {
    wsDeduper = new EventDeduper();
  },
  /** 登录后水合上次游标（best-effort）。 */
  async hydrateLastEventId(): Promise<void> {
    try {
      lastEventId = await AsyncStorage.getItem(LAST_EVENT_KEY);
    } catch {
      /* 存储不可用则忽略（下次重连从头补发） */
    }
  },
  setAuthLostHandler(fn: () => void) {
    onAuthLost = fn;
  },
  /** 管理员 MFA 宽限期已过：全局跳转「账号与安全」完成绑定。 */
  setMfaRequiredHandler(fn: () => void) {
    onMfaRequired = fn;
  },
  clear() {
    token = null;
    refreshToken = null;
    tenantId = null;
    lastEventId = null;
    wsDeduper = new EventDeduper();
    void AsyncStorage.removeItem(LAST_EVENT_KEY).catch(() => undefined);
  },
  /** 显式登出：清凭证并触发回登录页（App 侧 authLost handler 负责 setAuthed(false)）。 */
  logout() {
    this.clear();
    onAuthLost?.();
  },
};

export const api = client.api;

/** 兼容旧调用方（Workbench/SimpleScreens/LoginScreen/LeadDetail 等） */
export const apiGet = client.apiGet;
/** 完整响应（含 total/unread 附带字段；Inbox 未读徽标等场景）。 */
export const apiGetFull = client.apiGetFull;
export const apiPost = client.apiPost;
export const apiDelete = client.apiDelete;
export const apiPatch = client.apiPatch;

/** WS 重连等「不经过 REST 401 拦截器」的入口用：主动续期 access token。 */
export const refreshSession = client.refreshNow;
