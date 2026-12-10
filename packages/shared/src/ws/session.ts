/**
 * WS 会话内核（阶段 4.2 双端共享）：连接、断线重连、`last_event_id` 游标、帧去重。
 *
 * 为什么下沉：连接/重连/补发/去重这套逻辑此前是**三份**——web `useWsEvents`（有游标、
 * 无序号去重）、web `useAiStream`（有序号去重）、mobile 两处屏内各写一遍（有游标、无去重）。
 * 三份实现意味着三次修复、三种 bug。这里抽成与框架无关的内核，宿主只注入四件事：
 *
 *   - `connect`  浏览器 `new WebSocket` / RN 的 `new WebSocket`（RN 的构造函数签名一致）
 *   - `storage`  游标持久化（web 用 localStorage，RN 用 AsyncStorage 的内存镜像）
 *   - `schedule` 定时器（web 用 `window.setTimeout`，RN 用全局 `setTimeout`）
 *   - `refresh`  重连前续期 access token（WS 握手被 401 不经过 REST 拦截器，不续期会拿过期
 *                令牌 5s 高频空转——这是 web 侧踩过的坑，现同步给 RN）
 *
 * 明确不放进来：业务语义（哪些帧要刷新查询、哪些帧要追加到消息列表）。宿主在 `onFrame` 里做。
 */

import { buildWsUrl, parseWsFrame, type WsFrame } from "./frames";

export interface WsLike {
  onopen: ((ev?: unknown) => void) | null;
  onmessage: ((ev: { data: unknown }) => void) | null;
  onclose: ((ev?: unknown) => void) | null;
  onerror: ((ev?: unknown) => void) | null;
  close: () => void;
}

/**
 * 帧去重：`event_id` 为单调序号时按「必须更大」判定（补发场景会重放旧帧）；
 * 非数字 id（uuid 形态）用有界集合去重。无 `event_id` 的帧（心跳）一律放行。
 */
export class EventDeduper {
  private lastSeq = Number.NEGATIVE_INFINITY;
  private seen = new Set<string>();

  constructor(private readonly cap = 256) {}

  accept(eventId?: string | number | null): boolean {
    if (eventId === undefined || eventId === null || eventId === "") return true;
    const asNum = Number(eventId);
    if (Number.isFinite(asNum)) {
      if (asNum <= this.lastSeq) return false;
      this.lastSeq = asNum;
      return true;
    }
    const key = String(eventId);
    if (this.seen.has(key)) return false;
    this.seen.add(key);
    if (this.seen.size > this.cap) {
      const oldest = this.seen.values().next().value;
      if (oldest !== undefined) this.seen.delete(oldest);
    }
    return true;
  }

  reset(): void {
    this.lastSeq = Number.NEGATIVE_INFINITY;
    this.seen.clear();
  }
}

export interface WsSessionOptions {
  /** 连接 URL，**每次重连都会重新调用**（要带上最新游标）。 */
  url: () => string;
  /** 子协议（`nova.v1` + `nova.bearer.<jwt>`），同样每次重连重新调用。 */
  protocols: () => string[];
  connect: (url: string, protocols: string[]) => WsLike;
  onFrame: (frame: WsFrame) => void;
  readCursor?: () => string | null;
  writeCursor?: (eventId: string) => void;
  schedule: (fn: () => void, ms: number) => unknown;
  cancel?: (handle: unknown) => void;
  /** 重连前续期；返回 false 表示续期失败，走慢重连。 */
  refresh?: () => Promise<boolean>;
  /** 续期成功/正常断线的重连间隔（默认 5s）。 */
  backoffMs?: number;
  /** 续期失败/会话可疑时的慢重连间隔（默认 60s）。 */
  slowBackoffMs?: number;
  onOpen?: () => void;
  onClose?: () => void;
}

export class WsSession {
  private ws: WsLike | null = null;
  private timer: unknown = null;
  private closed = false;
  private delay: number;
  private readonly deduper = new EventDeduper();

  constructor(private readonly opts: WsSessionOptions) {
    this.delay = opts.backoffMs ?? 5000;
  }

  /** 处理一帧原始数据：解析 → 去重 → 落游标 → 交给宿主。返回 null 表示忽略。 */
  handleData(raw: unknown): WsFrame | null {
    const frame = parseWsFrame(raw);
    if (!frame) return null;
    if (!this.deduper.accept(frame.event_id)) return null;
    if (frame.event_id !== undefined && frame.event_id !== null && this.opts.writeCursor) {
      this.opts.writeCursor(String(frame.event_id));
    }
    this.opts.onFrame(frame);
    return frame;
  }

  start(): void {
    this.closed = false;
    this.open();
  }

  stop(): void {
    this.closed = true;
    if (this.timer !== null) {
      this.opts.cancel?.(this.timer);
      this.timer = null;
    }
    this.ws?.close();
    this.ws = null;
  }

  get connected(): boolean {
    return this.ws !== null;
  }

  private open(): void {
    if (this.closed) return;
    const ws = this.opts.connect(this.opts.url(), this.opts.protocols());
    this.ws = ws;
    ws.onopen = () => this.opts.onOpen?.();
    ws.onmessage = (ev) => this.handleData(ev.data);
    ws.onerror = () => ws.close();
    ws.onclose = () => {
      this.ws = null;
      this.opts.onClose?.();
      if (this.closed) return;
      this.scheduleReconnect();
    };
  }

  private scheduleReconnect(): void {
    const { schedule, refresh, slowBackoffMs = 60_000, backoffMs = 5000 } = this.opts;
    this.timer = schedule(async () => {
      this.timer = null;
      if (this.closed) return;
      // 先续期再重连：WS 握手被拒不经过 REST 拦截器，旧实现会拿过期令牌空转
      const ok = refresh ? await refresh() : true;
      this.delay = ok ? backoffMs : slowBackoffMs;
      this.open();
    }, this.delay);
  }
}

/** 便捷构造：把常见参数拼好（web/RN 各自的差异只有 connect/storage/schedule/refresh）。 */
export function createWsSession(
  opts: Omit<WsSessionOptions, "url"> & { tenantId: string | number; secure: boolean; host: string },
): WsSession {
  const { tenantId, secure, host, readCursor, ...rest } = opts;
  return new WsSession({
    ...rest,
    readCursor,
    url: () => buildWsUrl({ secure, host, tenantId, lastEventId: readCursor?.() ?? null }),
  });
}
