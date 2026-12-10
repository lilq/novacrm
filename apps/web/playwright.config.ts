import { defineConfig, devices } from "@playwright/test";

/**
 * Playwright 视觉回归（W1.6）。
 * - 基线在 Linux 容器生成并入库；CI 只做对比，不自动更新（updateSnapshots: none）。
 * - 用 Vite dev 起站点（无需后端：登录页可独立渲染）。
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  fullyParallel: true,
  reporter: [["list"]],
  // 基线已入库；CI 仅对比（缺失即失败）。复生成基线：UPDATE_SNAPSHOTS=1 npx playwright test
  updateSnapshots: process.env.UPDATE_SNAPSHOTS === "1" ? "all" : "none",
  // 阶段 0.3：动画与光标是两大抖动源；固定时钟由用例用 page.clock 负责
  expect: { toHaveScreenshot: { maxDiffPixelRatio: 0.02, animations: "disabled", caret: "hide" } },
  use: {
    baseURL: "http://127.0.0.1:4173",
    trace: "off",
  },
  webServer: {
    // CI 里 dev server 冷启动/绑定地址偶发导致 webServer 等待超时；显式 host + 放宽超时。
    command: "pnpm exec vite --port 4173 --strictPort --host 127.0.0.1",
    url: "http://127.0.0.1:4173",
    reuseExistingServer: !process.env.CI,
    timeout: 180_000,
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
