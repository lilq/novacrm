/** 跨平台后端主机解析（新增 iOS 模拟器支持）。
 *
 * - **iOS Simulator** 与宿主共享网络栈 → 直连宿主 `127.0.0.1:8000`（uvicorn 直连，无需端口映射）。
 * - **Android 模拟器** 沿用既有约定：`adb reverse tcp:18080 tcp:8000`，设备侧访问 `127.0.0.1:18080`。
 *
 * 真机（iOS/Android 实机）应改为宿主局域网 IP；可后续经构建期常量/环境注入覆盖。
 */
import { Platform } from "react-native";

export function resolveApiHost(platform: string): string {
  return platform === "ios" ? "127.0.0.1:8000" : "127.0.0.1:18080";
}

export const API_HOST = resolveApiHost(Platform.OS);
