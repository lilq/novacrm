import { resolveApiHost } from "../api/host";

describe("resolveApiHost（iOS/Android 后端主机判定）", () => {
  it("iOS 模拟器直连宿主 :8000", () => {
    expect(resolveApiHost("ios")).toBe("127.0.0.1:8000");
  });

  it("Android 走 adb reverse :18080", () => {
    expect(resolveApiHost("android")).toBe("127.0.0.1:18080");
  });
});
