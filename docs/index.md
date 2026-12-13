# NovaCRM

**AI-First 多租户 CRM**——一组有岗位、有记忆、有工具、有 KPI 的数字员工 Agent，自治运行「线索 → 立项（商机）→ 投标 → 合同 → 回款」的项目主线全流程。SaaS 只是交付形态，多 Agent 系统才是内核。

本站在线托管产品与架构文档；仓库地址：[github.com/lilq/novacrm](https://github.com/lilq/novacrm)。

![界面实录](screenshots/demo.gif)

*本机演示种子数据实拍：登录 → 工作台 → 商机看板 → AI 数字员工 / AI 助手*

## 从这里开始

<div class="grid cards" markdown>

-   **读懂架构**（约 5 分钟）

    ---

    [施工图](build/BUILD_ARCHITECTURE.md)讲 v1 怎么装、模块边界与迭代顺序；
    [技术架构](design/TECH_DESIGN.md)是选型与表结构的唯一事实源。

-   **看懂 AI 治理**

    ---

    [AI 总纲](design/AI_DESIGN.md) + 五份专项：[Skills](design/AI_SKILLS_DESIGN.md) ·
    [Tools/MCP](design/AI_TOOLS_MCP_DESIGN.md) · [知识库](design/AI_KB_DESIGN.md) ·
    [记忆](design/AI_MEMORY_DESIGN.md) · [评测](design/AI_EVAL_DESIGN.md)。

-   **核对安全基线**

    ---

    [AI 安全设计](design/AI_SECURITY_DESIGN.md)（SG1–SG23）：权限四源交集、密级与污点两闸、
    审计哈希链、下载 ticket 与内部服务认证。

-   **验证工程质量**

    ---

    克隆仓库后执行 `make gate`：静态机检 + 依赖自检 + 红线评测 + 470+ 单测，fail-closed；
    [契约与门槛](build/BUILD_CONTRACTS.md)给出全部数值口径。

</div>

## 界面速览

**PC Web（React 19 SPA）**

| 工作台 | 商机看板 | AI 助手 |
|---|---|---|
| ![工作台](screenshots/01-dashboard.png) | ![商机看板](screenshots/02-board.png) | ![AI 助手](screenshots/03-ask.png) |

| AI 数字员工 | 知识库 | 线索管理 |
|---|---|---|
| ![AI 数字员工](screenshots/04-ai-team.png) | ![知识库](screenshots/05-knowledge.png) | ![线索管理](screenshots/06-leads.png) |

| Inbox 收口 | AI 质量看板 | 审计 |
|---|---|---|
| ![Inbox](screenshots/07-inbox.png) | ![AI 质量看板](screenshots/08-ai-quality.png) | ![审计](screenshots/09-audit.png) |

**移动端（React Native 0.88，Android 模拟器实截；iOS 已补齐原生工程并经云端 macOS 模拟器 E2E 验证「登录→工作台」）**

| 登录 | 工作台 | 线索列表 | Inbox |
|---|---|---|---|
| ![移动登录](screenshots/mobile_00_login.png) | ![移动工作台](screenshots/mobile_05_home.png) | ![移动线索](screenshots/mobile_01_leads.png) | ![移动 Inbox](screenshots/mobile_04_inbox.png) |

> 截图为本地演示种子数据。移动工作台卡片中的「AI 能力降级——以下为规则/模板结果，非模型产出」提示，正是「AI 不可用时降级可见、确定性规则照常运行」设计原则的实拍。

## 质量证据

| 维度 | 现状 |
|---|---|
| 测试 | 470+ 用例（单元 / RLS 双租户集成 / 红线评测 / E2E），`make gate` 与 `make gate-full` 均 fail-closed |
| AI 评测 | 红线对抗集（越权 / 提示注入 / 上下文边界）+ Skill golden set + LLM judge 校准，G1–G4 门禁阻断发布 |
| 观测 | 业务记账层 · Langfuse trace 层 · OTel 基础设施层，`trace_id` 三处同值 |
| 文档 | 11 份设计文档约 165 万字，15 轮评审修订（问题清单 N1–N192），需求↔实现双向追溯 |

## 质量门禁全表

提交前执行（fail-closed，环境不满足即红）：

| 命令 | 范围 |
|---|---|
| `make gate` | 静态机检（架构 / 契约 / 清单 / 未定义名 / 双端导出对齐 / 文件大小棘轮 / 静默 except 棘轮）+ 依赖自检 deps-check + 红线评测 + 单测（`-m "not db"`） |
| `make gate-full` | gate + 治理列断言 + RLS 双租户 db 测试 + golden + E2E（需 compose 栈在跑） |
| `make nightly` | gate-full + golden 报告落盘（`server/reports/`，可入库举证） |
| `make release-gate` | gate-full + 评测资产严格 lint + G1 门禁结论落库 |
| `make gen-locks` | uv 由 `requirements.in` 生成 base/dev/heavy 三份锁（单一事实源） |
| `make kb-ablation` | 检索路线消融（关某路量化边际影响） |
| `make migration-roundtrip` | 迁移回滚演练（head → -1 → head） |
| `make perf-smoke` | k6 最小压测（首字 P95 / 检索 P95 SLA） |

CI（`ci.yml`）覆盖：server gate（静态机检 + deps-check + 红线评测 + 单测）、web build 与 Playwright 视觉回归（Linux 容器基线，只比对不自动更新）、workspace tests、安全扫描（gitleaks / Trivy / CycloneDX SBOM，非阻断报告制）；`ios-build.yml` 在 macos-latest 编译 RN 0.88 并用 Maestro 验证「登录→工作台」。另有 Woodpecker 流水线承担内网 gate / gate-full。

## 文档索引

按阅读顺序（权威关系见[施工图](build/BUILD_ARCHITECTURE.md) §1）：

| 文档 | 内容 |
|---|---|
| [PRD](design/PRD.md) | 功能全集、验收承诺、发布波次 |
| [技术架构](design/TECH_DESIGN.md) | 技术选型与表结构唯一事实源 |
| [AI 总纲](design/AI_DESIGN.md) | AI 行为与治理语义总纲 |
| [Skills](design/AI_SKILLS_DESIGN.md) · [Tools/MCP](design/AI_TOOLS_MCP_DESIGN.md) · [KB](design/AI_KB_DESIGN.md) · [Memory](design/AI_MEMORY_DESIGN.md) · [Eval](design/AI_EVAL_DESIGN.md) | 五份 AI 专项 |
| [洞察与报告治理](design/AI_INSIGHT_GOVERNANCE_DESIGN.md) | 报告制品、事实包质量、排序、复核与发布治理 |
| [安全基线](design/AI_SECURITY_DESIGN.md) | 平台安全基线（SG1–SG23） |
| [部署运营](design/OPS_DESIGN.md) | 部署与运营、服务清单单一事实源 |
| [施工图](build/BUILD_ARCHITECTURE.md) | v1 怎么装、模块边界、迭代顺序 |
| [契约与门槛](build/BUILD_CONTRACTS.md) | 契约冻结、GATE 门槛与全部数值口径 |
| [迭代计划](build/BUILD_ITERATIONS.md) · [需求追溯](build/BUILD_TRACEABILITY.md) · [决策记录](build/BUILD_DECISIONS.md) | 迭代 / 追溯矩阵 / ADR |

评审过程归档（问题清单 N1–N192、专项复核、快照）在仓库 `docs/review/`，不进正式站。

## 本地跑起来

```bash
# 服务端依赖
python3 -m venv server/.venv
server/.venv/bin/pip install -r server/requirements.txt -r server/requirements-dev.txt

# 基础设施栈（postgres / valkey / seaweedfs / nginx / langfuse / 观测）
docker compose -f deploy/docker-compose.yml up -d

# 建表 + 幂等种子，然后自检
make bootstrap && make doctor

# 前端
pnpm install && pnpm --filter @nova/web dev
```

演示业务闭环：`bash deploy/demo.sh`（compose 模式）或 `BASE=http://127.0.0.1:8000/api/v1 bash deploy/demo.sh`（本机原生模式），种子账号 `demo@nova.cn`。

## 反馈与贡献

- 缺陷与功能建议：[GitHub Issues](https://github.com/lilq/novacrm/issues)（外部 PR 请先开 issue 对齐范围）
- 使用与部署问答：[Discussions](https://github.com/lilq/novacrm/discussions)
- 安全缺陷：[SECURITY.md](https://github.com/lilq/novacrm/blob/main/SECURITY.md) 的私密渠道，请勿公开披露
- 门禁与代码边界：[CONTRIBUTING.md](https://github.com/lilq/novacrm/blob/main/CONTRIBUTING.md)
