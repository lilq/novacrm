import { test, expect } from "@playwright/test";

/** 登录页冒烟 + 视觉回归（W1.6）。登录页不依赖后端，可在 CI 独立运行。 */
test("login page renders and matches snapshot", async ({ page }) => {
  await page.goto("/login");
  // 冒烟：标题 + 密码框可见（不依赖后端）
  await expect(page.locator("h1")).toBeVisible();
  await expect(page.locator('input[type="password"]')).toBeVisible();
  // 视觉回归：基线在 Linux 生成并入库；CI 仅对比
  await expect(page).toHaveScreenshot("login.png", { maxDiffPixelRatio: 0.02 });
});
