# NovaCRM 技术架构设计（TECH_DESIGN）

| | |
|---|---|
| 文档版本 | v0.18（v0.17 → v0.18 见 §12.1 的 T114–T117，依据 `REVIEW_FINDINGS.md` v1.15 的 N189–N192：第十五轮开发档推理载体、单卡显存/内存预算与判定器四元组绑定） |
| 日期 | 2026-11-17 |
| 上游文档 | `PRD.md` v0.35、`AI_DESIGN.md` v0.20 |
| 同级专项 | `AI_SKILLS_DESIGN.md`、`AI_TOOLS_MCP_DESIGN.md`、`AI_KB_DESIGN.md`、`AI_MEMORY_DESIGN.md`、`AI_EVAL_DESIGN.md`；问题清单 `REVIEW_FINDINGS.md` |
| 表结构参照 | hxss-crm（`wk-crm-document/wk_crm_single库sql脚本/wk.sql` 197 表 + 各自研服务 mapper XML/DDL；调研报告见开发资料）。〔T16〕**只参照业务语义与字段含义，DDL 按本文约定重写**，不照搬基线开源 CRM 的类型、删除语义与状态码 |
| Agent 实现思想参照 | 公开可验证的开源 AI Agent 实践（吸收清单见 `AI_DESIGN.md` §14） |
| 修订标注 | 〔Tn〕= 本文评审修订项（v0.3 为 T1–T28，v0.4 新增 T29–T40，v0.5 新增 T41–T44，v0.6 新增 T45–T49，v0.7 新增 T50–T59，v0.8 新增 T60–T72，**v0.9 新增 T73–T75**），完整清单与原因见 §12.1；〔Rn〕= PRD 附录 B、〔Nn〕= REVIEW_FINDINGS、〔S/D/K/MM/En〕= 五份专项决策 |
| **v0.4 阅读指引** | §6 的 AI 域 DDL 是**表结构唯一事实源**；五份专项文档里的 DDL 片段是同一规格的分块呈现。自 v0.6 起，专项文档不再复制可执行 `CREATE TABLE`，只保留字段契约与语义；**冲突时以本文 §6 的列定义 + 专项的语义说明合并为准，任何新增列必须回写本文**。§2 新增「AI 治理列规范」，所有含 AI 可读数据的表都要带这些列。 |

---

## 1. 技术栈与总体架构

```
客户端：apps/web（React 19 + Vite + TS + shadcn/ui + TanStack Query）
        apps/mobile（React Native，见 §9；与 web 共享 TS 逻辑层）
        同一服务端：REST /api/v1 + WebSocket（站内信/卡片实时）
服务端：Python 3.12 单体（模块化）
  api/（FastAPI 路由）  modules/（lead/customer/project/contract/approval/...）
  rules/（〔T26〕确定性业务规则引擎：阶段联动/回收/到期/预警/SLA，PRD 原则 12；禁止 import ai/）
  ai/（AI_DESIGN 的 L2–L4：registry/gateway/agents/memory/kb/eval/obs）
  ws/（〔T13〕WebSocket 网关，多 api 实例经 Valkey pub/sub 扇出）
  infra/（db/valkey/oss/llm_gateway/event_bus/scheduler/otel——OTLP 双导出：Langfuse + Collector）
  worker/（〔T60〕Taskiq 任务）  scheduler/（APScheduler 定时）
数据：PostgreSQL 16（pgvector 0.8+ / pg_jieba / PGroonga）· Valkey 8 · SeaweedFS（S3 兼容）· ClickHouse（Langfuse trace）
模型：vLLM（GPU 生产，本地生成唯一承载）· TEI（embedding/reranker）· PaddleOCR（文档解析）· FunASR（语音）；〔T87〕开发/本机联调 = 开发者自备的本地引擎（NInfer/Strata/llama-server，OpenAI 兼容 API 经自研 llm_gateway 的 NOVA_LLM_LOCAL_URL 直连；ADR-048 移除 litellm），不入生产服务清单
部署：Docker Compose（nginx / api / worker / scheduler / postgres / valkey / seaweedfs / vllm
       / tei / doc-parse / asr / openbao / egress-proxy / otel 栈 / langfuse-web / langfuse-worker / clickhouse），详见 OPS_DESIGN
       〔T58：完整服务清单（含 egress-proxy、ai-eval-sandbox；原 litellm 已移除见 OPS §1.2/ADR-048）以 OPS §1.2 为准——§1 只列技术栈组件，清单漂移以 OPS 为单一事实源〕
```

> 〔T60〕**本节新增 §1.1–§1.4，是全文技术选型的唯一事实源**。此前选型分散在 §1 代码块、AI_DESIGN §11、OPS §1.2 与五份专项的“自研/开源思路”里：有的只写产品名没有版本，有的写“类/思路”没有可安装的库，有的把非开源组件（Elasticsearch、Redis 7.4、MinIO 社区版、云 ASR）当成既定选型。实现方按不同章节会装出两套环境。本节统一回答四件事：**用什么、什么许可证、为什么、什么时候换**。

### 1.1 选型原则（本轮新增，约束全文）

1. **框架/平台/基础设施必须开源**：OSI 许可优先（MIT / Apache-2.0 / BSD / MPL-2.0 / PostgreSQL License / LGPL）；不把 SSPL / BUSL / Elastic License 作为核心链路依赖。
2. **服务可有例外，但必须登记**：LLM API、地图、移动推送、云 ASR 等受合规、设备或供应链约束的服务允许商业例外；每个例外必须在 §1.2 标注“商业例外”，并在 §1.3 给出开源替代档。
3. **AGPL 隔离**：Grafana / Loki 等 AGPL 组件只用于内部观测，不作为库链接进业务进程；MinIO 社区版虽为 AGPL，但**上游社区版已归档停更**（T61），新部署不用。
4. **版本可锁定**：所有镜像固定 minor 版本 + digest；升级走变更评审，不做 `latest` 浮动。
5. **判定器与外部决策 API**〔T79/T86/T116〕：只把**本地自托管**决策模型（生产 = vLLM structured outputs 或 SGLang 原生 `systemone/kev.py`；**开发档 = llama.cpp 原生 `/v1/systemone`**）当作 System One 判定器；外部付费"决策/路由 API"（`api.jevt.dev` 一类）**不登记为组件、不进依赖清单、不进 CI**——既违反 5.7.6 本地化边界与数据出域管控，判定权重又不可复现。**第十五轮推论（〔T116〕）：判定器结论与「载体 × 权重 × 量化 × KV 精度」四元组绑定**，换任一项视同权重变更，走阈值重标与回归（详见 §1.2quater 的边界表与 `AI_EVAL_DESIGN.md` 〔E58〕）。
6. **安全基线以证据为准**〔T77〕–〔T85〕：认证强度、限流、响应头、扫描覆盖、内部服务认证、密钥分层、备份可恢复、审计防篡改每一项都要有可重跑判据（权威规格在 `AI_SECURITY_DESIGN.md`，本节只定列规范与承载点）。
7. **可替换**：
8. **「开源」按职责分层判定**
9. **抽取与解析栈只有一条主路径**〔T97〕：正文抽取只用 `trafilatura`（其内部依赖 lxml，**不再另开第二条 HTML 解析路径**）；`selectolax` 默认不装，只有当采集基准显示 trafilatura 吞吐不达标（阈值：< 40 页/秒/核）才启用；`lxml` 仅用于 XML/feed/ XPath 局部处理，禁止用于"正文抽取"；`Playwright` 只服务 JS 渲染页面，且必须跑在 `file-worker` 的 egress-deny + CPU/内存/时长上限沙箱内（SECURITY §5.1/§7.4）。文档结构解析按类型分派：PDF 文本层 `pypdfium2`、版面与表格 `PaddleOCR PP-StructureV3`（扫描件主路）/`Docling`（原生结构化备选）、DOCX `python-docx`、XLSX `openpyxl`。
10. **未登记即不可引入**〔T98〕：任何运行时或构建期依赖必须先出现在 §1.2 总表、§1.2bis 补登记表或商业例外清单，否则 **CI 失败**——`scripts/check_manifest.py` 把 `requirements*.lock` + `pnpm-lock.yaml` + 生产镜像包清单与登记表做差集，差集非空即阻断合并。原因：第十四轮一次性补登记 20+ 组件（导出与标识链、认证强度、供应链工具），若没有这条断言，"唯一事实源"会退化成建议清单，实现期各模块自行 pip install。
11. **许可按最上游基座判定，不按适配器或仓库标签**〔T99〕：模型/衍生资产登记 `license`（自身声明）**与** `base_license`（基座条款）两列，合规判定取二者交集；HF 的 `license` 字段只能作为线索不能作为结论。实例：`autotrust/GEV-26B-Decide` 自身标 `apache-2.0`，但基座为 `google/gemma-4-26B-A4B-it` → 受 Gemma 条款传导；`Cloudflare/clef-flash` 标 `apache-2.0` 且基座 `Qwen/Qwen3.5-9B`（Apache-2.0）→ 可商用无传导风险。
12. **权重与镜像一律可验证，禁止裸名引用**〔T100〕：权重写全路径 + 钉 revision/tag + `sha256`（`Cloudflare/clef-flash@<rev>`、`jaredpalmer/kev-4b@v1.0`），镜像 digest 固定 + `cosign` 验签。原因：同名仓库冲突在决策模型生态真实存在（`SDCalvo/gev`、`rajna/Gev`、`onatm/gev` 与 `autotrust/GEV-26B-Decide` 互不相关），裸名 `kev`/`gev` 是供应链投毒与"装错权重"的入口，与 TOOLS §7.3 防 Rug Pull 是同一类风险。

### 1.2 开源技术选型总表（唯一事实源）

> 开源属性：**OSI** = OSI 认可的开源许可；**源码可用** = 非 OSI 但源码可获取；**商业例外** = 外部服务，不要求开源。版本基线是“不低于/兼容”，具体 patch 由 OPS 发布单锁定。
>
> **实现状态（2026-12）**：状态词口径见 `CONTRIBUTING.md`「文档状态词（四态）」；决策与轮次见 `docs/build/BUILD_DECISIONS.md` ADR-051 与 `docs/review/NovaCRM_三项未完成能力实施计划_20261210.md`。
>
> | 能力 | 状态 | 当前证据 |
> |---|---|---|
> | shadcn/ui | **已实现** | 19 个原子 + `components/ui/index.ts` 唯一入口；55 条路由全量 token 化，`check_ui_atoms.py` 禁裸标签与中性/品牌色阶（ADR-053） |
> | React Hook Form + Zod | **已实现** | Web：Login / Register / AiCapture 已切 RHF+Zod；LeadImport 为动态行网格，按 `leadImportRowSchema` 逐行 `safeParse`（形态定案，不切 RHF）。Mobile：Login / LeadImport 已接共享 schema（`@nova/shared/schemas`），Register 无独立表单（P47 引导至 web）——计划覆盖面全部落定 |
> | Pydantic AI v2 编排 | **已实现（smoke 证据）** | `GatewayCallContext` 全字段透传 + `run_skill` 三态开关（`is_flag_value` 读 `value` 列：租户行 > 平台行 > 环境变量）；**G2 已成证**（200 条真实双跑：解析 100%/100%、字段一致 100%、worse 0%）；平台默认已开（Alembic `x1y2z3a4b5c6`），租户可显式回退。**G4 为 smoke 级**：判定 pass 但观测跨度 0.05 天、未落 `ai_eval_gate`（E58），7 天后须补 production 复核 |
> | ECharts | **已实现（按需）** | 依赖已登记（实施计划 13.2），封装层就绪（`lib/chart.ts` + `components/Chart.tsx`）；页面按需引用——当前页面以表格/面板呈现、暂无图表需求，0 引用是有意为之而非缺口（ADR-051「按需」口径） |
> | openapi-typescript | **未开始**（维持暂缓） | 仅 path/query 类型，`response_model` 治理在 backlog |
> | 前端依赖登记 | **已实现** | `check_manifest.py::check_node`（阶段 0.2） |
> | 双端 1:1（页面级） | **已实现** | `docs/build/page_parity.yaml` + `check_page_parity.py`：缺口 0 屏；动作缺口收敛至 **1 组**——`/security/keys` 属平台运营（`require_platform_admin`，实测 403），APP 无运营入口；其余 7 组已在 mobile 落地（审批已办、线索状态/删除、记忆键熔断、技能注册表只读、三库的模板/招标信息只读），机检强制 `actions_level`（ADR-055） |
>
> 原则 10 的登记差集**收窄为「直接依赖已登记」**（不含传递依赖——lock 全集不可能等于登记表）；npm 面同口径（dependencies + 构建链 devDeps，测试/lint 豁免），对账记录见 `docs/build/NPM_DEPENDENCY_AUDIT.md`。

**客户端与前端**

| 模块 | 选型 | 版本基线 | 许可证 | 开源属性 | 用途/边界 |
|---|---|---|---|---|---|
| Web 框架 | React + Vite + TypeScript | React 19.x / Vite 7.x / TS 5.x | MIT / MIT / Apache-2.0 | OSI | `apps/web` |
| UI 组件 | shadcn/ui + Radix UI + Tailwind CSS（+ lucide-react / clsx / tailwind-merge / CVA / tw-animate-css） | 当前稳定版 | MIT / MIT / MIT | OSI | 设计系统与可访问性；图标用 shadcn 官方图标库，`cn()` 由 clsx+tailwind-merge 组成，变体由 CVA 定义（阶段 0.2 对账回写，见 `docs/build/NPM_DEPENDENCY_AUDIT.md`） |
| 数据请求/状态 | TanStack Query + Zustand | v5.x / v5.x | MIT | OSI | 服务端状态与本地状态分离 |
| 表单/校验 | React Hook Form + Zod（+ `@hookform/resolvers`） | 当前稳定版 | MIT | OSI | 双端共享 schema |
| 国际化 | i18next + react-i18next | 当前稳定版 | MIT | OSI | 文案走 i18n 资源文件（一期仅简体中文，PRD 兼容口径）；阶段 0.2 补登记 |
| 图表 | Apache ECharts（`echarts/core`） | 6.x | Apache-2.0 | OSI | 报表/仪表盘；ADR-051 明令不用 `echarts-for-react`（2026-05 供应链投毒）；13.2 决策保留，仅 P46 质量看板趋势图 |
| 移动端 | React Native（bare workflow） | 0.8x | MIT | OSI | `apps/mobile`；与 web 共享 TS 逻辑层 |
| 移动导航/本地存储 | React Navigation + **AsyncStorage** | 当前稳定版 | MIT | OSI | 导航与离线缓存；**MMKV 移出本期需用清单**（仓内实际用 `@react-native-async-storage/async-storage`，阶段 0.2 对账修正） |
| 移动端原生能力 | datetimepicker / geolocation / picker / image-picker / audio-recorder-player | 当前稳定版 | MIT | OSI | 日期选择、签到定位、下拉、拍照/相册、语音录入（阶段 0.2 补登记） |
| 本地推送/通知 | Notifee | 当前稳定版 | Apache-2.0 | OSI | 本地通知；**W2 前不安装**（无引用）；远程推送见 §1.2 商业例外 |
| 包管理/构建 | pnpm（Turborepo **暂缓**） | 当前稳定版 | MIT | OSI | Monorepo；仓内无 `turbo.json`，脚本直接走 `pnpm --filter`（阶段 0.2 对账修正） |
| API 客户端生成 | openapi-typescript | 当前稳定版 | MIT | OSI | 从 OpenAPI 生成类型 |

**服务端与业务模块**

| 模块 | 选型 | 版本基线 | 许可证 | 开源属性 | 用途/边界 |
|---|---|---|---|---|---|
| 语言/运行时 | Python | 3.12.x | PSF-2.0 | OSI | 服务端 |
| Web 框架 | FastAPI + Uvicorn | 当前稳定版 | MIT / BSD-3-Clause | OSI | REST `/api/v1` |
| 数据访问 | SQLAlchemy 2（async）+ Alembic + psycopg 3 | 当前稳定版 | MIT / MIT / LGPL-3.0 | OSI | ORM/迁移/驱动 |
| 校验/配置 | Pydantic v2 + pydantic-settings | v2.x | MIT | OSI | 请求/响应/配置 |
| 认证 | PyJWT + argon2-cffi | 当前稳定版 | MIT / MIT | OSI | JWT 与会话；密码哈希 Argon2id |
| HTTP/解析 | httpx + lxml + selectolax + trafilatura | 当前稳定版 | BSD-3-Clause / BSD-3-Clause / MIT / Apache-2.0 | OSI | 采集与正文抽取 |
| 浏览器渲染采集 | Playwright | 当前稳定版 | Apache-2.0 | OSI | JS 页面采集（沙箱、限域） |
| 异步任务 | **Taskiq + taskiq-redis**（连接 Valkey）〔T60〕 | 0.11+ | MIT | OSI | 替代 ARQ（社区反馈其进入维护模式，W1 复核 commit 活跃度；见 §1.4） |
| 定时任务 | APScheduler | 3.x | MIT | OSI | 每日巡检/月结；单实例锁 |
| 模板/校验 | Jinja2 + jsonschema + PyYAML | 当前稳定版 | BSD-3-Clause / MIT / MIT | OSI | Skill 渲染/Contract 校验 |
| SQL 解析 | sqlglot | 当前稳定版 | MIT | OSI | NL2SQL AST 白名单（AI_DESIGN §7.4） |
| 日志/追踪 | structlog + OpenTelemetry SDK | 当前稳定版 | MIT / Apache-2.0 | OSI | 结构化日志与 OTLP |
| 病毒扫描 | ClamAV | 1.x | GPL-2.0 | OSI | 外部文件入库前扫描（KB §4.2） |
| 记忆候选抽取（写侧） | **Mem0 OSS（`mem0ai`）**〔T73〕 | 锁定 patch 版本（W1 复核后钉扎） | Apache-2.0 | OSI | **仅写侧候选抽取**，进程内嵌 `memory.extract` worker；不承载存储/读路径；影子 schema `ai_mem0` 可重建（MEMORY §4.10〔MM33–MM39〕） |

**数据与中间件**

| 模块 | 选型 | 版本基线 | 许可证 | 开源属性 | 用途/边界 |
|---|---|---|---|---|---|
| 关系库 | PostgreSQL | 16.x | PostgreSQL License | OSI | 业务与 AI 记账事实源 |
| 向量 | pgvector | 0.8+（**必须启用 iterative scan**，T62） | PostgreSQL License | OSI | KB/记忆向量检索 |
| 中文分词 | pg_jieba（一期）/ PGroonga（W3 评估） | 1.x / 4.x | BSD-3-Clause / PostgreSQL License | OSI | 中文全文检索；**不是 BM25**（T63） |
| 模糊匹配 | pg_trgm | 随 PG | PostgreSQL License | OSI | 名称/编号模糊查重 |
| 分区/维护 | pg_partman + pg_repack | 当前稳定版 | PostgreSQL License / BSD-3-Clause | OSI | 轨迹按日分区、表膨胀治理 |
| 缓存/队列 | **Valkey**（Redis 协议兼容）〔T61〕 | 8.x | BSD-3-Clause | OSI | 会话/队列/实时配额；Redis 8（AGPLv3）为兼容替代 |
| 对象存储 | **SeaweedFS**〔T61〕 | 3.9x | Apache-2.0 | OSI | S3 兼容；替代已归档的 MinIO 社区版 |
| 分析库 | ClickHouse | 24.x/25.x LTS | Apache-2.0 | OSI | Langfuse trace 明细，90 天 TTL |
| 密钥管理 | OpenBao | 2.x | MPL-2.0 | OSI | 替代 BUSL 的 Vault；租户密钥/凭证加密 |
| 出站代理 | Smokescreen | 当前稳定版 | MIT | OSI | 唯一 AI 出站通道（OPS §6.1） |
| 反向代理 | nginx | 1.26+ | BSD-2-Clause | OSI | TLS/静态/反代 |

**工程与交付**

| 模块 | 选型 | 版本基线 | 许可证 | 开源属性 | 用途/边界 |
|---|---|---|---|---|---|
| 代码托管/评审 | Gitea 或 Forgejo | 当前稳定版 | MIT / GPL-3.0 | OSI | PR + 双人 review；Skill/评测基线/迁移脚本同仓 |
| CI | Woodpecker CI 或 GitLab CE | 当前稳定版 | Apache-2.0 / MIT | OSI | 自托管 runner；G1/G3 门禁本地可跑 |
| 镜像仓库 | Harbor | 当前稳定版 | Apache-2.0 | OSI | 镜像签名/扫描/保留策略 |
| 容器运行时 | Docker Engine + Compose | 当前稳定版 | Apache-2.0 | OSI | 一期单机/多机编排；K8s 为 P2 |

**模型与推理服务**

| 模块 | 选型 | 版本基线 | 许可证 | 开源属性 | 用途/边界 |
|---|---|---|---|---|---|
| 本地推理（**开发档，第十五轮定案**） | **llama.cpp（`llama-server`）**〔T114〕 | 当前稳定 release（CUDA 12.8+ / Blackwell 构建；`/v1/systemone` 需含 2026-10-02 合并的 PR #29818，一手核验支持 `laya`/`julia-1`/`lev`/`openjev`/`kev`） | MIT | OSI | **开发机与本地评测的默认载体**：OpenAI 兼容 `/v1/chat/completions` + 原生 `/v1/systemone` + `--embedding`/`--rerank` + `--mmproj` 多模态 + GGUF 量化与专家层 CPU offload，单卡 24GB 可多模型常驻（预算见 §1.2quater）。经自研 llm_gateway 的 NOVA_LLM_LOCAL_URL 直连接入（ADR-048），端点登记在 `ai_model_endpoint`（`kind=dev`）。**不承载生产流量、不进生产镜像、CI 不安装** |
| 本地推理（开发档·实验位） | NInfer / Strata | — | Apache-2.0 / MIT | 个人项目 | 〔T115〕由第十轮的"开发档主承载"**降级为可选实验位**（一手核验：无 `/v1/systemone`、无多模型常驻、无企业支持通道），不进入任何验收路径与门禁证据链；仅在需要其独有量化格式时由开发者自备 |
| 本地推理（生产） | vLLM | 当前稳定版 | Apache-2.0 | OSI | 生产本地模型唯一承载（T64）；embedding/rerank 归 TEI |
| 生产推理（GPU） | vLLM | 当前稳定版 | Apache-2.0 | OSI | 开放权重模型的高吞吐服务 |
| 深度学习运行时 | PyTorch / PaddlePaddle | 当前稳定版 | BSD-3-Clause / Apache-2.0 | OSI | vLLM/TEI 依赖 PyTorch；PaddleOCR 依赖 PaddlePaddle |
| Embedding/Rerank 服务 | TEI（Text Embeddings Inference） | 当前稳定版 | Apache-2.0 | OSI | bge-m3 / bge-reranker-v2-m3；OPS 新增 `tei` 服务 |
| Embedding 模型 | BAAI bge-m3 | 当前稳定版 | MIT | OSI | 1024 维，多语/中文 |
| 重排模型 | BAAI bge-reranker-v2-m3 | 当前稳定版 | Apache-2.0 | OSI | cross-encoder 重排 |
| 文档解析 | pypdfium2 + python-docx + openpyxl | 当前稳定版 | Apache-2.0/BSD-3-Clause / MIT / MIT | OSI | PDF/Word/Excel 基础解析 |
| OCR/版面/表格 | PaddleOCR 3.x（PP-StructureV3） | 3.x | Apache-2.0 | OSI | 扫描件、密集表格、版面还原 |
| 复杂文档（备选） | Docling（默认备选）/ MinerU（评估位） | 当前稳定版 | MIT / MinerU Open Source License（Apache-2.0 基，非 OSI） | OSI / 源码可用 | Docling 做 Office/PDF 统一；MinerU 做高精度中文版面（隔离进程，法务确认后启用） |
| 语音识别 | FunASR（SenseVoice/Paraformer） | 当前稳定版 | MIT | OSI | 中文 ASR 默认档；faster-whisper 为备用 |
| 多模态 | Qwen2.5-VL-7B-Instruct | 当前稳定版 | Apache-2.0 | OSI | 名片/图片字段抽取；替代 GLM-4V 作为默认 |
| Agent 框架 | Pydantic AI v2 + pydantic-graph | v2.x | MIT | OSI | 单步决策/多节点编排 |
| 长程规划（实验） | DeepAgents | 当前稳定版 | MIT | OSI | 仅 A4 深度调研实验位 |
**推理载体选择（第十四轮新增，〔T111〕–〔T112〕；一手核验，替代第十轮"SGLang 全线移除"的定案）**

| 权重 / 场景 | 载体 | 一手证据 | 部署要点 |
|---|---|---|---|
| 生产生成模型（Qwen3 开放权重档、Qwen2.5-VL 多模态） | **vLLM** | vLLM 官方 *Structured Decisions Models* 支持表列 `Qwen3ForCausalLM / NextTokenStrategy`、`Qwen3_5ForSlotDecision`、`ClefFlashForJointSchema`、`D3ForSequenceClassification`，并要求 `--logprobs-mode raw_logprobs\|processed_logprobs`（label_mass 依赖原始 logprob） | 生产副本 ≥2；`ctx_window`/`max_concurrency`/`first_token_p95_ms` 实测后写入 `ai_model_endpoint`；不支持的读法返回 501（不得静默退化为提示词约束，TOOLS〔D42〕） |
| **决策权重：Clef / Clef-flash（Qwen3.5-9B 基座，Apache-2.0）** | **vLLM 或 SGLang 均可** | vLLM 支持表含 `ClefFlashForJointSchema`（JointSchemaStrategy）；SGLang 上游有 `srt/entrypoints/systemone/joint_schema.py`（"Clef checkpoint's joint schema head"） | 与既有生成面共池优先（省一个运行时）；若共池则必须按 `kind` 分队列，避免判定流量抢占 `interactive` 首字预算 |
| **决策权重：kev（Qwen3.5/3.8 基座，Apache-2.0）** | **SGLang**（vLLM 不能承载其指针头架构） | SGLang 上游 `python/sglang/srt/entrypoints/systemone/`：`protocol.py`（noul/choice/score 请求与答案模型，并**显式拒绝 decisions 字段混用**）、`kev.py`（"serve Kev pointer head decision models"，commit `ce66b3a`，2026-10-22，已含在 v0.5.21+ 线）、`serving.py`（复用 `/v1/decisions` 打分路径） | 引入 SGLang 时它是**第二个推理服务**：必须登记服务清单、GPU 配额、无出网、`KEV_API_KEY` 类 Bearer、镜像 cosign 验签；**不再需要 kev.serve**（第十四轮更正，见 AI_DESIGN §8.4.5） |
| 判定器零权重档（P0，W1） | **AnyJev over 现有 vLLM/SGLang** | `nokia-applied-research/AnyJev`（Apache-2.0，PyPI `anyjev 0.3.0`）README：stock `vllm serve` 即可、客户端只需 tokenizer，`engine="vllm" 进程内 / "server" 复用现成服务`，并支持 SGLangBackend/LlamaCppBackend；用 **cyclic shifts + prior correction** 去除位置与标签偏置 | 用现有 Qwen 权重即可出概率，无需新权重与新运行时；代价是多次前向 → 吞吐折损，须在 `ai_model_endpoint.max_concurrency` 按"每判定 N 次前向"折算；`canonical_order=True` 固定候选序 |
| 嵌入 / 重排 | **TEI**（bge-m3、bge-reranker-v2-m3） | 第十轮定案不变 | 与判定器共卡时按 `kind` 分池；TEI 无鉴权 → SECURITY §7.3 最小权限与来源限制 |
| 语音 / 文档解析 | FunASR、PaddleOCR（PaddlePaddle） | 第十轮定案不变 | `doc-convert`（LibreOffice headless）见 §1.2bis 导出链 |

> 〔T111〕**为什么更正**：第十轮以"SGLang 与 vLLM 同能覆盖 Qwen → 只留一个推理面"为由移除 SGLang。该推理在**生成模型**上成立，但**判定器**出现反例：SGLang 上游已提供 System One 服务面与 kev 指针头适配，而 vLLM 不支持该架构。若继续坚持"生产唯一推理面 = vLLM"，kev 就只能带自己的 `kev.serve` 进生产（第二个运行时 + 单点）。**新口径**：生产推理面 = **vLLM（默认）+ SGLang（仅当注册表里存在"只有 SGLang 能承载"的权重时启用）**，且必须由 `ai_model_endpoint.serving` 字段决定，不允许运行期临场选择；两个载体都要进 OPS §1.2 服务清单、SECURITY §7.3 认证基线与容量口径。
>
> 〔T112〕**选路判据（可据此开发）**：① 权重架构出现在 vLLM 支持表 → 用 vLLM；② 只出现在 SGLang（如 kev 指针头）→ 用 SGLang 并登记例外；③ 两者都在（如 Clef、Qwen3 生成档）→ **默认 vLLM**（生产已存在，边际运维成本 0）；④ 判定器 P0 档（AnyJev over 现有权重）不引入任何新载体；⑤ 载体选择变更 = 模型侧发布事件（走 OPS §1.3 与 `ai_route_change`）。
| MCP | 官方 MCP Python SDK | 2026-07-28 协议基线 | MIT | OSI | 客户端/服务端；仅 Streamable HTTP |

**观测与评测**

| 模块 | 选型 | 版本基线 | 许可证 | 开源属性 | 用途/边界 |
|---|---|---|---|---|---|
| 指标/告警 | Prometheus + Alertmanager | 当前稳定版 | Apache-2.0 | OSI | 基础设施/业务指标 |
| 日志 | Loki | 当前稳定版 | AGPL-3.0 | OSI（AGPL，仅内部） | 日志聚合 |
| 看板 | Grafana | 当前稳定版 | AGPL-3.0 | OSI（AGPL，仅内部） | 运营/租户/AI 三视图 |
| 链路 | OpenTelemetry Collector（+ Tempo 可选） | 当前稳定版 | Apache-2.0 | OSI | OTLP 双导出 |
| LLM 观测/评测 | Langfuse | v4.x 当前稳定 minor（锁定 minor） | MIT 核心（`/ee` 不用） | OSI | trace/数据集/实验/标注；EE 功能不启用 |
| 网关 | ~~LiteLLM~~ → 应用内自研 `infra/llm_gateway` | — | 自有代码（httpx） | — | **ADR-048 移除 LiteLLM**（2026-03 PyPI 投毒 + 职责已在自研网关）；路由/降级/记账（`llm_calls`）+ 路由键解析（A-04） |
| 评测库 | pytest + DeepEval / Ragas / promptfoo | 当前稳定版 | MIT / Apache-2.0 / Apache-2.0 / MIT | OSI | 指标与红队库，嵌进自研 runner；不作并列平台 |

**导出、标识与文档转换链（第十四轮补登记，〔T101〕–〔T103〕；此前 C1/C2 标识义务与标书交付有要求、无组件承载）**

| 模块 | 选型 | 版本基线 | 许可证（含证据口径） | 装配 | 用途 / 开发要点 |
|---|---|---|---|---|---|
| DOCX 生成 | python-docx | 1.1.x | MIT（OSI） | 一期装 | 报告、话术、标书分册合成；**C2 三要素写入 DOCX `core_properties`**（`category`=内容属性、`author`/`last_modified_by`=服务提供者编码、`keywords`/`comments`=内容编号与哈希），见下"标识写入契约" |
| DOCX 模板占位符 | 自研（python-docx + Jinja2 变量映射） | — | — | 一期装 | **不引入 `docxtpl`（LGPL-2.1-only，且能力可被约 20 行覆盖）**；若后续必须保留 Word 域/样式继承再评估 docxtpl，需法务确认 |
| HTML→PDF（报表/卡片/分析报告） | WeasyPrint | 70.x | BSD-3-Clause（OSI） | 一期装 | 服务端渲染；**必须关闭远程资源抓取**（自定义 `url_fetcher` 只允许本地与 SeaweedFS 预签名），否则导出功能自身变成 SSRF 面 |
| DOCX→PDF（**标书交付的唯一版式保真路径**） | LibreOffice headless（`soffice --headless --convert-to pdf`） | 25.x/26.x LTS | MPL-2.0（核心库）/ GPL-3.0（包装与文档）→ 以"**独立进程调用、不链接、不分发修改版**"登记 | 一期装（`doc-convert` 容器） | 见下"转换服务契约"。**禁止用 WeasyPrint/`pypdf` 做 DOCX 转换**（版式漂移的标书等于废标，属交付级风险） |
| PDF 元数据与标识写入 | pypdf | 7.1.x | BSD-3-Clause（GH SPDX 显示 NOASSERTION，**以仓库 LICENSE 文件为准并留证据链接**〔T103〕） | 一期装 | 写 `/Info` + XMP（`pdf:Producer`、自定义命名空间放三要素）；提供 `strip_or_verify()` 供 C10"禁止恶意删除篡改"取证 |
| PDF 对象级改写（备选） | pikepdf | 9.x | MPL-2.0（OSI） | 按需装 | 仅当需要改对象树/加密/QDF 调试时启用；默认不装 |
| 图像元数据处理 | Pillow | 11.x | MIT（OSI） | 一期装 | 名片/现场拍照的 **EXIF/GPS 剥离**（与 PRD 轨迹最小化同向）、缩略图、色彩空间固定 |
| 服务端富文本清洗 | nh3 | 0.3.x | MIT（OSI） | 一期装 | Rust 绑定、白名单标签/属性/CSS；用于备注、KB 手册导入、AI markdown 渲染前处理（SECURITY §4.1） |
| 前端渲染兜底清洗 | DOMPurify | 3.x | Apache-2.0（OSI） | 一期装 | 与 nh3 构成**双闸门**（服务端一次、渲染前一次），配合 CSP `script-src 'self'` + nonce |

> **标识写入契约（C1/C2 的可开发接口，第十四轮）**〔T101〕：`ai/export` 单一出口按产物类型分派，签名固定，任何模块不得自行落盘导出物。
>
> ```
> render(kind=report|tender_volume|daily|script, tenant_id, run_id, artifacts[], watermark=True)
>   → { file_id, sha256, mime, labeling: { explicit: bool, waiver_id?, implicit: {producer_code, content_id, attr} }, converted: bool, degraded_reason? }
> 内部顺序：内容装配 → nh3/排版 → （需 PDF 且源为 DOCX）doc-convert 池 → 元数据写入（DOCX core_properties / PDF Info+XMP）
>           → 显式标识绘制（首页/页脚/文本首末）→ sha256 入 sys_file → data_egress_event（labeling_applied）
> ```
>
> - **`labeling_waiver` 只在"显式标识绘制"这一步被读取**（SECURITY §5.4）；隐式元数据三要素**任何分支都必须写**，无 waiver 概念。
> - `doc-convert` 契约：`convert(in_file_id, out_mime, timeout=90s, cpu=1, mem=1GiB, fonts_required=[清单指纹])`；**字体缺失即失败返回 `fonts_missing`**（不允许"差不多"的版式），失败落 `ai_observed_action` 之外的正常失败路径 + 通知负责人。
> - 转换池：`doc-convert` 无出网路由、无业务库凭据（SECURITY §7.3/§7.4），并发上限 = CPU 核数 ÷ 2；LibreOffice profile 每任务独立临时目录，用后即焚。

**安全基线与交付链组件（第十四轮补登记，〔T104〕–〔T108〕；此前 SECURITY §3–§8 与 OPS §6.3 提了要求，组件层无承载）**

| 模块 | 选型 | 版本基线 | 许可证 | 装配 | 承载的条款 ↔ 开发要点 |
|---|---|---|---|---|---|
| TOTP 因子 | pyotp | 2.12.x | MIT（GH SPDX 显示 NOASSERTION，**以仓库 LICENSE 为准留证据**〔T103〕） | 一期装 | SECURITY §3.1：RFC 6238、SHA-1/30s/6 位；密钥以 OpenBao 派生密钥（`key_registry.purpose=mfa`）加密后存 `auth_factor.credential_cipher`；恢复码 10 个一次性 hash |
| passkey / WebAuthn | python-fido2 | 2.2.x | BSD-3-Clause（OSI） | 按需装（P2，随 IdP 结论） | SECURITY §3.1 推荐因子；服务端 RP 用 fido2，RN 侧走原生 passkeys 模块；**一期不阻塞**：`auth_factor.kind` 预留 `passkey` 枚举 |
| 密码学基元 | cryptography | 50.x | Apache-2.0 / BSD 双许可 | 一期装 | SECURITY §7.1/§8.1：AES-256-GCM 信封 + HKDF（租户×桶派生）、Ed25519 锚点签名、`hmac.compare_digest` 恒定时间比较（盲索引与恢复码校验）、哈希链 `prev_hash/row_hash` |
| S3 客户端与预签名 | boto3（配 SeaweedFS S3 兼容端点） | 1.x | Apache-2.0 | 一期装 | SECURITY §5.2：presigned URL 三档有效期（5/15/60 分钟）、`GetObject` 绑定 `tenant_id+object_id+action`、可选一次性；列举 API 不进业务角色（IAM policy 层面） |
| 魔数判定 | python-magic | 0.4.27 | MIT | 一期装 | SECURITY §5.1 步骤 2：与扩展名 + MIME 三重一致才入库；不一致 = `type_mismatch` 事件入 `security_event` |
| 反病毒 | ClamAV（已有，登记 freshclam 更新链） | 1.x | GPL-2.0（独立进程，不链接） | 一期装 | SECURITY §5.1 步骤 4：同步闸 10s 超时 → 隔离 + 异步复检；库文件 24h 未更新告警（OPS §4.2） |
| Python 依赖漏洞 | pip-audit | 0.1x | Apache-2.0 | 一期装（CI） | SECURITY §8.3：G1 阻断高危；漏洞 SLA 台账进 OPS §6.3 |
| 前端依赖漏洞 | pnpm audit（pnpm 自带，不另装工具） | — | MIT | 一期装（CI） | 同上；避免引入第二套扫描口径 |
| 镜像与 FS 扫描 | Trivy | 0.6x | Apache-2.0 | 一期装（CI + 发布前） | **与 Harbor 内置扫描二选一，定 Trivy 为准、Harbor 关扫描**〔T104〕：两套 CVE 库会导致"同一镜像两个结论"，无法向客户解释；Harbor 仍负责存储/签名分发与保留策略 |
| SBOM（镜像） | syft | 最新稳定 | Apache-2.0 | 一期装（发布流水线） | SECURITY §8.3 / PRD C13：产出 CycloneDX JSON，随版本归档；对客安全问卷可直接附 |
| SBOM（Python 与模型资产） | cyclonedx-python | 11.x | Apache-2.0 | 一期装 | 同上；模型权重条目必须含 `base_license` 与 `sha256`（原则 11/12） |
| 密钥泄露扫描 | gitleaks | 8.x | MIT | 一期装（pre-commit + CI） | SECURITY §8.3：命中即阻断合并；泄露处置走 §7.1 轮换 + `security_event` |
| 镜像签名与验签 | cosign（sigstore） | 2.x | Apache-2.0 | 一期装 | SECURITY §7.3 / OPS §1.2：镜像 digest 固定 + 签名；api 启动脚本先 `cosign verify`（密钥由 OpenBao 背书），未通过不拉起；回滚同样验签 |
| 架构依赖断言 | 自研 `scripts/check_architecture.py`（AST，零第三方依赖） | — | 自有代码 | 一期装（CI） | §1.6 依赖方向：`ai/` 不得 import `modules/*`；`rules/` 不得 import `ai/`；业务代码不得直连 `litellm`/`langfuse` SDK（只允许经网关与 obs 上报器）；**不引入 import-linter**——它许可干净但能力可被 60 行 AST 覆盖，且我们要断言的是自定义边界〔T105〕 |
| 平台 API 限流 | 自研 Valkey 令牌桶（不引 slowapi） | — | 自有代码 | 一期装 | SECURITY §4.2 三维限流：与配额预检共用 Valkey、不同 DB + key 前缀隔离；`429 + Retry-After`、指数退避（15m/1h/6h）；nginx `limit_req` 只做第一层粗筛，精确语义在服务端〔T106〕 |

> 登记原则说明〔T107〕：以上 14 项里 **12 项是"条款已要求、组件缺失"**（导出与标识链 3 项、认证强度 2 项、密码学 1 项、预签名 1 项、魔数 1 项、供应链工具 4 项）。凡此类补齐一律优先选**已有栈内语言的成熟库**；两处刻意"不装库"（架构断言、限流）是为了**减少依赖面 + 边界语义自定义**，并把理由写进本节而不是留给实现临场决定。


**商业例外清单（必须逐条登记，不得扩散）**

| 服务 | 现状 | 为什么例外 | 开源替代档 | 约束 |
|---|---|---|---|---|
| LLM API（DeepSeek / GLM 等） | 默认云端快档/长文档档 | 模型服务不是“框架”，且企业客户需要可控成本与合规备案 | **vLLM + Qwen3（Apache-2.0）/ DeepSeek-R1 蒸馏档（MIT，按模型卡）**，仅本地档 | 必须提供“仅本地模型”开关；云端出站经脱敏与 egress-proxy（AI_DESIGN §8.2） |
| 地图/定位 SDK（高德/腾讯） | APP 签到/轨迹 | 国内地图测绘资质与 POI 数据无法用纯开源替代 | MapLibre GL + 合规瓦片服务（需测绘资质/合作方） | 仅传坐标与逆地理编码；轨迹原文不出租户；替代评估列入开放问题 |
| 移动推送（APNs / 华为 / 小米等） | 离线推送 | iOS 无第三方替代；安卓厂商通道是到达率唯一可靠路径 | Android 可选 ntfy 自托管；iOS 仍为 APNs | 推送内容不含敏感字段；通道证书 30 天到期告警（OPS §4.2） |
| 云 ASR（可选） | 仅作 FunASR 不达标时的备选 | 方言/强噪场景云服务识别率更高 | FunASR（默认，MIT） | 租户显式开启；音频不长期留存；出站经脱敏 |
| 邮件/短信/钉钉/在线支付（二期） | 通知渠道与收款 | 短信/钉钉/支付是持牌或平台服务，无法用纯开源替代；邮件可自建 | 邮件 Postfix + OpenDKIM；站内信 WebSocket；Android ntfy | 仅发必要字段；短信/支付供应商需合规备案；不作为核心链路依赖 |

**许可合规义务（〔T72〕）**：
- **MIT / BSD / PostgreSQL License**：保留版权与许可声明；不强制开源衍生作品。
- **Apache-2.0**：保留 `NOTICE`（如有）；修改文件需标注；专利授权随分发生效。
- **MPL-2.0（OpenBao）**：修改其文件需以 MPL 公开该文件；不传染业务代码。
- **AGPL-3.0（Grafana / Loki）**：仅内部观测、独立部署、不链接业务进程、不对租户分发；若修改并通过网络提供服务，需提供对应源码。
- **GPL-2.0（ClamAV / Git 工具链）**：以独立进程/工具调用，不静态链接进业务代码。
- **禁止**：SSPL / BUSL / Elastic License 作为核心链路依赖；如供应商强制，按 §1.4 替换。

#### 1.2quater 开发机推理档位：RTX 5090（24GB VRAM / 64GB RAM）（第十五轮，〔T114〕–〔T117〕）

> 设立原因：开发环境实际是**单张 24GB 消费级卡 + 64GB 内存的笔记本**，用法是"同时起多个 llama.cpp 实例跑不同模型做开发与评测"。而此前文档的开发档写的是 NInfer/Strata（个人项目、没有判定端点），生产档 vLLM/SGLang 的常驻形态（单模型独占整卡、BF16/FP8 权重、FP16 KV）在这张卡上**装不下、也起不满**。缺的不是"再加一个工具"，而是一份有预算、有参数、有边界的开发档规格——否则"开发/评测能跑"与"设计写的是生产形态"之间会长期存在无法落地的空档。

**预算公式（先算再拉模型，超预算直接拒绝启动，不靠换页硬扛）**

```text
VRAM_used ≈ W(权重) + KV(上下文) + C(计算/图形缓冲 ≈ 1.5–2.0 GB) + M(mmproj/视觉塔，仅多模态会话)
VRAM 上界 = 22.5 GB（24 GB − 桌面/视频编码/显存碎片 ≈ 1.5 GB）
RAM_used  ≈ 常驻权重 mmap 未驻留部分 + MoE 专家层 offload + 宿主与容器
RAM 上界  = 48 GB（64 GB − Docker Desktop/WSL VM ≈ 16 GB，按实际分配调整）
```

下表是**估算锚点，不是承诺值**：每台开发机首次配置后必须实测（`nvidia-smi` 峰值 + `llama-server --slots` 观测 + 目标 `--context-size` 下的真实占用），把实测值写进个人 dev profile；CI 与门禁**不引用**本表数字〔T117〕。

| 档 | 权重（GGUF） | W 估算 | 建议 KV | 估算合计 | 共存规则 |
|---|---|---|---|---|---|
| 生成主力 27B 稠密 | Qwen3.8-27B 档 `Q4_K_M` / `UD-Q4_K_XL` | 15–17 GB | 32k，`--cache-type-k/-v q8_0` | ≈ 20–22 GB | **独占**：与任何第二个大档不同开 |
| 生成/判定折中 9B | Qwen3.5-9B 档 `Q4_K_M` | 5.0–6.0 GB | 32k q8_0 | ≈ 8–9 GB | 与判定档 + embedding 共存 |
| MoE（30B-A3B / Flash-Next 类） | `Q4_K_M` + `--n-cpu-moe N` | VRAM 8–11 GB（RAM +20–24 GB） | 32k q8_0 | VRAM ≈ 11–14 GB | 与判定档共存；**前提是 64GB RAM** |
| 判定档（System One） | kev 0.8B/4B 或 clef 判定档 `Q4_K_M`/`Q8_0` | 0.6–3.0 GB | 8k（`max_state_tokens` 见 `AI_DESIGN` §8.4 约束 5） | ≈ 2–4 GB | 常驻（`--keep`） |
| Embedding | bge-m3 GGUF（`--embedding`） | 0.7–1.2 GB（或 `-ngl 0` 落 CPU） | — | ≈ 1 GB | 常驻，显存紧张时降级 CPU |
| Rerank | bge-reranker-v2-m3 GGUF（`--rerank`） | 0.7–1.2 GB（或 CPU） | — | ≈ 1 GB | 同上 |
| 多模态 | 任一生成档 + `--mmproj` | +1.5–2.5 GB | — | — | 仅 OCR/版面会话内启用，用完卸载 |

**常驻组合（推荐 dev preset）**：`nova-dev` = 9B 生成 + 判定档 + embedding + rerank ≈ 12–15 GB VRAM，留 7–10 GB 给 KV 增长与多会话并发；27B/MoE 大档经 `--models-dir` 动态挂载（`--models-max 4`、`--models-memory-margin 1024`、`--models-autoload off`），拉起大档时判定档 `--keep` 保常驻、embedding 落 CPU——**这才是"同时跑多个模型"在单卡上的正确形态**。

**进程形态定案（与直觉相反，故显式写出）**：**不要"一模型一 `llama-server` 进程"**。单进程多模型（`--models-dir` + `--models-preset` + `--slots` + `--parallel`）才共享 KV 预算并有 LRU 卸载；多进程各自锁显存，24GB 起两三个即 OOM，且端口与 `--api-key` 无统一治理。网关侧把多个模型名映射到同一 base_url 的 `model` 字段（ADR-048 后由自研网关的端点登记承载），注册表按**"一条 endpoint × 多行 model"**落库〔T117〕。

**参数基线（可直接作为 dev 脚本 / Compose 模板）**

```bash
llama-server \
  --model /models/qwen3.5-9b-q4_k_m.gguf \
  --models-dir /models --models-max 4 --models-memory-margin 1024 --models-autoload off \
  --alias qwen3.5-9b-dev --jinja --ctx-size 32768 --parallel 4 \
  --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 --n-gpu-layers 99 \
  --n-cpu-moe 0 --keep qwen3.5-9b-dev --slots \
  --api-key "$DEV_LLAMA_KEY" --host 127.0.0.1 --port 8080
# embedding/rerank：同进程加 --embedding/--rerank，或另起 -ngl 0 的 CPU 进程，以实测显存决定
```

逐项理由：`--jinja` 让 chat template 与生产 vLLM 同源（模板漂移会直接扭曲 `/v1/systemone` 的 `<analysis>/<answer>` 一致率）；`--flash-attn on` 是 Blackwell 上装下 32k 上下文的前提；`--cache-type-k/-v q8_0` 是 24GB 的现实解，而生产用 FP16/BF16 KV——**精度不同即分布不同，两者不可混作同一门禁证据**；`--api-key` + `--host 127.0.0.1` 是 `AI_SECURITY_DESIGN.md` 〔SG23〕的硬要求，越界引用由 `OPS` 〔O72〕在发布前静态扫描拦截；`--models-autoload off` 防止开机即占满显存。

**开发档与生产档的边界（本轮最关键的一条）**

| 面 | 开发档（llama.cpp / 24GB 单卡） | 生产档（vLLM 默认 + SGLang 按需） | 结论 |
|---|---|---|---|
| 精度 | GGUF Q4/Q5/Q8 + KV `q8_0` | BF16/FP8 权重 + FP16 KV | 同权重不同量化 = 不同分布，**判定阈值不可平移** |
| 可作证据 | 本地冒烟（G1）+ 影子观察 | G2/G3/G4 放行证据 | 开发档结果默认 `evidence_tier=smoke`，不作放行依据〔E58〕 |
| 云端兜底 | 允许（大档跑不下即走云） | 受租户 `model_tier` × 密级矩阵约束；`local_only` 租户禁止溢出 | 开发机**不是** `local_only` 的证明环境；`kind=dev` 端点被生产引用即由〔O72〕拒绝发布 |
| 供应链面 | 开发者自备，不入镜像、CI 不安装 | 进 SBOM + Trivy 扫描 | llama.cpp 只出现在 dev profile，生产依赖图不变 |
| 数据 | 仅合成数据 / 影子租户脱敏样本 | 真实租户数据 | 开发机禁止连生产库（〔SG23〕） |

### 1.3 模块 → 框架映射（实现检查单）

> 术语约定：**四专项** = 记忆 / 知识库 / Skill / 工具·MCP 四个能力域；**评测（Eval）** 是横切专项，作为第五份专项文档。下文“五份专项”= 四专项 + 评测，避免“四份/五份”在同一套文档里混用。

| 业务/专项 | 实现框架与关键库 | 落地位置 | 备注 |
|---|---|---|---|
| 线索/客户/商机/合同/回款/任务 | FastAPI + SQLAlchemy + PostgreSQL RLS + Pydantic | `modules/*` | 业务规则在 `rules/`，禁止 import `ai/` |
| 审批流 | 自研 Python 解析器（`OrgTreeResolver`/`GroupApprovalResolver`）+ SQLAlchemy | `modules/approval` | 换解析器 = 新增 1 个类 |
| 公海/到期/预警/SLA | APScheduler + `rules/` 确定性作业 + `domain_events` outbox | `rules/`、`scheduler/` | AI 关闭时照常运行 |
| 外部采集 | httpx + Playwright + trafilatura + Pydantic + Taskiq | `modules/collection` | 本地模型抽取 → 云端复核 → 人工队列 |
| 报表/NL 问数 | sqlglot + 只读安全视图 + ECharts | `modules/report`、`ai/` | 不授予基表；`LIMIT 1000` |
| 投标中心 | KB 服务 + PaddleOCR + pydantic-graph + SeaweedFS | `ai/kb`、`modules/bid` | 标书分册并行起草；定稿走 Plan |
| 移动端 | React Native + React Navigation + Notifee + 开源后台定位插件 | `apps/mobile` | 地图/推送为商业例外；后台定位插件需在 RN spike 验证 |
| **记忆专项** | PostgreSQL 16 + pgvector 0.8（HNSW + iterative scan）+ bge-m3 + Taskiq；**写侧抽取 Mem0 OSS（`mem0ai`，可关闭）** | `ai/memory` | 自研 `MemoryStore` 是唯一事实源与唯一读路径；Mem0 只产候选，影子 schema 可 `TRUNCATE` 重建（MEMORY §4.10） |
| **知识库专项** | pydantic-graph + PaddleOCR/Docling + bge-m3 + bge-reranker-v2-m3（TEI）+ pgvector + pg_jieba/PGroonga | `ai/kb` | 解析→切分→标注→待审→检索全链路可重放 |
| **Skill 专项** | Agent Skills 规范（`SKILL.md` + YAML frontmatter）+ Jinja2 + jsonschema + Git loader | `skills/`、`ai/skills` | 不做运行时热更；Git 为权威源 |
| **工具/MCP 专项** | 官方 MCP Python SDK + Pydantic + httpx + sqlglot + OpenBao + Smokescreen + Taskiq | `ai/tools`、`ai/gateway` | 仅 Streamable HTTP；禁 stdio |
| **评测专项** | Langfuse（MIT 核心）+ pytest + DeepEval/Ragas/promptfoo + `ai_eval_*`（PG）+ ClickHouse | `ai/evals`、`ai_eval_*` | 门禁结论在 PG；平台只留证据 |

### 1.4 许可与替换触发条件

| 组件 | 当前选择 | 替换触发条件 | 替换目标 |
|---|---|---|---|
| 异步队列 | Taskiq（MIT） | 任务丢失/重试语义不满足，或社区停更 > 6 个月 | Dramatiq（LGPL-3.0）或 Celery（BSD-3-Clause） |
| 缓存/队列后端 | Valkey 8（BSD-3） | 需要 Redis 特有模块（RediSearch/JSON）且 Valkey 不兼容 | Redis 8（AGPLv3，接受网络 copyleft） |
| 对象存储 | SeaweedFS（Apache-2.0） | S3 兼容性/运维工具不足 | Garage（AGPLv3）或 Ceph RGW（LGPL） |
| 中文全文检索 | pg_jieba + `ts_rank_cd`（一期） | 召回率/P95 不达标，或需要真正的 BM25 | PGroonga（PostgreSQL License）或 OpenSearch（Apache-2.0）；ParadeDB `pg_search`（AGPL）仅作评估 |
| 向量检索 | pgvector 0.8 HNSW | 单表 > 5,000 万 chunk 或过滤召回持续不达标 | 按租户分区 + `hnsw.iterative_scan`；再评估 Qdrant/Milvus（Apache-2.0） |
| LLM 观测/评测 | Langfuse（MIT 核心） | 关键治理功能无法用自研补偿，或许可变化 | Opik（Apache-2.0）；Phoenix 为 ELv2，不作首选 |
| 本地推理 | NInfer/Strata（开发，不入生产）/ vLLM（生产） | 并发/首字延迟不达标 | vLLM 扩副本或换 TensorRT-LLM（Apache-2.0）；开发引擎替换成本≈0（OpenAI 兼容 API） |
| 文档解析 | PaddleOCR + Docling | 复杂表格/扫描件准确率不达标 | MinerU（自定义 Apache-2.0 基许可证，隔离进程） |
| 语音识别 | FunASR（MIT） | 方言/噪声场景 CER 不达标 | faster-whisper（MIT）；云 ASR 仅作商业例外 |
| 密钥管理 | OpenBao（MPL-2.0） | 需要云 KMS 托管 | 云 KMS 仅作商业例外，需登记数据流向 |
| 出站代理 | Smokescreen（MIT） | 云网络策略可提供等价 resolve-then-connect | 云 NAT + 安全组（须书面确认语义，OPS §6.1） |
| 记忆候选抽取 | Mem0 OSS（Apache-2.0，`mem0ai`） | 维护活跃度不达标（W1 复核）、抽取质量不优于自研，或参数/序列化不兼容 | **内置 `BuiltinExtractor`（默认路径，无需迁移）**；Memobase 仅单租户私有化 |
| llama.cpp（MIT） | 开发档推理与本地评测 | **可引入，但仅限开发机 profile**：不进生产镜像、不进 CI、不参与路由与 fallback 候选池；判定结论按"载体 × 权重 × 量化 × KV 精度"四元组绑定，降级为 `smoke` 级证据 | 若上游 `/v1/systemone` 实现与 `AI_DESIGN` §8.4 协议出现语义漂移（一致率断言失败）→ 判定器开发档改走 vLLM structured 复现路径，llama.cpp 仅保留生成档 |
| NInfer / Strata（个人项目） | 开发档实验位（无验收作用） | 仅在其独有量化格式确有必要时由开发者自备；文档不承诺支持路径 | 第十五轮降级理由：无 `/v1/systemone`、无企业支持通道、无多模型常驻；若长期无人使用即从清单移除 |

> 〔T60〕原因（N96）：v0.7 的 §1 只有一行“技术栈”，没有许可证、版本、模块映射与替换条件；五份专项各写“自研/开源思路”，实现方无法据此安装环境。企业交付时“这个组件能不能商用、出问题换什么”必须在一页内回答。本文把选型收敛为唯一事实源，专项只写“怎么用”。

**模块化单体边界**（预留拆分线）：
- modules 之间只经服务接口互调；任何跨模块写走 L1 服务方法。
- ai/ 只经 Tool Registry 调 modules。
- 〔T26〕rules/ 只调 modules 服务方法、不依赖 ai/（AI 关闭时规则照常运行，PRD §9 W1 出口标准）。rules/ 的写入 `actor_type=rule`，与人/AI 写入在审计上区分。

---

### 1.5 装配清单：二选一与"备选位"的定案（第十四轮，〔T108〕–〔T110〕）

> 原因（N175）：§1.2 里存在 9 处"A 或 B / 备选 / 评估位 / 可选"写法（Gitea 或 Forgejo、Woodpecker 或 GitLab CE、pg_jieba/PGroonga、Docling/MinerU、faster-whisper、DeepAgents、Tempo、K8s、NInfer/Strata）。**"或"不是选型**：实现期会把两个都装进镜像（依赖面、CVE 面、许可面同时翻倍），且 G1 门禁脚本要写两套。本轮逐个定案并给出触发替换的判据。

| 位置 | 定案（装） | 不装的另一方 | 判据 / 触发替换条件 |
|---|---|---|---|
| 代码托管与评审 | **Forgejo** | Gitea | 二者功能等价；Forgejo 由社区治理、无企业版分层风险。若客户已强要求 GitLab/Gitea，按 §1.4 例外登记后单点适配 CI 脚本 |
| CI | **Woodpecker CI** | GitLab CE | 与 Compose 同机、runner 可本地跑（G1 平台基线单测必须在内网 runner 跑通）；GitLab CE 仅在客户已有实例时作为备选 |
| 中文全文 | **pg_jieba（一期）** | PGroonga | W3 评估触发判据（任一成立）：长文中文检索召回 F1 < 0.85、检索 P95 > 400 ms、或需要假名/罗马字混排；届时以 `search_profile` 双写迁移，不改写业务查询 |
| 版面/表格解析 | **PaddleOCR PP-StructureV3（扫描件主路）+ Docling（原生结构化备选）** | MinerU | MinerU 许可为"Apache-2.0 基 + 自定义条款（非 OSI）"→ **不装**；触发评估判据：Docling+PaddleOCR 组合的表格结构还原失败率 > 15% 且法务放行其条款 |
| ASR | **FunASR（SenseVoice/Paraformer）** | faster-whisper | faster-whisper 按需装：仅当 FunASR 在客户方言/强噪样本上句错率 > 15%（评测集 `ds.asr.*` 实测） |
| 长程规划实验 | **不装 DeepAgents（spike 临时引入）** | — | A4 深度调研 spike 时在隔离分支引入；结论落 AI_DESIGN §4.4；spike 结束必须从依赖清单移除（`check_manifest.py` 断言） |
| 链路存储 | **不装 Tempo** | — | OTel Collector 双导出（Langfuse + Prometheus/Loki）已覆盖需求；触发判据：需要跨服务链路采样查询与 P99 归因分析时再评估 |
| 生产推理载体 | **vLLM + SGLang（按权重架构二选一，见 §1.2"推理载体选择"）** | — | 第十四轮更正：**撤销第十轮"SGLang 全线移除"**，依据与判据见 §1.2 与〔T111〕 |
| 开发档推理 | **llama.cpp（单进程多模型，见 §1.2quater）**；NInfer/Strata 降为实验位 | — | 〔T114/T115〕第十五轮定案：开发档要同时承载生成/判定/嵌入/重排/多模态且受 24GB 显存约束，只有 llama.cpp 同时具备原生 `/v1/systemone` + GGUF 量化 + 单进程多模型 LRU 常驻；NInfer/Strata 为个人项目、无判定端点，不入验收路径。**生产承载仍 = vLLM/SGLang** |
| 编排 | **Docker Compose（一期）** | K8s | P2 触发判据：需要 ≥3 节点弹性池（GPU 排队严重）或多可用区容灾时评估 K8s，届时镜像与配置面按 §1.4 重新登记 |
| 镜像扫描 | **Trivy（唯一 CVE 口径）** | Harbor 内置扫描（关闭） | 两套 CVE 库并存会出现"同一镜像两个结论"，无法向客户与测评解释〔T104〕 |

### 1.6 架构形态决策：内核先行 + 契约冻结，不先建独立 AI 中台（第十四轮，〔T113〕）

> 问题：是否需要**先实现 AI 中台，再基于中台实现 CRM**？定案：**不先建独立中台**；沿用现方案（FastAPI 模块化单体 + `ai/` 内核层），但把中台真正值钱的部分——**契约与资产**——在 W1 冻结，并把"何时外抽"写成可判据的工程条款。

**为什么不做"中台先行"（四条，全部可在文档里回溯）**

1. **判定链必须贴着业务数据**：四层交集、字段级投影、`call_data_class`、主体令牌、Plan 执行前重判、幂等与事务，都要在同一事务边界内读业务行与 RLS 结果。跨进程中台会把"判定"推到 RPC 另一侧——与 §4.4 判 DeepSeek dsh 不可行是同一条理由（工具与判定被推出进程边界）。
2. **抽象没有输入**：评测集、密级词表、红线用例、`admission` 默认值、判定器阈值全部来自真实 CRM 语料与真实权限拓扑；中台先行只能用想象的场景定抽象，几乎必然返工（本项目第十四轮还在补第十三轮之外的清单缺项，说明边界仍在动）。
3. **交付与验证节奏**：PRD 的双重定位要求"生产系统 + AI 能力验证平台"同时成立；中台先行会把 W1 变成"只有平台、业务不可演示、门禁无真实回归"，评测地基（G1 本地可跑）也失去被测对象。
4. **运维翻倍**：两套发布链、两套回归、契约兼容矩阵、跨服务追踪与鉴权传递、双份配额与计费口径；对 100+ 租户规模与当前团队体量不划算。

**三步落地（写进波次，可据此开发）**

| 步骤 | 时点 | 交付 | 判据 |
|---|---|---|---|
| ① 契约冻结 | W1 | 版本化契约清单：`ToolSpec v2`（含 `effect_policy`/`result_provenance`）、`TaskCard`（含 `slim_context`/`execution_mode`）、`run_envelope`、`ai_model_endpoint`、`ai_source_admission`、`labeling_waiver`、CAC manifest + `call_data_class`；每条契约带 `contract_version` 与兼容策略（新增字段宽松、删除/改语义需主版本） | CI 断言：契约变更必须有 `contract_version` 递增 + 兼容说明；`check_architecture.py` 通过（`ai/` 不 import `modules/*`、`rules/` 不 import `ai/`、业务不直连 litellm/langfuse SDK） |
| ② 真实业务烧边界 | W2–W3 | 用 A1/A2/A3/A5/A8 的真实 run 校准判定阈值、密级路由、评测基线与打扰预算；资产可独立打包（`ai/contracts/`、`ai/evals/`、`ai/model_endpoints.yaml`、`rules/`） | 每次跨档/换端点都走发布事件（OPS §1.3）；G4 按 `endpoint_id` 分层观察；出现"第二个消费方需要改内核代码"的 case = 边界划错的信号，记缺陷而非加开关 |
| ③ 按需外抽 | 触发时 | 把 L2 Registry + L3 Gateway（可选含 CAC 装配器）抽成独立服务，**契约不变、只换 transport**（MCP Streamable HTTP / 内部 REST + 服务令牌 `ai_principal`） | 触发条件见下表，**满足 ≥2 条才拆**；拆分动作需在 OPS §1.2 与 SECURITY §7.3 重新登记网络与认证边界 |

**外抽触发判据（≥2 条成立才启动拆分评审）**

| # | 判据 | 为什么这条能证明"值得拆" |
|---|---|---|
| 1 | 出现第 2 个业务系统（如独立投标工具、集团 BI）要在 3 个月内复用同一套 ToolSpec/Gateway/CAC | 复用是唯能为中台带来正收益的理由；没有它，中台只是多一层网络 |
| 2 | 需要跨语言客户端（Node/Go/其它团队栈）接入判定与工具 | 单进程 Python 无法服务跨语言消费方；MCP/HTTP 边界此时是必需而非优雅 |
| 3 | 内核需要与业务不同的发布节奏（业务周发、内核季发）且已发生 ≥3 次相互阻塞 | 证明发布链耦合已是真实成本 |
| 4 | GPU/推理容量需要独立弹性池与多团队配额调度 | 资源调度边界要求独立部署单元 |
| 5 | 合规要求判定与数据面物理隔离（私有化/VPC 交付，见 REVIEW §5 外部结论 7） | 隔离要求是架构性要求，不能靠应用层约定 |

**现方案已经具备的"中台雏形"（因此拆分成本低）**：`AgentRunner` 是唯一框架接缝（AI_DESIGN §3.1）、对外已有 MCP Server 规格（TOOLS §12）、模型侧有注册表 + 折算系数 + BYOK 规则（§8.4）、观测/评测侧已按 `contract_version` 钉扎（EVAL §5.3）。**结论：中台不是一个新项目，是这份文档里已经存在的三层接缝 + 一次 transport 切换。**


## 2. 数据模型通用约定（参照 hxss 自研风格 + 租户化）

- 主键 `id bigint`（雪花 ID，分库预留）。
- **每张业务表首列 `tenant_id bigint NOT NULL`**（hxss 无此字段，是 NovaCRM 最大差异）。
  - 〔T2〕**子表/明细表/关联表同样带 `tenant_id`**，如 crm_contact、crm_opp_contact、approval_task、crm_bid_doc_section。
  - 父子之间用复合外键 `FOREIGN KEY (tenant_id, parent_id) REFERENCES parent(tenant_id, id)`，父表建 `UNIQUE(tenant_id, id)`。这样 RLS 能逐表生效，也从约束上杜绝子记录挂到别的租户的父记录上。
- 审计五件套：`creator_id/creator_name/modifier_id/modifier_name` + `gmt_create_time/gmt_modify_time`（沿 hxss 自研风格）。
  - 〔T20〕写入另记 `actor_type smallint`（1人/2AI-Agent/3规则引擎/4系统代理/5集成），AI 写入同时记 `agent_run_id`。
- 〔T1〕**删除一律逻辑删，分两态**（PRD 原则 8、§5.11 回收站）：
  - `deleted_at timestamptz NULL`：NULL 为正常，非 NULL 为删除时间。
  - `archive_state smallint DEFAULT 0`：0 正常 / 1 回收站（可恢复，30 天）/ 2 封存（只读、不可恢复，留存期后由清理作业处置）。
  - 业务唯一约束一律建成部分唯一索引 `... WHERE deleted_at IS NULL`，例如 `UNIQUE(tenant_id, customer_code) WHERE deleted_at IS NULL`，保证删除后可以重建同编号记录。
  - 废弃基线开源方案的"status 混合删除"语义，也废弃 v0.2 的 `deleted smallint`（时间戳塞进 smallint 会溢出，且不能区分回收站与封存）。
- 乐观锁 `version int`；幂等键 `idempotency_key varchar(64)`（写表按需）。
- 枚举即 smallint + 代码内枚举类（沿用 hxss 风格），字典不进 DB。
- 时间线/流水：推广 crm_project 的 `*_node_record` 模式为通用 `crm_status_history`。
- 〔T11〕**敏感字段三列制**（手机号、证件号、银行账号等，PRD §8）：
  - `*_cipher bytea`：AES-GCM 加密，密钥在 **OpenBao**（MPL-2.0）或环境密钥中，按租户派生；云 KMS 为商业例外（§1.2）。
  - `*_hash char(64)`：HMAC-SHA256 盲索引，用于精确查找与查重。
  - `*_mask varchar`：脱敏展示值，例如 138****1234。
  - 业务代码只读 mask；解密走专用服务方法并写审计。
  - 盲索引密钥轮换见 §11-7。
- 〔T29〕**AI 治理列**（v0.4 新增四列，v0.6 增 `field_taint`；凡 AI 可读的表一律带齐；语义定义在 TOOLS §4.4 / §6.1 / §6.3，本节只定列规范）：

  | 列 | 类型 | 语义 | 谁写 | 谁读 |
  |---|---|---|---|---|
  | `data_class` | `smallint NOT NULL DEFAULT 2` | 行级默认密级 L0–L4；字段级密级在 `ai_field_policy`（§6）覆盖 | 迁移脚本按字段类型初始化 + 表 owner 可上调（不可下调） | Gateway 步骤 2c、KB 入库、记忆抽取、出站脱敏 |
  | `obj_principals` | `text[] NOT NULL DEFAULT '{}'` | 可见主体令牌集合（`p:t:`/`p:r:`/`p:d:`/`p:o:`/…，见 TOOLS §4.4）；**空数组 = 无人可见** | 权限变更时 outbox 重算 | 检索/记忆 SQL 预过滤（GIN） |
  | `acl_epoch` | `bigint NOT NULL DEFAULT 0` | 该行权限被重算的纪元号；租户级单调递增 | 权限重算作业 | 读时若 `acl_epoch < 当前纪元` 触发实时复核 |
  | `taint` | `smallint NOT NULL DEFAULT 0` | 该行是否含未经复核的外部来源内容：0 clean / 1 derived / 2 unreviewed / 3 external | 采集与解析管道 | Gateway 步骤 2d 的 Effect 压缩（TOOLS §6.3 R3） |
  | `field_taint` | `jsonb NOT NULL DEFAULT '{}'` | **字段级**污点：`{field_path: 0..3}`，只加在承载用户可写/外部派生字段的表；读路径按本次投影到的字段继承，不按整行继承 | 写入链路按 `tainted_fields[]` 回填 | Gateway 步骤 2d（TOOLS §6.3 R2〔D20〕）；无解除事件时默认 30 天有界衰减 |

  - `obj_principals` 建 GIN 索引：`CREATE INDEX ... USING gin (obj_principals);`，查询用 `obj_principals && :caller_tokens`。**它只是预过滤加速，不是判定依据**——判定仍在 Gateway 步骤 2 实时做（K7/D5）。
  - `taint` 只加在承载外部原文的表（`crm_tender_notice`、`crm_intel_item`、`crm_bid_doc`、`kb_chunk` 等），纯业务录入表默认 0 且不建索引。
  - 迁移顺序：先加列带默认值（不锁表）→ 后台分批回填 → 回填完成前，Gateway 对 `data_class IS NULL`/`obj_principals = '{}'` 的行按最严格档处理。
  > 〔T29〕原因（N13+N5+N9）：v0.3 只有 `T11` 的"敏感字段三列制"，能回答"这个手机号怎么存"，回答不了"这行数据整体能不能进 prompt"。密级、可见主体、权限纪元、污点这四件事此前分别散落在 KB、记忆、Gateway 三份文档里各写一套列名，实现层会出现四张表四个口径；集中成本表规范后，四条链路共用同一份判定输入。

- 〔T3〕**RLS**：所有业务表启用并强制行级安全。
  ```sql
  ALTER TABLE crm_customer ENABLE ROW LEVEL SECURITY;
  ALTER TABLE crm_customer FORCE ROW LEVEL SECURITY;
  CREATE POLICY tenant_isolation ON crm_customer
    USING (tenant_id = current_setting('app.tenant_id', true)::bigint)
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::bigint);
  ```
  - 应用连接角色 `novacrm_app`：非表 owner、无 `BYPASSRLS`；迁移用 owner 角色，运行时不使用。
  - 租户上下文只经 `SET LOCAL app.tenant_id = …` 在事务内设置。禁止会话级 `set_config(..., false)`：连接池复用会把上一个请求的租户带到下一个请求。
  - 上下文缺失时 `current_setting(..., true)` 返回 NULL，策略比较结果为 NULL，查不到任何行（fail-closed）；中间件同时报错告警。
  - worker / scheduler 作业**按租户拆分**：每个作业只处理一个租户，开事务前 `SET LOCAL`。跨租户扫描型作业（到期清理、配额对账）由调度器先枚举租户，再逐租户入队。
  - WITH CHECK 防止写入时把行改到别的租户。
  - 跨租户只读的三个通道见 §8。

---

## 3. 身份与租户域

| 表 | 关键字段 | 说明 |
|---|---|---|
| sys_user | id, mobile_cipher/hash/mask(唯一 hash), email, password_hash, realname, avatar, status(〔T6〕0正常/1锁定/2注销), last_login_* | **统一身份**（一人一号，跨租户）。〔T6〕"待激活/离职"是**成员关系**状态，移到 sys_membership；一个人在 A 公司离职并不影响他在 B 公司的身份 |
| sys_tenant | id, name, type(1业务租户/2集团账户), status(〔R33〕0试用/1正式/2宽限期/3欠费只读/4注销封存), plan_id, trial_end_at, grace_end_at, closed_at | 集团账户也是租户（type=2），不占席位。状态迁移由 rules/ 定时作业驱动，SOP 见 OPS §2.3 |
| sys_tenant_relation | id, group_tenant_id, biz_tenant_id, **UNIQUE(biz_tenant_id)** | 〔T5〕**一个子公司只属于一个集团账户**（一对多）。v0.2 写"多对多"，与 PRD「集团唯一归属」矛盾，并会导致撞单查重、集团视图口径歧义 |
| sys_membership | id, user_id, tenant_id, status(0待激活/1正式/2禁用/3离职), joined_at, left_at, handover_to_membership_id, track_consent_at, track_consent_version —— **UNIQUE(user_id, tenant_id)**〔T54：无此约束时同一人同一租户可插入重复成员关系，角色缓存与权限纪元重算都会双计〕 | 成员关系（一人多租户）。离职 → 数据移交给 handover 指向的人（PRD §5.11）。轨迹采集授权按 membership 记录（PRD §5.5，〔T15〕） |
| sys_membership_role | id, tenant_id, membership_id, role_id —— **UNIQUE(membership_id, role_id)**〔T54〕 | 租户内角色（多角色） |
| sys_role | id, tenant_id(NULL=内置模板), code, name, builtin(1内置不可删), data_scope(1本人/2本部门及以下/3全租户), permissions jsonb —— **UNIQUE NULLS NOT DISTINCT (tenant_id, code)**〔T54：防同租户重复 code；NULL 租户的内置模板行同样受约束〕 | 〔T8〕**只承载业务租户角色**：租户管理员/销售经理/销售代表/投标部负责人/投标人员。集团侧角色不放在这里，见 sys_group_role |
| sys_dept | id, tenant_id, parent_id, name, leader_user_id, path(物化路径 /1/5/12) | 租户内组织树：子公司(根)→事业部→部门 |
| sys_group_role | id, group_tenant_id, membership_id, role_code(group_manager/group_approver/group_admin) | 〔T8〕〔R8〕集团侧角色授予，引用的是**集团账户内的 membership**；group_admin = 集团账户管理员 |
| sys_group_member_scope | id, group_tenant_id, membership_id, biz_tenant_id | **管辖范围**：集团成员↔子公司。〔R10〕**默认空**，未配置即无管辖、看不到任何子公司数据，须由 group_admin 显式授予。v0.2 的"未配置=全部"属于默认放大权限，不符合最小权限原则 |
| plat_admin | id, user_id, role(ops/support/billing), status | 平台运营后台账号（PRD §6 导航③）；与租户体系隔离，不经 RLS 业务通道，所有操作审计 |
| sys_login_log / sys_audit_log | 操作审计（**category**（AI_EVAL_CONFIG/AI_MEMORY_EVENT/AI_REMEDIATION/…）/who/actor_type/when/what/before/after/trace_id），append-only | 跨租户动作双侧各落一条 |

---

## 4. 业务主线域（以项目为中枢）

> 参照映射：hxss 三套线索归一、双客户模型合并、wk_crm_business + crm_project_basic + tendering_info 融合为 crm_opportunity。以下只列**关键字段**，通用约定（tenant_id/审计/删除/version）不再重复。

### 4.1 项目线索（合并 wk_crm_leads / wj_crm_lead / crm_hx_domestic+foreign_leads）

`crm_lead` 字段：
- tenant_id；**lead_unique_code**（唯一编号，部分唯一索引）；project_name*。
- source_type：1公告采集/2招标平台/3官网/4广告/5转介绍/6导入/7手工；channel_code。
- intent_amount numeric(18,2)；owner_user_id；assigned_at（分配时间，"待处理超时回收"的计时起点）。
- 地区：region（省市区 code+name）；intl_continent/intl_country（国际线索）。
- customer_id（业主，立项后回填）。
- 联系方式：contact_name、contact_mobile_cipher/hash/mask（〔T11〕）、telephone、email、wechat。
- industry、project_type；**tender_code**（招标编号，索引）；**estimate_bid_date**（预计投标时间，有效性窗口依据）。
- status：0待处理/1跟进中/2培育中/3已立项/4无效（〔R20〕补「培育中」：意向明确但时间未到的线索不该被回收或作废）。
- invalid_reason；nurture_next_review_at（培育中的下次复核时间，到期由 rules/ 提醒）。
- last_time/last_content（冗余的最后跟进）；pool_time/pre_owner_user_id/receive_time（公海语义）；project_id（立项后回填）。

〔R20〕必填项随 source_type 不同：
- 公告采集、招标平台：tender_code、estimate_bid_date 必填。
- 手工、转介绍：可后补，校验放在立项前。

`crm_lead_rule`（租户单条）：cold_days（冷却）、max_hold（最大持有）、recycle_days（未跟进回收）、pending_recycle_days=3（待处理超时回收）、nurture_review_days=30（培育复核周期）。全部由 rules/ 执行。

`crm_lead_log`：lead_id、oper_type（分配/领取/退回/立项/作废/培育/回收）、origin→target（部门/人员）、hold_seconds（沿 hxss 持有时长统计）、actor_type（〔T20〕区分人工、规则回收与 AI）。

〔R27〕**线索立项 `lead.establish` 固定走 Plan 人确认**，AI 不能自动执行。立项事务内：建 opportunity、回填 lead.project_id/customer_id、lead.status=3，同时调用集团查重（§8 通道 3）。

### 4.2 客户（合并 wk_crm_customer + wj_customer 双模型）

`crm_customer` 字段：
- tenant_id；**customer_code**（租户内唯一，部分唯一索引）；customer_name*；social_credit_code（部分唯一索引，可空）。
- enterprise_category：需方 1房产/2制造/3政采…；供方 11部品/…。enterprise_nature：1国有/2民营/3外资/4合资。
- owner_user_id；deal_status/deal_time；primary_contact_id。
- 联系方式：mobile_cipher/hash/mask、telephone、email、website。
- 地址：region + address + lng/lat。
- 公海：pool_id、pool_time、protect_until（保护期）。
- last_time/last_content。

`crm_customer_collaborator`（**替代基线开源方案的 ro/rw longtext**）：tenant_id、customer_id、user_id、perm（1只读/2读写）。

`crm_contact`：tenant_id、customer_id、name、mobile_cipher/hash/mask、telephone、email、post、decision_role（1决策者/2影响者/3使用者/4把关者）、is_primary。

`crm_customer_business_info`（1:1，沿 wj_customer_business）：经营类目/区域/年采购额/资质等级…

公海沿用基线开源方案多公海模型：`crm_pool` + `crm_pool_rule`（type/limit_day/deal_handle）+ `crm_pool_relation` + 员工持有上限 `crm_pool_setting`。

规则：
- 〔R13〕**回收豁免**：客户下存在进行中的商机（end_type IS NULL）时，公海回收规则跳过该客户。避免商机跟进中、业主却被收回公海导致负责人失去访问权限。
- **项目负责人可读业主客户**：商机 owner 以及跟进团队成员对其商机的 customer 有只读权限，权限判定时与 collaborator 合并。

### 4.3 项目/商机（主线中枢，融合三表）

`crm_opportunity` 字段：
- 基础：tenant_id、**project_name***、customer_id*（业主）、**tender_code**（招标编号，索引）、information_code（信息备案号）、owner_user_id。
- 阶段与金额：stage_template_id、stage_code（阶段模板引用）、win_rate、estimate_amount numeric(18,2)、estimate_bid_date。
- 工程属性：bidding_type（1公开/2邀请/3定向议标）、project_sort（A~F）、structure_type（1高层~7特殊）、contracting_type（1~6）、steel_quantity_t、contracting_mode（1自主/2联营）。
- 关联人：related_contact，存于角色表 `crm_opp_contact`（tenant_id、opp_id、contact_id、role）。
- tender_opening_time。
- 终态（〔T10〕）：
  - `end_type`：NULL 进行中 / 1赢单·中标 / 2输单·失标 / 3关闭。替代 v0.2 的 is_end。
  - `close_reason_code`：关闭的原因码，含「关闭-撞单裁决」「无效」「客户放弃」。
  - end_reason。
  - report_archived（bool）。仅行业包要求「中标/失标报告归档后才允许置 1/2」；核心模板无此前置。
- 撞单（〔T10〕）：collision_status（0无/1待仲裁/2已裁决）、collision_request_id。撞单是**项目维度**，状态挂在商机上，不挂在投标申请上（〔R36〕）。
- last_time。

`crm_stage_template`（〔T23〕〔R1〕）：tenant_id、code、name、source（core / pack:construction）、is_default。核心通用模板与行业包模板并存，租户可复制后改造。

`crm_opportunity_stage`（模板明细）字段：
- template_id、code、name、rate、order_num。
- is_terminal、end_type。
- system_driven（bool，为 true 时只能由规则联动进入，人工不能直接拖入）。
- auto_from（联动条件，如 bid_request.status→1 进入「投标中」）。

〔T26〕〔R3〕**auto_from 由 rules/ 执行**（消费 domain_events），不是 AI 操作，AI 关闭时照常生效。

`crm_tendering_info`（1:1，平移 crm_project_tendering_info）：tenant_id、opp_id、tender_time、tech/commercial_finish_time、earnest_money、floor_area、steel_quantity、evaluate（A/B/C）、competitor、first/second_policymaker、site_survey…

`crm_bid_ledger`（1:1 台账，平移 bid_ledger）：tenant_id、opp_id、bid_amount、bid_date、first/last_bid_time、quote_situation…

`crm_status_history`（通用流水，推广 money_node/status_node 模式）：tenant_id、obj_type、obj_id、field、old_value、new_value、effective、operator、actor_type、created_at。

`crm_opp_follow` + `crm_opp_follow_member`（跟进/跟进团队，含提成比例，沿 wj_follow_member）。

### 4.4 投标协同（行业包）

`crm_bid_request`（投标申请单，状态机对齐 PRD 5.10）字段：
- tenant_id、opp_id*、requester_id、tender_dept_head_id。
- assignees（jsonb：[{user_id, lead}]）、required_time（要求递交时间）。
- status（〔T22〕）：0待受理/1制作中/2已提交审定/3已同步CRM/4已递交/20已拒绝/21已撤回。
- reject_reason、revision_no（被拒后重提的轮次）。

〔T22〕关于 status：
- **申请单只管「标书制作」生命周期，到「已递交」结束。**
- 开标、中标/失标、报告归档属于**商机**的结果，分别由 opportunity.end_type 与 crm_win_loss_report.status 表达。v0.2 把 5已开标/6中标/7失标/8报告归档也塞进申请单状态，同一事实两处存储，必然漂移。
- 撞单状态已移到商机（〔T10〕）。

〔T22〕同一商机同时只能有一张在途申请单：
```sql
CREATE UNIQUE INDEX uq_bid_request_active ON crm_bid_request(tenant_id, opp_id)
  WHERE status IN (0,1,2,3) AND deleted_at IS NULL;
```

`crm_bid_doc_section`：tenant_id、request_id、section_type（1商务/2资信/3技术）、content（richtext/url）、version、status（草稿/已审）、citations jsonb（AI 起草引用）。

`crm_quote`：tenant_id、opp_id、request_id、amount、version、status（0草稿/1待审定/2已审定/3已同步）、reviewer_id、reviewed_at —— **UNIQUE(tenant_id, opp_id, version)**〔T54：报价按版本管理，无此约束可插入同商机同版本两行，审定与同步状态失去指向〕。**审定通过才对销售可见**。

〔T17〕可见性强制落在读路径的每个出口，而不只是列表接口：
- 业务代码统一经 `QuoteRepository`，内置谓词：投标角色可见全部；其他角色仅 `status IN (2,3)`。
- 建立 `security_barrier` 视图 `v_crm_quote_visible`。NL2SQL、报表、kb 索引、集团视图**只能读该视图**，基表不授权给 readonly / group_reader 角色。
- 读路径回归测试覆盖：列表、详情、导出、NL 问数、助手问答、时间线摘要。

`crm_bid_member`：tenant_id、request_id、user_id、role（1牵头/2成员）。

`crm_win_loss_report`：tenant_id、opp_id、type（1中标/2失标）、sections jsonb（报价水平/资质匹配/技术方案/竞对对比/原因…）、status（0草稿(AI起草)/1已确认/2已归档）、ai_citations jsonb。
- 报告确认属于 FORBIDDEN，必须人工完成；AI 只起草。
- 归档后由 rules/ 回写 `opp.report_archived=true`，并允许置 end_type。

`crm_tender_doc`（招标文件/标书附件）：tenant_id、request_id、file_id、type（招标文件/标书版本/证明材料）。

`crm_qualify`（资质库，沿 hxss company_qualify/person_qualify）：tenant_id、qtype（1公司/2人员）、name、position、cert_type/level、issuer、expired_at、file_id、status。
- **到期预警 60/30 天**，由 rules/ 执行。
- 〔R43〕已过期资质对 AI 检索与标书引用不可见（kb 同步时过滤，AI_DESIGN §7）。

`crm_performance`（业绩库，沿 history_perform）：tenant_id、project_name、customer_name、contract_amount、area/height/span、sign_date、complete_date、role（总包/分包）、proof_file_ids jsonb、awards jsonb。

`crm_tech_doc`（技术库）：tenant_id、category_path（分类树）、title、file_id、content_tsvector（全文检索）。

`crm_bid_template`（模板库）：tenant_id、name、section_type、file_id、latest_version。

### 4.5 合同与回款（沿基线开源方案的，project 必填）

`crm_contract` 字段：
- tenant_id、opp_id*（必填）、customer_id*、name。
- contract_num（编号规则平移 wk_crm_number_setting）。
- money、sign_date、start/end_time、payment_type。
- received/unreceived_money（冗余）。
- approval_instance_id。

〔T9〕**状态拆成两个维度**，替代基线开源方案的 check_status 0–8 混装生命周期与审批：
- `lifecycle_status`：0草稿/1生效/2执行中/3已完成/4终止/5作废。
- `check_status`：0未提交/1审批中/2通过/3拒绝/4撤回。

规则：
- 审批通过 → lifecycle 由 0 变 1。
- 作废、终止各有独立的审批 biz_type。

〔T9〕建合同的前置条件：
- 行业包：opp.end_type=1（中标）。
- 核心模板：opp 处于「赢单」阶段即可。

`crm_receivables_plan`：tenant_id、contract_id、period_no、money、return_date、remind_days、status。

`crm_receivables`：tenant_id、contract_id、plan_id、money、return_time/type、check_status、approval_instance_id。

`crm_invoice`：tenant_id、contract_id、invoice_apply_number、money、title/tax_number、status。

### 4.6 拜访/任务/目标绩效

`crm_visit`（计划/签到/记录，沿 wk_crm_clock_in+wj_visit_plan）：tenant_id、customer_id、opp_id、plan_time、visit_type、sign_lat/lng/sign_time、sign_photo_file、record_content、score。

`crm_location_track`（轨迹，PRD 5.5）：tenant_id、membership_id、track_date、lat/lng、speed、source（app_gps）、collected_at。
- 〔T15〕**按日分区**（pg_partman 管理），保留 90 天，到期 `DROP PARTITION`。按月分区做不到"精确 90 天"，DELETE 大表清理还会造成膨胀与锁表。
- **采集前置**：`sys_membership.track_consent_at` 非空，且版本等于当前隐私条款版本；否则服务端拒收（PRD §5.5、§8 合规）。
- 轨迹查看按数据权限；实时位置看板默认关（租户配置）。

`crm_task`：tenant_id、title、owner_user_id、deadline、related（obj_type+obj_id）、status（0待办/1完成/2逾期）、complete_note、actor_type、card_id（AI 自动创建时关联卡片，供撤销使用）。

`perf_target`（〔T7〕）字段：
- tenant_id NOT NULL：集团目标的 tenant_id 填集团账户租户（type=2），不再用 NULL。v0.2 的 NULL 无法被 RLS 策略匹配，会导致集团目标对所有人不可见，或者需要例外策略。
- owner_type：1集团/2子公司/3事业部/4部门/5个人；owner_id。
- target_tenant_id：集团分解到子公司时指向子公司租户。
- period、dimension（1合同额/2回款额/3立项数）、amount、parent_target_id（分解链）、status。

〔T7〕集团分解到子公司的目标，会在子公司租户内落一条镜像目标（tenant_id=子公司，parent_target_id 引用集团目标的 id），子公司继续向下分解。

〔T7〕约束：**Σ下级 ≥ 上级**，即下级目标合计不得低于上级，允许加码。
- 提交分解时由服务层校验，下发前硬校验。
- 目标经审批生效（biz_type=target_review，〔R26〕）。

`perf_assessment` / `perf_assessment_item`：周期考核表（自评+经理评，biz_type=perf_plan 走审批）。

### 4.7 自定义字段（〔T12〕jsonb 替代 EAV）

`crm_field`：tenant_id、label（模块）、field_name、type（21 种）、options、required、field_type。另有 `crm_field_sort`、`crm_role_field`（auth_level 1/2/3）。语义沿基线开源方案的。

**值存储**：每张主表加 `ext jsonb DEFAULT '{}'`，按 `field_name → value` 存放，建 `GIN (ext jsonb_path_ops)` 索引。写入时由服务层按 crm_field 定义校验类型与必填。

〔T12〕不照抄基线开源方案的 `crm_{label}_data` EAV 四件套，原因：
- EAV 每查一个自定义字段就要多一次 join/pivot，列表筛选、排序、导出、NL2SQL 都很难写。
- PG 的 jsonb 加 GIN 索引原生支持包含查询与路径查询，单行读写原子，和 RLS 也天然一致。
- 迁移时把基线开源方案 EAV 行转列写入 ext（§10）。
- 附件仍沿 `sys_file.batch_id` 软关联。

### 4.8 时间线

`crm_activity`（基线开源方案单表多态）字段：
- tenant_id；activity_type（1线索~12邮件）；activity_type_id；type/category。
- content、related_ids jsonb、next_time、lng/lat。
- actor_type、card_id（AI 卡片同时出现在对象时间线，PRD §5.7.1）。

`crm_action_record`（字段变更）/ `crm_action_owner_record`（负责人变更）：带 actor_type。撤销时写一条新的变更记录，不改历史（〔R28〕）。

### 4.9 外部采集（PRD 5.9）

`collection_source`：tenant_id、name、stype（rss/page/api）、url、fetch_cron、parse_config jsonb（选择器/API 参数）、clean_rule jsonb（金额阈值/关键词过滤）、extract_template_id、target（公海|指定负责人）、cursor（增量游标：last_published_at/last_id，〔R31〕增量巡检）、enabled。

`collection_fetch_log`：tenant_id、source_id、fetch_at、items_new、items_dup、items_failed、status、error。

`collection_item` 字段：
- tenant_id、source_id、raw_uri、title_fingerprint（去重指纹）、raw_payload jsonb。
- extract_result jsonb：名称/类型/金额/地区/阶段。
- extract_model：local/cloud + 模型名。
- confidence numeric(3,2)。
- status：0待处理/1已入池/2待人工复核/3丢弃。
- lead_id（入池后回填）。

`collection_review`：tenant_id、item_id、reviewer_id、action（通过/丢弃/修正）、note。

规则：
- **幂等**：`UNIQUE(tenant_id, source_id, raw_uri, title_fingerprint)`。v0.2 的唯一索引缺 tenant_id 与 source_id，不同租户订阅同一来源时会互相去重，导致第二个租户永远采不到。
- 〔R30〕**confidence 由代码计算**，不让 LLM 自报。按必填字段齐全度、字段格式校验、金额/日期合理性、与原文的字符串回指命中率加权得出；LLM 自报的置信度与真实准确率无可靠相关性。
- 抽取顺序：本地模型 → 置信度 < 0.8 时升级云端模型（需租户允许云端，〔R39〕）→ 仍 < 0.8 进复核队列。复核通过才建线索（lead.source_type=公告采集）。

---

## 5. 审批流引擎（替代基线开源方案的三表，语义兼容 + 跨租户）

```sql
approval_flow(id, tenant_id, biz_type, name, status, version)
  -- biz_type: contract/contract_void/receivables/bid_request/quote/target_review/perf_plan/...
approval_flow_node(id, tenant_id, flow_id, seq, node_type,     -- dept_manager|users_or|users_and|level_up|group_approval
  resolver jsonb,       -- {org_up_level} 或 {group_role, match_scope: managed|all|fixed, fixed_users:[]}
  condition jsonb,      -- {field:'amount', op:'>=', value:100000}
  approver_scope jsonb, -- 本节点可见字段白名单（投影）
  sla_hours int)
approval_instance(id, tenant_id,          -- ★归属发起租户
  flow_id, biz_type, biz_id, submitter_id,
  status(0进行中/1通过/2拒绝/3撤回), current_seq, base_version, created_at)
approval_task(id, tenant_id, instance_id, node_id, seq,   -- tenant_id = 发起租户
  approver_user_id, approver_tenant_id, -- 集团节点时=集团账户租户
  status(0待办/1同意/2拒绝/3转交/4已改派), comment, decided_at,
  due_at, reassigned_from_task_id, reassign_reason)
approval_log(tenant_id, instance_id, action, actor, actor_type, detail, created_at)
```

- 〔R26〕biz_type 补 `target_review`（目标审批）与 `perf_plan`（绩效方案审批）。
- **解析器接口**（PRD 5.4 架构无关协议）：`resolve(node, instance) -> [approver]`。
  - 两个实现：`OrgTreeResolver`（本租户组织树向上）与 `GroupApprovalResolver`（集团审批组：按管辖范围匹配/角色全员/指定人员三策略，PRD §5.4）。
  - 换解析器 = 新增 1 个类。
- **跨租户参与**：集团审批人通过 `approval_instance` 只读投影视图（按 approver_scope 白名单出列）参与，并写 `approval_task`。单据数据与审批记录归属发起租户；集团账户侧同步写 `sys_audit_log`（双侧留痕）。
- **在途规则**：已解析节点的 approver 集合在实例创建时快照固化；后续未解析节点按最新配置解析。
- 〔T19〕**改派与超时**：
  - 审批人离职或禁用、管辖调整时，原 task 置 4已改派，新建 task 并以 `reassigned_from_task_id` 关联，记 reassign_reason。不改写原 task，保留完整审计链。
  - `due_at = 创建时间 + sla_hours`，由 rules/ 扫描超时：先提醒，再升级。
- **兜底**：解析结果为空 → 升级节点。业务租户由租户管理员处理；集团节点由 〔R8〕`group_admin`（集团账户管理员）人工指派（PRD §6 导航②「解析失败指派」），同时发超时提醒。
- 业务表只挂 `approval_instance_id + check_status` 两字段（沿基线开源方案的模式）。holdsBack：商机存在未决 `approval_instance` 时禁止阶段推进（代码校验）。

---

## 6. AI 与协作域（与 AI_DESIGN v0.12 + 五份专项对齐）

> 〔T30〕本表的 DDL 是表结构唯一事实源（见文档头 v0.4 阅读指引），语义与约束理由在专项文档。相对 v0.3：**`agent_memory_history` 废止**（改单表 + status 视图，MM4）；`agent_memory`/`kb_*` 按 MEMORY §4 / KB §4 重写；**新增 8 张治理表**（`ai_skill`/`ai_skill_overlay`/`ai_run_context`/`ai_principal`/`ai_field_policy`/`connector_credential`/`ai_mcp_server`/`ai_mcp_tenant_grant`，另 `ai_tool_spec`）。

| 表 | 关键字段 |
|---|---|
| agent_runs | id, tenant_id, agent_id, skill, **skill_version**, task_id, trigger, on_behalf(membership_id 或 `system_proxy`，〔R18〕定时/事件触发时以系统代理身份运行，权限 = 租户配置的代理权限集), **as_agent**(〔AI/D1〕双信封的归因位，仅用于记账与限流), **taint smallint**(run 最高污点档), **content_manifest_ref**(→ `ai_run_context`), **queue_class**, status(0运行/1成功/2失败/3打回/4挂起/**5已隔离中止**), turns, tool_calls jsonb, tokens_in/out, cost, model, **degraded bool + degrade_reason**(AI_DESIGN §8.3), latency_ms, **first_token_ms**(仅流式，TOOLS §8), error, trace_id(= OTel trace id = Langfuse trace id，三处同值贯穿，AI_DESIGN §10.1；运维页提供深链), created_at —— 〔T30〕补列理由（N7+N21+N11+N23）：**批量补救要按 `(agent_id, skill_version, model, 时间窗, tenant_id)` 索引**，缺 `skill_version`/`taint` 就查不出来；`degraded` 缺列则降级质量无法归因；`first_token_ms` 缺列则流式体验指标无事实源 |
| llm_calls | id, **tenant_id, agent_id**, run_id(可空：非 Agent 调用如采集抽取、kb 嵌入), **kind(business/eval/ingest/judge)**, **cost_pool(tenant/platform)**, route, model, **degraded bool + degrade_reason**, **interrupted bool + delivered_chars**(HM9：流式断连已交付前缀定格，token 缺失记 NULL 不填 0——成本告知面与真实交付一致), tokens_in/out, cost, latency, **first_token_ms**, status(**含 `interrupted`**), created_at, **endpoint_id(→ai_model_endpoint)**, **call_data_class**, **coef_version**〔T93〕 —— **计费/配额事实源**；〔T27〕补 tenant_id/agent_id；〔T48〕补 kind/cost_pool：评测与采集调用必须与业务调用同表不同类，平台评测用 `tenant_id=0` 保留租户（不引入 NULL 破坏 RLS；RLS 策略需显式允许平台评测角色写 0）。Langfuse 经 OTel 平行采集，不作账（AI_DESIGN §10.1 分层） |
| **ai_session_events**（HM1） | id, **tenant_id, membership_id, session_id, seq**(会话内单调递增，UNIQUE(session_id,seq)), **kind 闭集 v1 10 种**(SESSION_START/USER_MESSAGE/ASSISTANT_MESSAGE/ASSISTANT_ATTEMPT/TOOL_CALL/TOOL_RESULT/SYSTEM_NOTE/SESSION_SUMMARY/SESSION_END/SESSION_FORK), payload jsonb, **data_class smallint**(行级密级——留存策略输入), trace_id —— **copilot 会话交互史 append-only 唯一事实源**（AI_HARNESS_MIGRATION_DESIGN §3.1）：LLM 历史 = 纯函数派生（`session_fold.derive_messages`），压缩 = SESSION_SUMMARY 遮蔽区间不删除，fork = 前缀继承（inherited 标记，seq 保持原值）；应用角色仅 INSERT/SELECT（权限级 append-only，与 ai_run_events 同款）；写入单一咽喉 SessionEventRecorder（check_contracts 断言无旁路）；三态 ff_session_event_log |
| **sys_credential**（HM8） | id, **tenant_id(NULL=平台行，SELECT 例外策略 credential_platform_read)**, name, value_secret, description —— 凭证引用模式（$ENV:/$REF:）的存表面：配置/日志面零明文、每次 resolve 不缓存（轮换即时生效）；UNIQUE(name, COALESCE(tenant_id,0))；静态加密升级路径保留（列名 value_secret） |
| tool_call_log | id, tenant_id, run_id, tool, **tool_version**, **effect_declared / effect_decided**(〔T30〕两列并记：注册表声明值 vs Gateway 实际判定值，用于查"参数级上调命中了多少次"，N4), **effect_source**(code/platform_mapped), on_behalf, **caller_tokens text[] 摘要**(判定入参，取证用), **data_class_max**, **taint_at_call**, **tainted_fields text[]**(〔T49〕本次写入/读取涉及的字段路径，供字段级污点继承), input_digest, result_digest, before/after jsonb, decided_by(人审时), plan_id, card_id, undone_at, **remediation_batch_id NULL**(批量补救时回填), created_at |
| domain_events | id, tenant_id, event_type, actor, actor_type, payload_ref jsonb, occurred_at, dispatched_at, attempts —— 〔T20〕**事务性 outbox**：业务写入与事件在同一事务落库，dispatcher 轮询 `dispatched_at IS NULL` 投递到 rules/ 与 AI 触发器，失败按 attempts 退避重试；消费方按 event id 幂等 |
| trigger_rule | tenant_id, event_type, agent_id, skill, enabled, filter jsonb, schedule |
| plan | id, tenant_id, agent_id, run_id, on_behalf, op, target_type, target_id, diff jsonb, reason, status(pending/accepted/modified/rejected/expired/stale/superseded/**blocked/executed/execution_failed**〔T59：与 AI_DESIGN §3.5〔AI51〕同步——blocked=执行前重判不通过；executed/execution_failed=accepted 后的执行终态，失败时通知 on_behalf 与创建人〕), **base_field_versions jsonb**(〔T21〕diff 涉及字段及依赖字段的版本快照), **taint / skill_version / model / content_manifest_ref**(〔T30〕AI_DESIGN §3.5〔AI30〕批量补救键), **confirmed_by bigint**(与 run.on_behalf 不同人时记 maker-checker，SoD 见 TOOLS §4.6), expires_at |
| card | id, tenant_id, agent_id, run_id, card_type(评估/建议/草稿/预警/情报/**建议卡-污点降级**), target_type/target_id, content jsonb, citations jsonb, status(running/pending/accepted/dismissed/failed/superseded/expired/**auto_applied/undone**), expires_at, **undo_deadline, undo_payload jsonb, applied_tool_call_ids bigint[]** |
| collision_request | id, **tenant_id(=group_tenant_id)**, requester_tenant_id, requester_opp_id, target_tenant_id, target_opp_id, project_name, tender_code, reason, urgent(bool), status(0待仲裁/1归申请方/2归原跟进方/3允许并存/4已撤回), arbiter_id, decision_note, sla_due_at, escalated_at, decided_at —— **在途唯一：同 (requester_opp_id, target_opp_id) 只允许一条 status∈(0待仲裁) 在途**〔T54〕；〔T53〕裁决=3允许并存时**两侧商机 `collision_status` 回 0**（无撞单标记）但保留 `collision_request_id` 链接与时间线留痕（并存是正常态不是异常态，不应永久挂"已裁决"标记） |
| **agent_memory** | 〔T30〕按 `AI_MEMORY_DESIGN.md` §4 全量重写（列 `anchor_refs jsonb`+`obj_principals text[]`+`acl_epoch`+`source_taint`+`data_class`+`trust_level`+`status`+`superseded_by`+`extractor jsonb`+`evidence jsonb`…）。v0.3 的 `(agent_id, scope_id, key, value_text, confidence, version)` 模型**废止**：按 agent_id 分区会造成同一对象同一知识多份互斥副本（N1/MM4），且缺权限锚点使"调岗后即读不到"无法实现 |
| ~~agent_memory_history~~ | **v0.4 删除**。改 `agent_memory` 上的视图 `v_agent_memory_history WHERE status IN (2,3)`（〔MM4〕）。理由：只追加模型天然保留每版证据与抽取器版本，可按 `evidence.run_id` 批量回滚；删除权只需处理一张表；保留空表会让迁移脚本继续建没人读的表 |
| **ai_skill** | **无 tenant_id（平台资产）**; `skill_id`, `version`, `domain`, `agents text[]`, `status(draft/candidate/gray/active/deprecated/retired/quarantined)`, `frontmatter jsonb`, `body_hash char(64)`, `body_ref(seaweedfs object)`, `refs jsonb`, **`constraints jsonb`**, `acceptance jsonb`, `eval_run_id`, **`model_binding jsonb`**, `author_user_id`, **`approved_by`**, **`gray_tenants bigint[]`**, `published_at`, `retired_at`, `superseded_by`, `quarantine_reason` —— PK `(skill_id, version)`；**`UNIQUE(skill_id) WHERE status='active'` 与 `UNIQUE(skill_id) WHERE status='gray'`**；P2 的租户自定义技能另建 `ai_tenant_skill`，不与平台资产混存。见 SKILLS §4〔S15〕 |
| **ai_skill_overlay** | id, tenant_id, skill_id, **overlay_schema_version**, base_version, patch jsonb(**只允许白名单键**：disable/max_effect↓/autonomy↓/tools.deny↑/tighten/context_vars/locale，SKILLS §8), state(**pending_confirm/effective/rejected/withdrawn/needs_reconfirm/suspended**), proposed_by, **confirmed_by**(≠ proposed_by，maker-checker), **rebased_to**, cooling_until, eval_run_id, gmt_create_time —— **同一 `(tenant_id, skill_id)` 只能有一个 `effective`**；新版本不兼容时停留上一兼容版本 + `needs_reconfirm`，不回落默认〔S16〕 |
| **ai_run_context**（header） | `id`, `run_id UNIQUE`, tenant_id, `skills jsonb`, **`assembler_sha`**, `prompt_tokens`, `dropped jsonb`, `taint`, **`l4_masked int`**, created_at —— 一次 run 一行；`agent_runs.content_manifest_ref` 指向本行〔T49〕 |
| **ai_run_context_item** | id, tenant_id, run_id, zone(Z0–Z8 含 Z2R/Z2D), ref_type/ref_id, content_hash, tokens, trust, data_class, truncated bool, seq —— 一条分区内容一行；按 `(run_id, zone, seq)` 可重放；用途：事故归因、Eval 复现、成本分区、**举证 L4 未进入任何 prompt**（合规） |
| **ai_principal** | id, tenant_id, token(`p:<kind>:<id>`), kind(t/r/d/m/o/c/g/s/**x**), ref_id(NULL for `p:x`), active, **epoch bigint** —— 主体令牌目录；`p:x` 是**租户内公开**的单例令牌（无 id），不得用于服务身份；闭包展开公式见 TOOLS §4.4〔D16〕。`epoch` 即 §2〔T29〕`acl_epoch` 的租户级计数器。权限变更 = 新纪元 + 后台重算 `obj_principals` |
| **ai_field_policy** | tenant_id, object_type, field_path, **visible_to text[]**, **projection**(mask/hidden/aggregate_only), **data_class**, override_reason, effective_from/to —— 〔T31〕字段级可见性的**唯一定义处**（N9+N14）。此前报价可见性在安全视图（T17）、Gateway 在 `protected_fields`、kb 在 `acl jsonb`、记忆在 `sensitivity` 各判一次；改为本表 + `data_class` 后四条链路读同一份 |
| **connector_credential** | id, tenant_id, connector_type(external_mcp/byok_llm/mail/crm_push), **server_key NULL**(external_mcp 必填), **subject_type(1 tenant / 2 membership / 3 agent / 4 system_proxy)**, **subject_id**, **cipher bytea**(AES-GCM，租户派生密钥), **hash char(64)**, mask varchar, scopes text[], **audience varchar**(token 只对谁有效，禁止 passthrough，D7), status(active/rotating/revoked/**quarantined**), created_by, rotated_at, revoked_at —— **UNIQUE NULLS NOT DISTINCT (tenant_id, connector_type, server_key, subject_type, subject_id)**〔T52：PG 默认 `NULLS DISTINCT` 下 NULL≠NULL，mail/byok 类凭证（server_key、subject_id 为 NULL）可无限重复插入，「成员级凭证按人吊销」〔T47〕会吊销一行另一行仍可用；PG15+ 语法，本项目基线 PG16 满足〕；成员级凭证按人吊销〔T47〕。见 TOOLS §5.3 |
| **ai_mcp_server** | server_key, tenant_id(NULL=平台预审), display_name, endpoint, transport(**仅 streamable_http；stdio 禁**, D11), protocol_revision('2026-07-28'), **fingerprint char(64)**(tools/list 规范化 SHA-256), **baseline_fingerprint**, pinned_version, trust_class, tool_allowlist text[], max_effect(**外部硬上限 CONFIRM_WRITE**，D24), egress_policy_ref, **behavior_canary_ref**, **last_canary_at**, status(candidate/enabled/**quarantined**/retired), consent_required bool, last_drift_at, notes |
| **ai_mcp_tenant_grant** | tenant_id, server_key, enabled_by, **consent_at, consent_record**(租户管理员显式确认留痕), scope_granted text[], per_tenant_credential_id(→ connector_credential), max_effect_override, effect_downgrade_only bool, daily_call_limit, status —— 理由（N6/D8）：外部 MCP 若平台一处接入即全租户可用，等于把某一租户的凭证与配额卖给所有租户；两段式（平台预审 + 租户授权）是 MCP 安全最佳实践的 per-client consent 要求 |
| **ai_tool_spec** | tenant_id(NULL=平台), tool_name, version, effect, **effect_source**, effect_policy jsonb(参数级上调规则), data_reads_to/data_writes_to text[], scopes text[], trust_class, field_policies jsonb, idempotency(bool/由 Gateway 生成), concurrency, timeout_ms, queue_class, max_result_bytes, audit jsonb —— 〔T32〕注册表的**落库形态**（此前只存在于代码常量，无法灰度/回滚/审计，N22） |
| kb_space / kb_document / kb_chunk | 〔T30〕按 `AI_KB_DESIGN.md` §4 重写。`kb_space`(id, tenant_id, name, source_kind, default_acl, owner_mid, review_mode, status, created_at)；`kb_document`(tenant_id, **source_kind**, doc_id, doc_version, title, heading_path[], state(**八态**：draft/proposed/rejected/active/superseded/retired/quarantined/**invalidated**〔T52：K19 定案补入——源审批记录删除/封存时派生先例置 invalidated（源失效归因），v0.6 的「七态」漏了该态，与 KB §3.3/§3.4/§5.2 正文不一致〕), **source_trust**, obj_principals text[], data_class, valid_from/to, review_due, reviewed_by/at, batch_id, content_hash, object_ref(→ sys_file.id))；`kb_chunk`(tenant_id, doc_id, doc_version, chunk_id, seq, content, heading_path[], **block_kind**, **table_struct jsonb**, page_from/page_to, embedding, tsv, obj_principals, **source_trust**, data_class)。**`kb_chunk.acl jsonb{roles,dept_paths,obj_ref}` 废止** → 统一 `obj_principals text[]`（与 §2 T29、ai_field_policy 同一套令牌，K7）。`source_trust` 逐 chunk 存储（K16），用于污点按实际引用传播；`doc_version` 进主键理由（N15）：不带版本则文档更新后旧答案长期存在且无法归因 |
| **embedding profile**〔T94〕 | `kb_document`/`kb_chunk` 增加 `embed_profile`（= `endpoint_id` + `dim` + `model_version`）；检索强制同 profile，跨 profile 命中丢弃并计数；换代走影子列双写 + 影子索引（OPS〔O57〕），旧 profile 保留 30 天后清理 |
| kb_search_log | tenant_id, mid, run_id, query_hash, filters jsonb, hits jsonb, returned jsonb, **dropped_unauth int**(权限陈旧告警，K7), **caller_token_fingerprint**(缓存键同源，K13), tokens, latency_ms, created_at —— 表名统一为 `kb_search_log`（废止 `kb_qa_log`，K18）；FORCE RLS + 按 OPS 留存口径保留 |
| notification | id, tenant_id, user_id, type, title, payload jsonb, source_tenant_id, digest_key(同类合并/降噪), read_at, created_at（channel 预留列） |
| agent_quota | tenant_id, period, token_limit, token_used, status（联动 OPS 计费）—— **PK(tenant_id, period)**〔T54〕；〔R42〕**实时计数在 Valkey**（`INCRBY quota:{tenant}:{period}`，调用前预检、硬上限拦截），每 5 分钟与 llm_calls 汇总对账回写本表；DB 行只作结算快照 |
| **plan / plan_feature / plan_quota / tenant_plan** | plan(id, code, name, price_monthly, price_yearly)；plan_feature(plan_id, feature_key, enabled)；plan_quota(plan_id, quota_key, limit_value)；tenant_plan(tenant_id, plan_id, effective_from, billing_mode) —— 〔T52：OPS §3.1 定义却未入本表，违反「§6 是表结构唯一事实源」的自我声明；现收编，语义见 OPS §3.1〕 |
| **sys_feature_flag** | tenant_id(NULL=平台级), flag_key, enabled, whitelist text[], updated_by, updated_at —— 〔T52：OPS §1.3 使用（gray 灰度、AI 开关）但未在本表定义；FORCE RLS，平台级行 tenant_id NULL〕 |
| **egress_log** | ts, tenant_id, run_id, agent, tool, target_host, resolved_ip, decision, bytes, status —— 〔T52：OPS §6.1 出站留痕表收编；按日分区保留 180 天（OPS §6.2），非业务数据不入 RLS 白名单（平台安全设施，运营只读）〕 |
| **sys_file** | id, tenant_id, bucket, object_key, size, mime, sha256, uploader_mid, created_at —— 〔T52：§4.7 引用但从未定义；附件统一登记表，SeaweedFS 对象的 PG 侧索引〕 |
| rule_job_log | id, tenant_id, rule_code, target_type, target_id, action, result, error, created_at（rules/ 执行留痕，供「为什么被回收/为什么自动推进」追溯） |
| **ai_eval_gate** | id, env(dev/staging/prod), gate(G1..G4), verdict(pass/fail/waived), case_set_sha, grader_sha, baseline_ref, subject_skill_versions jsonb, model_routes jsonb, **envelope jsonb**(完整 run_envelope：seed/clock/assembler_sha/tool_specs_fingerprint/prompt_versions/shadow_tenant), **case_count int**, **redteam_hits int**, failures jsonb, **waiver_id**(双人签署，含失效期), **langfuse_url**, langfuse_ingested_at, created_at —— 〔T41/T48〕门禁结论的**唯一可举证记录**；trace 明细在 ClickHouse 有 TTL，本表永久保留 |
| **ai_eval_baseline** | id, name, version, approved_by(≠提交人), approved_at, case_ids jsonb, thresholds jsonb, artifact_ref(仓库路径 + blob sha), retired_at —— 〔T42〕「已通过集合」的定义与批准人；比较策略（required-pass / no-regression）在此声明 |
| **ai_eval_metric_daily** | day, env, tenant_id?, agent_id, skill_id@version, model, score_name, score_data_type, n, mean/p50/p95, gate_pass_rate, redteam_hits, cost_eval折算, judge_kappa —— 〔T43〕从 Metrics API/blob export 每日落库的**聚合副本**，90 天后仍可举证，并作为对租户报表的唯一数据源 |
| **ai_eval_case_ref** | case_id, git_path, git_blob_sha, dataset_name, langfuse_dataset_item_id?, risk(safety/quality/experience/cost), tier(G1..G4), data_class_max, shadow_only(bool), harvested_from(queue_id/trace_id) —— 〔T44〕用例的双源索引：正文只在 Git，本表存映射与来源，供一致性 lint 与反例回灌去重 |
| **ai_eval_annotation** | id, tenant_id?(平台标注可为 0), run_id, langfuse_trace_id, queue_id, label, score, annotator, data_class_max, created_at —— 〔T48〕人工标注的 PG 副本；与 Langfuse Annotation Queue 双写，**结论以本表为准**；未授权租户不入表（EVAL §8.2） |
| **ai_kill_switch_state** | tenant_id, scope(agent/skill/connector/memory_key/tool), scope_ref, status(on/**tripped**), tripped_by, tripped_at, reason, auto_remediate_batch_id, restored_at, restored_by —— 〔T33〕判点在 M0 下发前 + Gateway 步骤 0 两处（AI_DESIGN §4.2〔AI31〕）；必须有表，否则"紧急止血"只能靠改配置热重载 |
| **ai_remediation_batch** | id, tenant_id, trigger_ref(kill_switch/quarantine/incident), key jsonb(`{agent, skill_version, model, time_from/to, tenant}`), matched_runs int, planned_actions jsonb(dry_run 预览), status(dry_run/approved/executing/done/rolled_back), approved_by(≠ created_by), executed_at, tenant_notified_at —— 〔T33〕理由（N7）：v0.3 的事后处置只有单条 undo（72h 窗口）。窗口一过，被投毒的写入没有任何批量收敛手段 |

> 〔T76〕**Mem0 影子 schema `ai_mem0` 不纳入迁移**：它由 `mem0ai` 在独立 schema 内自建表，属于可丢弃投影（MEMORY §4.10〔MM36〕）。本表（§6）不列其内部列；部署与迁移只保证：①独立 DB role `ai_mem0_rw` 仅对该 schema 有 DML；②`ai_mem0.*` 表由迁移后置脚本注入 `tenant_id` 生成列 + FORCE RLS（策略读 `payload->>'tenant_id'`）；③`DROP SCHEMA ai_mem0 CASCADE` + 重建 CLI 是唯一回退路径。原因（N124）：TECH 声明自己是表结构唯一事实源，却不提影子 schema 的存在，实现方会把它当“未登记的主表”或反向要求它进 Alembic——两者都会把可丢弃投影升级成第二账本。

### 6.x CC1–CC20 新增表与迁移索引（2026-12-13，`AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN.md`）

| 表 | 语义 | 迁移 |
|---|---|---|
| `ai_task_plan` / `ai_task_plan_step` | CC6 任务计划（只读探索产出；批准后创建执行 run）与步骤 Todo 投影 | `dd2b3c4d5e6f` |
| `ai_session_index` | CC9 会话列表/搜索/标题投影（`ai_session_events` 的只读投影，可全量重建） | `cc1a2b3c4d5e` |
| `ai_hook_config` | CC13 租户 Hook 启用覆盖（只启用平台已注册函数） | `ee3c4d5e6f70` |
| `ai_package` / `ai_package_version` / `ai_package_install` | CC12 声明式技能包（manifest/HMAC 签名/版本/安装） | `ff4d5e6f7081` |
| `ai_mcp_agent_grant` | CC14 MCP per-agent 授权（缺失即拒绝） | `aa5e6f708192` |
| `ai_managed_config` | CC19 托管配置签名快照（scope/version/payload/signature/etag/active） | `bb6f708192a3` |
| `ai_agent_task` / `ai_agent_task_event` | CC16 Agent 任务板（幂等入队/租约/fencing/失败重投/独立事件账本） | `cc6e708192a3` |
| `ai_skill_draft`（扩列） | CC17 来源字段 `source_kind` / `trace_run_id`（intent=create） | `dd7f809203b4` |
| `ai_session_events`（索引修正） | 唯一键补 `tenant_id`：跨租户同名 `session_id` 不再互撞 | `ee8a91b3c5d7` |

约定：新增表一律 FORCE RLS + 应用角色仅授必要 DML（不授 DELETE 的表见各自迁移）；所有迁移在 `migrations/env.py` 导入 ORM 以纳入元数据校验；`ai_skill_draft` 由 `ai/evolution/drafts.py` 注册。

各表约定：
- 〔T18〕**撤销（PRD §5.7.1，〔R28〕）**：L1 自动执行时，在同一事务内写入：
  - tool_call_log（before/after）；
  - card(status=auto_applied, undo_deadline = now + 租户撤销窗口〔默认 72h〕, undo_payload = 回滚指令, applied_tool_call_ids)。
- 撤销执行流程：
  1. 校验 now < undo_deadline。
  2. 校验每个目标字段的当前 version 仍等于 after 时的 version，即没有后续人工修改或下游变更；否则返回 `UNDO.CONFLICT`。
  3. 按 undo_payload 回滚：新建类 → 软删进回收站；更新类 → 写回 before 值，并新增一条变更记录。
  4. card→undone，并在 tool_call_log.undone_at 记录时间。
  5. 写审计，作为 Eval 负反馈事件。
- 〔T21〕**Plan stale 字段级判定（〔R29〕）**：
  - 生成 Plan 时记录 diff 涉及字段（含依赖字段，如 estimate_amount → win_rate）的版本。
  - 字段级版本由 `crm_status_history` 或字段版本 map 提供。
  - 执行前逐字段比对；只有涉及字段变化才判 stale，并返回 `PLAN.STALE_FIELDS` + 变化字段列表。
- 〔T25/T59〕**plan.op 一期枚举（16 项，PRD §5.7.3）**：record.create / record.update / lead.establish / comment.create / task.recordOutcome / approval.submit / approval.withdraw / suggestion.decide / task.create / mail.draft / stage.advance / bid_request.submit / report.submit / collision.apply / **config.write〔T59：A9 配置变更，PRD R71 定案为 CONFIRM_WRITE〕** / **bid_doc.finalize〔T59：标书分册定稿，AI_DESIGN §3.3 已列 CW 但 v0.6 枚举漏配〕**。
- **collision_request** 归属集团账户租户，因为仲裁人在集团侧。两侧商机通过 opp.collision_request_id 关联，申请方与被申请方都只能看到投影字段。
  - 裁决由仲裁人人工作出（FORBIDDEN 不授予 AI）。裁决「归原跟进方」时，由 rules/ 将申请方商机置 `end_type=3, close_reason_code=关闭-撞单裁决`（〔R36〕）。
  - 超过 sla_due_at 未裁决时自动升级（escalated_at），urgent 单 SLA 减半。
- 〔T34〕**治理列的写入路径与一致性**：
  - `obj_principals` 与 `acl_epoch` 由**同一个 outbox 消费者**在同一事务内重算（成员/角色/部门/负责人变更四类事件）。分两个消费者会造成"令牌已变、纪元未变"或反之的中间态。
  - 重算作业按租户分片，`UPDATE ... SET acl_epoch = :new_epoch, obj_principals = ... WHERE acl_epoch < :new_epoch`，分批提交；单批 ≤5k 行以避免长事务。
  - 回填未完成期间，Gateway 步骤 2 对 `acl_epoch < 当前纪元` 的行**走实时判定**而不是信预过滤列（TOOLS §4.4 陈旧规则）。这就是为什么预过滤列可以滞后但判定不能滞后。
  - 理由（N9+N14）：v0.3 完全没有权限随动的落库形态，只有 TECH §7 一句"缓存按 perm_version 失效"。没有 `acl_epoch` 计数器，"缓存失效"就没有失效依据。
- 〔T35〕**密级与污点是两个维度，不可合并成一列**：`data_class` 说"这行有多敏感"（决定掩码与能否进 prompt），`taint` 说"这行内容是谁写的、可不可信"（决定 Effect 上限）。一行 L1 的公开招标公告可以是 `taint=3`；一行 L4 的病历式资质信息可以是 `taint=0`。合并的结果是要么公开信息被过度降级、要么敏感信息被当成可信内容注入。
- 〔T36〕**`ai_field_policy` 与 `v_crm_*_visible` 视图的关系**：视图（〔T17〕）是**性能与兜底**层，本表是**定义**层。一期用视图硬编码实现本表的口径（迁移成本低、可 RLS），二期把视图改为由本表生成（DDL 生成器 + 变更走 Plan 人确认）。约束：任何投影逻辑只允许出现在这两处，且必须能由本表描述；出现第三种投影即视为 N14 复发。

---


**第八轮新增：平台安全基线相关表（权威规格在 `AI_SECURITY_DESIGN.md` §3–§8，本节只定列规范，〔T77〕–〔T85〕）**

| 表 | 关键列 | 说明 |
|---|---|---|
| `auth_factor` | id, membership_id, kind(totp/passkey/sms_recovery), credential_cipher, verified_at, last_used, status(active/revoked), revoked_reason | MFA 因子仓库；恢复码为 10 个一次性 hash，用一次即失效（SECURITY §3.1） |
| `auth_session` / `auth_device` | sid, user_id, tenant_id, device_id, factor_level(1\|2), ip_class, created_at, last_seen, expires_at, revoked_at / 设备公钥指纹、绑定动作范围 | **因子等级进 JWT（`fid`）但不进权限判定**：等级只决定"能不能做审批类动作"，与〔R44〕四层交集正交；换绑 MFA/改密/被禁用 → 全量会话下线（N127） |
| `ai_source_admission` | tenant_id, agent_id, source_kind(feishu_chat/dm/github_issue/github_pr/github_comment/ci/rule/schedule), scope_ref, cell(listed_unmentioned/unlisted_mentioned/unlisted_unmentioned), strength(explicit/inferred/not_admitted), policy_version, effective_from, updated_by(≠确认人) | 触发强度的**唯一判定来源**，确定性表不是提示词；整表随 Policy 版本化，收紧不回溯在途工单但 resume 前必重校验（〔D37〕，N140） |
| `ai_observed_action` | id, tenant_id, run_id, agent_id, skill_id@version, intended_effect, intended_tool, intended_args_digest, would_require_plan, matched_rule, observed_at | `observe` 影子档的零副作用记录；对比报告与 G4 前置的证据源（N140） |
| `labeling_waiver` | id, tenant_id, artifact_type, contract_ref, legal_approved_by(≠applied_by), applied_by, effective_from/to, status(applied/revoked), revoked_at | 显式标识豁免；无有效记录 ⇒ 导出必须加标识（SECURITY §5.4，N130） |
| `key_registry` | id, purpose(db-field/object-storage/jwt-sign/eval-sandbox/backup/blind-index), owner_role, created_at, rotate_before, last_rotated, escrow_ceremony_id, parent_key_id, status | **无 owner 的 key 不允许存在**（CI lint 阻断部署）；派生关系落 `parent_key_id`（N133） |
| `sys_audit_anchor` | date, table_name, root_hash, prev_anchor_hash, signed_by_key(purpose=audit-anchor), signature, published_at, published_to | 审计哈希链的日锚点；锚点签名密钥与审计写入密钥分离、异地留存（N134） |
| `data_egress_event` | ts, tenant_id, actor, action(export/download/email/connector_push/clipboard), object_type, object_ref, rows, cols_digest, data_class_max, labeling_applied(bool), waiver_id?, dest, size | 出域动作集合化；`labeling_applied` 是 §8.1 的举证字段，L4 出现即 P0 告警（N129） |
| `security_event` | id, level(SEC-P0/P1/P2), kind(intrusion/cred_leak/enum/scan_hit/vuln/disclosure), affected_scope, detected_by(n8n? 实为 规则/扫描/外部报告/租户), opened_at, classified_at, customer_notified_at?, regulator_notified_at?, notice_ref, closed_at, remediation_ref | 安全事件与通知时限台账；与 AI 事件（OPS §7.1）**并行触发、分别计时**（N135） |
| `decision_model_registry` | id, weight_repo, revision(必钉), sha256, license, **base_license**, **license_evidence**, serving(**vllm / sglang / kev-serve(备选) / anyjev**——〔T111〕第十四轮更正：SGLang 上游已原生承载 kev 指针头（`srt/entrypoints/systemone/{protocol,kev,joint_schema,serving}.py`，commit `ce66b3a`，2026-10-22，v0.5.21+），vLLM 不承载该架构；**撤销第十轮"SGLang 全线移除"**，选路判据见 §1.2「推理载体选择」〔T112〕), systemone_adapter(native/joint_schema/kev_head/anyjev_shift), endpoint, questions_schema jsonb, max_state_tokens, state_policy, thresholds jsonb(按 端点+载体+适配器 三元组), calibrated(bool), order_stability_pct, null_sensitivity_pct, allowed_routes[], data_class_max, tenant_scope, verified_by, verified_at
| **ai_model_endpoint**〔T90〕 | `endpoint_id`(PK), tier(local/cloud-masked/cloud), base_url_ref, license, weight_repo, weight_revision(必钉), weight_sha256, **ctx_window**(NOT NULL，CAC 预算基数的唯一来源), out_max, streaming, tool_calling, structured_json, thinking(none/adaptive/always), max_concurrency, first_token_p95_ms, coef_version, kind(chat/embed/rerank/asr/vlm/decision/ocr), data_class_max, byok, credential_id?, thresholds jsonb, status(candidate/active/retired), owner_role, verified_at | **模型能力注册表 = 唯一事实源**（权威语义在 AI_DESIGN §8.4）。约束：`model_routes.yaml` 只能引用 `endpoint_id`；CI lint 断言 `requires ⊆ capabilities`、`thinking=adaptive/always` 禁入 `interactive`、许可证命中 §1.2 选型总表、`byok=true` 必须有 `credential_id`、`status≠active` 不得被引用（N161/N162/N172） |
| **ai_route_change**〔T92〕 | id, change_kind(route_table / endpoint / coef_table / embedding_profile / byok_grant), before_ref, after_ref, actor, approver(≠actor), ttl?, reason, gate_result_id(→`ai_eval_gate`), baseline_action(reused / rebuilt / reapproved), effective_at, rolled_back_at | 模型侧四类变更的留痕表，是 G1/G3 门禁与 §6.2 披露清单一致性核对的输入（EVAL〔E50〕、OPS〔O53〕、N164） |
| `sys_file` 扩展列 | + `scan_status(pending/clean/infected/error)`, `scan_at`, `magic_type`, `declared_type`, `archive_entries`, `decompressed_bytes`, `quarantined(bool)` | 上传统一闸门的落库形态，**全部入口共用**（此前只有 KB 链路有扫描，N129） |
| `sys_audit_log` 扩展列（〔T86〕`crm_audit` 为 v0.4 已废止别名，N85/E28/N146） | + `prev_hash`, `row_hash`, `seq`（`tool_call_log` 同套列；两表各自成链） | 哈希链 + 单调序；应用 DB 角色只有 `INSERT/SELECT`（无 UPDATE/DELETE），由 GRANT 强制而非代码约定（N134） |
## 7. API 规范

- 前缀 `/api/v1`。
- 〔T4〕**认证与租户上下文**：
  - `Authorization: Bearer <JWT>`：JWT **只含 sub(user_id)/sid(会话)/exp**，有效期 15 分钟，配 refresh token。
  - **角色不进 JWT**：每个请求按 (user_id, X-Tenant-Id) 解析 membership 与角色，结果缓存在 Valkey，key 带 `acl_epoch`（〔T40〕术语统一：v0.3 此处写作 `perm_version`，与 TOOLS §4.4 / §2〔T29〕同名机制两个叫法，N1）；角色/管辖/离职变更时 `acl_epoch`+1，缓存立即失效。〔T57〕**口径澄清（N72）**：`acl_epoch+1` 在权限变更的**业务事务内同步执行**（保证「变更提交即可见」，无越权窗口）；上文的 outbox 消费者只**异步重算 `obj_principals`** 物化列（允许秒级滞后，由 Gateway 实时复核兜底）——两者是同一纪元的「递增」与「按新纪元重算」两步，不冲突。v0.2 把 memberships/roles 写进 JWT，权限回收要等 token 过期才生效，离职员工最长还能操作一个 token 周期。
  - 〔T40〕解析 membership 的**同一处**产出 `caller_tokens text[]`（该成员的主体令牌闭包：`p:t:<tenant>`、`p:m:<membership>`、`p:x`（租户内公开）、其所属 `p:r:<role>`×N、`p:d:<dept>` 路径集、`p:g:<group>`（仅集团成员）、`p:o:<membership>`/`p:c:<membership>`（本人作为负责人/协作者）、`p:s:<sid>`（审批范围）），一次请求内只算一次，随 TaskCard/Gateway 判定与所有检索 SQL 透传。**闭包在服务端算，客户端不可传入**——这是 §2〔T29〕预过滤列与 D5 判定链的唯一入参来源（N6）。**服务身份（`system_proxy`）不自动获得 `p:x`**，只取规则声明的令牌（〔T45〕；v0.5 的 `p:x:<kind>` 写法废止，`p:x` 不得带 id）。
  - **`X-Tenant-Id` 必填**：缺失返回 400 `TENANT.REQUIRED`，非成员返回 403 `TENANT.NOT_MEMBER`。v0.2 的"缺失用默认租户"会在多租户用户误操作时把数据写进错误租户。
  - 服务端每个请求在事务内 `SET LOCAL app.tenant_id`（§2）。
- 资源命名：`/leads /customers /opportunities /contracts /approvals /tasks /cards /plans /kb …`。
  - 筛选 `?scene=`（沿基线开源方案的场景语义）。
  - 分页 `page/page_size`，响应 `{code, data, total}`。
- 错误码为 `code` 字符串，例如：
  - `APPROVAL.STALE`、`QUOTA.EXHAUSTED`、`PERM.DENIED`+reason——**拒绝必须带 reason 回给调用方/模型**。
  - 〔T21〕`PLAN.STALE_FIELDS`（附变化字段）。
  - 〔T18〕`UNDO.CONFLICT`（附后续变更说明）、`UNDO.EXPIRED`。
- 写接口幂等：`X-Idempotency-Key` 头。
- 〔T14〕**离线同步**（APP，PRD §6）：
  - 离线写入在本地排队，每条带 idempotency key 与 base version，联网后按序回放。
  - 版本冲突返回 409 `SYNC.CONFLICT` + 服务端当前值，由客户端提示用户选择覆盖或放弃；不做静默合并。
  - 离线仅允许跟进记录、拜访签到、任务完成三类写入。
- 〔T13〕**WebSocket**（`/ws`）：
  - 连接鉴权后按 membership 订阅 Valkey 频道 `ws:{tenant_id}:{user_id}`；多 api 实例经 Valkey pub/sub 扇出。
  - 每个事件带单调 `event_id`；客户端重连携带 `last_event_id`，服务端从 Valkey Stream（保留 24h）补发；超出保留期时客户端全量刷新。
  - 事件类型：`card.pending`、`card.auto_applied`、`approval.todo`、`notification.new`、`lead.assigned`、`quota.warning`、〔T37〕**`ai.run.status`**(queued/running/done/failed/**suspended_by_kill_switch**)、**`ai.stream.delta`**(run_id, seq, text，流式会话文本增量)、**`ai.tool.progress`**(run_id, tool, stage, done/total，长任务进度)、**`ai.remediation.progress`**(batch_id, matched/executed/failed)、`kb.review.pending`(待审区有新文档，K1)。
  - 事件带 `source_tenant_id`（跨租户标注）。
- 〔T37〕**AI 响应形态分层（三档，TOOLS §8）**——同一 run 只属于一档，端上按档选择 UI：

  | 档 | queue_class | 端上形态 | 服务端口径 |
  |---|---|---|---|
  | 流式会话 | `interactive` | A8/问一问打字机，首字 ≤3s | `POST /ai/asks` 建 run + WS `ai.stream.delta`；**不用 HTTP 长连接承载 SSE**（经 nginx 与 APP 侧网络库时 SSE 断连率高，WS 已有 `last_event_id` 补发机制可复用） |
  | 同步短任务 | `standard` | 转圈 ≤5min，返回结果卡片 | `POST /ai/runs` 201 + 轮询/WS `ai.run.status`；超时即转异步而非 500 |
  | 异步长任务 | `batch` | "已排期"卡片 + 进度条 | `POST /ai/runs` 202 返回 `run_id`；**必须返回 run_id 而不是等结果**（N11）；`ai.tool.progress` 汇报，可取消 `POST /ai/runs/{id}/cancel` |

  - **断线恢复**：`GET /ai/runs/{id}` 返回当前状态、已产出内容、`last_event_id`；端上重连用同一 run_id 续，不重跑（重跑会产生第二份写入与双份成本）。
  - 理由（N11）：v0.3 只有"超时 8 分钟 + WS 推卡片"，等价于把所有 AI 交互当作同步请求。扫 200 条标讯这种任务在 8 分钟档必然超时，超时后客户端不知道该重试还是等待，用户就重复点击、成本翻倍。
- 〔T38〕**fail-closed 错误码命名空间**（与 TOOLS §4.5 一一对应，端上据此决定"能不能重试"）：`AUTHZ.NO_PRINCIPAL`（不可重试）、`AUTHZ.OBJ_DENIED`（不可重试）、`AUTHZ.FIELD_MASKED`（降级返回，非错误）、`AUTHZ.STALE_EPOCH`（可重试一次）、`EFFECT.TAINT_COMPRESSED`（降级为建议卡，非错误）、`KILL.RUNNING`（不可重试，附恢复预期）、`SKILL.QUARANTINED`、`CONNECTOR.DRIFT_QUARANTINED`、`KB.DROPPED_UNAUTH`（提示"部分内容因权限变更未显示"）、`QUOTA.EXCEEDED`。
- **CRM MCP Server（对外，P2）**：〔T39〕本文不再展开，规范见 `AI_TOOLS_MCP_DESIGN.md` §12（OAuth 2.1 + 动态客户端注册已废弃 → 预注册、scope 最小化、READ 优先、写操作只能产出 Plan 并经 `InputRequiredResult` + 双通道确认、强制 `outputSchema`、`_meta` 合规标识、令牌吊销与 `audience` 校验）。**一期不实现但表结构先留位**：`sys_oauth_client`（client_id/redirect_uri 精确匹配/consent 记录/scopes/audience/status）与 `mcp_call_log`（沿用 tool_call_log 列 + client_id + external_subject）在 W3 建表，避免 P2 上线时才发现没有留痕表。
  - **2026-12-12 落库（W3 T39 最小只读子集提前，迁移源 ai-knowledge-base v2 的 MCP Server 思路）**：两表已建（迁移 `a3b5c7d9e1f3`）——`sys_oauth_client`（id/client_id uq/client_secret_hash=sha256(token)/name/subject_user_id/scopes text[]/status active|revoked/rate_limit_per_min/reviewer_id/revoked_at/gmt_create_time；**无 tenant_id 列 → 平台账账不进 RLS**，token 按 hash 全局定位）与 `mcp_call_log`（tenant_id/client_id/tool/args_digest/args_query/refused/result_hits/data_class_max/latency_ms/error/gmt_create_time；**带 tenant_id → FORCE RLS**）。网关 = `api/mcp_gateway.py` 挂载于 `/api/v1/mcp-server/mcp`（Streamable HTTP，SDK 2.3；`NOVA_MCP_SERVER_ENABLED` 默认关），只读三工具 kb_search/kb_get/kb_stats（scope 闭集 `kb.read`、`data_class_max=2` 不返回 L3/L4、权限过滤复刻 kb.search 召回语义、限速 (tenant,client,分钟)、逐调用留痕、禁 token passthrough）；client 签发/吊销管理面 `/api/v1/mcp-server/clients`（tenant_admin）。OAuth 2.1 全量 AS 与 crm.* scope 仍留 W3 全量。

---

## 8. 跨租户三通道实现要点（〔T28〕〔R12〕）

> v0.2 写"两通道"，漏了集团查重。PRD §3 明确跨租户只有三个通道：集团视图、审批投影、集团查重，三者之外一律不可跨租户。

0. **通道 0：跨租户读写的基础机制（〔T51〕，三通道共用地基）**：
   - RLS 之下，跨租户写入（集团审批人写发起租户的 `approval_task`、双侧审计）没有天然通道——会话上下文 `app.tenant_id` = 集团租户，`tenant_isolation` 策略的 USING/WITH CHECK 会拒绝。**禁止**用 BYPASSRLS 或放宽策略解决。
   - 一律经 **`SECURITY DEFINER` 写入函数**（owner = 专用高权角色 `novacrm_cross_tenant_writer`，**函数头固定 `SET search_path = pg_catalog, public`** 防 search_path 劫持）：函数内校验 `sys_group_role` + `sys_group_member_scope` 包含目标租户 → `SET LOCAL app.tenant_id = 目标租户` → 写入 → 在发起租户与集团租户**两个上下文各插一条 `sys_audit_log`**（同一事务内两次 `SET LOCAL` 切换）。
   - 跨租户**读**（collision_request 投影、审批单只读投影）走 `security_invoker = true` 的投影视图 + 显式 `WHERE` 过滤（`approver_scope` / `requester/target_tenant_id` 白名单），查询角色只授视图。
   - 原因（N70）：v0.6 写了「集团审批人写 approval_task」但没写怎么写进去。实现者最省事的解法就是给服务角色 BYPASSRLS——那会把三通道治理整体旁路；与其让每个通道各自发明例外，不如一条基础机制管住全部例外。

1. **集团视图（只读聚合）**：
   - 专用 DB 角色 `novacrm_group_reader`，只授予**安全视图**的 SELECT（报价走 `v_crm_quote_visible`，敏感字段只出 mask），基表不授权。
   - 〔T50〕**安全视图的执行语义（定案）**：视图为 **owner-definer 模式**（PG 默认，即**不**设 `security_invoker`）——视图 owner 为专用角色 `novacrm_view_owner`（持有基表 SELECT），查询角色只持有视图 SELECT，**租户过滤写在视图 `WHERE` 子句里**（`tenant_id = ANY(string_to_array(current_setting('app.tenant_ids', true), ',')::bigint[])`），敏感列在 SELECT 清单里 mask。原因（N69）：`group_reader` 对基表无 SELECT 权限时，下方 RLS 策略**永远不会被评估**（ACL 检查先于 RLS），是死代码；若改为给基表授权 + `security_invoker`，则 POLICY 只过滤行不过滤列，mask 与视图白名单全部失效。owner-definer 视图 + 视图内 WHERE 是「基表不授权 + 列级 mask」同时成立的唯一形态（与 §4.4 `v_crm_quote_visible` 同模式）。
   - 策略（〔T50〕**定位修正：纵深防御，非常规路径**）：
     ```sql
     -- group_view POLICY 仅在「基表被显式授权」的场景评估（当前设计不授权基表，属储备）；
     -- 常规路径不依赖它，避免把死代码当防线。
     CREATE POLICY group_view ON crm_opportunity FOR SELECT TO novacrm_group_reader
       USING (tenant_id = ANY (string_to_array(current_setting('app.tenant_ids', true), ',')::bigint[]));
     ```
   - `app.tenant_ids` **只由服务端计算**：sys_tenant_relation ∩ 当前集团成员的 sys_group_member_scope。任何请求参数都不能传入或扩大该集合；`current_setting` 缺省返回 NULL → `ANY(NULL)` 为假 → **fail-closed**。
   - **每次请求强制写跨租户审计**（who/tenants/scope）；导出必审计。
2. **跨租户审批投影**：
   - `approval_instance` 只读投影 API：按 `approver_scope` 白名单出列，附件默认禁止下载。
   - 集团审批人写 `approval_task` 时的权限校验 = `sys_group_role` + `sys_group_member_scope` 包含发起租户。
3. **集团查重（撞单检测）**：
   - `SECURITY DEFINER` 函数 `group_dedup(project_name_norm text, tender_code text)`（**`SET search_path = pg_catalog, public`，〔T51〕与通道 0 同一强制规范**），返回 `{hit bool, tenant_name, project_name_mask, stage_name}`。
   - 函数内部由 `current_setting('app.tenant_id')` 反查所属集团，只在同集团子公司间比对。调用方不能指定集团或租户。
   - 返回最小必要信息，不含金额、客户、负责人。
   - 每次命中在双侧租户各写一条审计。
   - 命中后申请方可发起 collision_request（§6）。

---

## 9. 双端方案（APP 为主场，双端 1:1）

- **Monorepo**：pnpm + Turborepo，包含：
  - `apps/web`（React 19 + Vite + shadcn/ui + TanStack Query + Zustand）
  - `apps/mobile`
  - `packages/api-client`（OpenAPI 生成）
  - `packages/shared`（类型/常量/业务规则）
- **APP 选型**：**React Native（首选，PRD §11-6）**。
  - 与 web 同为 React/TS，API client/hooks/业务规则可直接共享，这是 1:1 双端工作量的关键杠杆；生态成熟。
  - 备选 Flutter（性能好，但逻辑层要重写）；不推荐 uni-app（Vue 系，与 React 栈割裂）。
  - 技术 spike 在波次 1 首两周完成并回填本文档。
- 〔R6〕**"1:1" 指功能可达，不等于交互对等**。以下页面 APP 端只读或简化：批量导入、标书分册/版本对比、审批流设计器、字段/阶段配置、报表大屏、目标分解树、三库维护。APP 端使用 `packages/shared` 的同一业务规则，只替换展示组件。
- 设备能力（〔T69〕库级选型见 §1.2）：
  - 定位：高德/腾讯 SDK 属**商业例外**（测绘资质），替换评估为 MapLibre + 合规瓦片；后台定位用开源 RN 插件（W1 spike 验证保活/耗电/国产 ROM）。
  - 导航/本地存储/通知：React Navigation + MMKV + Notifee（均开源）。
  - 推送：APNs + 安卓厂商通道（**商业例外**，iOS 无替代）；Android 可选 ntfy 自托管。
  - 拍照/语音：系统相机；语音经 FunASR 自托管（默认）或云 ASR（例外）。
- 离线：见 §7〔T14〕。
- 移动 H5 不做交付端（PRD §6）。

---

## 10. hxss 数据迁移映射（种子/存量）

| hxss 来源 | → NovaCRM |
|---|---|
| wk_crm_customer + wj_customer（双模型） | crm_customer（wj 骨架 + 基线开源方案运营字段；ro/rw → collaborator 表） |
| wk_crm_leads + wj_crm_lead + crm_hx_domestic/foreign_leads | crm_lead（channel 区分来源；国内外用 region/intl 字段） |
| wk_crm_business + crm_project_basic + crm_project_tendering_info | crm_opportunity + crm_tendering_info（一等字段按 §4.3；is_end → end_type 映射） |
| crm_project_bid_ledger / collection_record / follow_record | crm_bid_ledger / crm_receivables* / crm_opp_follow |
| wk_crm_examine/step/record + crm_project_examine_log | approval_flow/node/instance/task（历史记录只迁 instance+log 归档） |
| wk_crm_contract.check_status(0–8) | 〔T9〕拆为 lifecycle_status + check_status（映射表随迁移脚本维护） |
| wk_crm_field + *_data + sort + role_field | 〔T12〕crm_field/sort/role_field 平移；`*_data` EAV 行按 batch_id **转列写入主表 ext jsonb** |
| project_new*/tech_library_*/history_perform/qualify（groupId 隔离） | 行业包表 + 统一补 tenant_id/deleted_at/archive_state/gmt 列 |
| wk_admin_user/dept/role | sys_user/sys_dept/sys_role（拆出 membership；〔T6〕原用户"离职"状态 → sys_membership.status=3） |
| 明文手机号/证件号列 | 〔T11〕迁移时加密写 cipher + 生成 hash/mask，明文列不落库 |

迁移脚本独立仓 `tools/migration/`，双写校验（行数/金额汇总对账）。

〔T55〕**一期明确不迁移、从零配置的来源**（避免「沿袭」被读成「迁移」）：`wk_crm_clock_in + wj_visit_plan`（存量拜访签到不迁移，首年从零记录——历史轨迹属个人信息，迁移需单独同意，得不偿失）；公海池配置（`crm_pool*` 四表按租户默认模板初始化，不搬旧值）；`crm_activity`/跟进历史（旧系统跟进记录以只读归档方式留在原库，不导入新系统时间线——时间线混入异构来源会污染 Agent 上下文与状态联动）。

---

## 11. 开放问题

| # | 问题 |
|---|---|
| 1 | React Native spike（波次 1 前两周）：导航/定位/推送/表单性能验证 |
| 2 | 集团视图聚合查询性能（百租户级）：物化视图触发阈值 |
| 3 | ~~雪花 ID vs 序列：多写迁移场景最终确认~~ 〔T56 **已定案（v0.7）**：雪花 ID。全部表已按 bigint 雪花设计（§2），迁移双写校验（§10）与未来分库均指向多写场景，序列无保留理由 |
| 4 | ~~Elasticsearch 引入时点（全文检索 PG FTS 不够时）~~ 〔T63 **已定案（v0.8）**：**不引入 Elasticsearch**（SSPL/Elastic License，非 OSI）。一期用 PG 内置 FTS + `pg_jieba`（中文分词）+ `ts_rank_cd`；W3 若召回/P95 不达标，按序评估 **PGroonga**（PostgreSQL License）→ **OpenSearch**（Apache-2.0）；ParadeDB `pg_search`（AGPL）仅在“必须真 BM25”时评估。替换判据见 §1.4 |
| 5 | 〔T12〕ext jsonb 自定义字段与检索组件同步策略：一期 GIN 索引 + PG FTS，无独立 ES；W3 若引入 OpenSearch，需补 outbox 增量同步与全量重建脚本（与 KB 索引同一套 pipeline） |
| 6 | ~~Langfuse OTLP 导出的采样率策略~~ **已定案（EVAL §9.1〔E10〕）**：失败/拒绝/CONFIRM_WRITE/安全命中/评测流量全量，成功低风险 READ 抽样 0.1；水位估算式与 ±30% 校准由 W1 spike 出数（联动 AI_DESIGN §13-7、OPS 开放问题 5） |
| 7 | ~~〔T11〕盲索引 HMAC 密钥轮换方案：双 hash 列过渡期 vs 离线重算；轮换期间查重的一致性~~ 〔T56 **已定案（v0.7）**：双 hash 列过渡。T11 已定「明文不落库」，离线重算需要明文（或旧密钥反推）均不可得；双列过渡是唯一保持轮换期查重连续性的方案，写入 §2 规范 |
| 8 | 〔T3〕RLS 对大表查询计划的影响：tenant_id 前导复合索引全覆盖后，压测 P95；必要时对高频报表走物化视图 |
| 9 | 〔T29〕`obj_principals` 在集团账户下的基数上限：`p:g` 展开为子公司成员集时单行可能到千级元素，GIN 写入放大与 `&&` 选择率需实测（W1 基准，AI_DESIGN §13-12 同源） |
| 10 | 〔T29〕四列治理字段的回填窗口与失败回滚：百万行表的 `acl_epoch` 重算作业是否要走 pg_repack；回填期间的实时复核开销占比 |
| 11 | 〔T36〕`ai_field_policy` 生成视图的 DDL 自动化：一期手工维护两套（视图 + 表）必然漂移，需要 CI 校验"表描述能覆盖视图定义" ~~，校验脚本由谁写~~ 〔T56 **已定案（v0.7）**：校验脚本由平台组随 W1 交付，并纳入 G1 红线集（与 O12 发布阻断同链路）——排期归属，无需外部输入〕 |
| 12 | ~~〔T37〕WS 承载流式增量 vs 引入 SSE 的取舍~~ 〔T56 **已定案（v0.7）**：§7 T37 已明确不用 HTTP 长连接承载 SSE（断连率、last_event_id 补发语义），本问与正文矛盾，关闭；剩余小项「`ai.stream.delta` 合并窗口 80ms 实测」并入 #1 的 RN spike 清单 |
| 13 | 〔T30〕`agent_memory` 迁移 ~~：v0.3 的 `agent_memory`/`agent_memory_history` 若已有种子环境数据，是清空重建还是写迁移映射（推荐清空——记忆是派生数据，可由业务数据重新抽取，且历史表模型不兼容只追加语义）~~ 〔T56 **已定案（v0.7）**：清空重建（推荐即定案——记忆是派生数据可重新抽取，旧历史表模型不兼容只追加语义；维持开放只会让迁移脚本多写一条永远不用的路径）〕 |
| 14 | 〔T32〕`ai_tool_spec` 与代码常量的一致性：CI 需断言"表内 active 版本 == 代码声明"，否则灰度回滚会出现表里有、代码里没有的工具 ~~；发布流水线的校验点位置待定~~ 〔T56 **已定案（v0.7）**：校验放发布流水线 deploy job 之前（G1 门禁执行点，与 O12 发布阻断同链路）〕 |
| 15 | 〔T60〕React Native 后台定位插件选型：需在 W1 spike 验证后台保活、精度 ≤50m、耗电与国产 ROM 兼容；开源候选（如 `@mauron85/react-native-background-geolocation`）若不可用，则原生模块自研（仅 iOS/Android 各 1 个） |
| 16 | 〔T61〕地图/推送商业例外的替代评估：MapLibre + 合规瓦片（测绘资质/合作方）与 ntfy 自托管 Android 推送的可行性，W2 前给结论；不阻塞一期（已按商业例外登记） |
| 17 | 〔T64/T95〕开放权重模型档的 GPU 容量：vLLM 承载 Qwen3/DeepSeek 蒸馏档时，单卡并发、首字 P95 与"仅本地模型"租户数上限。**测法已定（第十三轮）**：容量 = `ai_model_endpoint.max_concurrency × 副本数`（生产 ≥2 副本），压测三项——首字 P95、排队时长 P95、`interrupted_rate`；W1 出数前不得对仅本地租户承诺并发，且**不允许用"临时上云"绕过容量不足**（AI_DESIGN §8.4.2） |
| 18 | 〔T65〕OpenBao 与云 KMS 的边界：租户自带密钥（BYOK）是否要求云 KMS；若要求，按商业例外登记并补数据流向披露（OPS §6.2） |

---

## 12. 评审修订说明

### 12.1 修订表（按版本分列）

#### v0.7 修订（2026-11-17，依据 REVIEW_FINDINGS v1.4 的 N64–N95）

| ID | 位置 | 问题 | 修订 | 原因 | 承接 |
|---|---|---|---|---|---|
| T50 | §8.1 | 集团视图通道自相矛盾：`group_reader` 对基表不授权时 `group_view` POLICY 永不被评估（ACL 先于 RLS，死代码）；视图未声明执行身份，`security_invoker` 误用会让 mask 与白名单全部失效 | 定案 owner-definer 安全视图（owner 持基表 SELECT、查询角色只持视图 SELECT、租户过滤在视图 WHERE、敏感列在 SELECT 清单 mask）；POLICY 降级为「基表显式授权场景的纵深防御」并注明常规路径不依赖它 | 两种误实现（授权基表让 POLICY 生效 / security_invoker 视图）任一都是跨租户旁路；这是三通道中唯一只读聚合通道的地基（N69） | R12/R47；OPS §4 |
| T51 | §8（新增通道 0） | 「集团审批人写 approval_task」「双侧各落一条审计」「子公司读集团租户 collision_request」在 RLS 下没有可实现通道，文档一处机制都没给 | 新增通道 0：跨租户写一律走 SECURITY DEFINER 函数（校验管辖 → SET LOCAL 切上下文 → 双侧审计），函数头固定 search_path；跨租户读走 security_invoker 投影视图 + 白名单 WHERE | 实现者最省事的解法是给服务角色 BYPASSRLS/放宽策略——那会把三通道治理整体旁路（N70） | R12；§5/§6 |
| T52 | §6 | ①`connector_credential` 唯一键含 NULL 列，PG 默认 NULLS DISTINCT 下 mail/byok 类凭证约束失效；②`kb_document` 七态漏 `invalidated`；③OPS 自建表（plan/plan_feature/plan_quota/tenant_plan/sys_feature_flag/egress_log）与 `sys_file`（§4.7 引用）不在唯一事实源内；④`tenant_id=0` 平台保留租户未声明 | ①`UNIQUE NULLS NOT DISTINCT`；②八态（K19 联动）；③五表 + sys_file 收编 §6；④tenants 表 seed 保留 id=0 行（E22/E34 落点） | NULL≠NULL 使「成员级凭证按人吊销」吊销一行另一行仍可用；自建表游离在 RLS/审计约定之外；0 号租户的 FK 与 RLS 需要保留行才成立（N71） | TOOLS §5.3〔D26〕、KB〔K19〕、EVAL〔E34〕 |
| T53 | §4 状态机 | bid_request 拒绝后重提、lead 无效恢复、collision「允许并存」归位等迁移未定义，实现层各写各的 | collision 并存归位规则写入 §6 行内；bid_request：驳回 → revision_no+1 回「制作中」，仅「待受理/制作中」可撤回；lead「无效」仅管理员可恢复为「培育中」并留痕（规则引擎联动 auto_from 的守卫条件随 §5 各表维护） | 状态机只给枚举不给迁移矩阵时，rules/ 联动与前端按钮全靠猜（N72） | PRD 5.10 |
| T54 | §6 | 唯一约束/PK 缺口：sys_membership (user_id,tenant_id)、sys_membership_role、sys_role (tenant_id,code)、agent_quota PK、collision_request 在途唯一、crm_quote (tenant,opp,version) | 六处约束补齐（行内标注） | 缺约束 = 重复行 = 权限双计/版本指向失效/吊销失效（N72） | — |
| T55 | §10 | 迁移映射未覆盖 §4 明确沿袭的来源（拜访签到、公海配置、跟进历史），「沿袭」被读成「迁移」即返工 | 增补「一期明确不迁移、从零配置」清单 | 存量轨迹属个人信息迁移需单独同意；时间线混入异构来源会污染 Agent 上下文（N72） | PRD 5.5/原则 8 |
| T56 | §11 | 开放问题 3/7/12/13/14 与正文定案矛盾或属排期归属，挂着误导排期 | 五条定案关闭（雪花 ID、盲索引双列、WS/SSE 关闭、记忆清空重建、两个 CI 校验归属） | 开放清单应只留「需要输入的事」（用户拍板：关闭已隐含定案项） | R75 |
| T57 | §2 | T4「acl_epoch+1 缓存立即失效」与 T34「outbox 消费者同一事务重算」被读成同步/异步两种口径，存在「纪元未变缓存仍命中旧权限」的越权窗口疑虑 | 澄清：epoch+1 在权限变更业务事务内同步执行；outbox 只异步重算 obj_principals（实时复核兜底） | 两个口径各对一半，不写死会让实现方选错同步点（N72） | TOOLS §4.4 |
| T58 | §1 | §1 部署清单缺 egress-proxy/ai-eval-sandbox/litellm，与 OPS §1.2 漂移 | 声明「服务清单以 OPS §1.2 为单一事实源」 | 两份清单各维护一份必然漂移（N78） | OPS §1.2 |
| T59 | §6〔T25〕 | plan.op 14 项缺 `config.write` 与 `bid_doc.finalize`，但 §3.3/PRD A9 已把配置变更与标书定稿定为 CONFIRM_WRITE——CW 无 Plan 类型可用 | op 枚举扩至 16 项，PRD §5.7.3 / AI_DESIGN §3.5 同步 | Plan 引擎实现后 A9/A5 的人确认路径落不了库（N73） | PRD R71；AI_DESIGN〔AI47〕 |

#### v0.8 修订（2026-11-17，依据 REVIEW_FINDINGS v1.5 的 N96–N115：开源技术选型专项）

| ID | 位置 | 问题 | 修订 | 原因 | 承接 |
|---|---|---|---|---|---|
| T60 | §1（新增 §1.1–§1.4） | 技术选型只有一行代码块，没有许可证、版本、模块映射、替换条件；五份专项各写“自研/开源思路”，无法据此安装环境 | 新增选型原则、**开源技术选型总表**（客户端/服务端/数据/模型/观测 + 商业例外）、**模块→框架映射**、**替换触发条件**；Taskiq 替代 ARQ | 企业交付必须能一页回答“用什么、什么许可、为什么、何时换”；分散选型会装出两套环境（N96） | 全文；AI_DESIGN §11 |
| T61 | §1.2/§5 | Redis 7.4+ 为 RSALv2/SSPL，MinIO 社区版已归档停更；文档未标注 | 缓存/队列改 **Valkey 8（BSD-3）**，对象存储改 **SeaweedFS（Apache-2.0）**；Redis 8（AGPLv3）仅作兼容替代；备份表名同步 | MinIO 社区版无新补丁/二进制，继续使用等于把附件层锁在冻结代码上；Valkey 与 Redis 协议兼容，迁移成本最低（N97） | OPS §1.2/§5 |
| T62 | §1.2、AI_DESIGN §7.3、KB §5.1 | HNSW + `tenant_id/obj_principals` 过滤时，近似索引先扫描后过滤，过滤后可能返回不足结果 | 明确 **pgvector 0.8+ 必须启用 `hnsw.iterative_scan`**（strict/relaxed），并给出 `m=16/ef_construction=128/ef_search=100` 起始值与压测口径 | 过滤向量检索的召回不足是已知行为；不写死会表现为“知识库明明有却答没有”（N98） | KB〔K25〕、MEMORY〔MM26〕 |
| T63 | §1.2、§11-4/5 | 文档写 `tsv` + BM25，但 PG 原生只有 `ts_rank/ts_rank_cd`；默认分词不支持中文；Elasticsearch 非 OSI | 一期 **pg_jieba + `ts_rank_cd`**，明确“不是 BM25”；W3 按序评估 **PGroonga → OpenSearch**；不引入 Elasticsearch | 中文不分词时关键词路基本失效；把 ts_rank 当 BM25 会让阈值与排序口径失真（N99） | AI_DESIGN §7.3、KB §5.1 |
| T64 | §1.2/§1.4 | 只部署 Ollama，没有 vLLM/TEI；reranker、OCR、ASR 无承载服务 | 明确 **Ollama（开发）/ vLLM（生产）/ TEI（embedding+rerank）/ doc-parse（PaddleOCR）/ asr（FunASR）** 的分工；OPS 服务清单同步 | 7B CPU 推理与 cross-encoder 都需要独立算力；无部署形态的“本地重排”落不了地（N100） | OPS §1.2、AI_DESIGN §7.2/§8 |
| T65 | §1.2 | 密钥管理写“KMS/环境密钥”，未定开源实现 | 默认 **OpenBao（MPL-2.0）**；云 KMS 为商业例外并登记数据流向 | Vault 已转 BUSL，不属于开源；密钥是 AI 凭证与敏感字段加密的根（N101） | OPS §6、TOOLS §5.3 |
| T66 | §1.2 | 云 ASR / GLM-4V 作为默认档，与“框架/平台必须开源”冲突 | 默认改 **FunASR（MIT）** 与 **Qwen2.5-VL（Apache-2.0）**；云 ASR/多模态仅作可选例外 | 中文 ASR 与名片 OCR 已有可比的开源档；默认档决定大多数租户的数据流向（N102） | AI_DESIGN §8.1 |
| T67 | §1.2 | 地图/推送未区分“框架”与“合规例外” | 单列商业例外表：高德/腾讯地图、APNs/厂商推送；给出开源替代评估与约束 | 地图测绘资质与 iOS 推送无法纯开源替代；不登记会被误读为“选型未定”（N103） | PRD §11-7/8 |
| T68 | §1.2 | 文档解析只写“PaddleOCR 类/RAGFlow 思路”，无具体库与许可证 | 定 **pypdfium2 + python-docx + openpyxl + PaddleOCR PP-StructureV3**；Docling 备选；MinerU 仅在隔离进程评估 | 解析栈决定扫描件/表格的准确率与许可风险；“类/思路”不可安装（N104） | KB §4.3 |
| T69 | §1.2 | 移动端只写 RN，无导航/通知/后台定位/地图的库级选型 | 补 React Navigation、MMKV、Notifee、开源后台定位插件候选；地图/推送标例外 | RN 生态里后台定位与地图最容易踩到商业插件；W1 spike 必须有明确候选（N105） | §9 |
| T70 | §1.2/§1.4 | 评测/观测只写 Langfuse，未列许可边界与替代 | 明确 Langfuse **MIT 核心、`/ee` 不用**；评测库 DeepEval/Ragas/promptfoo 仅作库；替换目标 Opik（Apache-2.0） | 平台 EE 功能（审计/保留/RBAC）不能默认可用；不写边界会被当成已采购（N106） | EVAL §4 |
| T71 | §1.2 | ARQ 社区反馈已进入维护模式，仍作为生产队列 | 生产队列改 **Taskiq（MIT）**，保留 Dramatiq/Celery 退路；ARQ 仅原型期；W1 spike 复核上游 commit/issue 活跃度 | 队列是 AI run/采集/通知的主动脉，停更组件的缺陷无人修（N107） | OPS §1.2、AI_DESIGN §2 |
| T72 | §1.2 | 观测栈 Grafana/Loki 为 AGPL，未声明使用边界 | 标注“仅内部观测、不作为库链接、不对租户分发”；替代评估保留 | AGPL 的网络 copyleft 对 SaaS 交付有实际约束，必须在部署层隔离（N108） | OPS §4.3 |
| T73 | §1.2（应用依赖） | 多用户记忆框架调研后，未在选型总表登记 Mem0 OSS；文档只写「mem0 仅 W3 对比 spike」 | 新增 **Mem0 OSS（`mem0ai`，Apache-2.0）** 一行，明确「仅写侧候选抽取、进程内嵌 worker、影子 schema 可重建」 | 选型一旦被采用就必须在唯一事实源登记许可/版本/边界，否则专项与总表分叉（MEMORY §4.10〔MM33〕） | MEMORY §4.9/§4.10 |
| T74 | §1.2 记忆行、§1.4 | 记忆行仍写「自研 MemoryStore；mem0 仅 W3 对比 spike」，与 v0.7 选型冲突 | 记忆行改为「自研 `MemoryStore` 为唯一事实源与读路径 + Mem0 OSS 写侧抽取」；§1.4 新增替换触发条件（维护不活跃/质量不优 → 回 `BuiltinExtractor`） | 两处表述不一致会让实现方按旧文只做自研抽取，白丢一个已验证的抽取器（MEMORY〔MM34〕〔MM39〕） | MEMORY §4.10.4 |
| T75 | §1.1/§1.2 | 「框架/平台必须开源」未区分「存储/读路径」与「写侧辅助能力」，容易被读成"要么全用要么全不用" | 补充判定口径：**承载事实源/权限/审计的组件必须自研或满足 H1–H4；不承载权限的写侧辅助可用开源库，且必须可开关、可重建、不成为第二账本** | 用户口径是"框架开源"，不是"禁止一切第三方算法"；不写清会让 Mem0 被误当作记忆服务，或把有用能力一并否掉（MEMORY〔MM32〕〔MM33〕） | MEMORY §4.10.1 |
| T76 | §1.2/§6 | 技术栈轮残留旧名：`body_ref(minio)`/`minio_ref` 仍以 MinIO 命名；`ai_mem0` 影子 schema 未在唯一事实源声明；Langfuse 版本行写 `v3/v4` 与 EVAL/AI_DESIGN 的 v4 不一致 | `body_ref(seaweedfs object)`/`object_ref`；新增 `ai_mem0` 非迁移 schema 说明（独立 role + 生成列 RLS + DROP/重建）；Langfuse 版本改 `v4.x 当前稳定 minor` | MinIO 已替换却留在列名里会让迁移脚本继续建 `minio_ref`；影子 schema 未登记会被误当主表或要求进 Alembic；版本行不一会让部署单锁错 minor（N121/N124/N125） | OPS §1.2/§5、EVAL §4.4、AI_DESIGN §11.1 |
| T77 | §6/§7 | 无 MFA 因子表与会话因子等级，管理员权限与"是不是本人"脱钩，双签设计可被口令盗用绕过 | `auth_factor` + `auth_session.factor_level` + JWT `fid` 只决定动作前置、不进权限交集 | 前面七轮的 maker-checker 全部建立在"身份可信"之上；口令撞库是唯一还没被治理的身份入口（N127） | N127 / SG2 |
| T78 | §6 | 触发强度无处落表，"谁在哪个渠道以什么方式说话"只能硬编码进规则 | `ai_source_admission` 三维格子 + Policy 版本化 + resume 重校验 | 群聊 @ 机器人成为绕过 Plan 的通道；且租户侧无法自助表达"只有点名才算请求"（N140） | N140 / SG1、D37 |
| T79 | §1.2/§6 | 判定器（决策模型）无选型行、无注册表、无版本与校验和约束 | 新增 vLLM structured decisions（`/v1/systemone`）为服务化选型 + `decision_model_registry`；外部托管决策 API 不入表（默认禁用） | 判定器读整段业务上下文，浮动版本与未钉权重会让门禁结论不可复现；不登记就等于"随便一个模型都能判"（N139） | N139 / SG-AI71、E44 |
| T80 | §6 | observe 影子档无落库形态，"只记录本来会做什么"无法举证 | `ai_observed_action`（意图 + 将改字段摘要 + 命中规则） | G4 前置要求有证据，否则放开 L1 仍是拍脑袋（N140） | N140 / S32、D39 |
| T81 | §6/§2 | 上传统一闸门只有 KB 一处实现，`sys_file` 无扫描与结构校验列 | 扩展 `scan_status/magic_type/archive_entries/decompressed_bytes/quarantined`；扫描闸前置到所有入口 | 恶意文件的真实入口永远是没被想到的那个上传口；解析型 DoS 与 zip-bomb 无界（N129） | N129 / SG4 |
| T82 | §6 | 出域动作没有集合化记录，导出/复制/连接器推送各行其是 | `data_egress_event`（含 `labeling_applied`、`waiver_id`、`data_class_max`） | 批量爬取与标识义务都要能回答"谁在什么时候把什么送出去了"（N129/N130） | N129/N130 / SG4、SG5 |
| T83 | §6 | 标识豁免无归属记录，"谁批准关标识"无人可答 | `labeling_waiver`（法务签署人 ≠ 执行人、有期限、可撤销） | PRD C1 与 S25/KB §9.3 三处口径冲突的根因就是缺这张表（N130） | N130 / SG5、S33 |
| T84 | §2/§6 | 密钥无分层与派生记录、备份无加密算法与归属、无恢复可验证性 | `key_registry`（无 owner 不允许存在）+ 备份 AES-256-GCM + KMS 包裹 + 每日恢复校验 | "异地+加密"一句话不构成可恢复性证明；泄露时没有爆炸半径控制（N133） | N133 / SG8、SG9 |
| T85 | §2/§6/§7 | 审计只有 append-only 措辞；内部服务（ClickHouse/Ollama/Valkey/SeaweedFS 管理面）无应用层认证；无平台侧限流与响应头规范 | `sys_audit_log.prev_hash/row_hash/seq`（〔T86〕修正：原文误写已废止别名 `crm_audit`，N146）+ `sys_audit_anchor` 日锚点 + DB 角色 GRANT 强制；内部服务最小权限账号与来源限制；nginx 层 CSP/HSTS/nosniff/限流 | 观测与评测栈集中了全量 prompt/completion 却是链上认证最弱一环；等保与 SOC2 要的是技术防抹除（N128/N132/N134） | N128/N132/N134 / SG3、SG7、SG10 |
| T86 | §6/§1.1/§12 | 第九轮核验发现的残留：①T85 与 SECURITY §8.1 复活已废止表名 `crm_audit`；②§1.1 原则 5 引用未核实到的「Gemini decision」端点名 | ①哈希链列归属改回 `sys_audit_log`（+`tool_call_log` 同套列）；②改为「Google 系决策端点（公开检索未见对应产品，采购前先核实）」，与 AI_DESIGN/EVAL 同步修正 | 表名与端点名都是会被直接照抄进代码的字符串；废止名回潮等于 N55 类问题复发（N142/N146） | SECURITY〔SEC10〕、AI_DESIGN〔AI74〕、EVAL〔E46〕 |
| T87 | §1/§1.2/§1.4/§6 | 推理栈与用户实际环境不符：文档把 Ollama 当开发档与降级路径，实际开发用 NInfer（RTX 5090 单卡）/Strata（GGUF）、生产只部署 vLLM；SGLang 在生产已定 vLLM 后属第二套推理面 | **Ollama 全线移除**（选型/服务清单/降级链/折算行）；开发档 = NInfer/Strata（个人项目、OpenAI 兼容 API、不入生产清单、无 `/v1/systemone`）；`decision_model_registry.serving` 枚举收窄为 vllm；按用户拍板 GEV 等国外基座 decide 权重暂不引入，登记表置空、试点暂缓 | 选型与真实部署环境不一致会让 OPS 清单与成本表按错误组件规划；两套推理面=双倍运维与安全面（N153/N154/N155） | OPS〔O50〕、AI_DESIGN〔AI75〕、EVAL〔E47〕、SECURITY〔SEC11〕 |
| T88 | §6 registry | 第十一轮（2026-11-18 用户拍板第二次）：GEV 排除理由更正——国内网络可用（ModelScope 官方镜像含 NVFP4、本地零外呼），障碍是 Gemma Terms；国产 Qwen 基座同类（kev/Chinese Decision）已成熟 | registry 候选注更新：国产化候选（kev 0.8B/4B/9B、Chinese Decision 0.8B/2B、JPT/JEV-9B 备选）+ W2 spike 恢复；排除理由改「许可+国产替代更优」 | 登记表是判定器启用的事实源——候选与理由必须准确，否则下轮按错误前提重判（N157/N158） | AI_DESIGN〔AI76〕、EVAL〔E48〕、OPS〔O51〕、SECURITY〔SEC12〕 |
| T89 | §6 registry.serving | 第十二轮（2026-11-18，N159/N160）：kev 仓库全文核实——自定义指针头架构，vLLM 不能承载 kev；服务化载体随权重定 | serving 枚举改 `kev-serve / vllm`；kev 候选注补 `v1.0` tag+SHA-256 与 serving=kev-serve | 载体写错会让 spike 按错误环境搭建（vLLM 起不来 kev 权重），浪费一个 spike 周期（N159/N160） | AI_DESIGN〔AI77〕、EVAL〔E49〕、OPS〔O52〕 |
| T90 | §1.2/§6 | 无模型能力注册表，窗口/流式/结构化/思考/并发/许可证/校验和无处登记；CAC 的 60% 预算与 interactive SLA 没有数据源 | 新增 `ai_model_endpoint`（列见 §6）+ CI lint 与运行期双校验；`model_routes.yaml` 只引用 `endpoint_id` | 换档后窗口变化不重算预算 = 尾部静默截断；fallback 到不支持结构化的端点 = 解析失败或"看起来成功"（N161/N162/N172） | N161/N162/N172 / AI_DESIGN AI78、OPS O53、SECURITY SG18 |
| T91 | §6/§2 | BYOK 端点可绕过注册表与 egress 白名单直连；判定器算力记账类别缺失 | `ai_model_endpoint.byok/credential_id` + `llm_calls.kind` 增 `decision`；BYOK 密级上界只降不升（〔D22〕矩阵） | 不登记就能自定义 base_url = 网关旁路，直接吃掉密级矩阵与出境控制（N168/N171） | N168/N171 / AI_DESIGN AI81、SECURITY SG18 |
| T92 | §6/§7 | 模型侧变更（路由/端点/系数/embedding profile）无留痕表，发布门禁与披露清单无从核对 | 新增 `ai_route_change`（含 approver≠actor、gate_result_id、baseline_action） | 变更不留痕则"谁把标书从旗舰档挪到快档"不可答；披露清单与实际路由漂移也测不出（N164） | N164 / EVAL E50、OPS O53 |
| T93 | §6 llm_calls | `model` 是自由文本，同一模型不同量化/端点混算；无 `call_data_class`、无 `interrupted` 状态 | 补 `endpoint_id`/`call_data_class`/`coef_version`/`status=interrupted`；`model` 降为展示名 | 计费与评测按字符串切片必然漂移；密级逐次不可见则矩阵无法审计（N165/N167/N171） | N165/N167/N171 / AI_DESIGN AI82/AI84、TOOLS D43 |
| T94 | §6 kb_* | 换 embedding 模型未列发布事件，`kb_chunk` 无 profile 标记，新旧向量混池后无法回滚 | `kb_document`/`kb_chunk` 补 `embed_profile`(endpoint_id + dim + model_version)；检索强制同 profile，跨 profile 结果丢弃并告警；重建走影子列双写 + `vector_version` | 向量维度/语义空间换错即"检索悄悄变差"，且不可逆（重建要小时级），必须当作发布事件（N170） | N170 / KB K33、OPS O57、EVAL E54 |
| T95 | §11 | 开放问题 17（GPU 容量）无出数口径，"仅本地租户数上限"无法回答 | 保留为开放问题但给出测法：以 `ai_model_endpoint.max_concurrency` × 副本数为容量基线，W1 基准实测首字 P95 与排队率；同时定义溢出即排队不降密（AI_DESIGN §8.4.2） | 容量口径缺失会让运营在故障时本能地放宽密级换体验，正是 §8.4.2 要禁的动作（N166） | N166 / OPS O55、PRD R95 |
| T96 | §1.2 | 选型表未记录"哪些端点已核验、谁核验、核验时间"，商业例外清单与实际路由脱节 | 例外清单每行加 `endpoint_id` 关联与 `verified_at`；每周与 `ai_route_change`/披露清单三方 diff（OPS §6.3） | 例外清单是采购与合规的对客口径，脱离运行时登记就会漂（N164/N168） | N164/N168 / OPS O58、PRD C7 |

#### v0.17 修订（2026-11-18，依据 REVIEW_FINDINGS v1.14 的 N174–N188，第十四轮：清单缺项补齐、装配定案、载体更正、架构形态决策）

| ID | 位置 | 问题 | 修订 | 原因 | 承接 |
|---|---|---|---|---|---|
| T97 | §1.1 原则 9 | 抽取/解析栈出现"四件并存且无主路径"（httpx+lxml+selectolax+trafilatura+Playwright），实现期会出现两套正文抽取入口，安全属性不一致 | 原则 7 定唯一主路径：trafilatura 正文、lxml 仅 XML/feed、selectolax 需基准证明后才启用、Playwright 仅 JS 页且必须在 file-worker 沙箱；类型分派表 | 两套抽取 = 两套 URL/scheme 处理与两套大小限制，SSRF 与 zip-bomb 面只在"没被想到的那条路径"上出现；这也是 SECURITY §5.1 七步能落到具体库的前提 | N176 / SECURITY SG20、AI_KB K34 |
| T98 | §1.1 原则 12 | 本轮补登记的 20+ 组件若无强制断言，清单会退化为建议；实现期自行 pip install 使许可与 CVE 面失控 | 原则 8：`scripts/check_manifest.py` 对 requirements/pnpm-lock/生产镜像包清单与登记表做差集，差集非空 = CI 失败 | "唯一事实源"必须是可机检的约束，否则第六项安全基线（响应头/限流/扫描/签名）在实现期各写一套 | N175/N177 / OPS O61、SECURITY SG20 |
| T99 | §1.1 原则 11、§1.2 模型行 | 许可判定曾按仓库标签（GEV 适配器标 apache-2.0），会得出"可自由商用"的错误结论 | 原则 9：衍生资产登记 `license` + `base_license` 两列，取交集判定；以 GEV（基座 Gemma-4）与 clef-flash（基座 Qwen3.5）为对照例 | 基座条款对衍生模型有传导；客户场景是对外 SaaS 交付，误判即合规事故 | N179 / AI_DESIGN AI88、EVAL E55 |
| T100 | §1.1 原则 12 | 权重/镜像引用允许裸名，生态存在同名不同项目（gev/kev 多个无关仓库） | 原则 10：全路径 + revision/tag + sha256（权重）、digest + cosign 验签（镜像）；CI lint 校验格式与校验和存在 | 与 TOOLS §7.3 防 Rug Pull 同源；"装错权重"在判定器场景会静默改变概率分布与阈值语义 | N180 / AI_DESIGN AI89、SECURITY SG21 |
| T101 | §1.2bis 导出与标识链 | **C1/C2 与标书交付要求导出，但清单里只有解析侧组件（pypdfium2/python-docx/openpyxl 用于读）**：无 DOCX 生成、无 DOCX→PDF 保版式、无 PDF/DOCX 元数据写入 | 新登记 python-docx 生成 + 自研占位符（不装 docxtpl，LGPL）、WeasyPrint（HTML→PDF，禁远程资源）、**LibreOffice headless 独立容器 `doc-convert`**（DOCX→PDF 版式保真，字体缺失即拒）、pypdf 写 Info/XMP、Pillow 剥 EXIF；并给出 `render()` 与转换服务契约 | 版式漂移的标书等于废标；元数据三要素是 C2 的硬要求，没有组件就是"条款空转"；关闭远程抓取否则导出功能自身成 SSRF 面 | N174 / SECURITY SG20、OPS O62、PRD R99 |
| T102 | §1.2bis | LibreOffice 许可在 GH 显示 GPL-3.0（wrapper 与文档），核心库 MPL-2.0；与"AGPL 隔离"原则的口径需要明确 | 登记口径：MPL-2.0 组件 + **独立进程调用**（不链接、不分发修改版），容器化 + 无出网 + 资源上限 + 临时 profile 用后即焚 | 进程边界是 GPL/MPL 义务与解析型 DoS 防护的共同答案；同时避免"办公套件依赖被塞进业务进程" | N174/N178 / SECURITY §5.1/§7.4、OPS §1.2 |
| T103 | §1.2bis / §1.2ter | GH SPDX 对 pypdf/pyotp/python-magic 显示 NOASSERTION，PyPI 分类器也不一致；直接写"MIT/BSD"是未经核验的断言 | 许可证列改双轨：登记 SPDX + `license_evidence`（LICENSE 文件链接 + 取数日期），NOASSERTION 必须留证据后才能进清单 | 供应链合规判定不能建立在"我记得它是 MIT"上；这也是 §1.1 原则 1 的可审计化 | N177 / REVIEW §6.15、OPS O58 |
| T104 | §1.2ter 供应链工具 | 镜像 CVE 扫描存在两套口径风险（Harbor 内置 + Trivy）；SCA/SBOM/密钥扫描/签名无承载 | 定 Trivy 为唯一 CVE 口径（Harbor 关扫描、仍做存储与签名分发）；登记 pip-audit（Python）、pnpm audit（前端，不另装）、syft + cyclonedx-python（SBOM）、gitleaks（密钥）、cosign（签名与部署前验签） | 同一镜像两个结论无法向客户与测评解释；部署前验签是"未登记即不可路由"在镜像侧的对应物 | N176/N177 / SECURITY §8.3、OPS O63 |
| T105 | §1.2ter | 架构依赖方向（`ai/` 不 import `modules/*`、`rules/` 不 import `ai/`）此前是文字约定 | 登记自研 `scripts/check_architecture.py`（AST，零第三方依赖）进 CI；不引 import-linter（能力可被 60 行覆盖，且要断言的是自定义边界） | 内核/业务边界靠纪律维持必然漂移；这是"不先建中台"结论的技术前提（§1.5） | N181 / AI_DESIGN AI90、TECH §1.5 |
| T106 | §1.2ter | 三维限流无实现载体；与配额预检可能各写一套桶 | 定自研 Valkey 令牌桶（与配额预检共用实例、不同 DB + key 前缀隔离），429 + Retry-After + 指数退避；nginx `limit_req` 只做粗筛 | 两套桶语义会让"登录限流"与"配额限流"互相掩盖；SECURITY §4.2 的三维需要唯一实现 | N176 / SECURITY §4.2、OPS §4.2 |
| T107 | §1.2ter | 14 项补登记中 12 项属"条款已要求、组件缺失"，需要防止后续轮次重演 | 加登记原则说明：优先栈内语言成熟库；刻意不装库的两处（架构断言、限流）必须写理由 | 缺项的根因是"条款与组件没有对表机制"，不是一次性补齐就好 | N174–N177 / REVIEW §6.15 |
| T108 | §1.5（新增小节） | §1.2 存在 9 处「A 或 B / 备选 / 评估位 / 可选」不是选型：实现期会把两个都装进镜像（依赖面、CVE 面、许可面翻倍），G1 门禁脚本还要写两套 | 新增 §1.5 装配清单，逐项定案并给触发判据 | 「或」是把决策成本推给实现者；本轮安全基线又要求 CVE/SBOM 有唯一口径，两套并存等于没有口径 | N175 / OPS O63、SECURITY SG20 |
| T109 | §1.5 装配清单 | 逐项定案此前无记录（Gitea/Forgejo、Woodpecker/GitLab CE、pg_jieba/PGroonga、Docling/MinerU、faster-whisper、DeepAgents、Tempo、K8s） | 定案：Forgejo（Gitea 不装）、Woodpecker（GitLab CE 仅客户已有实例时）、pg_jieba 一期 + PGroonga 触发判据（长文中文召回 F1<0.85 或检索 P95>400ms）、PaddleOCR+Docling（**MinerU 不装**，非 OSI 条款）、FunASR（faster-whisper 句错率>15% 才装）、DeepAgents/Tempo 不装（spike 临时并须从清单移除）、K8s=P2 触发判据 | 装配面必须可机检（与原则 10 的差集断言配套），否则「唯一事实源」只在纸面 | N175 / OPS O61、EVAL E57 |
| T110 | §1.5 装配清单 | NInfer/Strata 作为开发档推理面进入总表，但二者为个人项目且不提供 `/v1/systemone`，存在「开发能用、生产不能跑」的假兼容 | 定案：**不入生产镜像、CI 不安装、仅开发机自用**；退出判据=生产 vLLM/SGLang 可在开发机以量化小档替代时删除该档 | 开发与生产的可用性差异必须在装配清单里写明，否则 spike 结论会在生产载体上落不了地 | N175/N178 / AI_DESIGN AI88、EVAL E54 |
| T111 | §1.2「推理载体选择」 | 第十轮以"vLLM 与 SGLang 同能覆盖 Qwen"为由移除 SGLang，但**判定器出现反例**：SGLang 上游已提供 `systemone` 服务面且原生支持 kev 指针头，vLLM 不支持该架构 | 新口径：生产推理面 = vLLM（默认）+ SGLang（仅当存在"只有 SGLang 能承载"的权重时）；证据入表（vLLM 支持表：Qwen3ForCausalLM/NextTokenStrategy、ClefFlashForJointSchema、Qwen3_5ForSlotDecision、D3；SGLang：`systemone/protocol.py`+`kev.py`(commit ce66b3a, 2026-10-22)+`joint_schema.py`，v0.5.21+） | 坚持"唯一 vLLM"会逼 kev 带自己的 kev.serve 进生产（第二个运行时、第二套鉴权与容量口径、单点）——那才是真正的运维风险 | N178 / AI_DESIGN AI87、EVAL E54、OPS O64、SECURITY SG21 |
| T112 | §1.2「推理载体选择」 | 载体选择此前无判据，容易按偏好拍 | 五条选路判据：①vLLM 支持表命中→vLLM；②仅 SGLang 命中→SGLang 并登记例外；③两者皆可→默认 vLLM；④P0 AnyJev over 现有权重不引入新载体；⑤载体变更=模型侧发布事件（`ai_route_change`） | 判据让"用哪个推理引擎"变成查表结果而非争论话题 | N178/N182 / AI_DESIGN §8.4、OPS §1.3 |
| T113 | §1.5 新增 | "是否先建 AI 中台"无定案文档；现方案的内核边界靠文字约定 | 新增 §1.5：定案**不先建独立中台**，改为"契约冻结（W1）→ 真实业务烧边界（W2–W3）→ 按需外抽（≥2 条触发）"，含四条反对先建中台的理由、5 条外抽触发判据、CI 架构断言（T105） | 判定链贴业务数据、抽象需要真实输入、交付节奏、运维翻倍——中台不是新项目，是已有三层接缝 + 一次 transport 切换 | N181 / AI_DESIGN AI90、PRD R100 |

#### v0.18 修订（2026-11-18，依据 REVIEW_FINDINGS v1.15 的 N189–N192）

| ID | 位置 | 问题 | 修订 | 原因 | 承接 |
|---|---|---|---|---|---|
| T114 | §1.2 / §1.2quater / §1.5 | 开发档只写 NInfer/Strata（个人项目、无判定端点、无多模型常驻），与用户实际环境（RTX 5090：24GB VRAM / 64GB RAM，多实例 llama.cpp 做开发与评测）不符；同时全库没有可据以开发的显存/内存预算 | 新增 **§1.2quater 开发机推理档位**：llama.cpp 定为开发档主载体，给出预算公式、七档显存/内存表、`nova-dev` preset、参数基线（逐项理由）与开发/生产边界表；§1.2 开发档拆为"主承载 + 实验位"两行；§1.5 装配清单同步 | 缺预算与参数就无法复现"开发能跑"这件事；把估算锚点与"每台机器实测入 dev profile、CI 不引用"写清，才不会让个人机器经验变成隐式契约 | N189/N190 |
| T115 | §1.2 / §1.4 | 第十轮把 NInfer/Strata 写成开发档主承载，但一手核验显示二者无 `/v1/systemone`、无企业支持通道 → 判定器在开发档根本没有承载 | 降级为**实验位**，不进入验收路径与门禁证据链；§1.4 许可与替换触发条件补两行（llama.cpp 限开发机 + 漂移退路；NInfer/Strata 不承诺支持） | 主承载的选择标准是"能否覆盖本设计要判的东西"，不是"谁的量化格式新"；无判定端点即无法承担 System One 的开发档验证，留着它会让人以为开发档可以出放行证据 | N190 |
| T116 | §1.1 原则 5 | 全文把"载体"当部署细节，未把量化与 KV 精度算进判定器结论的一部分 → 开发档（GGUF Q4 + KV `q8_0`）跑出的判定分布会被误当作生产证据 | 原则 5 增补推论：判定器结论与**载体 × 权重 × 量化 × KV 精度**四元组绑定，换任一项视同权重变更，走阈值重标与回归 | 一手事实是三条并行：vLLM 用 BF16/FP8 + FP16 KV、SGLang 承载 kev 指针头、llama.cpp 用 GGUF + `q8_0` KV，token 概率分布并不相同；而"阈值不可平移"本已是既有约束，精度差异只会放大它 | N189 |
| T117 | §1.2quater / §1.4 | llama.cpp 的多模型常驻是"一条 endpoint × 多模型名 + LRU 卸载"，与注册表隐含的"一模型一 endpoint"冲突；显存数字若写成承诺值，会把个人机器经验固化成契约 | 定案：注册表按 endpoint 记录进程、按 model 记录多行；`kind=dev`/`status=dev` 端点不进路由与 fallback 候选池；表内数字标注为估算锚点 + 每台机器实测入 dev profile，CI 与门禁不引用 | 不写清就会同时出两种错：开发者为每个模型起一个进程直到 OOM，或 CI 拿开发档估算值当容量断言 | N192 |

#### v0.4–v0.6 修订（2026-11-17，历史）

| ID | 位置 | 问题 | 修订 | 原因 | 承接 |
|---|---|---|---|---|---|
| T29 | §2 | 治理列缺失：能回答"手机号怎么存"，答不了"这行能不能进 prompt" | 新增 AI 治理四列规范 `data_class`/`obj_principals`/`acl_epoch`/`taint` + GIN 索引 + 迁移与回填顺序 + "预过滤只是加速不是判定" | 密级/可见性/权限纪元/污点此前散落在 KB、记忆、Gateway 三份文档各写一套列名，实现层会出现四表四口径 | N13+N5+N9 / D2 D6 K7 |
| T30 | §6 | AI 域表结构与四专项不一致；`agent_memory` 按 agent_id 分区；`agent_memory_history` 独立表；`kb_chunk.acl jsonb` 自成体系 | agent_runs/llm_calls/tool_call_log/plan 补列（skill_version/taint/degraded/first_token_ms/effect_declared-vs-decided/补救键）；`agent_memory` 指向 MEMORY §4；history 废止为视图；`kb_*` 按 KB §4 重写，`acl jsonb` 统一成 `obj_principals text[]` | 缺 `skill_version`/`taint` 就查不出批量补救范围；按 agent_id 分区造成同一知识多份互斥副本；两套 ACL 表达使检索与工具授权口径分叉 | N1+N7+N15+N16 / MM4 MM13 K4 K7 |
| T31 | §6（新增表） | 字段级可见性没有唯一定义处 | `ai_field_policy`（object_type, field_path, visible_to[], projection, data_class, effective_from/to） | 报价可见性此前在安全视图、`protected_fields`、kb acl、记忆 sensitivity 各判一次（N14 的字段级实例） | N9+N14 / D4 |
| T32 | §6（新增表） | ToolSpec 只存在于代码常量；外部 MCP 无接入留痕 | `ai_tool_spec`（落库形态，支持灰度/回滚/审计）+ `ai_mcp_server`（fingerprint/baseline_fingerprint/pinned/allowlist/quarantined）+ `ai_mcp_tenant_grant`（两段式：平台预审 + 租户 consent）+ `connector_credential`（cipher/hash/mask/scopes/**audience**/status，禁止 passthrough） | 常量无法版本化与灰度；无 baseline 指纹就没有漂移检测，而 rug-pull 只在"变更"那一刻显形；单侧接入等于把某租户的凭证与配额卖给全部租户 | N6+N22 / D3 D7 D8 D11 |
| T33 | §6（新增表） | 无紧急止血与批量补救的落库形态 | `ai_kill_switch_state` + `ai_remediation_batch`（key JSONB，dry_run 预览，approved_by ≠ created_by） | v0.3 事后处置只有 72h 单条 undo；窗口一过被投毒的写入无收敛手段；kill switch 无表则只能靠改配置热重载 | N7 / D9 |
| T34 | §6 各表约定 | 权限随动无实现口径 | obj_principals 与 acl_epoch 由同一 outbox 消费者同事务重算；分片 UPDATE 分批 ≤5k；回填期实时复核兜底 | 两个消费者会出现"令牌已变、纪元未变"的中间态；v0.3 只有一句"缓存按 perm_version 失效"，没有失效依据 | N9+N14 / D5 |
| T35 | §2/§6 | 密级与污点有被合并成一列的风险 | 显式声明两个维度不可合并，并给出反例（L1 公告可 taint=3；L4 资质可 taint=0） | 合并的结果要么公开信息被过度降级、要么敏感信息被当成可信内容注入 | N5+N13 |
| T36 | §6/§7 | 投影逻辑存在三处实现的风险 | 定义层 = `ai_field_policy`，性能层 = `v_crm_*_visible`，二者之外的投影实现视为缺陷复发；二期由表生成视图 + CI 断言覆盖 | 保留视图是为迁移成本与 RLS；但两套并存必须有一个可校验的主从关系 | N14 / D4 K8 |
| T37 | §7 | AI 交互只有"8 分钟超时 + WS 推卡片"一种形态 | 三档响应形态（interactive 流式 / standard 同步 / batch 异步返回 run_id），WS 增 `ai.stream.delta`/`ai.tool.progress`/`ai.run.status`/`ai.remediation.progress`/`kb.review.pending`；断线按 run_id 续不重跑 | 扫 200 条标讯必然超时，超时后端上不知道该重试还是等待，用户重复点击即成本翻倍；重跑还会产生第二份写入 | N10+N11 / D10 |
| T38 | §7 | 拒绝类错误无统一命名空间 | fail-closed 错误码表（10 个），并标注"可重试/不可重试/降级非错误" | 端上与模型都要能判断"这是没权限还是系统坏了"；混在一起会诱发无意义重试 | N4 / D5 |
| T39 | §7 | 对外 MCP Server 只有一句"只读工具优先" | 指向 TOOLS §12 完整规范；**一期不实现但 W3 先建 `sys_oauth_client` 与 `mcp_call_log` 留痕表** | P2 上线时才发现没有留痕表，等于对外暴露能力却补不了审计；动态客户端注册在 MCP 2026-07-28 已废弃，预注册 + redirect_uri 精确匹配要先定 | N6+N19 / D12 D13 |
| T40 | §7 | 同一机制两个名字（`perm_version` vs `acl_epoch`）；主体令牌闭包无产出点 | 术语统一 `acl_epoch`；认证解析处同产出 `caller_tokens text[]`，服务端算、客户端不可传入 | 交叉校验时会被当成两套机制；`caller_tokens` 是 T29 预过滤列与 D5 判定链的唯一入参，没有产出点就是悬空引用 | N1+N6+N9 / D2 D5 |
| T41 | §6（新增表） | 评测结论与基线无处落库，观测库（ClickHouse，90 天 TTL、不承诺 PITR）被隐含当事实源 | 新增 `ai_eval_gate`（含钉扎字段与 `waiver_id`）+`ai_eval_baseline`+`ai_eval_metric_daily`+`ai_eval_case_ref` | 「当时为什么允许发布」是合规与事故举证的第一问；明细可以过期，结论不行（N31） | N31/N37 / E8、E14 |
| T42 | §2/§6 | 评测数据在平台侧却不受本项目的治理列约束（密级/授权/保留） | dataset item 只存脱敏文本 + 对象引用；`data_class_max` 落 `ai_eval_case_ref`；L4 禁入；保留期分层（trace 90 天 / 结论永久） | 评测库是「别人家数据的副本」，而自托管平台恰好缺审计日志与保留策略（企业版功能）（N37） | N37 / E14 |
| T43 | §2 | 影子租户与 `shadow_*` 表没有落库形态，安全评测只能在真实权限拓扑上跑 | 合成租户 + `shadow_*` 同构影子表 + 内部凭证 `X-Eval-Sandbox`；Effect 断言只查影子表与 mock 连接器记账 | CI 服务账号若能读生产库，评测本身就是一次跨租户读取（N34） | N34 / E11 |
| T44 | §7/§8 | 评测运行与业务 run 的关联只靠字符串约定，跨环境无法对齐 | `trace_id` 三用贯穿 + `ai_eval_case_ref` 双源索引 + Langfuse 三 project（按环境）与租户 tag；API 端点以部署实例 OpenAPI 为准 | 钉扎不成立就无法复现；逐租户建 project 会让开通 SOP 与密钥轮转线性膨胀（N32/N39） | N32/N39 / E9、E16 |
| T45 | §7 | `caller_tokens` 闭包缺 `p:o/p:c/p:s`；TECH 又引入 `p:x:<kind>`，与 TOOLS 的 `p:x` 语义冲突 | 闭包补九类；`p:x` 唯一语义 = 租户内公开；服务身份不自动获得 `p:x`，`p:x` 不得带 id | 按原公式实现会让租户公开/负责人/协作者/审批范围对象全部不可见，实现者通常以通配「修复」，把 fail-closed 变 fail-open（N44） | N44 / D16 |
| T46 | §6 | `ai_skill` 有 `tenant_id`、缺唯一性；`ai_skill_overlay` 按 `skill_version` 绑定且状态枚举与 SKILLS 不一致；`ai_run_context` 与 SKILLS DDL 冲突 | `ai_skill` 改平台资产（无 tenant_id）+ 部分唯一索引；overlay 改 `overlay_schema_version` + `needs_reconfirm/suspended`；`ai_run_context` 拆 header/item | 并发发布会出两个 active；overlay 失效回落到默认对收紧型 overlay 等于放宽；两份 DDL 会让迁移脚本漏列（N46/N63） | N46/N63 / S15、S16 |
| T47 | §6 | `connector_credential` 只有 `(tenant, connector)`，无法按人吊销 | 增 `subject_type/subject_id` + 唯一键；成员级凭证按人吊销 | PRD R17 的离职吊销无法落到凭证层；个人邮箱/MCP 授权只能做成租户共享（N52） | N52 / D23 |
| T48 | §6 | `llm_calls` 无 `kind/cost_pool`；`ai_eval_gate` 缺完整钉扎；`ai_eval_annotation` 表不存在；`kb_search_log` 名称不一致 | 补列/补表/改名；平台评测用 `tenant_id=0` 保留租户；`ai_eval_gate.envelope` 存完整 run_envelope | 评测记账与门禁落库在开发第一周就会卡住，实现方会先建临时表并永久留在生产（N55） | N55 / E22 |
| T49 | §2/§6 | 污点只有整行 `taint`，无法表达字段级；`ai_run_context` 无法同时支持「回放」与「按 zone 聚合」 | 增 `field_taint jsonb`；`ai_run_context` 拆 header + item；`content_manifest_ref` 指向 header | 整行继承会让一次外部写入永久降级该对象所有自动写；两种查询需要不同表形态，后补列会锁表（N49/N63） | N49/N63 / D20 |

> 说明：v0.4 有意把新表都放进本文 §6 而不是各专项文档各自建表。五份专项的 DDL 片段是同一规格的分块呈现（见文档头 v0.4 阅读指引）；迁移脚本以本文为准，专项文档负责语义与判定逻辑。

### 12.2 v0.3 修订（2026-11-16，依据 PRD v0.20 全局评审）

> 本轮依据 PRD v0.20 全局评审（PRD 附录 B）同步修订。下表每项给出问题与原因，"承接"列指向 PRD 附录 B 的条目。

| ID | 位置 | 问题 | 修订 | 原因 | 承接 |
|---|---|---|---|---|---|
| T1 | §2 | `deleted smallint` 存"封存时间戳"会溢出，且无法区分回收站与封存；唯一约束未考虑软删 | deleted_at timestamptz + archive_state；部分唯一索引 | PRD §5.11 回收站可恢复 vs 封存只读是两种状态；不建部分索引，删除后无法重建同编号 | R41 |
| T2 | §2 | 只要求"业务表"有 tenant_id，子表未要求 | 子表全带 tenant_id + 复合外键 | 子表无 tenant_id 时 RLS 无法逐表生效，只能靠 join 父表，漏写即越权 | — |
| T3 | §2 | RLS 示例缺 FORCE、WITH CHECK；`current_setting` 缺省会报错；未规定连接角色与上下文设置方式 | FORCE + WITH CHECK + 非 owner 角色 + SET LOCAL + worker 按租户拆分 + fail-closed | owner/BYPASSRLS 角色会绕过 RLS；会话级 set_config 在连接池下会串租户；worker 无上下文时行为未定义 | R12 |
| T4 | §7 | JWT 内嵌 memberships/roles；X-Tenant-Id 缺失用默认租户 | JWT 只含身份；角色按请求解析 + 权限纪元失效（v0.3 写作 `perm_version`，v0.4 统一为 `acl_epoch`，见〔T40〕）；X-Tenant-Id 必填 | 权限回收不能等 token 过期（离职场景）；默认租户会导致写错租户 | R10 |
| T5 | §3 | sys_tenant_relation 写"多对多" | UNIQUE(biz_tenant_id)，一对多 | PRD 规定子公司唯一归属一个集团；多对多会让查重与集团视图口径歧义 | R12 |
| T6 | §3 | sys_user.status 含"待激活/离职" | 移到 sys_membership；user 只保留 正常/锁定/注销 | 统一身份跨租户，离职是对某个租户而言的 | — |
| T7 | §4.6 | perf_target 用 tenant_id NULL 表示集团 | 集团目标落在集团账户租户；owner_type 五级；Σ下级≥上级校验 | NULL 与 RLS 不兼容；分解约束来自用户确认 | R25/R26 |
| T8 | §3 | sys_role 混入集团侧角色 | sys_role 只放业务角色；集团角色统一在 sys_group_role（补 group_admin） | 两处授予同一类角色会产生双源权限；PRD 新增集团账户管理员 | R8 |
| T9 | §4.5 | 合同 check_status 0–8 混装生命周期与审批 | lifecycle_status + check_status 双维度；pack/core 前置不同 | 单字段无法表达"生效后发起作废审批中"等组合状态 | R1 |
| T10 | §4.3 | is_end 只有中标/失标/无效；撞单状态挂在投标申请 | end_type + close_reason_code；撞单字段移到商机 | 核心模板需要通用的赢单/输单/关闭；撞单是项目维度（PRD §11-9） | R1/R36 |
| T11 | §2/§4 | 手机号等明文存储，未定义加密与查找方式 | cipher/hash/mask 三列制 | PRD §8 要求敏感字段加密；加密后还需要能精确查重 | R39 |
| T12 | §4.7 | 照抄基线开源方案的 EAV 四件套 | crm_field 定义 + 主表 ext jsonb + GIN | EAV 查询/筛选/NL2SQL 代价高；jsonb 在 PG 下原生高效且与 RLS 一致 | — |
| T13 | §1/§7 | WS 未说明多实例扇出与断线补发 | Valkey pub/sub + event_id + Stream 补发 | 多 api 实例下事件会丢；APP 网络切换后卡片丢失 | — |
| T14 | §7 | 离线同步未定义冲突处理 | 白名单写入 + base version + 409 SYNC.CONFLICT | 外勤离线是 APP 主场景，静默覆盖会丢数据 | R6 |
| T15 | §4.6 | 轨迹按月分区却要 90 天清理；未落授权前置 | 按日分区 + DROP PARTITION；consent 字段 + 服务端拒收 | 精确保留期与清理成本；个人信息合规要求先授权后采集 | R39 |
| T16 | 头部 | "照抄/平移"表述易导致照搬基线开源 CRM DDL 缺陷 | 声明只参照语义，DDL 重写 | 删除语义、状态码、EAV 等多处已证明不宜照搬 | — |
| T17 | §4.4 | 报价"审定后可见"只在列表接口过滤 | Repository 谓词 + security_barrier 视图 + 读路径回归测试 | 详情、导出、NL 问数、助手、kb 都是泄露出口 | R16/R40 |
| T18 | §6/§7 | 无撤销所需的数据结构 | card 增 auto_applied/undone 与撤销字段；UNDO.* 错误码；撤销流程 | PRD 定义了 72h 撤销窗口与失效条件，需要落库支撑 | R28 |
| T19 | §5 | 审批无改派/超时字段 | 4已改派 + reassigned_from + due_at/sla_hours | 离职、管辖调整、超时升级都需要可追溯的改派链 | R8 |
| T20 | §2/§6 | domain_events 只有 dispatched 布尔，未定义投递语义；写入方不可区分 | outbox（dispatched_at/attempts）+ actor_type | 规则引擎依赖事件驱动，丢事件会使阶段联动失效；审计需区分人/AI/规则 | R3 |
| T21 | §6 | plan.base_version 是对象级 | base_field_versions 字段级 | 对象级判定下活跃商机的 Plan 几乎必然 stale（PRD §5.7.3） | R29 |
| T22 | §4.4 | 申请单状态混入开标/中标/失标/归档；可重复在途 | 状态收敛为制作生命周期；在途唯一部分索引 | 同一事实双存会漂移；同一商机重复投标申请无业务意义 | R14 |
| T23 | §4.3 | 阶段模板只有租户模板，未区分核心/行业包 | crm_stage_template(source) | 用户确认"核心通用 + 行业包覆盖" | R1 |
| T25 | §6 | plan.op 未列举 | 14 项枚举与 PRD 对齐 | 投标申请/报告/撞单申请需要 Plan 类型 | R29 |
| T26 | §1/§4 | 阶段联动/回收/预警的执行方未定义（隐含在 AI 中） | 独立 rules/ 模块，禁止依赖 ai/ | PRD 原则 12：确定性规则不经 LLM，AI 关闭时须照常运行 | R3 |
| T27 | §6 | llm_calls 无 tenant_id/agent_id | 补列，run_id 可空 | 非 Agent 调用无法计费；无 tenant_id 不能建 RLS | R42 |
| T28 | §8 | "跨租户两通道"漏了集团查重；集团视图未限定安全视图 | 三通道；group_reader 只读安全视图；查重为 SECURITY DEFINER 函数 | PRD 三通道原则；查重若直接查询他租户表会突破 RLS | R12 |

> T24 已在评审中合并入 T23，编号保留不复用。

---

变更记录：
- v0.18（2026-11-18）——第十五轮（`REVIEW_FINDINGS.md` v1.15，N189–N192）：**新增 §1.2quater 开发机推理档位**——按用户实际环境（RTX 5090：24GB VRAM / 64GB RAM，多实例 llama.cpp 做开发与评测）把 **llama.cpp 定为开发档主载体**（原生 `/v1/systemone` + GGUF 量化 + 单进程多模型 LRU + `--embedding/--rerank/--mmproj`），给出预算公式、七档显存/内存表、`nova-dev` preset、参数基线与开发/生产边界表；**NInfer/Strata 降为实验位**（无 `/v1/systemone`、个人项目、不入验收路径）；**原则 5 增补"判定器结论 = 载体 × 权重 × 量化 × KV 精度四元组绑定"**（换任一项视同权重变更，开发档结果只作 `smoke` 级证据，不作放行依据）；§1.5 开发档行、§1.4 替换触发条件与退路、endpoint 注册口径（一条 endpoint × 多行 model、`kind=dev` 不进路由与 fallback）同步。生产承载边界不变：vLLM/SGLang 仍是生产唯一路径，llama.cpp 不入镜像、不进 CI。T114–T117
- v0.17（2026-11-18）——第十四轮（`REVIEW_FINDINGS.md` v1.14，N174–N188）：①**清单缺项补齐**——新增 §1.2bis「导出、标识与文档转换链」（python-docx 生成、自研占位符不装 docxtpl、WeasyPrint 禁远程抓取、LibreOffice headless 独立容器 `doc-convert` 为 DOCX→PDF 唯一路径、pypdf 写 Info/XMP、Pillow 剥 EXIF、nh3+DOMPurify 双闸门，含 `render()` 与转换契约与三态失败）与 §1.2ter「安全基线与交付链」（pyotp/fido2/cryptography/boto3/python-magic/pip-audit/trivy/syft/cyclonedx/gitleaks/cosign + 两处刻意自研：架构断言与限流）；②**装配定案**——新增 §1.5（9 处"或/备选"逐个定案与触发判据）；③**载体更正**——撤销第十轮"SGLang 全线移除"：SGLang 上游已原生承载 kev 指针头，改为 vLLM 默认 + SGLang 按需的载体池并给五条选路判据〔T111/T112〕；④新增 §1.6 架构形态决策（**不先建独立 AI 中台**：契约冻结 → 真实业务烧边界 → ≥2 条触发才外抽）；⑤原则重编并新增 9–12（抽取主路径、未登记即不可引入、许可按基座判定、引用必须可验证）；T97–T113 入 §12.1。

- v0.16（2026-11-18）——第十三轮（`REVIEW_FINDINGS.md` v1.13，N161–N173）：§6 新增 **`ai_model_endpoint`（模型能力注册表 = 唯一事实源）** 与 `ai_route_change`（模型侧四类变更留痕，含 `baseline_action`）；`llm_calls` 补 `endpoint_id`/`call_data_class`/`coef_version` 与 `status=interrupted`，**计费与评测口径由自由文本 `model` 改为 `endpoint_id`**；`kb_*` 增加 `embed_profile`（换向量模型成为发布事件）；§11 开放问题 17 给出容量测法；T90–T96 入 §12.1。

- v0.15（2026-11-18）——第十二轮（`REVIEW_FINDINGS.md` v1.12，N159–N160）：`decision_model_registry.serving` 枚举改 `kev-serve / vllm`（载体随权重定——kev 指针头架构 vLLM 不能承载，用自带 kev.serve）；候选注补 kev `v1.0` tag+SHA-256〔T89〕。
- v0.14（2026-11-18）——第十一轮（`REVIEW_FINDINGS.md` v1.11，N157–N158，用户拍板第二次）：`decision_model_registry` 候选注更新——判定器解冻、国产化候选（kev/Chinese Decision 主、JPT/JEV-9B 备），GEV 排除理由更正（网络可用；障碍=Gemma Terms）〔T88〕。
- v0.13（2026-11-18）——第十轮（`REVIEW_FINDINGS.md` v1.10，N153–N156，用户拍板）：推理栈对齐实际环境——Ollama 全线移除，开发档=NInfer/Strata（不入生产）、生产=vLLM+TEI；SGLang 移除；`decision_model_registry.serving` 收窄为 vllm 且登记表置空（GEV 等国外基座 decide 权重暂不引入，W2 试点暂缓）。T87 入修订表。
- v0.12（2026-11-18）——第九轮（`REVIEW_FINDINGS.md` v1.9，N142–N152）：T85 哈希链表名修正（`crm_audit` 废止别名回潮 → `sys_audit_log`/`tool_call_log`）；§1.1 原则 5 的「Gemini decision」改为待核实表述；T86 入修订表。无架构变更。
- v0.11（2026-11-17）——第八轮平台安全基线（`REVIEW_FINDINGS.md` v1.8 N126–N141 + `AI_SECURITY_DESIGN.md`）：§6 新增 11 张基线相关表/列族（`auth_factor`、`auth_session`/`auth_device`、`ai_source_admission`、`ai_observed_action`、`labeling_waiver`、`key_registry`、`sys_audit_anchor`、`data_egress_event`、`security_event`、`decision_model_registry` + `sys_file` 扫描列 + `crm_audit` 哈希链列），§1.1 增判定器与"证据优先"两条原则，T77–T85 入 §12.1。要点：MFA 因子等级只决定动作前置、不进权限交集；`state`/参数摘要按 `data_class` 掩码；审计应用角色仅 `INSERT/SELECT`。
- v0.10（2026-11-17）——跨轮残留收尾（REVIEW_FINDINGS v1.7，N116–N125）：`body_ref(seaweedfs object)`/`object_ref` 清理 MinIO 命名；新增 `ai_mem0` 非迁移 schema 说明；Langfuse 版本改 `v4.x`；见 §12.1 T76。不改变表结构与服务清单。
- v0.9（2026-11-17）——依据多用户记忆框架调研（T73–T75）：记忆选型落地为「自研 `agent_memory` 主账 + Mem0 OSS 写侧候选抽取」；§1.1 增按职责分层判定开源；§1.2 增 Mem0 OSS 行、记忆行改写；§1.4 增替换触发；`ai_mem0` 可重建。
- v0.8（2026-11-17）——依据 `REVIEW_FINDINGS.md` v1.5（N96–N115，第五轮开源技术选型评审）。主要内容：**§1 新增 §1.1–§1.4 技术选型唯一事实源**（开源总表 + 模块映射 + 商业例外 + 替换触发条件，T60）；Valkey/SeaweedFS 替代 Redis 7.4/MinIO 社区版（T61）；pgvector 0.8 iterative scan 与中文 FTS 更正（T62/T63）；vLLM/TEI/PaddleOCR/FunASR 服务化（T64）；OpenBao、FunASR、Qwen2.5-VL、解析栈、RN 库级选型（T65–T69）；Langfuse 许可边界与 Taskiq 替代 ARQ（T70/T71）；AGPL 隔离（T72）。
- v0.7（2026-11-17）——依据 `REVIEW_FINDINGS.md` v1.4（N64–N95，第四轮全局评审）。主要内容：**本文 §8.1 集团视图通道定稿**（owner-definer 安全视图，T50）与**新增通道 0 跨租户读写基础机制**（SECURITY DEFINER + 双侧审计，T51）；`connector_credential` 唯一键 NULLS NOT DISTINCT、`kb_document` 八态、OPS 自建五表与 sys_file 收编本文 §6（T52）；状态机迁移与六处唯一约束补齐（T53/T54）；迁移不迁移清单（T55）；开放问题 3/7/12/13/14 定案关闭（T56）；acl_epoch 同步/异步口径澄清（T57）；plan.op 扩 16 项（T59）。
- v0.6（2026-11-17）——依据 `REVIEW_FINDINGS.md` v1.3（N44–N63）与五份专项回写（详见 §12.1，T45–T49）。主要内容：`caller_tokens` 闭包补全与 `p:x` 语义定案（T45）；`ai_skill`/`ai_skill_overlay` 唯一性与版本绑定（T46）；凭证 subject 维度（T47）；`llm_calls.kind/cost_pool`、`ai_eval_gate.envelope`、`ai_eval_annotation`、`kb_search_log`（T48）；`field_taint` 与 `ai_run_context` header/item 拆分（T49）。本版不新增业务面，只修正会导致建错表/判错权限的列与约束。
- v0.5（2026-11-17）——依据 `REVIEW_FINDINGS.md` v1.2（N24–N43）与评测专项 `AI_EVAL_DESIGN.md` 回写（详见 §12.1，T41–T44）。主要内容：**§6 新增评测四表** `ai_eval_gate`（门禁结论 + 钉扎字段 + waiver）、`ai_eval_baseline`、`ai_eval_metric_daily`（score 聚合永久副本）、`ai_eval_case_ref`（用例双源索引）；明确「trace 明细在 ClickHouse 有 TTL、结论与基线在 PG 永久」的分层（N31）；`shadow_*` 影子表与合成租户作为安全评测执行形态（部署形态见 OPS §1.2 的 `ai-eval-sandbox` 无出网容器，N34/N35）；开放问题 6 以 EVAL §9.1 采样口径关闭。
- v0.4（2026-11-17）——依据 `REVIEW_FINDINGS.md`（N 系列）与四份专项文档回写（详见 §12.1，T29–T40）。主要内容：**§2 新增 AI 治理四列规范**（data_class / obj_principals / acl_epoch / taint，含索引与回填顺序）；§6 AI 域表结构按专项重写（agent_memory 改单表 + history 废止为视图、kb_* 加 doc_version 与待审区、补 skill_version/taint/degraded/first_token_ms 等补救与归因列）；**新增 10 张治理表**（ai_skill / ai_skill_overlay / ai_run_context / ai_principal / ai_field_policy / ai_tool_spec / connector_credential / ai_mcp_server / ai_mcp_tenant_grant / ai_kill_switch_state / ai_remediation_batch）；§7 三档响应形态与 WS 流式/进度事件、fail-closed 错误码命名空间、`caller_tokens` 产出点与 `acl_epoch` 术语统一、对外 MCP Server 指向 TOOLS §12 并提前建留痕表；§11 开放问题 9–14。
- v0.3（2026-11-16）——依据 PRD v0.20 全局评审修订 T1–T28（详见 §12.2）。主要内容：删除语义与 RLS 加固、子表租户化、JWT 瘦身与租户头必填、集团一对多与管辖默认空、rules/ 规则引擎模块、撤销与字段级 stale 的数据结构、投标申请/合同状态重构、EAV 改 jsonb、敏感字段加密、跨租户三通道。
- v0.2 ——接入 Langfuse（LLM 工程观测层，AI_DESIGN §10）：§1 技术栈补 `ai/…/obs` 模块、OTLP 双导出、ClickHouse 与 langfuse 服务；§6 `agent_runs.trace_id` 定义三用规范、`llm_calls` 明确计费事实源定位；§11 增开放问题 6。
- v0.1 初稿。

