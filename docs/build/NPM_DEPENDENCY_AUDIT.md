# npm 依赖存量对账（阶段 0.2）

> 目的：在前端依赖纳入 `check_manifest.py` 差集断言**之前**，先把存量清干净——否则一上线就红，
> 团队会用「加白名单」而不是「改依赖」来止血。
>
> 口径（随 ADR-053 固化）：**运行时 `dependencies` 与构建链 devDependencies 必须登记；
> 测试/lint 工具豁免**（它们不随产物分发，登记只增加噪音）。
> 依据：TECH §1.1 原则 10〔T98〕「未登记即不可引入」+ ADR-051 §B「直接依赖已登记」。
>
> 基线：2026-12-10，`pnpm-lock.yaml` 为版本事实源。

## 一、已用但未登记（处置：回写 TECH §1.2 客户端表）

| 包 | 版本 | license | 用途 | 处置 |
|---|---|---|---|---|
| `i18next` / `react-i18next` | ^27 / ^18 | MIT | 20 个页面在用的文案层（PRD「文案走 i18n 资源文件」） | 登记「国际化」行 |
| `lucide-react` | ^1.89 | ISC | `components/ui/dialog.tsx` 关闭图标（shadcn 官方图标库） | 登记到「UI 组件」行 |
| `@react-native-async-storage/async-storage` | ^3.1 | MIT | mobile 本地持久化（WS 游标、会话） | 登记「移动端本地存储」行，**替换** TECH 里未落地的 MMKV |
| `@react-native-community/{datetimepicker,geolocation}` | ^9.3 / ^3.4 | MIT | 日期选择、签到定位 | 登记「RN 原生能力」行 |
| `@react-native-picker/picker` | ^2.12 | MIT | 下拉选择 | 同上 |
| `react-native-image-picker` | ^8.3 | MIT | 拍照/相册（AI 录入、附件） | 同上 |
| `react-native-audio-recorder-player` | ^3.6 | MIT | 语音录入（FunASR 链路） | 同上 |
| `tailwind-merge` / `clsx` / `class-variance-authority` | ^3.7 / ^2.1 / ^0.7 | MIT / MIT / Apache-2.0 | shadcn 组件基础工具（`cn()`、变体） | 登记到「UI 组件」行 |
| `tw-animate-css` | ^1.3 | MIT | Tailwind v4 动画（替代 v3 的 tailwindcss-animate） | 登记到「UI 组件」行 |

## 二、已登记但未用（处置：标注或删除）

| 项 | TECH §1.2 登记 | 实测 | 处置 |
|---|---|---|---|
| Turborepo | 「包管理/构建：pnpm + Turborepo」 | 仓内无 `turbo.json`，脚本直接走 pnpm filter | TECH 改为「pnpm（Turborepo 暂缓）」 |
| MMKV | 「移动导航/本地存储：React Navigation + MMKV」 | 实际用 AsyncStorage | 同上，MMKV 移出需用清单 |
| Notifee | 「本地推送/通知」 | 无引用（推送属 W2 商业例外） | 保留登记但注明「W2 前不安装」 |
| `openapi-typescript` | 「API 客户端生成」+ ADR-051 维持暂缓 | 仅 `packages/api-client` devDependency | 维持暂缓，devDep 不纳入断言 |

## 三、已装未用（处置：删除或限期使用）

| 包 | 实测 | 处置 |
|---|---|---|
| `msw` ^3.0（dev） | 全仓 0 引用 | **保留**：阶段 0.3 的 vitest 网络桩会用到；若阶段 2 结束仍 0 引用则删除 |
| `@react-native/new-app-screen` | 0 引用（RN 模板残留） | **删除**（随下一次 `pnpm install` 一并清 lock） |
| `echarts` ^6.1 | `lib/chart.ts` + `components/Chart.tsx` 有引用，但**无页面引用 Chart.tsx** | **保留**（13.2 决策）：阶段 2 的 D 波在 AiQuality 接入趋势图 |
| `react-native-screens` | 无直接 import | **保留**：`@react-navigation/native-stack` 的必需原生依赖（间接使用，非死依赖） |

## 四、对账后的断言范围（check_node）

- 检查：根 `package.json` + `apps/*/package.json` + `packages/*/package.json` 的 `dependencies`；
  另加构建链 devDependencies 白名单（`vite` / `typescript` / `tailwindcss` / `@tailwindcss/vite` / `@vitejs/plugin-react`）。
- 跳过：`@nova/*` 内部 workspace 包、测试与 lint 工具。
- 实现：纯 JSON 解析（**不调 `node -e`**——server-gate job 不装 node）。

## 五、遗留

- `@react-native/new-app-screen` 的删除需要更新 `pnpm-lock.yaml`；本次只登记处置结论，删除随
  阶段 1.3 安装新依赖时一并执行（同一次 lock 变更，避免两次全量回归）。
