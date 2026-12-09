import { describe, it, expect } from "vitest";

import { buildWsUrl, normalizeDegradeReason, parseWsFrame } from "@nova/shared";

describe("shared ws/ai-ui logic (W1.5)", () => {
  it("parseWsFrame: object vs invalid", () => {
    expect(parseWsFrame('{"type":"notification","event_id":5}')?.event_id).toBe(5);
    expect(parseWsFrame("not-json")).toBeNull();
    expect(parseWsFrame("[]")).toBeNull();
    expect(parseWsFrame(123)).toBeNull();
  });

  it("buildWsUrl: wss + tenant + last_event_id", () => {
    const u = buildWsUrl({ secure: true, host: "example.com", tenantId: 7, lastEventId: "e1" });
    expect(u.startsWith("wss://example.com/ws?X-Tenant-Id=7")).toBe(true);
    expect(u).toContain("last_event_id=e1");
    // 无 last_event_id 时不得带空参数
    expect(buildWsUrl({ secure: false, host: "h", tenantId: 1 })).toBe("ws://h/ws?X-Tenant-Id=1");
  });

  it("normalizeDegradeReason trims blanks", () => {
    expect(normalizeDegradeReason("  ")).toBeUndefined();
    expect(normalizeDegradeReason("llm down")).toBe("llm down");
  });
});
