# 变更记录

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [SemVer](https://semver.org/lang/zh-CN/)。

> 时间线说明：仓库于 2026-12-08 公开，属于把本机长期迭代的成果整理后开源。本文档按**里程碑**汇总，不按提交日期罗列；过程证据（评审快照、问题清单 N1–N192、ADR、追溯矩阵）见 `docs/review/` 与 `docs/build/`。

## [Unreleased]

### Planned

- W2：预签名 URL / DLP / 移动端加固 / SCA-SBOM / 判定器试点
- W3：密钥轮换 / 恢复演练 / 记忆时序旁路 / 外部 MCP 接入
- 行业包（垂直行业）阶段模板覆盖

### Added

- **设计系统全量落地**（ADR-053）：19 个原子组件 + `components/ui/index.ts` 唯一入口；55 条路由调色板→语义 token（62 文件 856 处）；新增 `check_ui_atoms.py` 机检（禁裸原子标签与中性/品牌色阶），接入 `make static-checks`
- **双端页面能力矩阵**（ADR-055）：`docs/build/page_parity.yaml` + `check_page_parity.py` 五段断言（路由闭合/屏存在/可达性闭包/豁免有据/无孤儿屏）；补齐 mobile P39「出处与失效」屏，**缺口 0 屏**、动作缺口 8 组显式登记
- **Runner 治理上下文与三态开关**（ADR-054）：`GatewayCallContext` 透传 12 个治理参数（此前 `response_json` 写死 False、密级/截断/服务约束全丢）；`run_skill` 支持 off/shadow/on；新增 `ai_runner_shadow_pair` 影子对比表（只存指针与差异）
- **前端门禁**：`make web-check`（tsc + vitest + build，CI web job 同为一条命令）+ `make gate-all`；文件大小棘轮扩到 `apps/*/src`
- **依赖登记补齐 npm 面**：`registry.yaml` 新增 `node_packages`，`check_manifest.check_node` 差集断言（48 项直接依赖）；对账记录见 `docs/build/NPM_DEPENDENCY_AUDIT.md`
- **视觉基线基建**：确定性 mock + `page.clock` 冻结时间 + 容器内重录 workflow（`playwright:v1.65.2-noble` + `fonts-noto-cjk`）

### Fixed

- `infra/quota.reconcile()` 聚合补齐 `kind='business'` 过滤——此前 eval/judge/ingest 的成本每 5 分钟被算进租户额度，与实时累加口径不一致
- 设计 token 在生产构建中丢失（`:root` 自定义属性被构建链丢弃）——改为 `@theme` 直接声明，Playwright 读 `getComputedStyle` 断言实际颜色
- 文字按钮「蓝底蓝字不可见」（`<Button className="text-primary">` 落在 primary 变体上）：新增 `link` 变体，全站同类 14 处修正，浏览器复验对比度 5.3:1

- **RN 设计 token 与组件层**（阶段 4.3/4.5）：`tokens.json` 为唯一事实源，RN 侧 1224 处裸 hex 收敛为 token（1023 处迁移 + 201 处登记为业务标签色）；新增 `apps/mobile/src/components/ui`（Card/Button/Notice/EmptyState/Badge），`check_tokens.py` 双向校验并禁止未登记色值
- **双端 WS 内核与 ai-ui 逻辑同源**（阶段 4.2）：`ws-session.ts`（`WsSession`/`EventDeduper`）收敛四处重连实现；`ai-ui.ts` 下沉 `AI_BADGE_TEXT`、`formatCitationQuote`（截断统一 60，修正 web/mobile 60 vs 50 不一致）、`formatCitationSource`、`formatScore`、`formatPercent`、`normalizeDegradeReason`、`formatUndoDeadline`；`check_component_parity` 新增两条断言防回流
- **mobile 共享表单 schema**（阶段 4.4）：RN 侧 `safeParse` 生效；修通 Metro 对 zod v4 ESM 的转译（babel 插件 + transformIgnorePatterns + 子路径映射），`make mobile-bundle` 实证产物 2.18MB

### In progress

- RHF+Zod 表单收口：Login / Register / AiCapture 已切 RHF；LeadImport 按形态定案为「逐行 schema 校验」（非 RHF 场景）
- RN 组件层已铺开：26/34 屏接入 `EmptyState`，局部空态样式清零（`check_ui_atoms` 新增 RN 段机检）
- Maestro 五链路已写就（`tools/ci/maestro-ios-*.yaml` + `make mobile-e2e`），待 macOS 模拟器 + 演示种子账号执行
- Runner 转默认：33 处业务调用点分批迁到 `run_skill`（批 1 建议卡类 → 批 4 平台类）
- 全站 55 条路由视觉基线（需容器内生成）

## [0.1.0] - 2026-12-10

首个公开里程碑：I0–I8 迭代主体落地，业务主线「线索 → 立项 → 投标 → 合同 → 回款」可在本地演示闭合。

### Added

- **AI 治理地基**：M0 主 Agent + 9 个子 Agent 的 hub-and-spoke 编制；Plan/确认/撤销三段式；低风险写操作自动执行、中高风险人确认
- **权限与隔离**：权限四源交集（执行人 ∩ Agent 能力 ∩ Skill 白名单 ∩ 全局禁列）+ 密级/污点两闸；多租户 RLS、集团/子公司/事业部多级组织与跨租户审批
- **Agentic RAG**：五类知识源 + 混合检索（pgvector 向量 + pg_jieba 全文 + 权限过滤）+ 重排 + 出处引用
- **评测门禁平台**：红线对抗集（越权/提示注入/上下文边界）+ Skill golden set + LLM judge 校准，G1–G4 阻断发布
- **双端 1:1**：React 19 SPA 与 React Native 0.88 共享 TS 逻辑层（WS / ai-ui / 表单 schema）
- **观测三层**：业务记账层 + Langfuse trace 层 + OTel 基础设施层，`trace_id` 三处同值
- **文档资产**：11 份设计文档（PRD / TECH / AI 总纲 + 五份 AI 专项 / 安全 / 运营）与 `docs/build/` 施工图、契约、追溯、ADR

### Changed

- iOS 补齐原生工程，改为云端 macOS（Xcode 16）构建 + 模拟器「登录→工作台」Maestro E2E，产物 `ios-e2e-artifacts`
- CI 加固：pnpm workspace 统一、uv 生成 base/dev/heavy 三份锁、deps-check 依赖自检、静默 except 与文件大小棘轮
- 文档与实现偏差处置：能力未到位的条目在 README / `TECH_DESIGN.md §1.2` 显式标注「接入中」

### Security

- 安全基线 SG1–SG23 加固：P0 台账、下载 ticket、内部服务认证、写限流、导出闸、step-up、容器加固
- 审计哈希链覆盖写路径；gitleaks / Trivy / SBOM 纳入 CI（报告制，非阻断）

### Notes

- 本地演示凭据（`demo@nova.cn`）仅用于开发档种子数据，生产环境须替换并从密钥管理注入。
- 依赖版本由 `make gen-locks` 与 pnpm 锁统一管理，不按单包机器人 PR 升级。
