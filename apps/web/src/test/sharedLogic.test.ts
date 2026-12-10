import { describe, it, expect } from "vitest";

import {
  AI_BADGE_TEXT, buildWsUrl, EventDeduper, formatCitationQuote, formatCitationSource,
  formatPercent, formatScore, normalizeDegradeReason, parseWsFrame, WsSession,
} from "@nova/shared";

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

  it("EventDeduper：单调序号必须更大，心跳帧放行，uuid 去重", () => {
    const d = new EventDeduper();
    expect(d.accept(1)).toBe(true);
    expect(d.accept(1)).toBe(false);        // 重复
    expect(d.accept(3)).toBe(true);
    expect(d.accept(2)).toBe(false);        // 补发重放的旧帧
    expect(d.accept(undefined)).toBe(true); // 心跳
    expect(d.accept("a-1")).toBe(true);
    expect(d.accept("a-1")).toBe(false);
  });

  it("WsSession：去重后才落游标与回调（补发重放不会重复触发）", () => {
    const cursors: string[] = [];
    const frames: string[] = [];
    const session = new WsSession({
      url: () => "ws://x/ws",
      protocols: () => ["nova.v1"],
      connect: () => ({ onopen: null, onmessage: null, onclose: null, onerror: null, close: () => {} }),
      onFrame: (f) => frames.push(String(f.type)),
      writeCursor: (id) => cursors.push(id),
      schedule: () => 0,
    });
    session.handleData('{"type":"notification","event_id":10}');
    session.handleData('{"type":"notification","event_id":10}'); // 重放
    session.handleData('{"type":"notification","event_id":11}');
    session.handleData("ping");
    expect(frames).toEqual(["notification", "notification"]);
    expect(cursors).toEqual(["10", "11"]);
  });

  it("ai-ui 展示归一：引用截断 60、出处优先 source、评分/比率缺失为 —", () => {
    const long = "甲".repeat(80);
    expect(formatCitationQuote(long)).toBe("「" + "甲".repeat(60) + "…」");
    expect(formatCitationQuote("短引用")).toBe("「短引用」");
    expect(formatCitationSource({ source: "KB", title: "忽略" })).toBe("KB");
    expect(formatCitationSource({ title: "仅标题" })).toBe("仅标题");
    expect(formatCitationSource({ source: "  " })).toBeUndefined();
    expect(formatScore(null)).toBe("—");
    expect(formatScore(0.8734)).toBe("0.87");
    expect(formatPercent(null)).toBe("—");
    expect(formatPercent(0.9123)).toBe("91.2%");
    expect(AI_BADGE_TEXT).toContain("AI 生成");
  });
});
