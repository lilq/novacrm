# NovaCRM

[![CI](https://github.com/lilq/novacrm/actions/workflows/ci.yml/badge.svg)](https://github.com/lilq/novacrm/actions/workflows/ci.yml)
[![iOS Build](https://github.com/lilq/novacrm/actions/workflows/ios-build.yml/badge.svg)](https://github.com/lilq/novacrm/actions/workflows/ios-build.yml)
[![Docs](https://img.shields.io/badge/docs-lilq.github.io%2Fnovacrm-0A5C36)](https://lilq.github.io/novacrm/)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![License](https://img.shields.io/badge/License-MIT-yellow.svg)

> An AI-first, multi-tenant CRM where a **team of digital marketing agents** runs the full pipeline — lead → qualification → bidding → contract → payment — governed by a **self-evolution loop** (propose → paired-replay gate → hash-pinned release → guarded canary → auditable outcome) and an **append-only, replayable event trail** for every agent run. SaaS is just the delivery form; **the multi-agent system is the core**.

多租户 SaaS 的「**AI 数字营销团队**」：一组有岗位、有记忆、有工具、有 KPI 的数字员工 Agent，自治跑完「线索 → 立项（商机）→ 投标 → 合同 → 回款」；每一次方法论改进都走**受治理的自进化闭环**——机器产草案、评测门判定严格增益、哈希钉扎发布、分桶灰度守卫、闭环全程可审计；每一次 Agent 执行都留**可重放的过程事实**（append-only 事件流，状态 = 事件折叠、恢复 = 重放 + 喂值）。**SaaS 只是交付形态，多 Agent 系统才是内核。**

![界面实录](docs/screenshots/demo.gif)

*本机演示种子数据实拍：登录 → 工作台 → 商机看板 → AI 数字员工（12s / 900px）*

## 四条入口

| 想做的事 | 怎么开始 |
|---|---|
| **3 分钟跑通业务闭环** | `bash deploy/demo.sh`（compose）或 `BASE=http://127.0.0.1:8000/api/v1 bash deploy/demo.sh`（本机原生） |
| **5 分钟读懂架构** | 文档站 [施工图](https://lilq.github.io/novacrm/build/BUILD_ARCHITECTURE/) · [技术架构](https://lilq.github.io/novacrm/design/TECH_DESIGN/) |
| **10 分钟验证工程质量** | `make gate`（静态机检 + deps-check + 红线评测 + 819 单测，fail-closed） |
| **5 分钟复现性能门禁** | `make perf-run SCENARIO=b0-baseline STAGE=crm`（k6 压测 + 四级判定落盘 `var/perf/<run_id>/`）→ `make perf-gate`（GATE-P 判决件：指纹→数据档→Goodput） |

## 项目亮点

| 维度 | 数据 |
|---|---|
| 代码规模 | **12.9 万行**（Python / TS / Kotlin，724 文件） |
| 测试 | **900+** 用例（819 无库单测 + 87 活库集成 + 438 活栈 E2E），fail-closed |
| 设计文档 | **14 份约 170 万字**（design）+ 14 份评审归档，15 轮评审（问题清单 N1–N192） |
| AI 评测 | 红线对抗集 + Skill golden set + judge 校准，G1–G4 阻断发布；**paired replay 严格增益门**（EV1）兜住候选发布 |
| AI 洞察治理 | 报告制品化（事实包 sha / 版本 / 复核 / 发布台账）· 事实包质量契约 · 可解释排序 · 批量复核 · 发布幂等 · 客户 360 关键人 · 人机协作 · 改判台账；**11 张新表 + 16 单元 + 2 DB 集成**，App 全流程可达 |
| 性能测试 | **k6 场景工厂 + 四级业务判定门禁 GATE-P**（6 场景 × 5 业务流，33 文件）；真模型实测 **TTFT p95=1.24s @ Qwen4-35B-A3B**、rag-gate **Recall@8=1.0**、golden 抽取准确率 **0.98** |
| 迭代管理 | I0–I8 波次交付 + **P-0…P-4 性能独立轨道**，每步可演示闭环，需求↔实现双向追溯 |
| 运行时补强 | 四组能力：上下文工程 / 计划交互 / 生态治理 / 团队记忆；同一 API、同一治理判定，PC/App 1:1 |
| 业务链路验证 | 活栈 E2E：主干 **30/30** · Copilot 提案→确认 **26/26**（step-up on/off）· I5 **31/31** · I6 **57/58** · I7 **170/181** · 阶段闸门 **13/13** |

**区别于「套壳 Demo」的八点**：

- **模型提议、代码决定、证据留痕**——LLM 只出建议/草稿，状态、权限、幂等、审批由确定性代码执行
- **权限四源交集 + 两闸**——执行人 ∩ Agent 能力 ∩ Skill 白名单 ∩ 全局禁列，再经密级/污点两闸**只向下压**
- **确定性规则不依赖 AI**——公海回收、阶段联动、到期预警、采集注入初筛走规则引擎/确定性代码，不耗配额，AI 挂了业务照跑
- **对外能力 = 最小面 + fail-closed**——MCP 对外只读三工具（scope 闭集、密级上限 L2、限速、逐调用留痕），token 只存哈希、主体禁用/离职即拒，开关默认关；未配置的外推渠道自动跳过，出网必须先过 egress 白名单
- **三层观测**——业务记账 · Langfuse trace · OTel，`trace_id` 三处同值
- **性能以业务判定为准（Goodput 门禁）**——压测不数 HTTP 200，数「业务真的做对了」：四级判定（请求成功 ∧ 流程完成 ∧ 业务完成 ∧ 结果合格）+ **Goodput 有效吞吐**，Python 与 k6 双侧同口径且有 parity 机检防漂移；「诚实的降级」算合格、「沉默的错误」判失败
- **自进化闭环（不是自动改代码）**——失败证据聚类产草案、paired replay 判定严格增益、正文哈希钉扎贯穿评测/发布/装配、请求级分桶灰度 + 守卫状态机自动停投/扩量、改进闭环全程可审计；机器产草案、人批准、机器执行发布
- **过程可回放（Run 事件流）**——append-only `ai_run_events` 是执行重建的唯一事实源：状态 = 事件折叠（`fold_events` 纯函数，live 与 replay 同一折叠不漂移）、恢复 = replay + 喂值（全项目单一恢复动词）、大产物走指针事件；与审计哈希链分工固定（哈希链管合规取证 / 事件流管执行重建 / outbox 管通知 / Langfuse 管模型观测）

## 核心特性

- **两级 Agent 编制**：M0 主 Agent（意图/分解/调度/验收/兜底）+ 9 个子 Agent，hub-and-spoke 编排
- **自治矩阵**：低风险写操作自动执行（事后卡片 + 可撤销），中高风险走 Plan 人确认，全程审计
- **统一知识底座**：五类知识源，混合检索（pgvector + pg_jieba + 权限过滤）+ 重排 + 出处引用
- **集团多租户**：集团 → 子公司 → 事业部、跨租户集团审批、撞单仲裁；只改状态不删数据（审计哈希链）
- **Run 编排内核机制**：`ai_run_events` append-only 事件流（23 种事实闭集 + 单一写入咽喉）· 会话层可回放与 fork（`ai_session_events` 同构事实源 + 前缀继承分支）· 并行委派 fanout + 控制工具（agent_list/wait/interrupt）· 请求快照（REQUEST_HEADER：进模型即可重建）· 失败 attempt 单独留痕 · 流式中断定格（成本告知面=真实交付）· 守卫管线五阶段（PRE 策略链/GUARD 顺序机检/APPROVAL fail-closed/EXECUTE/POST）· 死循环提醒守卫 · 三通道投递（followup/steer/inject）· 凭证引用模式（$ENV:/$REF: 零明文）· 生成式目录（文档=代码，CI 验新鲜度）· 波次屏障式部分结算（多意图失败不整批回滚）· 事件级裁决门（止血/密级 checker 抛错即否决，fail-closed）· 同对象写歧义显式失败（advisory lock 关竞态）· Plan 批准即「喂值恢复」（恢复期重判止血/权限/字段级 stale）· P42 因果瀑布双端可展开（run → 工具/验收/委派子树 1:1 投影）
- **上下文工程与交互调度**：工具渐进披露（L1 目录 + `tool.search` + deferred 激活）· 工具结果三层治理（4k 预览/落盘/TTL）· 压缩 + 重注入 + 熔断（数字/引用保留 ≥0.95）· 统一 CAC 装配（Z0–Z8 + 随机 nonce + L4 丢弃 + 稳定前缀）· 只读工具并发调度 · 任务计划（只读探索 → 批准 → 执行，写仍逐笔转提案）· run 内提问（挂起/回答续跑/超时降级）· 拒绝原因与计数熔断 · 会话索引/搜索/标题 · 双端 ToolCard · 词级 diff 与 hunk 采纳
- **自进化机制（EV1–EV9）**：paired replay 候选评测门 · 发布/装配哈希强校验 · 记忆乐观锁与修订链（CAS 防双 active）· 记忆「只供对照、现状以实测为准」消费协议 · 请求级分桶灰度（`gray_tenants ∩ bps` 双闸）+ 自动守卫 · 改进闭环证据链 · 半自动 Skill 演化 worker · 高危操作逐笔授权（challenge → 一次性码 → 原子消费）· 定时任务 lease/fencing
- **生态治理与团队记忆**：声明式技能包（HMAC 签名/安装/回滚/准入）· 6 类生命周期 Hook（fail-closed）· MCP resources/prompts + per-agent 授权 · 端点预设/测速/路由预览/配置快照 · Agent 任务板（SKIP LOCKED/租约/fencing/重试/触发器入板）· 技能自创建（成功轨迹 → 草案 → 审核 → 导出）· 记忆自动抽取门控 + 后台固化 · 托管配置签名/回滚（step-up + 第二确认人）· run 级草稿工作区/TTL/提升
- **成本闸三层与外部触达**：调用前预估拒新（`check_budget`）→ 调用后折算记账（`llm_calls` 事实源 + Valkey 实时口径 + 5 分钟对账）→ 越线预警（80%/95% 两档站内信 + 审计，当月每档一条防告警风暴；预警是成本告知面而非安全闸，fail-open 不影响记账与调用）；周用量摘要与预警经 webhook（HMAC 签名）/飞书/Telegram 外推，渠道未配置自动跳过、单渠道失败不传染
- **四通道采集管道**：manual 粘贴 / mcp 连接器 / http_import 内网导入 / **rss_import 订阅源**（每日 08:30 自动 + 手动触发，竞对情报/招标公告订阅）——四通道同池：confidence 代码计算、同源同题幂等、maker-checker 复核；RSS 出网走标准库 XML 解析（DOCTYPE 剥离防 XXE，零新依赖）+ egress 白名单，出网管控在 Smokescreen 网络层、代码不旁路
- **注入初筛（污点入口增强）**：中英注入模式零 token 确定性初筛，命中条目行级污点提至 3（对齐 run 级 TAINT_CAP）——注入内容即使复核通过入池，也无法被 AI 工具链自动写入业务数据；复核队列显式标注「注入嫌疑」
- **对外只读 MCP Server**：租户自有 Cursor/IDE 等 AI 客户端直连检索知识库（`kb_search`/`kb_get`/`kb_stats`）——客户端两段闸的镜像治理：token 只存 sha256、scope 闭集、密级上限 L2 不返回 L3/L4、按 (tenant, client) 限速、逐调用留痕、主体禁用/离职即拒；最小面 + 开关默认关
- **AI 洞察与报告治理**：报告制品化（事实包 sha / 版本 / 复核批次 / 发布台账）· 事实包质量契约（缺数据显式降级，不把缺失写成 0）· 证据键校验 · 可解释排序（score/components/reasons）· 分层预筛与 taxonomy 覆盖度 · 批量复核/部分批准 · 发布幂等与按渠道重试 · 联系人影响力/决策链 · 人机协作度量（改写率/复核负担）· 人工改判台账 · Agent 入职文档；**同一 API + 同一数据口径，PC/App 同能力，App 为外勤主入口**
- **性能测试体系（GATE-P）**：**接口 200 ≠ 任务完成**——k6 场景工厂（基准/容量阶梯/长稳/流量突变/多轮/校准 × CRM 主线、Copilot 流式、KB 问答、AI 问数、投标链五业务流），四级业务判定 + Goodput 为门禁指标；**运行隔离证据链**（run_id 目录 + manifest + 判定逐笔 JSONL + 产物哈希，`verify-run.py` 三段式：版本指纹 → 数据档指纹防混轮 → 指标判定）；**合成性能数据档**（SEED=42 幂等 + expected_facts 黄金判定字段 + lead100…combined10k 物理档 + 影子租户隔离）；**双基线策略**（`mock-perf` 确定性 provider 把性能基线钉在代码版本上——时延/故障率可编程、不烧配额，生产结构性禁用；真实端点小档测推理层容量回填 `max_concurrency`）；**Agent 专项**（扇出并行度 / 级联降级声明正确率 / 长尾分支 P99 / 负载下 RAG 引用质量 / kill -9 恢复）；流式口径单一事实源（TTFT/TPOT 压测口径与 `llm_calls.first_token_ms` 运行时观测同源，空块不充当首字、缺失记 None 不填 0）

## 界面

| 工作台 | 商机看板 |
|---|---|
| ![工作台](docs/screenshots/01-dashboard.png) | ![商机看板](docs/screenshots/02-board.png) |

| AI 数字员工 | AI 助手 |
|---|---|
| ![AI 数字员工](docs/screenshots/04-ai-team.png) | ![AI 助手](docs/screenshots/03-ask.png) |

知识库、线索、Inbox、AI 质量看板、审计与移动端截图见[文档站首页](https://lilq.github.io/novacrm/)。

## 技术栈

| 层 | 选型 |
|---|---|
| 客户端 | React 19 + Vite + TS + shadcn/ui（token 化 + 原子机检）· React Native 0.88（双端原生）· 共享 TS 层 `@nova/shared` |
| 服务端 | Python 3.12 模块化单体：FastAPI + SQLAlchemy 2 (async) + Pydantic v2；Taskiq 三档 + APScheduler |
| 数据 | PostgreSQL 16（pgvector + pg_jieba + pg_trgm）· Valkey · SeaweedFS（S3） |
| AI | Pydantic AI v2 编排（`ff_runner_pydantic` 三态开关，平台默认开 + 租户可回退；G2 200 条真实样本达标）+ 自研 LLM Gateway；`ai/runlog` run 事件流（`ff_run_event_log` 三态灰度，append-only + 纯函数折叠 + 重放式恢复）；开发档 llama.cpp，生产档 vLLM；PaddleOCR / FunASR |
| 观测/部署 | OpenTelemetry + Langfuse（自托管）+ Prometheus/Grafana/Loki/Alloy；**k6 场景工厂压测**（判据与判决分离：thresholds 只出信号，判决权在 `verify-run.py`）；Docker Compose 全栈（nginx/api/worker/scheduler/pg/valkey/s3/egress/langfuse） |

选型唯一事实源是 [`TECH_DESIGN.md`](docs/design/TECH_DESIGN.md) §1——**依赖未登记即不可引入**，`check_manifest.py` 在 CI 阻断合并。

## 架构概览

```mermaid
graph TB
    subgraph Clients["客户端（双端 1:1，共享 TS 逻辑层）"]
        W["apps/web<br/>React 19 SPA"]
        M["apps/mobile<br/>React Native"]
    end
    W --> NG["nginx（部署态入口）"]
    M --> NG
    W -. "开发态：vite 代理 :8000" .-> API
    M -. "开发态：adb reverse :18080→:8000<br/>（iOS 模拟器直连 :8000）" .-> API
    EXT["外部 AI 客户端<br/>Cursor / IDE 等"] -.->|MCP 只读三工具<br/>Bearer client token| API
    PERF["tools/perf · k6 场景工厂<br/>四级业务判定 + GATE-P 门禁"] -.->|b0/c1/s1/e1/e2 × 五业务流<br/>影子租户 + 数据档| API
    NG --> API["api · FastAPI 模块化单体<br/>/api/v1 + /ws + mcp-server（只读对外）"]
    API --> MOD["modules/<br/>CRM 业务模块 · 采集管道（RSS/注入初筛）<br/>渠道分发（webhook/飞书/TG）"]
    API --> RUL["rules/<br/>确定性规则引擎<br/>（禁止 import ai/）"]
    API --> AIC["ai/<br/>Policy · Context · Evidence<br/>Copilot · Tools · Eval · Evolution<br/>Runlog（事件流/折叠/恢复）"]
    API --> INF["infra/<br/>LLM Gateway · OTel<br/>限流 · 审计哈希链 · 配额预警"]
    API --> WSK["ws/<br/>WebSocket 扇出<br/>（Valkey pub/sub）"]
    API --> WRK["worker（Taskiq 三档）<br/>scheduler（APScheduler）"]
    WRK --> PG[("PostgreSQL 16<br/>pgvector · pg_jieba")]
    WRK --> VK[("Valkey")]
    WRK --> S3[("SeaweedFS")]
    AIC --> GW["自研 LLM Gateway"]
    GW --> C["模型端点（按迭代启用）<br/>云 LLM API · 生产 vLLM · 开发档 llama.cpp"]
```

实线 = 部署态（nginx 统一入口）；虚线 = 开发态 / 旁路面（双端直连 uvicorn `:8000`；tools/perf 针对运行栈压测）。模块边界与数值口径见 [`BUILD_ARCHITECTURE.md`](docs/build/BUILD_ARCHITECTURE.md)、[`BUILD_CONTRACTS.md`](docs/build/BUILD_CONTRACTS.md)。

**AI Agent 在业务主线中的作用**：业务主线是「线索 → 立项（商机）→ 投标 → 合同 → 回款 → 复盘」。M0 主 Agent 负责意图识别、任务分解、调度与验收；9 个子 Agent 按岗位分工——线索侧做采集、去重、初筛与要素补全，客户/商机侧做画像、阶段推进与风险提示，投标侧做招标解析、资质核验、标书草稿与分册 diff，合同/回款侧做条款与逾期预警，复盘侧把结果沉淀为知识、技能与记忆。所有 Agent 遵守同一条边界：**只读探索可直接执行；写入一律先生成计划或 Plan 提案，经人确认后由确定性代码执行**；每一步留 run 事件、工具调用与审计证据，失败可回放、可撤销、可追责。

**AI 洞察与报告治理的架构位置**：报告制品/复核/发布是确定性模块（`server/modules/report`、`server/modules/review`），排序/预筛/分类在 `server/modules/insights|collection|semantic`，联系人影响力在 `server/modules/crm/influence.py`；LLM 只在组装层（`api/report_assembly.py`、`worker/report_tasks.py`）经 Skill Registry 与自研 Gateway 调用。数据链为 `ai_fact_bundle → ai_report → revision → publish_attempt`，正文与事实包解耦；缺数据显式降级，不把缺失写成 0。

**双端口径**：客户端共享 `@nova/shared`，两端调用同一组 `/api/v1/insight-reports`、`/api/v1/reviews/batches`、`/api/v1/insights/governance/*` 接口。P35 报表中心内嵌「AI 经营周报」页签（App 可生成/逐项复核/批准/退回/多渠道路由/发布/重生成），客户 360 详情与洞察治理为 App 栈屏；PC 为等价入口。页面矩阵由 `check_page_parity.py` 与 `check_component_parity.py` 机检。

## 目录结构

```text
apps/web · apps/mobile          # React 19 SPA · React Native（Android + iOS 双端原生工程）
server/api|modules|rules        # FastAPI 路由（含对外只读 MCP 网关）· CRM 业务模块（采集/RSS/分发）· 确定性规则引擎（禁止 import ai/）
server/ai                       # skills/tools/memory/evals · evolution/（演化 worker·drafts）· runlog/（run 事件流·折叠·恢复·因果树）· paired_replay · skill_rollout · improvement_runs · skill_hash · stepup
server/modules/report|review|agent_manifest # 报告制品/批量复核/Agent 入职文档（确定性；不 import ai/）
server/modules/insights|collection|semantic # 排序/预筛/taxonomy（确定性；不 import ai/）
server/infra                    # db · llm_gateway · lease.py（定时任务租约 + fencing token）· otel · audit 哈希链
server/worker                   # Taskiq 三档 broker · rollout_tasks（灰度守卫）· evolution_tasks（演化草案）· scheduler
server/migrations|scripts|tests # Alembic 迁移 · 种子/评测/门禁脚本（含 verify_evolution_chain.py 演练）· pytest（-m db 为 RLS 集成档，-m perf 为性能专项档）
deploy/                         # compose / nginx / postgres / langfuse / observability / backup / perf（数据档 manifest 与基线）/ perf compose override
docs/                           # design（需求与架构）/ build（施工图）/ review（评审归档）
tools/                          # E2E 测试 / 演示 MCP server / **perf（k6 场景工厂：lib+scenarios+stages+orchestrator）**
```

## 快速开始

环境要求：Python 3.12、Node 22+、pnpm、Docker Compose。

```bash
python3 -m venv server/.venv
server/.venv/bin/pip install -r server/requirements.txt -r server/requirements-dev.txt

docker compose -f deploy/docker-compose.yml up -d   # 数据库/缓存/对象存储/入口
make bootstrap                                     # 建表 + 幂等种子（owner 通道）
make doctor                                        # 依赖/端口/迁移 head/schema 漂移/种子逐项自检

pnpm install && pnpm --filter @nova/web dev        # 前端
```

移动端：Android 需 SDK + 模拟器（`cd apps/mobile && pnpm android`，走 `adb reverse tcp:18080 tcp:8000`）；iOS 需 macOS + Xcode 16，无本地 Mac 时走云端 `ios-build.yml`。后端地址由 `apps/mobile/src/api/host.ts` 决定，配置见 [`.env.example`](.env.example)。

无 Docker 的本机原生部署见 [`docs/review/NovaCRM_本地无Docker部署问题清单与解决方案_20261209.md`](docs/review/NovaCRM_本地无Docker部署问题清单与解决方案_20261209.md)。

> AI 洞察与报告治理能力默认关闭；按租户开启 `ff_report_artifact`、`ff_report_publish`、`ff_batch_review`、`ff_ranking_v2`、`ff_prefilter`、`ff_taxonomy_v2`、`ff_contact_influence`、`ff_collab_metrics`、`ff_decision_ledger`、`ff_agent_manifest`。设计/迁移/验收见 [`AI_INSIGHT_GOVERNANCE_DESIGN.md`](docs/design/AI_INSIGHT_GOVERNANCE_DESIGN.md)。

## 质量门禁

提交前执行（fail-closed，环境不满足即红）：

| 命令 | 范围 |
|---|---|
| `make gate` | 静态机检（架构/契约/清单/未定义名/双端导出对齐/文件大小与静默 except 棘轮/**fold 折叠纯函数**/**判定口径 parity**）+ deps-check + 红线评测 + 单测（含 flag 生效 API 级验证） |
| `make gate-full` | gate + 治理列断言 + RLS 双租户 db 测试 + golden + E2E（需 compose 栈在跑；`NOVA_PERF_GATE=1` 追加性能门禁可选段） |
| `make release-gate` | gate-full + 评测资产严格 lint + G1 门禁结论落库 + **perf-gate（性能证据强制：无 perf run 产物 = insufficient_evidence 阻断）** |
| `make perf-run` | k6 场景工厂压测（`SCENARIO=b0-baseline\|c1-capacity\|s1-soak\|e1-spike\|e2-multiturn\|calib` × `STAGE=crm\|ai-copilot\|ai-kb\|ai-nl2sql\|bid`）——run_id 隔离落盘 `var/perf/<run_id>/`（manifest + 判定逐笔 JSONL + summary 双格式 + 产物哈希） |
| `make perf-gate` | GATE-P 三段式判决（版本指纹 → 数据档指纹防混轮 → 四级判定率/Goodput/p95 vs 基线；语义复用 `GateDecision`，豁免走既有双人 waiver 通道） |
| `make perf-nightly` | gate-full + selfcheck + 数据档重灌 + 压测 + 门禁判决 + Agent 专项（先观测后门禁） |

AI 洞察治理与运行时补强已并入上述门禁：报告事实包/证据键单测、报告全链路 DB 集成、MCP token 轮换 DB 集成、计划/提问/任务板/技能草案/托管配置 DB 集成；`schema-check` 覆盖 116 张表（缺列 0）；`make web-check`（tsc + 17 vitest + build）、`make mobile-bundle` 与 mobile jest 9 passed 覆盖双端。当前 `make gate` 825 passed / 4 skipped / 88 deselected、`make db-tests` 88 passed。

双端一致性由 `check_component_parity`（aiui 导出集合 1:1）与 `check_page_parity`（62 行矩阵 / 58 路由 / 58 栈屏 + 7 Tab，登记缺口 0）在 `make gate` 内 fail-closed。App 覆盖计划确认/问答、会话搜索与 fork、ToolCard/DiffView、技能包安装/回滚/卸载、任务认领/重试、技能草案审核/导出、端点运营（预设/预览/导出/测速/快照）、MCP per-agent 授权、托管配置版本查看、记忆批量确认；MFA step-up 类动作（配置发布/回滚）保留 PC 二次确认。

活栈业务链 E2E：主干 **30/30**、Copilot 提案→确认 **26/26**（`ff_stepup_grant` on/off）、I5 计划/审批 **31/31**、I6 投标链 **57/58**（ASR 未单独同意）、I7 RLS/集团 **170/181**（LLM 离线/分区环境项）、阶段闸门 **13/13**。

CI（`ci.yml`）跑 server gate（**PYTHONHASHSEED=1/42 双种子**，防迭代序泄漏进事件折叠类控制流）、web build 与 Playwright 视觉回归、workspace tests、安全扫描（gitleaks / Trivy / SBOM）；`ios-build.yml` 在 macos-latest 验证 iOS 构建与登录链路。全部命令与代码边界见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。

## 文档

| 入口 | 内容 |
|---|---|
| [`PRD.md`](docs/design/PRD.md) · [`TECH_DESIGN.md`](docs/design/TECH_DESIGN.md) | 功能全集与验收承诺 · 选型与表结构唯一事实源 |
| [`AI_DESIGN.md`](docs/design/AI_DESIGN.md) + 五专项 | Skills / Tools·MCP / KB / Memory / Eval |
| [`PERF_DESIGN.md`](docs/design/PERF_DESIGN.md) | **性能测试专项**：四级判定/Goodput 口径 · k6 场景工厂 · 数据档 · GATE-P 门禁 · Agent 专项 · 双基线策略（决策〔P1〕–〔P16〕） |
| [`AI_SECURITY_DESIGN.md`](docs/design/AI_SECURITY_DESIGN.md) · [`OPS_DESIGN.md`](docs/design/OPS_DESIGN.md) | 安全基线 SG1–SG23 · 部署与运营 |
| [`AI_INSIGHT_GOVERNANCE_DESIGN.md`](docs/design/AI_INSIGHT_GOVERNANCE_DESIGN.md) | AI 洞察与报告治理：报告制品化/事实包质量/可解释排序/预筛与 taxonomy/批量复核/发布治理/客户 360 关键人/人机协作/改判台账/Agent 入职文档（含实现状态与偏差） |
| [`自进化机制迁移实施方案`](docs/review/NovaCRM_自进化机制迁移实施方案_self-evolving-agent-harness对标_20261212.md) | EV1–EV9 机制详述 / 实施记录 / 双端生效闭环（对标 self-evolving-agent-harness） |
| [`对标 deepseek-harness 补强实施方案`](docs/design/AI_HARNESS_MIGRATION_DESIGN.md) | HM1–HM14：会话可回放与 fork / 并行委派 / 守卫管线阶段化 / 请求快照 / 生成式目录 / 凭证引用 / PTC 编排（对标 deepseek-ai/deepseek-harness） |
| [`参考开源 AI Agent 补强实施方案`](docs/design/AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN.md) | 渐进披露 / 工具结果治理 / 上下文压缩 / 统一 CAC / 计划模式 / run 内提问 / 会话产品化 / 技能包市场 / Hook / MCP / 任务板 / 技能自创建 / 记忆固化（含改动原因、业务流程适配、验收与回滚） |
| [`CHANGELOG.md`](CHANGELOG.md) | 按里程碑的变更汇总（实现明细与迁移记录） |
| [`Agent 内核机制迁移实施方案`](docs/review/NovaCRM_Agent内核机制迁移实施方案_prodagent对标_20261212.md) | run 事件流 / 恢复语义 / 部分结算 / 因果树 / 裁决门 M1–M10 详述与实施记录（对标 prodagent；ADR-056/057、契约 C-10） |
| [`docs/build/`](docs/build/BUILD_ARCHITECTURE.md) | 施工图 / 契约与门槛 / 迭代 / 追溯 / ADR（§16 性能矩阵登记性能能力 ↔ 轨道） |

在线阅读（含界面速览、门禁全表与文档索引）：[https://lilq.github.io/novacrm/](https://lilq.github.io/novacrm/)

## 项目状态与 Roadmap

活跃开发中（180+ 提交）。I0–I8 主体已落地（AI 治理地基、双端 1:1、Agentic RAG、评测门禁 G1–G4、安全基线加固）；2026-12 补齐 iOS 双端原生工程、云端模拟器 E2E、CI 门禁加固，落地**自进化机制 EV1–EV9**（候选评测门 / 哈希钉扎发布 / 记忆修订链 / 分桶灰度守卫 / 改进闭环 / 演化 worker / 逐笔授权 / lease 续跑，双端生效闭环，业务连通演练 16/16），迁移 ai-knowledge-base 实战项目的五项工程化能力（成本预警 / RSS 订阅采集 / 注入初筛 / 对外只读 MCP Server / 渠道分发），完成 **prodagent 对标机制迁移 M1–M10**（`ai_run_events` 事件流与纯函数折叠 / 恢复语义单一动词 / 波次屏障式部分结算 / P42 因果瀑布双端 / 事件级裁决门 / 大产物指针事件 / 写歧义防线 / ScriptedLlm 确定性测试 / CI 双种子——ADR-056/057，`ff_run_event_log` shadow 形态全量回归绿），完成 **deepseek-harness 对标迁移 HM1–HM14**（会话层 append-only 与 fork 分支 / 并行委派 fanout 与子代理控制面 / 守卫管线五阶段化与顺序机检 / 请求快照与失败 attempt 留痕 / 流式中断定格 / 死循环守卫 / 生成式目录 verify 闸门 / 凭证引用模式 / 三通道投递 steer·inject / PTC 受限 DSL 编排 draft→approve→run / MCP 前缀消歧；run 事件流闭集 15→20，845+ 测试全绿，业务冒烟 chat→fork→steer 全链通），完成 **AI 洞察与报告治理**（报告制品化/事实包质量契约/可解释排序/批量复核/发布治理/客户 360 关键人/人机协作/改判台账/Agent 入职文档；App 全流程可达），并建成**性能测试体系 P-0…P-4**（四级判定 + Goodput 口径 / k6 场景工厂 / 合成数据档 / GATE-P 三段式门禁 / Agent 专项五件 / mock-perf 双基线；真模型 Qwen4-35B-A3B 全链路实测：rag-gate Recall@8=1.0、golden 抽取 0.98、流式首字 0.52s、nl2sql p95 2.4s、copilot TTFT p95 1.24s）。后续波次：

- [ ] W2：run 事件流转正（影子对账连续 7 天偏差 0 → flag on）/ 预签名 URL / DLP / 移动端加固 / SCA-SBOM / 判定器试点
- [ ] W3：密钥轮换 / 恢复演练 / 记忆时序旁路 / 外部 MCP 全量（**只读子集已先行**：`kb_search`/`kb_get`/`kb_stats` 三工具 + client 签发吊销已落地，OAuth 2.1 全量与 crm.* scope 待全量）
- [ ] 自进化 P3 深化：paired 评测接真实 golden 跑批报告、改进闭环看板扩展（采纳率趋势）
- [ ] 性能轨道深化：c1 容量阶梯实测回填 `ai_model_endpoint.max_concurrency`（OPS §1.2 W1 基准口径的执行载体）/ s1 4h 长稳入 nightly / 性能基线两周出数后从宽容初值收紧 / agentic-rag 语料重灌后复跑
- [ ] W2：会话事件流转正（shadow diff 率 <1% ×7 天 → flag on）/ HM10 LLM 压缩经 G3 质量门后租户开放 / PTC 编排灰度
- [ ] 双端 UI 接入：会话 fork 分支 / 长任务插话（steer）/ PTC 编排台 / 并行委派进度（API 面已就绪：OpenAPI 类型已重新生成，web/app 构建全绿）
- [ ] 行业包（垂直行业）阶段模板覆盖

详见 [`BUILD_ITERATIONS.md`](docs/build/BUILD_ITERATIONS.md)。

## 联系

作者、岗位方向与考察通道见 [PORTFOLIO.md](PORTFOLIO.md)；反馈与安全披露见 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [SECURITY.md](SECURITY.md)。

## License

[MIT](LICENSE)
