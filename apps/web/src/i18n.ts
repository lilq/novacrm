/** i18n 初始化（PRD §11「一期仅简体中文；文案走 i18n 资源文件预留」）。
 * 用户遍布国内外（用户拍板 2026-11-21）：结构上预留多语言与多时区，一期只交付 zh-CN。 */

import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import zhCN from "./locales/zh-CN.json";

i18n.use(initReactI18next).init({
  resources: { "zh-CN": { translation: zhCN } },
  lng: "zh-CN", // 一期唯一语言；多语言为 P2（PRD §11），切换器随 i18n 资源补齐
  fallbackLng: "zh-CN",
  interpolation: { escapeValue: false },
});

/** 展示层时区：一期默认 Asia/Shanghai（用户遍布国内外，后续按用户偏好时区设置项开放）。
 * 后端一律 UTC timestamptz 存储（TECH §2），仅在展示层换算。 */
export const DISPLAY_TZ = "Asia/Shanghai";

export function fmtTime(iso: string | null | undefined, withDate = true): string {
  if (!iso) return "-";
  const d = new Date(iso);
  const date = d.toLocaleDateString("zh-CN", { timeZone: DISPLAY_TZ, year: "numeric", month: "2-digit", day: "2-digit" });
  if (!withDate) return date;
  const time = d.toLocaleTimeString("zh-CN", { timeZone: DISPLAY_TZ, hour: "2-digit", minute: "2-digit", hour12: false });
  return `${date} ${time}`;
}

export function fmtDate(iso: string | null | undefined): string {
  return fmtTime(iso, false);
}

export default i18n;
