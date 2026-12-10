/** 全站视觉基线（阶段 0.3）：55 条需登录路由逐页截图。
 *
 * 默认跳过（NOVA_VISUAL_ALL=1 才跑），原因写在 ci.yml 的 web-e2e 注释里：
 * 基线必须在与 CI **同一镜像**内生成（字体光栅化不同即全红），而当前开发机没有 docker。
 * 启用顺序：本机/容器内 `NOVA_VISUAL_ALL=1 UPDATE_SNAPSHOTS=1 pnpm exec playwright test` →
 * 基线入库 → CI 改用 mcr.microsoft.com/playwright:v1.65.x-noble 并去掉本开关的前置条件。
 *
 * 路由清单与 apps/web/src/App.tsx 的一致性由本文件末尾的 drift 用例守护（避免两处各写一份 */
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

import { FROZEN_NOW, installMocks, seedAuth } from "./_mocks";

const HERE = dirname(fileURLToPath(import.meta.url));

/** [实际路径, 基线文件名]；参数路由给一个固定雪花 ID，保证与 mock 无关的稳定渲染 */
const ROUTES: [string, string][] = [
  ["/", "root"],
  ["/inbox", "inbox"],
  ["/tasks", "tasks"],
  ["/visits", "visits"],
  ["/calendar", "calendar"],
  ["/leads", "leads"],
  ["/leads/100000000000000001", "lead-detail"],
  ["/pool", "pool"],
  ["/customers", "customers"],
  ["/customers/100000000000000001", "customer-360"],
  ["/customers/merge", "customers-merge"],
  ["/collisions", "collisions"],
  ["/lead-import", "lead-import"],
  ["/opportunities", "opportunities"],
  ["/opportunities/100000000000000001", "opportunity-detail"],
  ["/board", "board"],
  ["/contracts", "contracts"],
  ["/receivables", "receivables"],
  ["/invoices", "invoices"],
  ["/approvals", "approvals"],
  ["/approval-flows", "approval-flows"],
  ["/bid", "bid"],
  ["/bid-library", "bid-library"],
  ["/ask", "ask"],
  ["/ask-data", "ask-data"],
  ["/knowledge", "knowledge"],
  ["/kb-review", "kb-review"],
  ["/kb-provenance", "kb-provenance"],
  ["/collection", "collection"],
  ["/memory", "memory"],
  ["/ai-team", "ai-team"],
  ["/ai-config", "ai-config"],
  ["/ai-governance", "ai-governance"],
  ["/ai-quality", "ai-quality"],
  ["/ai-endpoints", "ai-endpoints"],
  ["/org", "org"],
  ["/fields-flow", "fields-flow"],
  ["/settings", "settings"],
  ["/security", "security"],
  ["/account", "account"],
  ["/audit", "audit"],
  ["/track", "track"],
  ["/targets", "targets"],
  ["/target-board", "target-board"],
  ["/assessments", "assessments"],
  ["/reports", "reports"],
  ["/group", "group"],
  ["/group/approvals", "group-approvals"],
  ["/group/reports", "group-reports"],
  ["/group/browse", "group-browse"],
  ["/group/targets", "group-targets"],
  ["/group/collisions", "group-collisions"],
  ["/group/members", "group-members"],
  ["/group/audit", "group-audit"],
  ["/group/ai-governance", "group-ai-governance"],
];

const ENABLED = process.env.NOVA_VISUAL_ALL === "1";

test.describe("全站视觉基线", () => {
  test.skip(!ENABLED, "设置 NOVA_VISUAL_ALL=1 且基线已在同镜像内生成后启用");

  for (const [path, name] of ROUTES) {
    test(`visual ${path}`, async ({ page }) => {
      await page.clock.setFixedTime(FROZEN_NOW);
      await seedAuth(page);
      await installMocks(page);
      await page.goto(path, { waitUntil: "networkidle" });
      // 字体就绪后再截图；否则同一页面两次渲染的字体回退可能不同
      await page.waitForFunction(() => (document as unknown as { fonts: { status: string } }).fonts.status === "loaded");
      await expect(page).toHaveScreenshot(`${name}.png`);
    });
  }
});

/** 路由清单漂移守护：App.tsx 新增路由必须同步到上面的 ROUTES。 */
test("ROUTES 与 App.tsx 路由表一致", () => {
  const src = readFileSync(resolve(HERE, "../src/App.tsx"), "utf-8");
  const appRoutes = new Set(
    [...src.matchAll(/<Route path="([^"]+)" element=\{<RequireAuth><(\w+)/g)].map((m) => m[1]),
  );
  // App.tsx 用 :id 参数，视觉用例用固定 ID；比对时把固定 ID 折回参数形态
  const specRoutes = new Set(
    ROUTES.map(([p]) => p.replace(/\/100000000000000001/g, "/:id")),
  );
  expect([...appRoutes].filter((r) => !specRoutes.has(r))).toEqual([]);
  expect([...specRoutes].filter((r) => !appRoutes.has(r))).toEqual([]);
});
