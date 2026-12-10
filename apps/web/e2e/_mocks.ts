/** 视觉回归的确定性环境（阶段 0.3）。
 *
 * 三条不确定性此前让「全站基线」不可做（评审实测）：
 *   1. 数据：CI 的 web-e2e 没有后端 —— 这里用 page.route 拦截 `/api/v1/**` 回固定 fixture；
 *   2. 时钟：Calendar / TargetBoard / Assessments / Reports / GroupTargets / TargetTree 以「当前日期」
 *      作默认周期 —— 用 page.clock 冻结到固定时刻，否则跨月即全红；
 *   3. 字体：CSS 字体栈首位是 Noto Sans CJK SC（见 index.css），镜像内必须装该字体。
 *
 * 用法：installMocks(page) → seedAuth(page) → goto(route) → toHaveScreenshot。
 * 新增页面如果渲染出错误态，**优先补 fixture**，不要放宽断言。
 */
import type { Page } from "@playwright/test";

/** 冻结时刻：2026-12-10 10:00 UTC（月内看板不缺数据，也不是月初/月末边界） */
export const FROZEN_NOW = new Date("2026-12-10T10:00:00Z");

/** 假会话：与 stores/auth.ts 的持久化结构一致（token 只用于发请求，mock 不校验） */
export const FAKE_SESSION = {
  token: "e2e-token",
  refreshToken: "e2e-refresh",
  tenantId: "100000000000000001",
  tenants: [{ id: "100000000000000001", name: "演示租户", type: 1, status: 1 }],
  realname: "演示用户",
};

/** 与后端一致的包装：{code:"OK", data: ...}；列表页拿 data 迭代，详情页拿 data 取字段。 */
function ok(data: unknown) {
  return { code: "OK", data };
}

/**
 * 按路径片段回固定数据。命中顺序 = 数组顺序，先命中先用。
 * 未命中的 `/api/v1/**` 一律回 `{code:"OK", data: []}`——空态本身就是合法基线。
 */
const FIXTURES: { match: RegExp; data: unknown }[] = [
  { match: /\/auth\/login$/, data: { access_token: "e2e-token", refresh_token: "e2e-refresh", tenants: FAKE_SESSION.tenants, user: { realname: "演示用户" } } },
  { match: /\/auth\/me$/, data: { realname: "演示用户", roles: ["tenant_admin"], data_scope: 3 } },
  { match: /\/auth\/tenants$/, data: FAKE_SESSION.tenants },
  // 工作台/看板类返回对象（这些页面读 data.xxx，返回数组会渲染异常）
  { match: /\/crm\/dashboard|\/dashboard/, data: { lead_count: 12, opp_amount: 1200000, task_due: 3, visit_today: 2, trend: [] } },
  { match: /\/ai\/quality/, data: { availability: 0.999, adoption_rate: 0.42, undo_rate: 0.03, days: [] } },
  { match: /\/ai\/usage|\/ai\/runs/, data: { total_tokens: 0, total_cost: 0, items: [] } },
  { match: /\/kb\/feedback\/summary/, data: { adopted: 0, rejected: 0, adoption_rate: null, recent_rejections: [] } },
];

export async function installMocks(page: Page): Promise<void> {
  await page.route("**/api/v1/**", async (route) => {
    const url = route.request().url();
    for (const f of FIXTURES) {
      if (f.match.test(url)) {
        await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(ok(f.data)) });
        return;
      }
    }
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(ok([])) });
  });
  // 字体就绪再截图：否则首屏用回退字体，基线与对比两端不一致
  await page.addInitScript(() => {
    window.addEventListener("load", () => void (document as unknown as { fonts?: { ready: Promise<unknown> } }).fonts?.ready);
  });
}

/** 登录态直接写 localStorage，跳过登录接口（RequireAuth 只读 store 初值）。 */
export async function seedAuth(page: Page): Promise<void> {
  await page.addInitScript((session) => {
    localStorage.setItem("nova_auth", JSON.stringify(session));
  }, FAKE_SESSION);
}
