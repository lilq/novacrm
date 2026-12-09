# NovaCRM

[![CI](https://github.com/lilq/novacrm/actions/workflows/ci.yml/badge.svg)](https://github.com/lilq/novacrm/actions/workflows/ci.yml)
[![iOS Build](https://github.com/lilq/novacrm/actions/workflows/ios-build.yml/badge.svg)](https://github.com/lilq/novacrm/actions/workflows/ios-build.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![React Native](https://img.shields.io/badge/React_Native-0.8x-61DAFB?logo=react&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)
![Valkey](https://img.shields.io/badge/Valkey-8-DC382D?logo=valkey&logoColor=white)
![Langfuse](https://img.shields.io/badge/Langfuse-self--hosted-0A5C36)
![License](https://img.shields.io/badge/License-MIT-yellow.svg)

> An AI-first, multi-tenant CRM where a **team of digital marketing agents** runs the full pipeline — lead → qualification → bidding → contract → payment. SaaS is just the delivery form; **the multi-agent system is the core**.

多租户 SaaS 的「**AI 数字营销团队**」——由一组有岗位（JD）、有记忆、有工具、有 KPI 的数字员工 Agent，自治运行「线索 → 立项（商机）→ 投标 → 合同 → 回款」的项目主线全流程。**SaaS 只是交付形态，多 Agent 系统才是内核。**

NovaCRM 同时是 **AI 能力验证与实验平台**：提示词/Skill、结构化输出、上下文压缩、分层记忆、多 Agent 编排、工具调用/MCP、RAG、Text2SQL、语音、多模态、护栏、Eval、模型路由等业界主流 AI 技术，全部在真实业务落点上验证并持续优化。

## 项目亮点

| 维度 | 数据 |
|---|---|
| 代码规模 | **8.8 万行**（Python / TypeScript / Kotlin，527 个文件） |
| 测试 | **470+** 用例（单元 / RLS 双租户集成 / 红线评测 / E2E），门禁 fail-closed |
| 设计文档 | **11 份约 165 万字**（PRD / 技术架构 / AI 总纲 + 五份 AI 专项 / 安全 / 运营），历经 15 轮评审修订（问题清单 N1–N192） |
| AI 评测资产 | 红线对抗集（越权 / 提示注入 / 上下文边界）+ Skill golden set + LLM judge 校准，G1–G4 门禁阻断发布 |
| 迭代管理 | I0–I8 波次交付，每步可演示业务闭环，需求↔实现双向追溯矩阵 |

**工程特色（区别于"套壳 Demo"的地方）**：

- **模型提议、代码决定、证据留痕**——LLM 只产出建议/草稿；状态迁移、权限、幂等、审批由确定性代码执行
- **权限四源交集 + 两闸**——AI 实际权限 = 执行人权限 ∩ Agent 能力配置 ∩ Skill 白名单 ∩ 全局禁列，再经密级与污点两闸**只向下压**
- **确定性规则不依赖 AI**——公海回收、阶段联动、到期预警由规则引擎执行，不经 LLM、不耗配额，AI 挂了业务照常跑
- **红线评测归零即阻断发布**——越权 / 提示注入 / 上下文边界对抗集，任何红线失败发布即失败
- **三层观测贯穿**——业务记账层（计费/配额/审计事实源）· Langfuse trace 层 · OTel 基础设施层，`trace_id` 三处同值

## 界面速览

**PC Web（React 19 SPA）**

| 工作台 | 商机看板 |
|---|---|
| ![工作台](docs/screenshots/01-dashboard.png) | ![商机看板](docs/screenshots/02-board.png) |

| AI 数字员工 | 知识库 |
|---|---|
| ![AI 数字员工](docs/screenshots/04-ai-team.png) | ![知识库](docs/screenshots/05-knowledge.png) |

| 线索管理 | AI 质量看板 |
|---|---|
| ![线索管理](docs/screenshots/06-leads.png) | ![AI 质量看板](docs/screenshots/08-ai-quality.png) |

**移动端（React Native，Android 模拟器实截；iOS 已补齐原生工程并经云端 macOS 模拟器 E2E 验证「登录→工作台」，与 PC 同源接口）**

| 移动工作台（AI 卡片 + 降级可见） | 线索列表 | Inbox 收口（待办 / AI 建议 / 消息） |
|---|---|---|
| ![移动工作台](docs/screenshots/mobile_05_home.png) | ![线索](docs/screenshots/mobile_01_leads.png) | ![Inbox](docs/screenshots/mobile_04_inbox.png) |

> 上图为本地演示种子数据。工作台卡片中的「AI 能力降级——以下为规则/模板结果，非模型产出」提示，正是"AI 不可用时降级可见、确定性规则照常运行"设计原则（PRD 原则 12）的实拍。

## 核心特性

- **AI-first 自治矩阵**：低风险写操作 AI 自动执行（事后卡片通知 + 可撤销），中高风险走 Plan 人确认，全程审计；人工介入收敛到「对外商务沟通」与「审批/审定把关」两类点位
- **两级 Agent 编制**：M0 主 Agent（意图识别/任务分解/调度/验收/兜底）+ 9 个子 Agent（线索专员/立项专员/项目管家/情报分析员/投标助理/审批秘书/数据分析师/销售教练/运营管家），hub-and-spoke 编排
- **统一知识底座（RAG）**：产品手册/企业知识/投标三库/竞对情报/业务数据五类知识源，混合检索（pgvector 向量 + pg_jieba 全文 + 权限过滤）+ 重排
- **集团多租户**：集团 → 子公司 → 事业部多级组织、管辖范围、跨租户集团审批、集团撞单仲裁；只改状态、不删数据（软删除/封存 + 审计哈希链防篡改）

## 技术栈

| 层 | 选型 |
|---|---|
| Web | React 19 + Vite + TypeScript + shadcn/ui（Radix 底座，**接入中**：Button/Card/Input 已落地，RHF+Zod 表单逐步替换）+ TanStack Query（SPA） |
| 移动端 | React Native 0.88（**Android + iOS 双端原生工程**）；共享 TS 逻辑层 `@nova/shared`（WS / ai-ui / 表单 schema）；iOS 经云端 macOS(macos-latest / Xcode 16) 构建 + 模拟器「登录→工作台」端到端验证（Maestro）；组件层 1:1 **接入中** |
| 服务端 | Python 3.12 模块化单体：FastAPI + SQLAlchemy 2 (async) + Pydantic v2 |
| 异步/定时 | Taskiq（worker 三档：interactive/standard/batch）+ APScheduler |
| 数据 | PostgreSQL 16（pgvector + pg_jieba + pg_trgm）· Valkey · SeaweedFS（S3） |
| AI | Pydantic AI v2 为主编排（**接入中**：`AgentRunner` 协议 + 单/多步 + PydanticAI runner 已落地，默认仍用手搓 runner 灰度）；自研 LLM Gateway（原生 tools/tool_calls）；本地开发档 llama.cpp，生产档 vLLM；PaddleOCR / FunASR |
| 观测 | OpenTelemetry（OTLP 双导出）+ Langfuse（自托管）+ Prometheus / Grafana / Loki / Alloy |
| 部署 | Docker Compose（nginx / api / worker / scheduler / postgres / valkey / seaweedfs / egress-proxy / langfuse / 观测栈） |

完整选型（许可证、版本基线、边界与例外）的唯一事实源见 `docs/design/TECH_DESIGN.md` §1——任何依赖**未登记即不可引入**，`check_manifest.py` 差集断言在 CI 阻断合并。

## 架构概览

```mermaid
graph TB
    subgraph Clients["客户端（双端 1:1，共享 TS 逻辑层）"]
        W["apps/web<br/>React 19 SPA"]
        M["apps/mobile<br/>React Native"]
    end
    W -- "部署态" --> NG["nginx"]
    M -- "部署态" --> NG
    W -. "开发态：vite 代理 :8000" .-> API
    M -. "开发态：adb reverse :18080→:8000<br/>（iOS 模拟器直连 :8000）" .-> API
    NG --> API["api · FastAPI 模块化单体<br/>/api/v1 + /ws"]
    API --> MOD["modules/<br/>CRM 业务模块"]
    API --> RUL["rules/<br/>确定性规则引擎<br/>（禁止 import ai/）"]
    API --> AIC["ai/<br/>Policy · Context · Evidence<br/>Copilot · Tools · Eval"]
    API --> INF["infra/<br/>LLM Gateway · OTel<br/>限流 · 审计哈希链"]
    API --> WSK["ws/<br/>WebSocket 扇出<br/>（Valkey pub/sub）"]
    API --> WRK["worker（Taskiq 三档）<br/>scheduler（APScheduler）"]
    WRK --> PG[("PostgreSQL 16<br/>pgvector · pg_jieba")]
    WRK --> VK[("Valkey")]
    WRK --> S3[("SeaweedFS")]
    AIC --> GW["自研 LLM Gateway"]
    GW --> C1["云 LLM API"]
    GW --> C2["生产 vLLM"]
    GW --> C3["开发档 llama.cpp"]
```

> v1 常驻服务 6–8 个：nginx、api、worker、scheduler、postgres、valkey、seaweedfs、egress-proxy（出站默认拒绝）。模块边界、GATE 门槛与全部数值口径见 `docs/build/BUILD_ARCHITECTURE.md` 与 `BUILD_CONTRACTS.md`。
>
> **两种接入面**：实线 = 部署态（compose/生产），nginx 为统一入口（TLS/限流/静态资源）；虚线 = 本地开发态，双端直连 uvicorn `:8000`——Web 经 vite 代理（`apps/web/vite.config.ts`）、Android 经 `adb reverse tcp:18080 tcp:8000`、iOS 模拟器直连宿主 `:8000`（载体：`apps/mobile/src/api/host.ts`），均不经 nginx。

## 目录结构

```text
├── apps/
│   ├── web/                # React 19 SPA（PC 端）
│   └── mobile/             # React Native（移动端，功能主场）
├── server/
│   ├── api/                # FastAPI 路由（routes/ + ws_gateway）
│   ├── modules/            # CRM 业务模块（identity/crm/kb/bid/perf/security/...）
│   ├── rules/              # 确定性业务规则（阶段联动/公海/预警/SLA）
│   ├── ai/                 # AI 子系统（agents/skills/tools/memory/kb/evals/config）
│   ├── infra/              # db/llm_gateway/otel/security/audit_chain/ratelimit/...
│   ├── worker/ scheduler/  # Taskiq 任务与定时作业
│   ├── migrations/         # Alembic 迁移
│   ├── scripts/            # 种子/评测/门禁脚本
│   └── tests/              # pytest 单测（-m db 为 RLS 双租户集成档）
├── deploy/                 # docker-compose / nginx / postgres / langfuse / observability / backup
├── docs/
│   ├── design/             # 需求与参考架构（PRD / TECH / AI_DESIGN / OPS + 五份 AI 专项）
│   ├── build/              # 施工图（架构 / 契约 / 迭代 / 追溯 / 决策）
│   └── review/             # 评审与问题清单归档
└── tools/                  # E2E 测试 / 演示 MCP server
```

## 快速开始

环境要求：Python 3.12、Node 22+（根 `engines` ≥22.11）、pnpm、Docker Compose。

```bash
# 1. 服务端虚拟环境
python3 -m venv server/.venv
server/.venv/bin/pip install -r server/requirements.txt -r server/requirements-dev.txt

# 2. 起基础设施栈（数据库/缓存/对象存储/入口）
docker compose -f deploy/docker-compose.yml up -d

# 3. 建表 + 幂等种子（迁移走 owner 通道，可重复执行）
make bootstrap

# 4. 环境自检（依赖/端口/迁移 head/schema 漂移/种子计数逐项报告）
make doctor

# 5. 前端
pnpm install && pnpm --filter @nova/web dev
```

**移动端（Android / iOS）**：

```bash
# Android：需 Android SDK + 模拟器
cd apps/mobile && pnpm android

# iOS：需 macOS + Xcode 16（RN 0.88 要求）
cd apps/mobile && bundle install && (cd ios && bundle exec pod install) && npx react-native run-ios
```

- 后端地址由 `apps/mobile/src/api/host.ts` 决定：**iOS 模拟器直连宿主 `127.0.0.1:8000`；Android 走 `adb reverse tcp:18080 tcp:8000`**。
- 无本地 Mac 时 iOS 走云端：`.github/workflows/ios-build.yml`（macos-latest 编译 + 内置最小后端桩 + Maestro「登录→工作台」截图，产物 `ios-e2e-artifacts`）。

配置经环境变量注入，参考 `.env.example`（开发默认值均可本地直用，生产环境须替换并从密钥管理注入）。

> 无 Docker 的本机原生部署（conda PG16 + Redis + 用户级 Android SDK + 模拟器）另见
> [`docs/review/NovaCRM_本地无Docker部署问题清单与解决方案_20261209.md`](docs/review/NovaCRM_本地无Docker部署问题清单与解决方案_20261209.md)，
> 含 20+ 项环境问题清单与一键恢复脚本。

## 3 分钟跑通业务闭环

内置演示脚本，适合快速验证与面试演示：

```bash
bash deploy/demo.sh                # compose 模式（nginx :80 入口）
BASE=http://127.0.0.1:8000/api/v1 bash deploy/demo.sh   # 本机原生模式（uvicorn 直连）
```

演示动线：**管理员登录 → 建线索（手机号三列制加密存储）→ 立项（一个事务生成客户+联系人+商机并回填链路）→ 记跟进 → 建任务 → 审计可见**。演示账号 `demo@nova.cn`（种子数据，仅本地开发档）。

进一步演示 AI 侧：登录后走 AI 助手对话（意图识别 → 卡片确认 → 写操作回执）、知识库问答（混合检索 + 重排 + 出处引用）、评测看板（G1–G4 门禁结论落库可查）。

## 开发门禁

提交前执行（fail-closed，环境不满足即红）：

| 命令 | 范围 |
|---|---|
| `make gate` | 本地快速门禁：静态机检（架构/契约/清单/未定义名/双端导出对齐/文件大小棘轮/静默 except 棘轮）+ **依赖自检 deps-check** + 红线评测 + 单测（`-m "not db"`） |
| `make gate-full` | 完整门禁：gate + 治理列断言 + RLS 双租户 db 测试 + golden + E2E（需 compose 栈在跑） |
| `make nightly` | gate-full + golden 报告落盘（`server/reports/`，可入库举证） |
| `make release-gate` | gate-full + 评测资产严格 lint + G1 门禁结论落库 |
| `make gen-locks` | uv 由 `requirements.in` 生成 base/dev/heavy 三份锁（单一事实源） |
| `make kb-ablation` | 检索路线消融（关某路量化边际影响） |
| `make migration-roundtrip` | 迁移回滚演练（head → -1 → head） |
| `make perf-smoke` | k6 最小压测（首字 P95 / 检索 P95 SLA） |

### 持续集成（GitHub Actions）

| Job（`ci.yml`） | 内容 |
|---|---|
| server gate | 静态机检 + 依赖自检(deps-check) + 红线评测 + 单测 |
| web build / web e2e | tsc+vite 构建；Playwright 视觉回归（Linux 容器基线，CI 只比对不自动更新） |
| workspace tests | `pnpm -r test`（Web + Mobile） |
| security | gitleaks 密钥扫描 · Trivy 依赖 + CycloneDX SBOM · Trivy 镜像扫描（非阻断，报告制） |

另有 `ios-build.yml`：`macos-latest`（Xcode 16）编译 RN 0.88，并以最小后端桩 + Maestro 在 iOS 模拟器验证「登录→工作台」（截图入库 `ios-e2e-artifacts`）。

## 文档索引

按阅读顺序（权威关系见 `docs/build/BUILD_ARCHITECTURE.md` §1）：

| 文档 | 内容 |
|---|---|
| `docs/design/PRD.md` | 功能全集、验收承诺、发布波次 |
| `docs/design/TECH_DESIGN.md` | 技术架构与开源选型唯一事实源、表结构唯一事实源 |
| `docs/design/AI_DESIGN.md` + 五专项 | AI 行为与治理语义（Skills / Tools·MCP / KB / Memory / Eval） |
| `docs/design/AI_SECURITY_DESIGN.md` | 平台安全基线（SG1–SG23） |
| `docs/design/OPS_DESIGN.md` | 部署与运营、服务清单单一事实源 |
| `docs/build/BUILD_ARCHITECTURE.md` | 施工图：v1 怎么装、模块边界、迭代顺序 |
| `docs/build/BUILD_CONTRACTS.md` | 契约冻结、GATE 门槛与全部数值口径 |
| `docs/build/BUILD_ITERATIONS.md` / `BUILD_TRACEABILITY.md` / `BUILD_DECISIONS.md` | 迭代计划 / 需求追溯 / ADR |
| `docs/review/README.md` | 历轮评审与问题清单归档 |

## 项目状态与 Roadmap

活跃开发中（160+ 提交）。当前进度：I0–I8 迭代主体落地（AI 治理地基、双端 1:1、Agentic RAG、评测门禁平台 G1–G4、安全基线加固）；2026-12 补齐 **iOS 双端原生工程 + 云端 macOS 构建/模拟器 E2E**，并完成 **CI 门禁加固**（pnpm workspace、uv 依赖锁、deps-check、静默 except/文件大小棘轮、镜像构建修复）。后续波次：

- [ ] W2：预签名 URL / DLP / 移动端加固 / SCA-SBOM / 判定器试点
- [ ] W3：密钥轮换 / 恢复演练 / 记忆时序旁路 / 外部 MCP 接入
- [ ] 行业包（垂直行业）阶段模板覆盖

详见 `docs/build/BUILD_ITERATIONS.md`。

## 联系我

这个项目是我独立完成的 **AI 工程作品集项目**——从 PRD、架构设计到治理与评测的完整工程实践，覆盖三个岗位方向的完整能力：

| 方向 | 在本项目中的体现 |
|---|---|
| **AI 全栈开发** | React 19 SPA + React Native 移动端 + FastAPI 后端 + PostgreSQL/pgvector 数据层 + LLM Gateway——双端 1:1 全链路打通 |
| **AI 系统架构** | 模块化单体 + 三内核（Policy/Context/Evidence）+ 权限四源交集 + 审计哈希链 + 多租户 RLS；11 份设计文档历经 15 轮评审修订 |
| **FDE（AI 落地交付）** | 3 分钟业务闭环演示脚本、可插拔行业包设计、AI 能力验证平台（RAG / Text2SQL / 语音 / 多模态 / 评测全部在真实业务落点验证） |

**招聘方快速考察通道**：

- 5 分钟看懂架构 → `docs/build/BUILD_ARCHITECTURE.md`
- 3 分钟跑通业务闭环 → `bash deploy/demo.sh`
- 10 分钟验证工程质量 → `make gate`（470+ 测试 + 红线评测，fail-closed）

📧 **lileiqiang-123@163.com** · GitHub：[@lilq](https://github.com/lilq)

> 欢迎岗位机会、技术交流与项目合作；如需架构走读或现场演示，邮件即可约时间。

## License

[MIT](LICENSE)
