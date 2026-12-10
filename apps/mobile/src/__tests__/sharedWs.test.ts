/**
 * 双端共享逻辑冒烟（W1.5 / W1.6）：mobile 侧验证 `@nova/shared` 的 WS 帧解析与重连 URL。
 * 纯函数、不依赖 RN 运行时，是最小但真实的移动端测试落点。
 */
import { buildWsUrl, EventDeduper, parseWsFrame } from "@nova/shared";

describe("@nova/shared/ws（mobile 共享层）", () => {
  it("buildWsUrl 带租户并在有游标时附 last_event_id", () => {
    expect(buildWsUrl({ secure: false, host: "127.0.0.1:18080", tenantId: 0 })).toBe(
      "ws://127.0.0.1:18080/ws?X-Tenant-Id=0",
    );
    expect(
      buildWsUrl({ secure: true, host: "api", tenantId: 7, lastEventId: "42" }),
    ).toBe("wss://api/ws?X-Tenant-Id=7&last_event_id=42");
  });

  it("parseWsFrame 仅接受 JSON 对象", () => {
    expect(parseWsFrame("not-json")).toBeNull();
    expect(parseWsFrame("[1,2]")).toBeNull();
    expect(parseWsFrame('{"type":"msg","event_id":5}')).toEqual({ type: "msg", event_id: 5 });
  });

  it("EventDeduper 双端同一规则：重放旧 event_id 被丢弃", () => {
    const d = new EventDeduper();
    expect(d.accept(100)).toBe(true);
    expect(d.accept(100)).toBe(false);
    expect(d.accept(99)).toBe(false);
    expect(d.accept(101)).toBe(true);
  });
});
