# NovaCRM

> 多租户 SaaS 的「**AI 数字营销团队**」——由一组有岗位（JD）、有记忆、有工具、有 KPI 的数字员工 Agent，自治运行「线索 → 立项（商机）→ 投标 → 合同 → 回款」的项目主线全流程。**SaaS 只是交付形态，多 Agent 系统才是内核。**

NovaCRM 同时是 **AI 能力验证与实验平台**：提示词/Skill、结构化输出、上下文压缩、分层记忆、多 Agent 编排、工具调用/MCP、RAG、Text2SQL、语音、多模态、护栏、Eval、模型路由等业界主流 AI 技术，全部在真实业务落点上验证并持续优化。

## 核心特性

- **AI-first 自治矩阵**：低风险写操作 AI 自动执行（事后卡片通知 + 可撤销），中高风险走 Plan 人确认，全程审计；人工介入收敛到「对外商务沟通」与「审批/审定把关」两类点位
- **两级 Agent 编制**：M0 主 Agent（意图识别/任务分解/调度/验收/兜底）+ 9 个子 Agent（线索专员/立项专员/项目管家/情报分析员/投标助理/审批秘书/数据分析师/销售教练/运营管家），hub-and-spoke 编排
- **权限四源交集 + 两闸**：AI 实际权限 = 执行人权限 ∩ Agent 能力配置 ∩ Skill 白名单 ∩ 全局禁列，再经密级与污点两闸**只向下压**；Effect 判定由平台执行，不采信自声明
- **模型提议、代码决定、证据留痕**：LLM 只产出建议/草稿；状态迁移、权限、幂等、审批由确定性代码执行；每次 AI run 记录模型、成本、证据、确认人与执行结果
- **确定性规则不依赖 AI**：公海回收、阶段联动、到期预警、SLA 由业务层规则引擎执行，不经 LLM、不消耗配额，AI 不可用时照常运行
- **三层评测门禁**：输出 / 轨迹 / 副作用三层评测对象，红线评估集归零即阻断发布（G1–G4 门禁 + `waiver_id` 豁免留痕）
- **三层观测体系**：`agent_runs`/`llm_calls` 业务记账层（计费/配额/审计事实源）· Langfuse LLM 工程观测层 · OTel 基础设施层，`trace_id` 三处同值贯穿
- **集团多租户**：集团 → 子公司 → 事业部多级组织、管辖范围、跨租户集团审批、集团撞单仲裁；只改状态、不删数据（软删除/封存 + 审计链完整保留）

## 技术栈

| 层 | 选型 |
|---|---|
| Web | React 19 + Vite + TypeScript + shadcn/ui + TanStack Query（SPA） |
| 移动端 | React Native（与 Web 共享 TS 逻辑层，双端 1:1） |
| 服务端 | Python 3.12 模块化单体：FastAPI + SQLAlchemy 2 (async) + Pydantic v2 |
| 异步/定时 | Taskiq（worker 三档：interactive/standard/batch）+ APScheduler |
| 数据 | PostgreSQL 16（pgvector + pg_jieba + pg_trgm）· Valkey · SeaweedFS（S3） |
| AI | Pydantic AI v2 为主编排；自研 LLM Gateway（应用内）；本地开发档 llama.cpp，生产档 vLLM；PaddleOCR / FunASR |
| 观测 | OpenTelemetry（OTLP 双导出）+ Langfuse（自托管）+ Prometheus/Grafana/Loki/Alloy |
| 部署 | Docker Compose（nginx / api / worker / scheduler / postgres / valkey / seaweedfs / egress-proxy / langfuse / 观测栈） |

完整选型（许可证、版本基线、边界与例外）的唯一事实源见 `docs/design/TECH_DESIGN.md` §1。

## 架构概览

```text
apps/web（React SPA）   apps/mobile（React Native）
        └──────────────┬──────────────┘  HTTPS
                    nginx
                       │
                 api（FastAPI 单体，/api/v1 + /ws）
                  ├─ modules/   CRM 业务模块
                  ├─ rules/     确定性规则引擎（禁止 import ai/）
                  ├─ ai/        Policy / Context / Evidence / Copilot / Tools / Eval
                  ├─ infra/     LLM Gateway / OTel / 限流 / 审计链
                  └─ ws/        WebSocket 事件扇出（Valkey pub/sub）
                       │
     worker（Taskiq） · scheduler（APScheduler）
                       │
     PostgreSQL（pgvector） · Valkey · SeaweedFS · egress-proxy（出站默认拒绝）
                       │
     云 LLM API / 生产 vLLM / 开发档 llama-server（按迭代启用）
```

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

环境要求：Python 3.12、Node 20+、pnpm、Docker Compose。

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
cd apps/web && npm install && npm run dev
```

配置经环境变量注入，参考 `.env.example`（开发默认值均可本地直用，生产环境须替换并从密钥管理注入）。

## 开发门禁

提交前执行（fail-closed，环境不满足即红）：

| 命令 | 范围 |
|---|---|
| `make gate` | 本地快速门禁：静态机检（架构/契约/清单/未定义名/双端导出对齐）+ 红线评测 + 单测 |
| `make gate-full` | 完整门禁：gate + 治理列断言 + RLS 双租户 db 测试 + golden + E2E（需 compose 栈在跑） |
| `make nightly` | gate-full + golden 报告落盘 |
| `make release-gate` | gate-full + 评测资产严格 lint + G1 门禁结论落库 |

任何运行时/构建期依赖必须先登记 `deploy/manifests/registry.yaml`，`check_manifest.py` 做差集断言——**未登记即不可引入**，CI 阻断合并。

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

## 项目状态

活跃开发中。当前进度：I0–I8 迭代主体落地（AI 治理地基、双端 1:1、Agentic RAG、评测门禁平台 G1–G4、安全基线加固）；后续波次按 `docs/build/BUILD_ITERATIONS.md` 推进。正式产品名与域名待定，不影响设计与实现。
