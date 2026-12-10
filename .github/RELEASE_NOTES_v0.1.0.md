# NovaCRM v0.1.0 · Release Notes 草稿

发布后把下面 `---` 之间的正文粘到 GitHub Release（tag `v0.1.0`）即可。

---

## NovaCRM v0.1.0 — AI-first 多租户 CRM 首个公开里程碑

**一句话**：一组有岗位、有记忆、有工具、有 KPI 的数字员工 Agent，自治运行「线索 → 立项 → 投标 → 合同 → 回款」全流程。SaaS 只是交付形态，多 Agent 系统才是内核。

**时间线说明**：仓库于 2026-12-08 公开，属于把本机长期迭代的成果整理后开源，不是两天写成的项目。可核对的过程证据在仓库内：`docs/review/snapshots/`（2026-11-25 评审快照）、`docs/review/`（问题清单 N1–N192 与专项复核）、`docs/build/BUILD_DECISIONS.md`（ADR）与 `BUILD_TRACEABILITY.md`（需求追溯）。

### 本版包含

- **AI 治理地基**：M0 主 Agent + 9 个子 Agent（hub-and-spoke）；Plan / 确认 / 撤销三段式；低风险写操作自动执行、中高风险人确认，全程审计
- **权限与隔离**：权限四源交集（执行人 ∩ Agent 能力 ∩ Skill 白名单 ∩ 全局禁列）+ 密级 / 污点两闸；多租户 RLS；集团 → 子公司 → 事业部多级组织与跨租户审批
- **Agentic RAG**：五类知识源 + 混合检索（pgvector 向量 + pg_jieba 全文 + 权限过滤）+ 重排 + 出处引用
- **评测门禁平台**：红线对抗集（越权 / 提示注入 / 上下文边界）+ Skill golden set + LLM judge 校准，G1–G4 阻断发布
- **双端 1:1**：React 19 SPA 与 React Native 0.88 共享 TS 逻辑层；iOS 补齐原生工程，云端 macOS 构建 + 模拟器「登录→工作台」E2E
- **三层观测**：业务记账层 · Langfuse trace 层 · OTel 基础设施层，`trace_id` 三处同值
- **工程门禁**：`make gate` fail-closed（静态机检 + deps-check + 红线评测 + 470+ 单测），CI 与 Woodpecker 双流水线

### 怎么快速验证

```bash
bash deploy/demo.sh                                      # compose 模式：3 分钟业务闭环
BASE=http://127.0.0.1:8000/api/v1 bash deploy/demo.sh    # 本机原生模式
make gate                                                # 10 分钟验证工程质量
```

- 文档站：https://lilq.github.io/novacrm/
- 架构导读：https://lilq.github.io/novacrm/build/BUILD_ARCHITECTURE/
- 变更明细：[CHANGELOG.md](https://github.com/lilq/novacrm/blob/main/CHANGELOG.md)

### 已知边界

- 本地演示凭据（`demo@nova.cn`）仅用于开发档种子数据，生产环境须替换并从密钥管理注入
- Web 端 shadcn/ui 组件替换、移动端组件层 1:1 对齐、Pydantic AI v2 默认编排处于「接入中 / 灰度」状态，README 与 `TECH_DESIGN.md §1.2` 已显式标注
- 依赖版本由 `make gen-locks` 与 pnpm 锁统一管理，不按单包机器人 PR 升级

---

## 发布操作（维护者）

```bash
# 前提：内容改动已 commit 并 push 到 main，且 Settings → Pages 已选 GitHub Actions
git tag -a v0.1.0 -m "NovaCRM v0.1.0: AI-first multi-tenant CRM, I0–I8 主体落地"
git push origin v0.1.0
```

随后在 GitHub → Releases → Draft a new release：选择 tag `v0.1.0`，标题 `NovaCRM v0.1.0`，正文粘贴上文 `---` 之间内容，勾选 `Set as the latest release`。
