# 变更记录

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [SemVer](https://semver.org/lang/zh-CN/)。

> 时间线说明：仓库于 2026-12-08 公开，属于把本机长期迭代的成果整理后开源。本文档按**里程碑**汇总，不按提交日期罗列；过程证据（评审快照、问题清单 N1–N192、ADR、追溯矩阵）见 `docs/review/` 与 `docs/build/`。

## [Unreleased]

### Planned

- W2：预签名 URL / DLP / 移动端加固 / SCA-SBOM / 判定器试点
- W3：密钥轮换 / 恢复演练 / 记忆时序旁路 / 外部 MCP 接入
- 行业包（垂直行业）阶段模板覆盖

### In progress

- Web 端 shadcn/ui 逐步替换手搓组件（Button/Card/Input 已落地，RHF+Zod 表单迁移中）
- 移动端组件层与 Web 1:1 对齐；Pydantic AI v2 编排从灰度转默认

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
