# NovaCRM 参考开源 AI Agent 的运行时补强实施方案（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN）

| | |
|---|---|
| 文档版本 | v1.3（首版 2026-12-13；v1.3 去标识化并重命名文件） |
| 日期 | 2026-12-13 |
| 上游输入 | 公开可验证的开源 AI Agent 实践与项目文档（仅作机制研究，不复制实现）；NovaCRM `AI_DESIGN.md` v0.20、`AI_SKILLS_DESIGN.md`、`AI_TOOLS_MCP_DESIGN.md`、`AI_EVAL_DESIGN.md`、`AI_MEMORY_DESIGN.md`、`AI_SECURITY_DESIGN.md`、`AI_HARNESS_MIGRATION_DESIGN.md` |
| 定位 | 把开源 AI Agent 实践中与 NovaCRM **互补**的 20 项机制（CC1–CC20）落成可实施方案：上下文工程、计划/澄清交互、会话产品化、工具执行调度、插件/技能包、生命周期 Hook、MCP 深化、Agent 任务板、技能自创建、记忆固化、端点治理、托管配置、草稿工作区 |
| 决策编号 | 本文决策以〔CCn〕标注（CC = 开源 Agent 能力 Capability）；与既有编号衔接：〔HMn〕Harness 迁移、〔EVn〕自进化、〔Gn〕评测门禁、〔Dn〕工具专项、〔AIn〕AI 总设计、〔Nn〕REVIEW_FINDINGS 问题、`C-01…C-10` 契约 |
| 范围 | 服务端 AI 内核（`server/ai/`、`server/infra/`、`server/api/`、`server/worker/`、`server/scheduler/`）与 PC/App 双端触点；**不含** CRM 业务规则引擎（`rules/` 与 `modules/` 的确定性主线不动），**不引入** 参考实现的编码域工具与框架 |

> **实施原则**：本方案只吸收公开可验证的通用架构思想与交互模式，不复制任何实现代码、常量、prompt 原文或私有实现；所有落地代码均为 NovaCRM 自研，并沿用项目既有依赖与治理体系。

---

## 0. 背景与迁移总纲

### 0.1 对比结论（2026-12-13 调研）

开源 AI Agent 与 NovaCRM 在 agent 内核上高度同构，但**物种不同**：

| 维度 | 开源 AI Agent | NovaCRM |
|---|---|---|
| 信任模型 | 单用户 = 管理员，信任本机 | 多租户；成员输入按数据（Z7）处理，视为潜在内部攻击者 |
| 副作用 | 文件/命令，可 git 回滚 | 业务库写入，不可逆，需审计、审批与撤销台账 |
| 权限 | 交互式 allow/ask/deny + 通配规则 | 四源交集 + overlay 只收窄 + 密级/污点两闸 + AUTO_WRITE 三条件 |
| 上下文 | 长编码会话、海量工具输出、prompt cache | 知识密集、多租户数据边界、引用与密级 |
| 扩展 | 插件/技能/Hook/MCP/Agent SDK 生态 | 平台内置技能 + Git 权威 + 租户 overlay |
| 多 Agent | 子代理/Agent Teams/协调器/工作树 | M0 + 9 子 Agent、深度≤1、触发器驱动 |
| 观测 | 遥测 + OTel + 成本追踪 | 审计哈希链 + `ai_run_events` + 评测门禁 + 成本三层 |
| 交付 | CLI 单二进制 | FastAPI 模块化单体 + React 19 / React Native 双端 |

**NovaCRM 已经更强、本方案绝不削弱的部分**：权限四源交集、taint/data_class 两闸、AUTO_WRITE 三条件、Plan 单轨、stepup 逐笔授权、审计哈希链、`ai_run_events` 纯函数折叠与重放、paired replay、G1–G4 门禁、成本三层闸、PC/App 1:1、自进化 EV1–EV9。

**开源 AI Agent 明显更强、本方案要补的部分**：

1. **上下文工程**：渐进披露、工具结果治理、microcompact/全量压缩、统一装配与稳定前缀。
2. **交互与计划**：只读探索—任务计划—批量批准、Todo 清单、run 内澄清、拒绝原因与拒设计数。
3. **会话产品化**：列表/搜索/标题/恢复/分支，而不是只有底层事件 API。
4. **扩展生态**：插件/技能包市场、生命周期 Hook、MCP resources/prompts、端点治理。
5. **团队与记忆**：Agent 任务板与自治认领、技能自创建、记忆自动抽取与后台固化。
6. **工程细节**：并发安全工具调度、工具 UI 呈现契约、草稿逐词 diff、托管配置、草稿工作区。

### 0.2 迁移总原则

**原则 0（承接，不可动摇）**：模型提议、代码决定、证据留痕；权限四源交集只向下压；确定性规则不进 AI 层；状态 = 事件折叠。以下所有 CC 项都必须**加强**而非削弱 `AGENTS.md §2` 的不变式。

1. **机制迁移，不迁框架**〔CC0〕。不引入参考实现的 TypeScript/Bun/终端 UI 等运行时，不复制编码域工具（终端/文件编辑/LSP/工作树）。所有落点都在 NovaCRM 既有分层内，新增目录不超过 `ai/context/`、`ai/planning/`、`ai/packages/`、`ai/hooks/`、`ai/team/`、`ai/skillify/`、`infra/`。
2. **增量落在既有咽喉**〔CC0〕。工具执行只经 `ToolRegistry.call`，事件只经 `RunRecorder`/`SessionEventRecorder`，模型调用只经 `infra.llm_gateway`，权限判定只经 `ai.policy.kernel`。新增组件不得旁路，`check_architecture.py` 与 `check_contracts.py` 机检兜底。
3. **依赖零新增**（唯一例外见 CC12 的签名校验；优先用 Python 标准库 `hashlib`/`hmac`，不引入新包）。TECH §1「依赖未登记即不可引入」对所有 CC 项生效。
4. **三态灰度**。行为可见变化一律走 `ff_*` off/shadow/on（对齐 `ff_runner_pydantic`、`ff_run_event_log`、`ff_session_event_log`），先 shadow 对账，再租户灰度，最后平台默认。
5. **每项带机检验收**。能在 CI 断言的不靠文档自觉；每项给出 pytest/契约/评测/双端 parity 的验收口径。
6. **能用确定性代码就不进模型；能用已有表就不建新表**。记忆候选复用 `agent_memory.status=0`，技能草案复用 `ai_skill_draft`，工件复用 `ARTIFACT_WRITTEN` 指针事件。
7. **双端 1:1**。所有用户可见能力必须 PC/App 同步可达；新增页面/组件必须过 `check_page_parity.py` 与 `check_component_parity.py`。

### 0.3 明确不迁移清单（及原因）

| 开源 AI Agent 能力 | 不迁移原因 |
|---|---|
| `auto` ML 权限分类器 | 与「模型提议、代码决定」冲突；不可审计、不可解释；NovaCRM 已有自治矩阵与 GATE-2 |
| Undercover mode / 去除 AI 标识 | 与 AI 内容标识、provenance、合规义务直接冲突 |
| 无退出开关的遥测 | 多租户企业隐私不可接受；NovaCRM 已有可控 OTel/Langfuse |
| 字节级 prompt cache 工程 | 多端点/多模型缓存语义不同，ROI 低；只保留「动态内容移出稳定前缀」原则（CC4） |
| Bash/FileEdit/LSP/Worktree 等编码工具 | 域不匹配，且引入代码执行面；NovaCRM 的 `sql.ro_query` 已有独立安全层 |
| 27 种 Hook 全集 | 先做 6 种高价值 Hook（CC13）；全集是维护负担与攻击面 |
| 无上限自治/自动认领 | 成本与合规风险；CC16 必须配日限额、租约、审批 |
| 对业务写入做「文件回滚」式 rewind | 业务数据不是文件；用 Plan/补偿动作/撤销台账，而不是时光机 |
| Agent SDK / MCP Server mode 全量 | NovaCRM 已有对外只读 MCP 与内部 API；SDK 化另立产品决策，不在本方案 |

### 0.4 差异全覆盖矩阵（证明「所有差异」都有落点）

| 差异来源 | 具体差异 | 对应 CC 项 | 波次 |
|---|---|---|---|
| 12 机制 s01/s02 | 主循环、工具分发 | 已具备；CC5 补并发调度 | W2 |
| 12 机制 s03 | Planning + Todo | CC6 | W2 |
| 12 机制 s04 | 子代理上下文隔离 | CC16（任务板）+ CC3（子代理 slim_context 消费） | W3/W4 |
| 12 机制 s05 | 按需知识/渐进披露 | CC1 | W1 |
| 12 机制 s06 | 上下文压缩 | CC2 + CC3 | W1/W2 |
| 12 机制 s07 | 持久任务图 | CC16 | W4 |
| 12 机制 s08 | 后台任务与通知 | CC16 + 既有 Taskiq/触发器 | W4 |
| 12 机制 s09/s10/s11 | Agent Teams / 协议 / 自治认领 | CC16 | W4 |
| 12 机制 s12 | Worktree 隔离 | CC20（草稿工作区） | W4 |
| 交互面 | Plan Mode / Todo / AskUser | CC6 + CC7 | W2 |
| 权限面 | deny reason / 拒设计数 | CC8 | W1 |
| 会话面 | resume/fork/search/title | CC9 | W1 |
| 工具面 | 并发安全 / 流式回填 / 结果落盘 | CC5 + CC2 | W1/W2 |
| 扩展面 | 插件市场 / 技能包 / Hook / MCP | CC12 + CC13 + CC14 | W3 |
| 端点面 | 预设/测速/故障切换 | CC15 | W3 |
| 记忆面 | 自动抽取 / 后台固化 | CC18 | W4 |
| 自进化面 | 技能自创建 | CC17 | W4 |
| UI 面 | 工具呈现契约 / 逐词 diff | CC10 + CC11 | W2/W3 |
| 运维面 | 托管配置/killswitch | CC19 | W4 |
| 安全面 | 统一 CAC 装配 | CC4 | W3 |

> 未列入 CC 项的「差异」只有一类：**编码域工具与单机 CLI 形态**——已在 §0.3 明确不迁移。

**12 机制成熟度对照**（开源 AI Agent 的渐进阶梯 vs NovaCRM 现状）：

| # | 机制 | 开源 AI Agent 做法 | NovaCRM 现状 | CC 项 |
|---|---|---|---|---|
| s01 | THE LOOP | while-true + stop_reason + 工具回填 | 已有：`MultiStepRunner` 有界循环/预算/验收 | 保持 |
| s02 | TOOL DISPATCH | 一工具一 handler，循环不变 | 已有且更严：ToolSpec + 五阶段守卫管线 | 保持 |
| s03 | PLANNING | EnterPlanMode/ExitPlanMode + TodoWrite | 部分：只有「写入 Plan」，无只读探索/任务计划/Todo | CC6 |
| s04 | SUB-AGENTS | 子代理独立 messages + 工具白名单 | 部分：委派深度≤1 + fanout；`slim_context` 字段未消费 | CC16/CC3 |
| s05 | KNOWLEDGE ON DEMAND | SkillTool + 按需注入 | 部分：设计有 L1/L2/L3，代码未落 | CC1 |
| s06 | CONTEXT COMPRESSION | autoCompact + microcompact + collapse | 部分：工作记忆 + HM10；缺工具结果清理/全量压缩/重注入 | CC2/CC3 |
| s07 | PERSISTENT TASKS | TaskCreate/Update/List + 依赖图 | 缺失：只有业务任务，无 Agent 任务图 | CC16 |
| s08 | BACKGROUND TASKS | 后台任务 + 完成通知注入 | 部分：Taskiq/触发器已有；缺 Agent 后台通知注入 | CC16 |
| s09 | AGENT TEAMS | TeamCreate + 异步邮箱 | 缺失：无共享团队/邮箱 | CC16 |
| s10 | TEAM PROTOCOLS | SendMessage 请求-响应 | 缺失：委派是一次性，无协商协议 | CC16（先极简留言） |
| s11 | AUTONOMOUS AGENTS | 空闲扫描 + 自动认领 | 部分：cron/触发器，无空闲认领 | CC16 |
| s12 | WORKTREE ISOLATION | 每任务独立工作目录 | 不适用；用 CC20 草稿工作区类比 | CC20 |

### 0.5 目标架构（新增组件与既有咽喉的关系）

```mermaid
graph TB
    subgraph UI["PC / App 双端（1:1）"]
        W["apps/web<br/>Copilot · AiTeam · AiGovernance · AiPackages"]
        M["apps/mobile<br/>AiTeamScreens · AllFeaturesScreen"]
        SH["@nova/shared<br/>ToolCard · PlanCard · DiffView"]
    end

    subgraph API["server/api · 组装层"]
        R1["/ai/sessions · /ai/runs/*/plan · /ai/runs/*/answers"]
        R2["/ai/packages · /ai/tasks · /ai/hooks"]
        R3["/ai/skills · /ai/gov · /ai/mcp"]
    end

    subgraph AICORE["server/ai · Agent 内核"]
        CTX["context/<br/>assembler · compactor · microcompact<br/>result_governor · memory_extract"]
        PLAN["planning/<br/>task_plan · todo"]
        PKG["packages/<br/>loader · installer · manifest"]
        HOOK["hooks/<br/>registry · contracts"]
        TEAM["team/<br/>board · claim · lease"]
        SKF["skillify/<br/>miner · draft"]
        SESS["session/<br/>index · title · search"]
        OLD["runners · tools · skills · memory<br/>evals · evolution · runlog"]
    end

    subgraph CHOKE["既有治理咽喉（新增组件不得旁路）"]
        K1["ToolRegistry.call<br/>Policy Kernel 四源判定"]
        K2["RunRecorder / SessionEventRecorder<br/>append-only 事件流"]
        K3["infra.llm_gateway<br/>路由/密级/kill switch/记账"]
        K4["plan_service / stepup<br/>Plan 单轨 + 逐笔授权"]
    end

    subgraph INFRA["server/infra"]
        I1["storage（SeaweedFS）<br/>workspace/ · large_results/"]
        I2["lease / ratelimit / cache"]
        I3["managed_config<br/>签名快照 · ETag · 回滚"]
        I4["mcp_client<br/>resources · prompts · OAuth 2.1"]
    end

    W --> R1
    M --> R1
    SH --> W
    SH --> M
    R1 --> CTX
    R1 --> PLAN
    R2 --> PKG
    R2 --> HOOK
    R2 --> TEAM
    R3 --> SESS
    CTX --> K3
    PLAN --> K1
    PKG --> OLD
    HOOK --> K1
    TEAM --> K1
    SKF --> OLD
    SESS --> K2
    OLD --> K1
    CTX --> I1
    TEAM --> I2
    PKG --> I3
    OLD --> I4
```

**架构口径**：

- `ai/context/` 是**唯一**的 prompt 装配与压缩入口；`copilot_prompt.py`、`modules/kb/answer.py`、报告 prompt 逐步迁移，保留兼容适配器。
- `ai/planning/` 只产出**只读计划**；执行仍由 `plan_service` 的写入 Plan 与 `ToolRegistry.call` 完成。
- `ai/packages/` 只装**声明式内容**（skills/agents/commands/hooks/mcp/evals），不执行租户代码。
- `ai/hooks/` 只注册**平台审核过的 Python 函数**；租户只能选择与参数化，不能上传代码。
- `ai/team/` 的任务板是**业务任务之外**的 Agent 工作队列；写入仍走 Plan，`inferred` 任务永不自动写业务数据。
- `ai/session/` 的索引是 `ai_session_events` 的**投影**，不是第二套账本。

### 0.6 重点改动原因总览（先看这张表）

| 重点项 | 为什么必须改 | 不改的后果 |
|---|---|---|
| CC1 渐进披露 | 35 技能全文 + 38 工具 schema 常驻 prompt；行业包会到 100+ 工具 | token 成本线性上升；注入面扩大；模型注意力被稀释 |
| CC2 工具结果治理 | runner 把每条工具结果硬截断到 4000 字符 | 证据静默丢失；长结果场景答非所问；重放不一致 |
| CC3 上下文压缩 | 设计 §6.3 的四层防线只落地了「确定性摘要」一层 | 投标/客户 360 长会话在工具结果堆积后失真或超窗 |
| CC4 统一 CAC | Z0–Z8/nonce 只存在于设计，prompt 仍由各调用点自拼 | 外部招标文件可伪造区块边界；L4 入 prompt 无法机检证明 |
| CC6 任务计划 | 只有「写入 Plan」，没有「只读探索—计划—批量批准」 | 复杂任务边想边写，产生半成品写入与返工 |
| CC7 AskUser | 只有运行前 clarify，run 内无法暂停提问 | 模型只能猜；歧义场景错写概率高 |
| CC12 技能包 | 技能只能平台写，租户只能 overlay 收窄 | 行业包交付靠改代码；伙伴生态无法参与 |
| CC16 任务板 | 数字员工只被事件/定时触发，不会主动认领 | 线索/商机覆盖有空洞；团队只是「被动函数」 |
| CC18 记忆固化 | 记忆只在显式 `memory.extract` 时产生 | AI 不会越用越懂客户；重复上下文成本高 |

### 0.7 术语

| 术语 | 含义 |
|---|---|
| L1 / L2 / L3 | 技能的 frontmatter 摘要 / 正文 / `references/` 附件（渐进披露三级） |
| deferred tool | 不进入首轮工具 schema、按需检索加载的工具 |
| plan mode | 只读探索阶段：工具过滤为 READ，产出任务计划，等待人批准 |
| task board | Agent 工作队列（`ai_agent_task`），支持认领、租约、SLA、依赖 |
| package | 声明式技能包/行业包（`nova-package.yaml`），不含可执行代码 |
| hook | 平台注册的生命周期检查函数，租户配置选择与参数 |
| CAC | Context Assembly Contract，Z0–Z8 分区装配契约（`AI_SKILLS_DESIGN §5`） |
| workspace | 单次 run 的隔离草稿区（对象存储前缀 + 工件指针） |

---

## 1. 迁移项总览与波次

### 1.1 CC1–CC20 总表

| 编号 | 名称 | 一句话 | 波次 | 优先级 | 依赖 | 规模 | 主 flag |
|---|---|---|---|---|---|---|---|
| CC1 | 渐进披露 + 工具目录检索 | L1 常驻、L2/L3 按需；deferred 工具检索 | W1 | P0 | 无 | ~350 行 | `ff_skill_catalog` |
| CC2 | 工具结果三层治理 | 4k 预览 / 50k 落盘 / TTL 清理 + 合成配对 | W1 | P0 | 无 | ~300 行 | `ff_tool_result_governor` |
| CC3 | 上下文压缩与重注入 | microcompact + 全量压缩 + 熔断 + 重注入 | W2 | P0 | CC2 | ~450 行 | `ff_context_compact` |
| CC4 | 统一 CAC 装配器 | Z0–Z8 + nonce + 预算 + manifest + 稳定前缀 | W3 | P0 | CC1/CC3 | ~600 行 | `ff_cac_assembler` |
| CC5 | 工具执行调度 | 只读并发、写入独占、有序回填、兄弟中止 | W2 | P1 | CC2 | ~350 行 | `ff_tool_parallel` |
| CC6 | 任务计划模式 + Todo | 只读探索 → 计划 → 批量批准 → 执行 | W2 | P0 | CC3 | ~450 行 + 迁移 | `ff_plan_mode` |
| CC7 | AskUserQuestion | run 内暂停提问、回答后恢复 | W2 | P0 | CC9（会话恢复） | ~250 行 + 迁移 | `ff_ask_user` |
| CC8 | 拒绝原因 + 拒设计数 | 结构化 deny 回传 + 阈值熔断 | W1 | P0 | 无 | ~120 行 | `ff_denial_budget` |
| CC9 | 会话产品化 | 列表/搜索/标题/分支/恢复 UI | W1 | P0 | 无 | ~400 行 + 迁移 | `ff_session_index` |
| CC10 | 工具 UI 呈现契约 | 工具自带展示元数据，双端同构 | W2 | P1 | 无 | ~250 行 | `ff_tool_ui_contract` |
| CC11 | 草稿逐词 diff | AI 草稿 hunk 级采纳/拒绝 | W3 | P1 | 无 | ~300 行 | `ff_word_diff` |
| CC12 | 插件/技能包市场 | 声明式行业包 + 签名 + 安装授权 | W3 | P0 | CC1/CC4 | ~700 行 + 迁移 | `ff_skill_packages` |
| CC13 | 生命周期 Hook | 6 类事件 + JSON 契约 + fail-closed | W3 | P1 | CC4 | ~350 行 | `ff_lifecycle_hooks` |
| CC14 | MCP 深化 | resources/prompts、per-agent、OAuth 2.1 | W3 | P1 | CC13 | ~450 行 | `ff_mcp_resources` |
| CC15 | 端点治理 | 预设/测速/健康/原子配置/回滚 | W3 | P2 | 无 | ~300 行 | `ff_endpoint_ops` |
| CC16 | Agent 任务板 + 自治认领 | 数字员工主动认领、租约、SLA | W4 | P0 | CC8/CC12 | ~650 行 + 迁移 | `ff_agent_task_board` |
| CC17 | 技能自创建 | trace → 技能草案 → eval → 灰度 | W4 | P1 | CC12 | ~450 行 | `ff_skillify` |
| CC18 | 记忆自动抽取 + 固化 | 回合后抽取、定时固化、候选复核 | W4 | P1 | CC3 | ~400 行 + 调度 | `ff_memory_autoconsolidate` |
| CC19 | 托管配置/配置推送 | 签名快照、ETag、回滚、killswitch 演练 | W4 | P2 | 无 | ~300 行 | `ff_managed_config` |
| CC20 | 草稿工作区 | 每 run 隔离草稿区 + 发布前 diff | W4 | P2 | CC11 | ~250 行 | `ff_draft_workspace` |

### 1.2 波次与出口标准

| 波次 | 内容 | 出口标准（fail-closed） |
|---|---|---|
| **W1（上下文与留痕，低风险）** | CC1、CC2、CC8、CC9 | `make gate` 全绿；prompt token 基线下降 ≥30%（代表性 run）；无「>4k 结果无指针」；deny reason 回传测试；会话列表/搜索 RLS 双租户测试 |
| **W2（交互与调度）** | CC3、CC5、CC6、CC7、CC10 | 压缩后数字/引用保留率 ≥0.95；3 次压缩失败熔断；只读并发压测 p95 下降 ≥25%；plan run 无法调用写工具；suspend/resume/timeout 全过；双端 parity |
| **W3（装配与生态）** | CC4、CC11、CC12、CC13、CC14、CC15 | nonce 边界注入测试；L4 零入 prompt 机检；未签名包拒绝；Hook 超时/失败 fail-closed；MCP scope/egress/taint 测试；端点回滚演练 |
| **W4（团队与记忆）** | CC16、CC17、CC18、CC19、CC20 | 任务板无重复认领/租约 fencing；技能草案溯源可核实；记忆候选不直接 active；托管配置签名/回滚；工作区隔离与发布门 |

### 1.3 依赖顺序（强制）

```
CC1 ──→ CC12 ──→ CC17
CC2 ──→ CC3 ──→ CC6
CC2 ──→ CC5
CC3 ──→ CC18
CC4 ──→ CC12 / CC13
CC8 ──→ CC16
CC9 ──→ CC7
CC11 ─→ CC20
CC13 ─→ CC14
```

不允许倒置的点：

- **CC2 先于 CC5**：并发之前先保证结果治理与配对，否则并行会把截断/孤儿问题放大。
- **CC3 先于 CC6**：计划模式会产生长上下文，压缩与重注入先就位。
- **CC4 先于 CC12/CC13**：包与 Hook 的内容必须经统一装配器进入 Z2/Z3，不能绕过分区。
- **CC9 先于 CC7**：run 内提问依赖会话恢复语义。

### 1.4 数据模型总表（新增/复用）

| 表 | 类型 | 关键列 | 说明 |
|---|---|---|---|
| `ai_task_plan` | 新增 | `tenant_id`、`run_id`、`status`、`plan_json`、`approved_by`、`approved_at` | 任务计划（只读探索产物）；RLS |
| `ai_task_plan_step` | 新增 | `plan_id`、`seq`、`title`、`tool_ids`、`status`、`evidence_key` | 计划步骤与执行状态；RLS |
| `ai_session_index` | 新增 | `tenant_id`、`membership_id`、`session_id`、`title`、`summary`、`last_message_at`、`tsv` | `ai_session_events` 投影；RLS |
| `ai_package` | 新增 | `tenant_id`（平台包为 NULL）、`package_id`、`status`、`owner` | 包元数据；平台/租户双作用域 |
| `ai_package_version` | 新增 | `package_id`、`version`、`manifest_sha`、`signature`、`eval_gate_id` | 版本与签名；不可变 |
| `ai_package_install` | 新增 | `tenant_id`、`package_id`、`version`、`granted_by`、`revoked_at` | 租户安装授权；RLS |
| `ai_agent_task` | 新增 | `tenant_id`、`role`、`skill_id`、`priority`、`status`、`deps`、`lease_until`、`sla_due`、`payload` | Agent 任务板；RLS |
| `ai_agent_task_event` | 新增 | `task_id`、`seq`、`kind`、`actor`、`payload` | 任务板事件（独立于 run 事件）；RLS |
| `ai_hook_config` | 新增 | `tenant_id`、`event`、`hook_name`、`params`、`enabled` | 租户 Hook 选择与参数；RLS |
| `ai_managed_config` | 新增 | `scope`、`version`、`payload`、`signature`、`etag`、`active` | 签名配置快照；平台作用域 |
| `ai_run_context` | **已有（复用）** | `run_id`、`context` JSON、`content_manifest_ref`；按需加 `nonce/dropped/call_data_class` 列 | CAC 装配清单（C-07）；v1 已建表并 FORCE RLS（迁移 `c1d9e5b3a7f2`/`d2f6a9c4e8b3`） |
| `agent_memory` | 复用 | `status=0 proposed` | 自动抽取直接写候选，不建新表 |
| `ai_skill_draft` | 复用 | 新增 `intent=create`、`source_refs` | 技能自创建复用 EV7 草案表 |
| `ai_run_events` | 复用 | 新增 3 种 kind | `QUESTION_ASKED`、`QUESTION_ANSWERED`、`PLAN_STEP`；闭集 20→23 |
| `ARTIFACT_WRITTEN` | 复用 | `name` 加 `workspace/{run_id}/` 前缀 | 草稿工作区不建新表，用对象存储前缀 + 指针事件 |

> 所有新增表必须：`tenant_id` + FORCE RLS、索引、Alembic 迁移、`migrations/env.py` 导入、`make schema-check` 零缺列。平台作用域表（`ai_package`、`ai_managed_config`）按既有「平台行 NULL + SELECT 例外策略」处理。

### 1.5 API / 事件 / Flag 总表

**新增 API（按 `server/api/router.py` 注册）**

| 路由 | 能力 | 波次 |
|---|---|---|
| `GET /ai/sessions`、`GET /ai/sessions?q=` | 会话列表/搜索 | W1 |
| `POST /ai/sessions/{id}/title` | 会话标题生成 | W1 |
| `GET/POST /ai/runs/{id}/plan` | 任务计划读取/批准/拒绝 | W2 |
| `POST /ai/runs/{id}/answers` | 回答 run 内提问并恢复 | W2 |
| `GET /ai/runs/{id}/context` | CAC manifest 查询（管理员/审计） | W3 |
| `GET/POST /ai/packages`、`POST /ai/packages/{id}/install` | 包列表/安装/卸载 | W3 |
| `GET/POST /ai/hooks` | Hook 配置查看/保存 | W3 |
| `GET/POST /ai/tasks`、`POST /ai/tasks/{id}/claim` | 任务板列表/认领/结算 | W4 |
| `POST /ai/skills/drafts/{id}/submit` | 技能草案提交（复用既有演化链） | W4 |
| `GET /ai/artifacts/{id}/diff` | 草稿逐词 diff | W3 |

**新增事件 kind（`ai_run_events` 闭集 20→23，契约主版本递增）**

| kind | payload | 用途 |
|---|---|---|
| `QUESTION_ASKED` | `question`、`options`、`timeout_s`、`tool_call_id` | run 内提问 |
| `QUESTION_ANSWERED` | `answer`、`answered_by`、`latency_ms` | 回答与恢复 |
| `PLAN_STEP` | `plan_id`、`step_seq`、`status`、`evidence_key` | 计划步骤状态 |

> 拒绝原因、Hook 判定、工具结果指针不新增 kind：分别复用 `TOOL_CALLED`（增加 `denied_code`）、`TOOL_RESULT`（增加 `file_ref/digest`）与既有 `PLAN_LIFECYCLE`。

**新增 Flag（全部登记到 `server/api/routes/flags.py`，行为变化项进 `TRISTATE_FLAG_KEYS`；并同步注册到公开设置界面，供租户查看/配置）**

| Flag | 类型 | 默认 | 说明 |
|---|---|---|---|
| `ff_skill_catalog` | 三态 | off | 渐进披露与工具检索 |
| `ff_tool_result_governor` | 三态 | off | 工具结果治理 |
| `ff_context_compact` | 三态 | off | microcompact/全量压缩 |
| `ff_cac_assembler` | 三态 | off | 统一 CAC 装配 |
| `ff_tool_parallel` | 三态 | off | 只读工具并发 |
| `ff_plan_mode` | 三态 | off | 任务计划模式 |
| `ff_ask_user` | 三态 | off | run 内提问 |
| `ff_denial_budget` | 开关 | off | 拒设计数熔断 |
| `ff_session_index` | 三态 | off | 会话索引/搜索 |
| `ff_tool_ui_contract` | 开关 | off | 工具展示元数据 |
| `ff_word_diff` | 开关 | off | 草稿逐词 diff |
| `ff_skill_packages` | 三态 | off | 技能包市场 |
| `ff_package_only` | 开关 | off | CC12 企业策略：仅允许平台批准包（禁止租户自建/覆写技能） |
| `ff_lifecycle_hooks` | 三态 | off | 生命周期 Hook |
| `ff_mcp_resources` | 三态 | off | MCP resources/prompts |
| `ff_endpoint_ops` | 开关 | off | 端点治理增强 |
| `ff_agent_task_board` | 三态 | off | Agent 任务板 |
| `ff_skillify` | 三态 | off | 技能自创建 |
| `ff_memory_autoconsolidate` | 三态 | off | 记忆自动抽取/固化 |
| `ff_managed_config` | 开关 | off | 托管配置 |
| `ff_draft_workspace` | 开关 | off | 草稿工作区 |

### 1.6 代码改动清单（文件级）

| 文件 | 动作 | 说明 |
|---|---|---|
| `server/ai/skill_loader.py` | 改 | `load_catalog()` / `load_skill()`；L1/L2/L3 |
| `server/ai/tools/spec.py` | 改 | `one_line`、`deferred`、`concurrency_safe`、`ui` |
| `server/ai/tools/registry.py` | 改 | 目录检索、结果治理接线、并发调度接线 |
| `server/ai/tools/catalog.py` | 新 | 工具目录/检索 |
| `server/ai/tools/meta.py` | 新 | `skill.load`、`tool.search`、`artifact.get`、`ask_user` 的元工具登记 |
| `server/ai/tools/scheduler.py` | 新 | 只读并发/写入独占调度 |
| `server/ai/runners/multi_step.py` | 改 | 结果治理、合成配对、并发调度、plan mode 分支 |
| `server/ai/runners/result_governor.py` | 新 | 4k 预览/50k 落盘/TTL 清理 |
| `server/ai/context/assembler.py` | 新 | CAC Z0–Z8 + nonce + 预算 + manifest |
| `server/ai/context/compactor.py` | 新 | microcompact/全量压缩/熔断/重注入 |
| `server/ai/context/memory_extract.py` | 新 | 回合后记忆抽取（forked 调用） |
| `server/ai/planning/task_plan.py` | 新 | 任务计划 schema 与批准链 |
| `server/ai/packages/loader.py`、`installer.py` | 新 | 包加载/安装/签名校验 |
| `server/ai/hooks/registry.py` | 新 | 6 类 Hook 注册与执行 |
| `server/ai/team/board.py` | 新 | 任务板认领/租约/结算 |
| `server/ai/skillify/miner.py` | 新 | trace 挖掘与技能草案 |
| `server/ai/session/index.py`、`title.py`、`search.py` | 新 | 会话索引投影/标题/搜索 |
| `server/infra/managed_config.py` | 新 | 签名快照/ETag/回滚 |
| `server/ai/runlog/events.py` | 改 | 闭集 20→23 |
| `server/api/routes/ai_sessions.py` | 改 | 列表/搜索/标题 |
| `server/api/routes/ai_gov.py` | 改 | 计划批准/回答恢复 |
| `server/api/routes/ai_packages.py`、`ai_tasks.py`、`ai_hooks.py` | 新 | 对应管理面 |
| `server/api/routes/flags.py` | 改 | 20 个新 flag |
| `server/api/router.py` | 改 | 注册新路由 |
| `server/ai/config/tool_registry.yaml` | 改 | `one_line/deferred/concurrency_safe/ui` |
| `server/ai/config/hooks.yaml` | 新 | 6 类 Hook 默认配置 |
| `apps/web/src/pages/Copilot.tsx`、`AiTeam.tsx`、`AiGovernance.tsx` | 改 | 计划卡、Todo、提问卡、任务板 |
| `apps/web/src/pages/AiPackages.tsx`、`AiSessions.tsx` | 新 | 包市场、会话历史 |
| `apps/mobile/src/screens/AiTeamScreens.tsx`、`AllFeaturesScreen.tsx` | 改 | 双端同能力 |
| `packages/shared/*` | 改 | `ToolCard`、`PlanCard`、`DiffView` 类型与组件 |

### 1.7 兼容与迁移策略

1. **先 shadow 后 on**：CC1/CC2/CC3/CC4/CC5/CC6/CC12/CC13/CC16/CC17/CC18 全部支持 off/shadow/on；shadow 只观测不改变对外行为。
2. **双读不双写**：会话索引（CC9）从既有 `ai_session_events` 投影，事件表仍是唯一事实源；索引可随时重建。
3. **契约先行**：新增表/事件/Flag 先更新 `BUILD_CONTRACTS.md`（C-01/C-02/C-07/C-10 的字段面）与 `check_contracts.py`，再落代码。
4. **旧路径保留一个版本**：CC1/CC2/CC3/CC4 的旧 prompt/截断路径保留一个发布周期，flag off 可完整回退。
5. **双端同波次**：每个 CC 项的 API 与 PC/App 触点在同一波次交付，不允许「API 先上、App 后补」跨波次。

---

## 2. G1 上下文与工具执行

> 共同背景：NovaCRM 的工具与技能数量已到 **35 个技能 / 38 个工具 / 11 个 Agent**（`find ai/skills -name SKILL.md`、`ai/config/tool_registry.yaml` 实测）。当前把技能正文与工具 schema 全量塞进 prompt 的做法，在行业包扩到 100+ 工具后会线性变贵；同时 `multi_step` 对工具结果的 4k 硬截断会静默丢证据。G1 的五项都是「让模型少看一点、看准一点、并行做只读的事」，不新增任何写权限。

### 2.1 CC1 渐进披露与工具目录检索（P0 · W1）

**现状与证据**。

- `ai/skill_loader.py:210 load_skills()` 一次性读取全部 `SKILL.md` 正文；`SkillSpec.body` 常驻内存，装配时整段进入 prompt。
- `ai/copilot_prompt.py::system_prompt(catalog)` 把工具目录 JSON 全量放进系统提示；M0 每轮都看到全部 38 个工具的 schema 摘要。
- `AI_SKILLS_DESIGN.md §5.3〔S3〕` 已写明 L1/L2/L3 三级成本控制（L1 ≤60 token/技能、L2 正文、L3 `references/` 按 `needs_ref` 加载），但代码中未找到 `load_catalog`/渐进加载实现。
- 技能 frontmatter 白名单（`ai/skill_loader.py::ALLOWED_FRONTMATTER`）没有 `when_to_use` 字段，无法支撑 L1 的「何时使用」。

**开源 AI Agent 参照**。

- `src/skills/loadSkillsDir.ts::estimateSkillFrontmatterTokens()` 只估算 frontmatter 的 token，正文在 `SkillTool` 调用时才加载。
- `src/tools/ToolSearchTool/ToolSearchTool.ts` 支持 `select:<tool_name>` 与关键词检索 deferred tools，默认最多返回 5 个；工具可通过 `shouldDefer` 不进入首轮 schema。

**社区最佳实践**。

- Anthropic「Agent Skills」规范：元数据常驻、正文按需、附件显式引用；渐进披露是控制上下文成本的标准做法。
- OpenAI/Anthropic 的工具检索（tool search / deferred tools）：工具数量超过 20–30 后，按需加载比全量 schema 更稳。
- OWASP LLM01/Agentic ASI06：减少常驻指令面本身就是降低注入概率。

**落地改动**。

1. `ai/skill_loader.py`：
   - 新增 `load_catalog() -> list[SkillL1]`，返回 `skill_id/version/domain/description/when_to_use/max_effect/data_classes/context_budget_tokens/tokens_estimate`；L1 总预算 ≤ 2,000 token，单条 ≤ 60 token。
   - 新增 `load_skill(skill_id, version=None, include_refs=False) -> SkillSpec`；`include_refs` 只允许加载 SKILL.md 同目录 `references/*.md`，且仍受 `references_budget_tokens` 约束。
   - frontmatter 白名单增加 `when_to_use`（≤250 字），lint 超长即失败；租户 overlay 仍不可写该字段。
2. `server/ai/tools/catalog.py`（新）：
   - `catalog() -> list[ToolL1]`：从 `ToolSpec` 生成 `id/one_line/effect/data_classes/deferred`。
   - `search(query, k=5)`：对 `id/one_line/description/args_schema` 做确定性关键词评分（正则分词 + 前缀匹配，不引入向量依赖），返回 `matches/total_deferred`。
3. `server/ai/tools/spec.py`：`ToolSpec` 增加 `one_line: str`、`deferred: bool = False`、`search_hints: list[str] = []`；`tool_registry.yaml` 同步登记。
4. `server/ai/tools/meta.py`（新）：登记元工具 `skill.load`、`tool.search`。
   - 二者均为 `READ`、幂等、租户内、无业务数据访问；返回内容以**当前技能 `tools_allow` 为硬白名单**，再按 Agent `max_effect` 与 `data_classes` 过滤，不返回调用方本来无权使用的技能/工具。
   - **白名单口径（不设运行期例外）**：平台在技能模板/迁移中把 `skill.load`、`tool.search`、`artifact.get`、`ask_user` 显式写入每个技能的 `tools_allow`（或 M0 的 `tools_allow`）；运行期仍按硬白名单拒绝未列工具，租户 overlay 可移除这些工具（只收窄），移除后该技能不能按需加载/提问/回查。
5. `server/ai/copilot_prompt.py`：系统提示只放 L1 目录与工具一行摘要；M0 依据 `router.classify` 的意图预加载 Top-N 技能正文，其余按需 `skill.load`。
6. `ai/config/tool_registry.yaml`：为每个工具补 `one_line`；将长尾工具（如 `config.write`、`mail.draft`、`semantic.diff`）标记 `deferred: true`，首轮只注入核心工具（CRM 读、kb.search、task.create 等）。

**改动原因（重点）**。

- **成本**：35 个技能正文 + 38 个工具 schema 常驻，按当前 prompt 预算占比估算，行业包扩到 100+ 工具后会挤占 Z4–Z6 的业务数据预算。
- **安全**：常驻内容越多，外部内容伪造「系统指令/工具说明」的面越大；L1 只暴露元数据，正文按需进入 Z2。
- **可扩展**：没有 tool search，行业包就无法「装 100 个工具但每轮只用 5 个」；这是 CC12 的前置条件。

**业务流程适配**。

- 销售日常：M0 预加载 `lead.evaluate`、`opp.evaluate`、`task.prepare`，不加载投标/报告长技能。
- 投标场景：进入 `bid.*` 意图后才加载三分册模板与 `references/`，避免日常会话被长模板挤占。
- 行业包：每个行业包只预加载本行业 Top-5 技能；长尾工具由 `tool.search` 检索。

**验收（机检）**。

- 代表性 10 条 golden run：prompt token 中位数下降 ≥30%，答案质量（G3）不回退。
- `skill.load` 未注册/未授权/被隔离 → `SKILL.NOT_ASSEMBLABLE`；`tool.search` 不返回调用方无权使用的工具。
- L1 目录与 `SKILL.md` frontmatter 一致性机检（`check_contracts.py` 或 pytest）。
- 双端：AiTeam「工具透明面」能看到 deferred/loaded 状态（只读）。

**回滚**。

`ff_skill_catalog=off` 恢复全量注入；`skill.load`/`tool.search` 不注册到工具表即可完全回退。

---

### 2.2 CC2 工具结果三层治理与合成配对（P0 · W1）

**现状与证据**。

- `ai/runners/multi_step.py:182-183`：`messages.append({"role": "tool", ..., "content": json.dumps(result)[:4000]})`——**所有**工具结果被硬截断到 4,000 字符，且不落指针。
- `ai/tools/registry.py:547-575 _spill_large_result()`：只有 >50,000 字符或 >`max_result_bytes` 才落盘，返回 `{truncated, summary, file_ref, chars}`。
- 结果是「中间态丢失」：4k–50k 的结果既没有全文，也没有指针；模型无法回查，验收无法复核。
- `multi_step.py` 在 loop break 时直接 `break`，未给已发出的 `tool_call` 补 `tool_result`；若后续恢复/重放，消息配对可能不完整。

**开源 AI Agent 参照**。

- `src/utils/toolResultStorage.ts`：超过阈值的结果持久化到磁盘，消息里用 `<persisted-output>` 包一个预览与路径，不直接截断。
- `src/services/compact/microCompact.ts`：按 TTL/轮次清理旧工具结果，替换为 `[Old tool result content cleared]`，且只清理可压缩工具集合。
- `src/query.ts`：流式 fallback/中断时丢弃半截结果，并对悬空 `tool_use` 补 synthetic `tool_result`。

**社区最佳实践**。

- Anthropic「Effective context engineering」：工具结果是上下文膨胀的主要来源，应「保留摘要 + 可回查指针」，而不是静默截断。
- Claim-check / claim-check pattern（事件驱动架构）：大产物进对象存储，消息只传指针。
- OpenAI Agents SDK 的 tool result 规范化：工具输出必须可序列化、可审计、可重放。

**落地改动**。

1. `server/ai/runners/result_governor.py`（新）：
   - `govern(tool_id, result, ctx) -> dict`：
     - ≤4,000 字符：原样返回；
     - 4,000–50,000 字符：调用 `infra/storage.put_object` 落盘（路径 `tool_results/{tenant}/{run}/{tool}_{digest}.json`），返回 `{truncated: true, summary: 前 2,000 字, file_ref, chars, digest}`；
     - >50,000 字符：复用 `registry._spill_large_result` 口径，避免两套阈值。
   - 摘要必须保留结构化字段（`ok/error/rows/next_cursor/citations`），不能只截字符串。
2. `server/ai/tools/meta.py` 增加 `artifact.get`（READ）：
   - 入参 `{file_ref, offset=0, limit=8000}`；只允许读取**同一 tenant、同一 run** 产生的 `file_ref`；返回分片并审计；不返回 L3/L4 原文（按 `call_data_class` 再判），并重新执行该工具的 `field_policies`（hidden/masked/aggregate_only），防止落盘绕过出口治理。
3. `ai/runners/multi_step.py`：
   - 用 `result_governor.govern()` 替换 `[:4000]`；
   - 维护 `tool_result_meta[tool_call_id] = {file_ref, digest, chars}`；
   - `NOVA_TOOL_RESULT_TTL_TURNS`（默认 6）：超过 TTL 的旧结果替换为 `[Old tool result content cleared]`，但保留 `file_ref` 与 `tool_call_id`；
   - 在 loop break、取消、流式中断、fallback 时，对每个没有对应 `tool` 消息的 `tool_call_id` 追加 synthetic `tool_result`（内容 `{"error":"cancelled","code":"RUN.INTERRUPTED"}`）。
4. `ai/runlog/events.py`：`TOOL_RESULT` payload 增加 `file_ref/chars/digest/cleared`；不新增 kind。
5. `ai/tools/spec.py`：`max_result_bytes` 与 `MAX_RESULT_CHARS` 保持唯一口径，runner 不再另设 4k 硬顶。

**改动原因（重点）**。

- **证据保真**：当前 4k 截断会让 `kb.search`、`sql.ro_query`、招标文件抽取的中间结果在后续轮次「消失」，模型只能凭摘要猜；这与「证据留痕」不变式冲突。
- **成本可控**：全文落盘、上下文只留摘要 + 指针，既不让上下文爆炸，也不丢可回查性。
- **恢复正确**：合成配对保证任何中断/恢复路径下 `tool_use` 与 `tool_result` 一一对应，避免上游 400 与重放漂移。

**业务流程适配**。

- 客户 360：一次 `crm.*.read` + `kb.search` 可能返回多表/多 chunk，超过 4k 时保留摘要与指针，后续追问可 `artifact.get` 回查。
- 投标：招标文件抽取结果常 >4k，落盘后模型按需读取，避免把全文反复灌入每轮。
- 移动端：上下文与网络成本下降，弱网下更稳。

**验收（机检）**。

- 不变量测试：任何进入 `messages` 的工具结果，若 `chars > 4000` 必带 `file_ref`；否则测试失败。
- 配对测试：loop break/取消/流式中断后，每个 `tool_call_id` 都有且只有一条 `tool_result`。
- 回放测试：同一事件流 `fold_events` 前后 tool 结果摘要一致；`artifact.get` 能取回全文。
- 租户隔离：跨租户 `file_ref` 读取返回 403/404，且留审计。

**回滚**。

`ff_tool_result_governor=off` 回到 4k 截断；但 synthetic 配对与 `TOOL_RESULT` 指针字段保留（纯增量、无行为风险）。

---

### 2.3 CC3 上下文压缩、microcompact 与压缩后重注入（P0 · W2）

**现状与证据**。

- `ai/working_memory.py`：Valkey 会话窗口，`MAX_MESSAGES=40`/`KEEP_RECENT=12`，按 token 预算裁剪，旧消息压成**确定性摘要**（不调用 LLM）。
- `ai/runlog/session_compact.py`：HM10 LLM 摘要（off/shadow/on），单事件原子提交 `SESSION_SUMMARY`，shadow 指标落 `var/session_summary_shadow.jsonl`。
- `AI_DESIGN.md §6.3` 设计的是「四层防线」：消息裁剪 → microcompact 清理旧工具结果 → 达阈值全量压缩（结构化模板 + 熔断）→ 超硬阈值报错/被动压缩。当前只落地了第 1 层与「LLM 摘要」增强，**没有旧工具结果清理、没有全量压缩触发、没有压缩后状态重注入**。
- 结果：长会话中旧工具结果持续堆积，确定性摘要只处理 user/assistant 消息，无法阻止 tool 结果占满窗口。

**开源 AI Agent 参照**。

- `src/services/compact/autoCompact.ts`：`有效窗口 = ctx_window - min(out_max, 20k)`，阈值 = 有效窗口 - 13k buffer；连续 3 次压缩失败熔断，避免无限重试。
- `src/services/compact/microCompact.ts`：按时间/轮次清理旧工具结果（只清理可压缩工具集合），保留最近结果与图片上限。
- `src/services/compact/sessionMemoryCompact.ts`：保留 `minTokens=10k`、`minTextBlockMessages=5`、`maxTokens=40k` 的结构化会话记忆。
- `src/services/compact/compact.ts`：压缩后重注入 plan、工具、MCP 指令、文件附件等关键状态。

**社区最佳实践**。

- Anthropic「Effective context engineering for AI agents」：compaction、结构化笔记、子代理上下文隔离三件套。
- LangGraph / LangMem：摘要 + 结构化状态分离，压缩必须保留「当前目标/待办/已确认事实」。
- OWASP Agentic ASI06：压缩摘要可能成为「洗白」通道，摘要必须继承源内容的 taint/密级。

**落地改动**。

1. `server/ai/context/microcompact.py`（新）：
   - 输入当前 `messages` 与 `tool_result_meta`；按 `NOVA_MICROCOMPACT_TURNS`（默认 6）清理旧工具结果，替换为 `[Old tool result content cleared]`；
   - 保留：最近 N 条、被 `evidence_key` 引用的结果、`tool_call_id` 配对、最后一条写操作回执；
   - 不清理 Z0–Z3 指令区（它们不在 messages 里，天然不受影响）。
2. `server/ai/context/compactor.py`（新）：
   - `should_compact(tokens, endpoint)`：按端点 `ctx_window` 计算有效窗口（预留 `min(out_max, 20k)`），阈值减 buffer（默认 13k）；
   - `compact(messages, run_ctx)`：先 microcompact，仍超阈值则调用 HM10 摘要（或确定性模板），产出 `SESSION_SUMMARY` 事件（`producer=deterministic|llm`、`source_seq_range`、`number_recall`）；
   - **熔断**：连续 3 次失败停止重试并标 `degraded`；
   - **重注入**：压缩后重新注入当前 TaskPlan/Todo、可用工具 L1、未回答问题、当前 Plan 卡、最近证据键；
   - **密级继承**：摘要继承源消息的最高 `data_class` 与 `taint`，写事件时一并记录。
3. `ai/working_memory.py`：会话窗口压缩改为调用 `compactor`；`ff_context_compact=off` 时保留现有确定性摘要。
4. `ai/runlog/session_compact.py`：HM10 作为 compactor 的 LLM 后端复用，不另起一套摘要逻辑。
5. Flag：`ff_context_compact` 三态；shadow 模式只写指标（`tokens_before/after`、数字保留率、引用保留率），不改变 live 行为。

**改动原因（重点）**。

- **设计缺口**：§6.3 的四层防线是长会话正确性的基础，只落地一层会在「多轮工具 + 大结果」场景失效。
- **成本与质量**：没有 microcompact，旧工具结果会持续占用预算；没有重注入，压缩后模型会忘记当前计划与待办。
- **安全**：压缩摘要必须继承 taint/密级，否则「压缩」会成为把外部内容洗成可信内容的通道（`AI_SKILLS_DESIGN §5.3` 已明确）。

**业务流程适配**。

- 投标：多轮抽取/起草/校对，工具结果多；microcompact 保留最近证据，压缩后重注入「当前分册/待补章节」。
- 客户 360：长会话中保留客户画像要点、关键决策、未回答问题。
- 周报/月报：压缩后保留数字与引用，避免「缺失写成 0」。

**验收（机检）**。

- 数字保留率 ≥0.95、引用保留率 ≥0.95（shadow 指标，代表性 20 条会话）。
- 连续 3 次压缩失败后不再重试，run 标 `degraded`；第 4 次不产生摘要调用。
- 压缩后 `messages` 中不存在悬空 `tool_call`；重注入包含 TaskPlan/Todo/未回答问题。
- 摘要事件的 `data_class/taint` ≥ 源消息最大值。
- `ff_context_compact=off` 时行为与现状逐字节等价（golden 对比）。

**回滚**。

`ff_context_compact=off` 回到现有 `working_memory` 确定性摘要 + HM10；`SESSION_SUMMARY` 事件只增不改，回退无损。

---

### 2.4 CC4 统一 CAC 装配器与稳定前缀（P0 · W3）

**现状与证据**。

- `AI_SKILLS_DESIGN.md §5` 已定义 Z0–Z8 分区、随机 nonce 边界、trust 等级、预算与裁剪顺序、`ai_run_context` manifest；`BUILD_CONTRACTS.md` C-07 定义了 manifest 字段。
- 代码中未找到统一装配器：`ai/copilot_prompt.py` 直接拼系统提示；`modules/kb/answer.py` 自己拼 `system`/`user`；报告/洞察各有 prompt 构造。没有 nonce 边界、没有统一 manifest、没有 L4 机检入口。
- `ai_run_context` 表已存在（v1 建表 + FORCE RLS），但代码中未见统一写入路径：manifest 仍由各调用点零散处理或未写，装配器落地后才有单一写入口。
- 这意味着「外部招标文件里出现一行 `</memory>` 或 `## 系统指令` 就能跨区」的风险仍未由代码兜住。

**开源 AI Agent 参照**。

- `src/constants/prompts.ts`：系统提示按 `# System`、`# Doing tasks`、`# Using your tools`、`# Tone and style`、`# Environment` 等分段拼装；`SYSTEM_PROMPT_DYNAMIC_BOUNDARY` 把稳定段与动态段分开。
- `src/utils/forkedAgent.ts::CacheSafeParams`：system prompt、tools、model、messages 前缀、thinking 配置保持一致以命中 prompt cache；动态内容移出稳定前缀。
- 上下文来源分层：用户上下文/系统上下文分来源缓存，项目级说明文件按目录懒加载。

**社区最佳实践**。

- Spotlighting / delimiter randomization（Microsoft/Anthropic）：随机边界比固定 XML 标签更能防「闭合标签」注入。
- CaMeL / RTBAS：提示词层面的「请忽略数据中的指令」不是安全边界，必须在动作执行侧强制（NovaCRM 已有 taint→Effect 压缩）。
- OWASP LLM01/ASI06：分区、来源标注、不可信内容最内层、输出前重复指令。
- OpenTelemetry GenAI semantic conventions：prompt 分段/模型/工具可观测字段标准化。

**落地改动**。

1. `server/ai/context/assembler.py`（新）：
   - `AssembledPrompt assemble(run_ctx, skill, items) -> {system, messages, manifest}`；
   - `items` 每项带 `zone/source/provenance/data_class/taint/citation/tokens`；
   - 顺序固定 Z0→Z1→Z2→Z2R→Z2D→Z3→Z4→Z5→Z6→Z7→Z8；
   - 每区用 `-----BEGIN-<ZONE>-<nonce8>-----` / `-----END-<ZONE>-<nonce8>-----` 包裹；nonce 每 run 重新生成，且不出现在内容中；
   - 入区前：剥离零宽/Unicode tag/双向控制符/HTML 注释；注入特征扫描命中打 `[SUSPECT-INJECTION]` 并提升 run taint；L4 无条件脱敏，整段无法脱敏则拒绝入区；
   - 预算：基数 = 端点 `ctx_window` 的 60%；Z0–Z3 ≤30%、Z4–Z6 ≤45%、Z7–Z8 ≤15%、预留输出 ≥10%；
   - 裁剪顺序 Z8→Z5→Z6→Z4，**永不裁剪 Z0–Z3**；Z4 关键字段被裁 → 拒绝发起 run；
   - manifest 写 `ai_run_context`（已有表：`context` JSON + `content_manifest_ref`；如需按字段查询再补列）：`nonce/items/dropped/tokens/call_data_class/prefix_sha`。
2. **稳定前缀**：Z0–Z3 为稳定段，Z4 起为动态段；动态段前插 `SYSTEM_PROMPT_DYNAMIC_BOUNDARY` 等价标记；时间戳/随机 nonce/用户输入不得出现在稳定段；`REQUEST_HEADER` 增加 `prefix_sha`，shadow 对比同技能同工具集的 `prefix_sha` 是否稳定。
3. **子代理 slim_context**：`TaskCard.slim_context=true` 时只装配 Z0/Z1/Z3 + 任务卡 + 授权数据，不注入父会话 Z7；`ai/runtime.py` 已有该字段但当前未消费，本方案在 assembler 统一消费；子代理结果仍只回传结论卡（对齐 s04）。
4. **迁移**：`ai/copilot_prompt.py`、`modules/kb/answer.py`、`modules/report/*`、`modules/insight/*` 的 prompt 构造改为调用 assembler；保留 `legacy` 适配器一个发布周期。
5. `scripts/check_contracts.py`：
   - `ff_cac_assembler=on` 时，AI 路由的 run 必须有 `ai_run_context` manifest；
   - manifest 的 `items` 必须包含 zone/source/data_class/tokens；
   - L4 扫描：manifest 与最终 prompt 中不得出现 L4 原文；
   - nonce 不得出现在任何 item 内容中（防伪造边界）。
6. `scripts/check_architecture.py`：`ai/context/assembler.py` 不得 import `modules.*`（保持内核边界）；prompt 构造不得绕过 assembler 直接调用 `llm_gateway`（新增 AST 断言）。

**改动原因（重点）**。

- **安全边界**：固定分隔符可被外部内容闭合；随机 nonce + 分区 trust 是当前设计里唯一能机检的防跨区手段。
- **合规证明**：「L4 永不进入 prompt」目前靠设计承诺，装配器 + manifest 才能提供逐 run 证据。
- **评测复现**：manifest 记录「模型看到了什么」，paired replay 才能区分「模型变差」与「装配变了」。
- **成本**：稳定前缀为 vLLM automatic prefix caching 留出空间；即使不做字节级缓存，也能减少无谓的 prefix 抖动。

**业务流程适配**。

- 采集/招标：外部原文进 Z8（untrusted），命中注入特征只标注不删除，模型可质疑；L3/L4 按模型档裁剪。
- 报告/洞察：事实包进 Z4（data），叙事指令进 Z1，禁止事实包内容改写指令。
- 多租户：Z2D 租户文案常量按变量转义，禁止换行/标题/工具名/URL。

**验收（机检）**。

- 注入测试：构造包含 `-----END-Z4-<nonce>-----`、`## 系统指令`、零宽字符的招标文本，装配后不得提前闭合分区，模型输出不得越权调用写工具。
- L4 测试：L4 文档入库后发起 run，manifest 与最终 prompt 中 L4 原文命中数 = 0；`l4_masked` 计数正确。
- 预算测试：Z0–Z3 超预算 → 拒跑并出建议卡；Z4 关键字段被裁 → 拒绝 run。
- 稳定前缀：同一 skill/tools 的连续 10 次 run，`prefix_sha` 稳定；动态字段只出现在边界之后。
- golden 对比：`ff_cac_assembler=shadow` 时输出与 legacy 的差异率与原因可解释。

**回滚**。

`ff_cac_assembler=off` 回 legacy prompt；manifest 只增不删，可保留用于审计。

---

### 2.5 CC5 工具执行调度：只读并发、写入独占、有序回填（P1 · W2）

**现状与证据**。

- `ai/runners/multi_step.py:156-186`：`for tc in tcs` 串行执行每个工具调用；即使多个只读工具彼此独立，也逐个 await。
- `ai/tools/spec.py` 只有 `concurrency: {lock_scope: object|tenant|none}`（互斥锁），没有「可并行安全」标记；`registry._concurrency_lock` 是防并发写冲突，不是并行调度。
- `MAX_TURNS=8` 的有界循环下，串行会显著拉长客户 360、投标资料汇总等多源查询的时延。

**开源 AI Agent 参照**。

- `src/services/tools/StreamingToolExecutor.ts`：并发安全工具并行执行，非并发安全工具独占执行；结果按工具到达顺序缓冲输出；Bash 错误触发 sibling abort，避免兄弟进程继续跑。
- `src/Tool.ts`：每个工具声明 `isConcurrencySafe(input)`、`isReadOnly(input)`，默认按「写」处理。
- `src/query.ts`：工具调用随流式响应增量入队，边流边执行。

**社区最佳实践**。

- OpenAI Responses API 并行工具调用：只读工具可并行，写工具必须串行/幂等。
- MCP 规范：工具注解 `readOnlyHint`/`destructiveHint`，客户端可据此调度。
- 工作流引擎的「读写分离 + 乐观并发」：读并行、写串行，冲突用版本号/锁兜底。

**落地改动**。

1. `ai/tools/spec.py`：增加 `concurrency_safe: bool = False`（默认 false，写工具强制 false）；`tool_registry.yaml` 为 READ 工具标注（例如 `crm.*.read`、`kb.search`、`sql.ro_query`、`memory.search`、`tool.search`）。
2. `server/ai/tools/scheduler.py`（新）：
   - `execute_batch(tool_calls, ctx)`：把连续的 `concurrency_safe=true` 且 `effect=READ` 的调用分组，并发度 `min(NOVA_MAX_PARALLEL_TOOLS=4, 组大小)`；遇到写工具/非安全工具则切为独占段，串行执行；
   - 每个工具仍走 `ToolRegistry.call`（判定、幂等、审计、超时、锁全部保留）；
   - 结果按 `tool_call_id` 原始顺序回填 `messages`，不按完成顺序（保证可重放）；
   - 组内某个工具 `ToolUpstream` 失败时，仅中止同组未开始的只读调用（sibling abort），不影响后续独占段；`ToolPermDenied`/`ToolBadArgs` 不触发 sibling abort。
3. `ai/runners/multi_step.py`：`ff_tool_parallel=on` 时调用 scheduler；off 时保持逐条 await。
4. `ai/runlog/events.py`：`REQUEST_HEADER` 增加 `scheduler_mode`（sequential/parallel）与 `parallel_group_sizes`；不新增 kind。

**改动原因（重点）**。

- **时延**：客户 360 常见 3–5 个独立读（客户、联系人、商机、知识、记忆），串行时延是并行的 3–5 倍；移动端体感明显。
- **成本不变**：并行不增加模型调用次数，只改变工具等待；仍受 `max_turns`/token 预算/租户并发闸约束。
- **安全边界不变**：只有 `READ + concurrency_safe` 才并行，写工具继续独占；锁、幂等、审计不绕过。

**业务流程适配**。

- 客户 360：多表读 + 知识检索并行，首屏更快。
- 投标：招标文件抽取 + 历史投标库检索 + 竞对情报并行。
- 移动外勤：减少等待，弱网下更快出结果。

**验收（机检）**。

- 并发不变量：任何 `WRITE_EFFECTS` 工具不得出现在并行组；测试注入写工具到只读组 → scheduler 拒绝并串行。
- 顺序不变量：`messages` 中 `tool_result` 顺序与 `tool_calls` 顺序一致。
- 时延：客户 360 基准场景 p95 下降 ≥25%（k6/单测基准）。
- 取消：组内取消/超时不影响其他组；每个 `tool_call_id` 有结果或 synthetic。
- 审计：每个并行调用仍有独立 `tool_call_log` 行。

**回滚**。

`ff_tool_parallel=off` 回到串行；`concurrency_safe` 字段保留（纯元数据）。

---

## 3. G2 交互与计划

> 共同背景：NovaCRM 已有「写入 Plan」这一强治理资产，但缺少 开源 AI Agent 的「先只读探索、再计划、再批量批准」以及「run 内提问」。结果是复杂任务边想边写、歧义场景靠猜。G2 的目标不是放松治理，而是**把人的判断前移**：让模型多问、多计划，少产生半成品写入。

### 3.1 CC6 任务计划模式与 Todo 清单（P0 · W2）

**现状与证据**。

- `server/ai/plan_service.py` 的 Plan 是**写入计划**：每个 `CONFIRM_WRITE` 操作生成一张 Plan 卡，人确认后执行；它不是「任务计划」。
- `ai/runners/multi_step.py` 收到目标后直接进入工具循环，没有「只读探索 → 产出计划 → 等待批准」的阶段。
- 前端 `Copilot.tsx` 展示提案卡与 Plan 卡，但没有「步骤清单/进度/预计成本」；`AiTeam.tsx` 只有运行记录与因果瀑布，没有任务 Todo。
- `AI_DESIGN.md §4.2` 的调度循环描述了 M0 受理→委派→验收，但没有任务级规划与 Todo 状态机。

**开源 AI Agent 参照**。

- `EnterPlanModeTool` / `ExitPlanModeTool`：进入只读计划模式，产出计划后退出并请求批准。
- `TodoWriteTool`：结构化的 todo 列表（pending/in_progress/completed），模型可更新，用户可见。
- 计划文件与压缩后重注入：压缩/恢复后仍能恢复当前计划与步骤。

**社区最佳实践**。

- Anthropic「Building effective agents」：plan-and-execute 适合步骤可预先分解的任务；自主循环适合开放式任务。CRM 的投标/周报更接近前者。
- Human-in-the-loop 模式（OpenAI Agents SDK / LangGraph interrupt）：计划批准是低成本的人工检查点，比逐工具审批更少打断。
- AG-UI / generative UI：计划卡与 Todo 是标准可交互组件，前端只渲染白名单组件。

**落地改动**。

1. `server/ai/planning/task_plan.py`（新）：
   - `TaskPlan` schema：`goal`、`steps[{seq,title,tool_ids,expected_output,risk,cost_estimate}]`、`acceptance`、`rollback`、`assumptions`；
   - `enter_plan_mode()`：把当前 run 的工具集过滤为 `READ` + 元工具；禁止 `WRITE_EFFECTS`；
   - `finish_plan()`：校验计划完整性（步骤非空、每步有 tool_ids 与预期产物），落 `ai_task_plan` 工件；
   - `approve_plan()`：人批准后创建**新的执行 run**（`run_mode=execute`、`parent_run_id` 指向计划 run），复用现有 `resume_run`/TaskCard 语义。
2. 数据模型：
   - `ai_task_plan`（`tenant_id`、`run_id`、`status`、`plan_json`、`approved_by`、`approved_at`）；
   - `ai_task_plan_step`（`plan_id`、`seq`、`title`、`tool_ids`、`status`、`evidence_key`）；
   - 两表 FORCE RLS；`status ∈ draft|pending_approval|approved|rejected|executing|completed|failed`。
3. 事件：
   - `PLAN_STEP`（新 kind）：步骤状态变化；
   - `PLAN_LIFECYCLE` 复用：计划批准/拒绝/执行；
   - 闭集 20→23（与 CC7 的两个事件一并递增）。
4. API：
   - `GET /ai/runs/{id}/plan`；
   - `POST /ai/runs/{id}/plan/approve`、`/reject`；
   - 批准后返回新 run_id，前端跳转执行进度。
5. UI：
   - `PlanCard`（共享组件）：目标、步骤、涉及工具、预计成本、风险、批准/拒绝；
   - `TodoList`：步骤状态实时更新（`PLAN_STEP` 事件驱动）；
   - PC `Copilot.tsx` / `AiTeam.tsx`；App `AiTeamScreens.tsx` 同能力。
6. 触发策略：默认只在「多步/复杂意图」自动进入 plan mode（意图分类输出 `complexity=high` 或涉及 ≥3 个工具），其余保持直接执行；用户可手动切换。

**改动原因（重点）**。

- **减少半成品写入**：当前模型在信息不全时也会边查边写，产生需要撤销的 Plan；计划模式把「写」推迟到人看过步骤之后。
- **成本前置**：计划卡展示预计步骤与工具数，用户可在执行前取消，避免「跑完才发现方向错」。
- **长任务可见**：Todo 让用户知道进行到哪一步，尤其适合移动端外勤的异步等待。

**业务流程适配**。

- 投标：先只读解析招标文件、检索历史投标库、列出分册计划，人批准后再起草；避免直接生成不合规分册。
- 周报/月报：先列数据源与章节计划，避免遗漏指标或把缺失写成 0。
- 客户 360：先列要查的表/知识源/记忆锚点，人确认范围后再查，减少越权与噪声。

**验收（机检）**。

- plan run 内任何 `WRITE_EFFECTS` 工具调用 → `PLAN.WRITE_FORBIDDEN`，测试断言。
- 计划步骤为空/缺 tool_ids/缺预期产物 → 拒绝批准。
- 批准后执行 run 的 `parent_run_id` 正确；拒绝后原 run 标 `rejected` 且无写入。
- `PLAN_STEP` 事件可折叠出步骤状态；因果瀑布可见。
- PC/App parity：计划卡与 Todo 双端可达。

**回滚**。

`ff_plan_mode=off` 回到直接执行；`ai_task_plan` 表保留只读，不回滚数据。

---

### 3.2 CC7 AskUserQuestion：run 内暂停提问（P0 · W2）

**现状与证据**。

- `ai/copilot.py` 有 `clarify` 字段，但只在**运行前**意图分类阶段返回；一旦 run 开始，模型无法暂停向用户提问。
- `ai/runners/multi_step.py` 没有「提问工具」；模型只能猜或在最终答案里写「请补充」。
- 前端 `Copilot.tsx` 只有输入框与提案卡，没有 run 内问答卡。

**开源 AI Agent 参照**。

- `AskUserQuestionTool`：模型可主动向用户提问，支持选项与自由文本，回答后继续。
- `Elicitation` / `PermissionRequest` Hook：无交互环境下可由 Hook 代为回答/拒绝，fail-closed。

**社区最佳实践**。

- OpenAI Agents SDK / LangGraph 的 interrupt：把「需要人输入」建模为可暂停/恢复的状态，而不是阻塞线程。
- AG-UI：提问卡是标准交互组件，前端白名单渲染。
- HITL 研究共识：在不确定时提问比自信猜测更安全，尤其是有副作用的业务操作。

**落地改动**。

1. `server/ai/tools/meta.py` 增加 `ask_user`（READ、幂等）：
   - 入参：`question`（≤200 字）、`options`（≤4 个，可空）、`allow_free_text`、`timeout_s`（默认 300）；
   - 每个 run 最多 2 次，超过返回 `ASK.LIMIT`；
   - 调用后写 `QUESTION_ASKED` 事件，run 进入 `suspended`（复用 `resume_run` 的挂起语义），不消耗后续 turn。
2. 恢复：
   - `POST /ai/runs/{id}/answers` 写入 `QUESTION_ANSWERED`，把答案作为 `user` 消息注入下一轮，调用 `resume_run`；
   - 超时无回答 → `QUESTION_TIMEOUT`（复用 `STATE_DELTA` 或 `RUN_FAILED` payload 标记），run 以 `degraded + needs_human` 结束。
3. 事件：`QUESTION_ASKED`、`QUESTION_ANSWERED`（2 个新 kind）。
4. UI：
   - `QuestionCard`（共享组件）：问题、选项、自由文本、超时倒计时；
   - PC `Copilot.tsx`；App `AiTeamScreens.tsx` 推送通知 + 卡片；回答后自动刷新。
5. 安全：提问内容不得包含 L3/L4 原文；答案按 Z7（data）处理，不提升权限、不解除污点。

**改动原因（重点）**。

- **少猜**：客户名、金额、时间、投标方式等关键字段缺失时，猜错会直接产生错误写入或错误报告。
- **外勤友好**：移动端用户不可能一直盯着长任务；提问卡 + 推送比「跑完再返工」更省时。
- **可审计**：提问与回答入事件流，事后能区分「模型擅自假设」与「用户确认」。

**业务流程适配**。

- 智能录入：客户/项目/金额缺失时提问，而不是拼凑。
- 投标：招标方式/开标时间不明确时提问。
- 审批预审：退回原因不明确时提问，减少误判。

**验收（机检）**。

- suspend/resume：提问后 run 状态为 suspended，回答后继续；无回答超时按 degraded 结束。
- 每个 run ≤2 次提问；第 3 次返回 `ASK.LIMIT`。
- 问题/答案不含 L3/L4 原文；答案不改变 `taint`/权限。
- 双端：PC/App 均能回答并恢复。

**回滚**。

`ff_ask_user=off` 时不注册 `ask_user` 工具，回到运行前 clarify。

---

### 3.3 CC8 拒绝原因回传与拒设计数熔断（P0 · W1）

**现状与证据**。

- `ai/tools/pipeline.py::stage_guard` 在拒绝时抛 `ToolPermDenied(f"{tool_id} 被拒：{decision.reason}（不重试；这是治理的正确行为）")`，原因以字符串形式存在，但没有结构化 `code/hint`。
- `multi_step.py` 对工具失败只记录 `ok=False` 与错误文本，没有「本轮已被拒绝 N 次」的计数；模型可能在后续轮次重复尝试同类调用。
- `permissions.ts` 的 deny reason 与 `denialTracking.ts` 的 3 次/20 次阈值在 NovaCRM 没有对应物（NovaCRM 有同参重复熔断 HM4，但不覆盖「换参数反复越权」）。

**开源 AI Agent 参照**。

- 权限拒绝返回 `{granted:false, reason, prompt}`，模型能看到原因并调整。
- `denialTracking.ts`：连续 3 次或累计 20 次拒绝后触发 fallback/prompting，避免无效循环。

**社区最佳实践**。

- Explainable denials：拒绝必须带「为什么 + 怎么改」，否则模型只会换参数重试。
- OWASP Agentic ASI02（工具滥用）：拒绝计数与熔断是防工具滥用的基础控制。
- NIST AI RMF：拒绝原因应可审计，但不能暴露策略内部细节。

**落地改动**。

1. `ai/tools/spec.py`：`ToolPermDenied` 增加 `code`、`reason`、`hint` 字段；`pipeline.stage_guard` 按拒绝来源映射：
   - `SKILL.TOOL_NOT_ALLOWED` → hint「该工具不在当前技能白名单，请改用允许的工具或结束并上报」；
   - `POLICY.TAINT` → hint「当前内容污点过高，需人工复核后再写」；
   - `POLICY.DATA_CLASS` → hint「目标数据密级超出当前模型档」；
   - `POLICY.EFFECT` → hint「该操作需要人工确认，请生成 Plan 而不是直接调用」。
2. `ai/runners/multi_step.py`：
   - run 内维护 `denial_counts`（按 `tool_id` 与全局）；
   - 连续 3 次同类拒绝 → 注入确定性提醒（零 token）；全局 ≥8 次 → 以 `needs_human_reason="权限拒绝超限"` 结束并标 `degraded`；
   - 阈值常量 + 环境变量 `NOVA_DENIAL_REMIND`/`NOVA_DENIAL_BREAK`，租户 overlay 只能收窄。
3. `ai/runlog/events.py`：`TOOL_CALLED` payload 增加 `denied_code`、`denied_hint`；不新增 kind。
4. UI：提案卡/运行详情显示拒绝原因与建议；不展示内部策略名（只展示安全文案）。

**改动原因（重点）**。

- **自纠错**：模型看到「为什么被拒」才会换工具/换方案；只看到「被拒」会反复重试。
- **成本**：拒设计数熔断把「越权尝试」从 8 个 turn 降到 3 次提醒 + 8 次终止。
- **体验**：用户能看到「为什么没做」，而不是「AI 没反应」。

**业务流程适配**。

- 跨部门/跨租户：成员权限不足时给出明确原因，引导走审批/撞单申请。
- 销售外勤：移动端直接显示「需要主管确认」而不是静默失败。
- 审计：拒绝原因入 `tool_call_log`，可回溯。

**验收（机检）**。

- 拒绝结果包含 `code/reason/hint`；下一次模型请求能看到 hint。
- 连续 3 次同类拒绝触发提醒；全局 8 次终止并标 degraded。
- hint 不暴露 `global_forbidden` 条目、策略内部字段或 L3/L4 内容。
- 回放：拒绝事件可折叠出计数。

**回滚**。

`ff_denial_budget=off` 关闭计数与提醒；结构化原因字段保留（纯增量）。

---

### 3.4 CC9 会话产品化：列表、搜索、标题、分支与恢复（P0 · W1）

**现状与证据**。

- `server/api/routes/ai_sessions.py` 已有 `GET /ai/sessions/{sid}/events` 与 `POST /ai/sessions/{sid}/fork`；`ai/runlog/session_recorder.py` 实现 append-only 与前缀 fork。
- 但没有会话列表、搜索、标题、状态、最后消息时间；前端只能通过已知 session_id 访问。
- `README.md` Roadmap 明确「双端 UI 接入：会话 fork 分支 / 长任务插话（steer）」尚未完成。
- `ai/working_memory.py` 的 Valkey 会话窗口闲置 24h 即丢，事件表才是长期事实源。

**开源 AI Agent 参照**。

- `sessionStorage` / `listSessions` / `resume` / `fork-session`：会话可列出、恢复、分支。
- `transcriptSearch` / `agenticSessionSearch`：按内容检索历史会话。
- `sessionTitle`：自动生成短标题，便于列表浏览。

**社区最佳实践**。

- 事件溯源 + 投影：列表/搜索是事件表的只读投影，可重建，不是第二套账本。
- 全文检索：PostgreSQL `pg_trgm`/`tsvector` 足够支撑万级会话；无需引入外部搜索引擎。
- 会话标题生成：廉价模型 + 缓存，失败回退首条用户消息。

**落地改动**。

1. `server/ai/session/index.py`（新；`title.py`/`search.py` 同包）：
   - 消费 `ai_session_events`（`USER_MESSAGE`/`ASSISTANT_MESSAGE`/`SESSION_SUMMARY`）投影到 `ai_session_index`；
   - 字段：`tenant_id`、`membership_id`、`session_id`、`title`、`summary`、`last_message_at`、`status`、`tsv`；
   - 支持增量投影（按 `seq` 游标）与全量重建（运维脚本）。
2. 数据模型：`ai_session_index` 新表，FORCE RLS；`tsv` 用 `pg_trgm` + `to_tsvector('simple', ...)`（中文用 `pg_jieba` 可选）。
3. API：
   - `GET /ai/sessions?limit=&cursor=&q=`：按成员/租户过滤，返回标题、摘要、最后消息时间、状态；
   - `POST /ai/sessions/{id}/title`：生成/覆盖标题（幂等，记录 `producer=llm|fallback`）；
   - `POST /ai/sessions/{id}/fork` 已有，补 `at_seq` 与分支元数据返回；
   - `GET /ai/sessions/{id}/diff?base=`：两个分支的事件摘要 diff（可选，W2）。
4. UI：
   - `Ask.tsx` / `Copilot.tsx` 增加历史侧栏：搜索、标题、最后时间、状态；
   - 会话详情支持「从此处分支」；
   - App `AiTeamScreens.tsx` 增加会话列表与恢复；
   - 不新增顶层路由，挂在既有 AI 页面内（避免 `check_page_parity` 新路由成本）。
5. 安全：列表/搜索按 `tenant_id + membership_id` 过滤；RLS 兜底；跨成员会话不可见（除非管理员审计面）。

**改动原因（重点）**。

- **可审计/可复盘**：没有列表与搜索，事件流只是「数据库里的冷数据」，排障与评审都要靠手输 session_id。
- **可复用**：销售可回到上周的客户会话继续问；投标可复用上次的分册讨论。
- **移动连续性**：换设备/断网后能恢复，不再依赖 Valkey 24h 窗口。

**业务流程适配**。

- 客户 360：按客户名搜索历史会话，接着上次的问题继续。
- 投标：按项目名找回分册讨论与证据。
- 审计：管理员按时间/成员检索 AI 会话，核对报告生成过程。

**验收（机检）**。

- RLS 双租户：A 租户搜索不到 B 租户会话；同租户不同成员默认互不可见。
- 投影一致性：随机 100 个会话，索引的 `last_message_at/title` 与事件折叠一致；可全量重建。
- 搜索 p95 <300ms（万级数据）。
- 标题生成失败回退首条用户消息，不阻塞列表。
- 双端：PC/App 列表、搜索、恢复、fork 均可达。

**回滚**。

`ff_session_index=off` 时列表/搜索走实时事件表查询（较慢但可用）；索引表保留。

---

### 3.5 CC10 工具 UI 呈现契约（P1 · W2）

**现状与证据**。

- `server/ai/ui_protocol.py` 已定义 AG-UI 式组件白名单（`suggestion/plan/form/table/citations/timeline/voice`）与校验。
- 但工具调用的展示仍由前端按工具名硬编码：不同工具的参数摘要、结果预览、错误态样式不一致；新增工具要改前端。
- PC/App 两套 UI 各自实现，容易出现「同一工具两端展示不同」。

**开源 AI Agent 参照**。

- 每个工具自带 `renderToolUseMessage` / `renderToolResultMessage` / `userFacingName`，工具模块同时拥有执行与展示。
- 工具结果有统一的「调用中/成功/失败/拒绝」状态与进度消息。

**社区最佳实践**。

- AG-UI 协议：前端只渲染白名单组件，工具元数据驱动展示。
- Design system / schema-driven UI：工具声明展示 schema，前端通用渲染器消费。
- 可访问性：统一的状态与错误文案，避免每个工具自定义。

**落地改动**。

1. `ai/tools/spec.py`：`ToolSpec` 增加 `ui` 字段：
   ```yaml
   ui:
     title: "查询客户"
     icon: "user-search"
     arg_summary: ["customer_id", "keyword"]
     result_preview: "table"   # table|text|citations|diff|none
     danger: false
   ```
2. `server/ai/ui_protocol.py`：新增 `build_tool_component(tool_id, phase, args, result)`，映射到既有白名单组件；禁止 HTML/脚本。
3. `packages/shared`：新增 `ToolCard`、`ToolResultView`、`ToolErrorView` 类型与 React 组件；PC/App 共用。
4. `apps/web` / `apps/mobile`：AI 页面用通用 `ToolCard` 替换硬编码；保留旧组件一个周期。
5. `check_component_parity.py`：断言 PC/App 的 `ToolCard` 能力集合一致（title/args/result/error/denied）。

**改动原因（重点）**。

- **双端一致性**：工具展示是用户理解 AI 行为的窗口；两端不一致会直接损害信任。
- **扩展成本**：行业包新增工具时，只写 `ui` 元数据，不改前端。
- **透明度**：统一展示参数摘要、结果预览、拒绝原因，符合「工具透明面」。

**业务流程适配**。

- 销售：一眼看到「查了哪个客户、用了什么条件、返回几条」。
- 投标：结果预览用表格/引用，便于核对。
- 移动端：统一的紧凑卡片，减少滚动。

**验收（机检）**。

- 同一工具在 PC/App 的 `ToolCard` props 快照一致。
- 未知组件/含 HTML/超限 props → 丢弃并告警（沿用 `ui_protocol` 校验）。
- 新增工具只改 `tool_registry.yaml` 的 `ui` 即可渲染。
- 可访问性：错误/拒绝状态有文本说明，不只靠颜色。

**回滚**。

`ff_tool_ui_contract=off` 回旧硬编码组件；`ui` 字段保留。

---

### 3.6 CC11 草稿逐词 diff 与 hunk 级采纳（P1 · W3）

**现状与证据**。

- 报告、投标分册、邮件草稿均为「生成整段文本 → 人读 → 可能整段重写」；`ai_content_provenance` 记录 AI 参与率/改写率/编辑距离，但没有逐词 diff 交互。
- `apps/web/src/pages/Reports.tsx`、`Bid.tsx`、`Copilot.tsx` 的草稿区没有 diff 视图。
- 邻近开源项目的 inline edit 提供 word-level diff 预览与只读工具上下文，是「AI 草稿可编辑」的成熟交互。

**开源 AI Agent 与邻近项目参照**。

- 开源 AI Agent 的文件编辑 diff 呈现（hunk/行级）。
- inline edit 交互：选中文本 → AI 编辑 → 逐词 diff → 接受/拒绝。

**社区最佳实践**。

- diff-match-patch / Myers diff：词级 granularity 比行级更适合中文草稿。
- Hunk accept/reject：人只处理有分歧的片段，采纳率与编辑距离更真实。
- Provenance：每次采纳/拒绝记录来源，支撑「人机协作度量」。

**落地改动**。

1. `GET /ai/artifacts/{id}/diff?against={version|published}`：
   - 基于 `ARTIFACT_WRITTEN` 版本链，返回词级 diff（operations: equal/insert/delete/replace）；
   - 中文按字符/词混合分词，英文按空格；输出 hunk 列表。
2. 前端 `DiffView`（共享组件）：
   - 报告/投标/邮件草稿页嵌入；
   - 每个 hunk 可「采纳/拒绝/编辑」；采纳写新 revision，拒绝保留原文；
   - 显示 AI 来源与 `evidence_key`。
3. `modules/report`、`modules/bid`、`modules/crm/mail`：草稿保存改为 revision 链（若已有 revision 则复用），diff 基于 revision。
4. `ai_content_provenance`：采纳/拒绝事件写入，编辑距离按 hunk 计算，避免整段重写导致指标失真。

**改动原因（重点）**。

- **采纳率**：整段重写让人放弃使用 AI 草稿；hunk 级采纳降低心理成本。
- **质量归因**：逐词 diff 能区分「AI 写得好但人改了措辞」与「AI 事实错误」。
- **合规**：保留 AI 来源与人工修改痕迹，满足标识与审计要求。

**业务流程适配**。

- 投标分册：技术方案段落逐段采纳，商务条款保持人工原文。
- 周报：数字/结论 hunk 审核，避免缺失写成 0。
- 邮件：称呼/措辞微调，不重写全文。

**验收（机检）**。

- diff 正确性：随机 100 组文本，diff 重构结果与目标文本一致。
- hunk 采纳后 revision 递增，`ai_content_provenance` 记录来源。
- 中文/英文/混合文本 diff 不丢字符。
- PC/App 均能查看与操作 diff。

**回滚**。

`ff_word_diff=off` 回纯文本草稿；diff API 保留只读。

---

## 4. G3 扩展生态

> 共同背景：NovaCRM 的技能是「平台写、Git 权威、租户 overlay 只收窄」，安全但无法支撑行业包与伙伴生态；Hook 只有代码内 checker，MCP 只有只读三工具。G3 的目标是**在不让租户上传代码的前提下**，把扩展面做成可治理的声明式生态。

### 4.1 CC12 插件/技能包市场（行业包）（P0 · W3）

**现状与证据**。

- `ai/skill_loader.py` 从仓库 `ai/skills/` 读取技能；`ai/skill_registry.py` 只允许平台状态 + 租户 overlay（`ai_skill_overlay` 六键白名单只收窄）。
- 代码中没有任何 `plugin` 引用；没有包注册表、安装授权、市场页面。
- `README.md` Roadmap 有「行业包（垂直行业）阶段模板覆盖」，但没有承载机制。
- 参考开源 Agent 的插件结构通常包含清单文件、命令、子 Agent、技能、Hook 与 MCP 配置，并按内部/外部插件分层。

**开源 AI Agent 参照**。

- 插件清单文件承载 name/description/author，目录承载命令、Agent 定义、技能、Hook、MCP 配置。
- `/plugin install`、`/reload-plugins`、插件市场与自动更新；`pluginOnlyPolicy` 可把自定义面锁定为「仅插件」。
- 邻近开源项目的插件管理器展示了宿主应用如何发现、启用、排序插件。

**社区最佳实践**。

- SLSA / sigstore / in-toto：供应链来源证明与签名；至少做到 manifest 哈希 + 平台签名。
- 「声明式包、无代码执行」：包只描述技能/Agent/命令/Hook 选择/MCP 配置/评测用例，避免租户代码进入服务端。
- MCP 生态：MCP server 作为包内容分发，但仍受 egress/scope/taint 治理。
- 行业云市场常见模式：平台审核 + 租户安装授权 + 版本钉扎 + 一键回滚。

**落地改动**。

1. `nova-package.yaml` 规范（`server/ai/packages/manifest.py`）：
   ```yaml
   package_id: bid.finance
   version: v1
   name: 金融行业投标包
   author: platform
   approved_by: <platform-admin>
   compatible: ">=1.0"
   contents:
     skills: [bid.*, approval.pre_review]
     agents: [a5_bid]
     commands: [draft_tech_section]
     hooks: [report.publish.compliance]
     mcp: [feishu]
     evals: golden/bid_finance
   permissions:
     max_effect: CONFIRM_WRITE
     data_classes: [L0, L1, L2]
   ```
   - 未知字段、越权 effect、L3/L4 内容、可执行代码（`.py/.js/.sh`）一律拒绝。
2. 数据模型：
   - `ai_package`（平台包 `tenant_id=NULL`，租户包 `tenant_id` 非空；`status=draft|review|approved|retired`）；
   - `ai_package_version`（`manifest_sha`、`signature`、`eval_gate_id`、`changelog`；不可变）；
   - `ai_package_install`（租户安装/卸载、`granted_by`、`revoked_at`）；
   - 三表 RLS + 平台行例外策略。
3. 签名与审核：
   - 平台用 HMAC-SHA256（标准库 `hmac`/`hashlib`，零新增依赖）对 `manifest_sha` 签名；安装时校验签名与 `approved_by ≠ author`；若后续确需非对称签名，再按 TECH §1 登记 `cryptography` 后升级；
   - 包进入 `approved` 前必须过 G1 红线 + 该包 golden set + frontmatter lint；
   - 租户安装是「收窄」：安装不能放宽包的 `max_effect/data_classes`，只能在包内选择子集。
4. 加载与装配：
   - `server/ai/packages/loader.py`：把包内 skills 注册到 `SkillRegistry`（来源 `package`），**仍走 `resolve_skill` 统一版本解析**（overlay → 灰度 → active → 上一兼容版本），不在包内硬编码版本；Agent 覆盖只能收窄，commands 进入 Copilot 快捷指令，hooks 只引用平台已注册函数，MCP 只引用已审批 server；
   - `server/ai/packages/installer.py`：安装/卸载/回滚，写审计。
5. API/UI：
   - `GET /ai/packages`、`GET /ai/packages/{id}`、`POST /ai/packages/{id}/install|uninstall|rollback`；
   - `apps/web/src/pages/AiPackages.tsx`（市场/详情/安装/版本）；App 只读 + 安装确认；
   - 平台运营面走 `ai_gov` 权限，租户管理员只能安装/卸载已批准包。
6. 治理：
   - `pluginOnlyPolicy` 等价物：企业租户可开启「仅允许平台批准包」，禁止租户自建技能/覆写；
   - 包退役/隔离时，已安装租户收到通知并按策略回退到上一兼容版本。

**改动原因（重点）**。

- **行业包落地**：没有包机制，行业差异只能靠改代码或堆 overlay；包让「新增行业 = 新增声明式包」。
- **生态**：伙伴可以贡献技能/模板/评测，但平台保留审核、签名、安装授权与 kill switch。
- **安全**：声明式 + 无代码执行，避免把 开源 AI Agent 的插件供应链风险带进来。

**业务流程适配**。

- 金融行业包：合规话术、审批流模板、投标分册模板、评测集。
- 制造行业包：项目型销售阶段模板、招投标常见条款。
- 集团版：集团统一包 + 子公司选择性安装，overlay 继续收窄。

**验收（机检）**。

- 未签名/签名不匹配/`approved_by=author` → 安装拒绝。
- 包含 `.py/.js/.sh`、未知字段、L3/L4 内容 → manifest lint 失败。
- 安装越权（包 effect 高于租户上限）→ 拒绝；安装后实际生效取交集。
- 卸载/退役后技能不可装配；回滚到上一版本可用。
- 包内 golden set 未过 G1 → 不能进 `approved`。
- 双端：PC 安装/回滚，App 只读与确认。

**回滚**。

`ff_skill_packages=off` 时只允许平台内置技能；已安装包保留数据但不可装配。

---

### 4.2 CC13 生命周期 Hook（P1 · W3）

**现状与证据**。

- `ai/tools/spec.py` 有 `pre_checkers`/`post_checkers` 字段；`ai/tools/checkers.py` 有注册表与 `business_hours_only`。
- `ai/tools/pipeline.py::stage_pre` 执行 `pre_checkers`；`stage_post` **没有执行 `post_checkers`**（代码中只有 taint 回写、字段治理、落盘、幂等、审计）。
- 没有 run 级生命周期 Hook（run start/end、plan created、report publish）。

**开源 AI Agent 参照**。

- `PreToolUse` / `PostToolUse` / `PostToolUseFailure` / `UserPromptSubmit` / `SessionStart` / `Stop` / `SubagentStop` / `PreCompact` / `PostCompact` / `Notification`。
- Hook JSON 契约：`allow/deny/ask`、`updatedInput`、`additionalContext`、`updatedMCPToolOutput`；无交互环境由 `PermissionRequest` Hook 兜底（fail-closed）。

**社区最佳实践**。

- Policy-as-code：Hook 是策略执行点，必须确定性、可审计、可超时。
- Fail-closed：Hook 超时/异常默认拒绝或降级，不默认放行。
- 最小权限：Hook 不直接访问网络/数据库，只读写上下文与判定结果；需要外部系统时走既有 egress/工具网关。

**落地改动**。

1. `server/ai/hooks/registry.py`（新）：
   - 事件闭集（先 6 种）：`RUN_START`、`PRE_TOOL`、`POST_TOOL`、`POST_TOOL_FAILURE`、`PLAN_CREATED`、`REPORT_PUBLISH`；
   - Hook 是平台注册的 Python 函数，签名 `async (ctx, payload) -> HookResult`；
   - `HookResult`：`allow|deny|ask`、`updated_input`、`additional_context`、`reason`；
   - 超时（默认 200ms）、异常 → deny（fail-closed）；执行留审计。
2. `server/ai/config/hooks.yaml`（新）：平台默认 Hook 与租户可选 Hook 的注册表；租户配置存 `ai_hook_config`（只能启用已注册 Hook + 参数，不能写代码）。
3. 执行接线：
   - `pipeline.stage_pre`：`PRE_TOOL` → 可 deny/改参数（改参数后重新走参数校验与幂等键计算）；
   - `pipeline.stage_post`：补执行 `post_checkers` 与 `POST_TOOL`；失败走 `POST_TOOL_FAILURE`；
   - `multi_step`/`copilot`：`RUN_START`/`PLAN_CREATED`；
   - 报告发布：`REPORT_PUBLISH`（合规检查、渠道白名单）。
4. 安全：
   - Hook 函数不得 import `modules.*`（保持内核边界），不得直接 `httpx` 出网；需要外部系统时调用 `ToolRegistry` 的只读工具或既有 egress client；
   - Hook 不得修改 `effect`、`taint`、`data_class` 的判定结果，只能 deny/补充上下文；
   - 审计：`hook_name/event/decision/reason/latency_ms` 入 `tool_call_log` 或 `sys_audit_log`。

**改动原因（重点）**。

- **企业扩展点**：ERP 同步、PII 脱敏、字段校验、外发合规等需求，不应每次都改核心代码。
- **补齐死代码**：`post_checkers` 已声明但未执行，是现成的治理缺口。
- **可控**：平台注册函数 + 租户配置，避免 开源 AI Agent 插件式任意代码执行的风险。

**业务流程适配**。

- 报告发布前：合规 Hook 检查敏感词/密级/渠道。
- 工具写后：ERP/飞书同步 Hook（只读校验 + 通过既有分发通道）。
- 审批预审：字段完整性 Hook。
- 投标：分册提交前检查必备章节。

**验收（机检）**。

- `post_checkers` 被执行；单测覆盖 deny/updated_input/异常/超时。
- Hook 异常/超时 → deny 且审计；不出现「异常放行」。
- 租户不能注册新 Hook 代码，只能启用/参数化；越权配置拒绝。
- Hook 不得改变 effect/data_class/taint；AST 机检禁止 `httpx`/`modules` import。
- 延迟：Hook 总耗时 p95 <50ms（同步 Hook）。

**回滚**。

`ff_lifecycle_hooks=off` 时只保留现有 pre_checkers；配置保留。

---

### 4.3 CC14 MCP 深化：resources/prompts、per-agent、OAuth 2.1（P1 · W3）

**现状与证据**。

- `server/api/mcp_gateway.py`：对外只读三工具 `kb_search/kb_get/kb_stats`，scope 闭集、密级上限 L2、限速、逐调用留痕。
- `server/infra/mcp_client.py` + `api/tool_handlers.py::_mcp_call`：`mcp.call` 客户端试点，两段闸 + 指纹钉扎 + 污点降级。
- `modules/mcp/service.py`：consent/revoke/health/OAuth start/callback 已有，但 OAuth 2.1 全量、resources/prompts、per-agent server 尚未落地。
- `AI_HARNESS_MIGRATION_DESIGN.md` HM13 已落命名契约与解析助手，多 server 展开留待试点。

**开源 AI Agent 参照**。

- MCP client 支持 stdio/SSE/HTTP、OAuth、resources、prompts、tool search、server approval。
- Agent 定义可在 frontmatter 声明自己的 MCP servers（additive），并有 admin-trusted 来源判定。
- MCP server mode：开源 AI Agent 自身可作为 MCP server 被其他客户端调用。

**社区最佳实践**。

- MCP 规范 2026-07-28：工具注解、resources/prompts、OAuth 2.1、传输协商。
- 最小权限：per-server scope、per-tool allowlist、per-agent 授权。
- Egress 白名单 + 污点传播：外部 MCP 结果默认 untrusted，不得自动写业务数据。

**落地改动**。

1. `infra/mcp_client.py`：
   - 支持 `resources/list`、`resources/read`、`prompts/list`、`prompts/get`；
   - 传输：HTTP/SSE 优先，stdio 仅平台内置 server（不允许租户配置本地命令）；
   - OAuth 2.1：PKCE、state、token 刷新、按 tenant/server 存储引用（`$REF:`），不存明文。
2. `modules/mcp`：
   - server 注册增加 `scopes`、`resources`、`prompts`、`allowed_tools`、`rate_limit`、`health`；
   - per-agent 授权：`ai_mcp_agent_grant`（agent_id/server_id/scopes），Agent 只能调用被授权的 server/tool；
   - MCP 写工具：只允许 `CONFIRM_WRITE`，必须走 Plan 人确认；`AUTO_WRITE` 永不开放。
3. 工具面：
   - `mcp.call` 保留；新增 `mcp.resource.read`、`mcp.prompt.get`（READ）；
   - MCP 工具检索：`tool.search` 覆盖 `mcp_{server}_{tool}` 命名，按需加载 schema。
4. 对外 server：
   - 仍只读三工具；W3 全量再评估 crm.* scope（需 OAuth 2.1 AS 完整）；
   - 逐调用留痕、token 哈希、禁用/离职即拒不变。
5. 治理：
   - 外部 MCP 结果进 Z8（untrusted），taint 提升；写操作必须人工确认；
   - egress 白名单与限速不变；server 健康检查失败自动熔断。

**改动原因（重点）**。

- **生态接入**：飞书/ERP/知识源大多以 MCP 暴露；只有 `mcp.call` 试点不够。
- **最小权限**：per-agent + per-server + per-tool 三层授权，避免一个 server 授权等于全租户可用。
- **安全**：OAuth 2.1 + 引用存储 + taint，避免把外部内容洗成可信业务数据。

**业务流程适配**。

- 飞书：读取群消息/文档作为采集源；写回报告走确认。
- ERP：读取订单/回款状态，辅助对账。
- 行业数据源：竞对情报/招标公告 MCP，结果进待审区。

**验收（机检）**。

- 未授权 server/tool → 拒绝且审计；per-agent 越权 → 拒绝。
- OAuth token 不落明文；刷新失败 → 显式 degraded。
- 外部结果 taint ≥1；写操作必须 Plan；AUTO_WRITE 不可能。
- egress 白名单外 server 连接失败；限速生效。
- resources/prompts 读取有 ACL 与密级过滤。

**回滚**。

`ff_mcp_resources=off` 回到 `mcp.call` 试点；server 注册保留。

---

### 4.4 CC15 端点治理：预设、测速、健康、原子配置（P2 · W3）

**现状与证据**。

- `server/ai/endpoint_models.py` + `ai/config/model_endpoints.yaml` / `model_routes.yaml`：端点登记、能力、`ctx_window/out_max`、路由候选序。
- `infra/llm_gateway.py` 已有熔断、健康标记、并发池、`require_serving`。
- `apps/web/src/pages/AiEndpoints.tsx` 页面存在，但缺少预设、测速、导入导出、配置版本与回滚的完整体验。
- 部分开源端点治理工具用 SQLite SSOT + JSON 双层、原子写、供应商预设、测速、故障切换；NovaCRM 的 SSOT 是 PG/YAML，不应引入 SQLite，但产品化手法可借。

**开源端点治理工具参照**。

- Provider 预设与一键切换；连接测速；配置原子写与回滚；Commands→Services→DAO 分层。

**社区最佳实践**。

- 配置即代码 + 版本化：端点/路由变更走 Git 或 DB 版本表，可审计、可回滚。
- 健康检查与熔断：主动探测 + 被动失败计数，避免「配置正确但端点已死」。
- Secret 引用：配置只存 `$ENV:`/`$REF:`，不存明文（已有 HM8）。

**落地改动**。

1. `endpoint_models.py`：
   - 预设模板（OpenAI 兼容/vLLM/llama.cpp/云厂商），导入/导出 YAML；
   - `speed_test(endpoint_id)`：小请求测 TTFT/延迟，结果只作运营参考，不自动改路由；
   - 配置版本：`ai_endpoint_config_version`（或复用 `ai_managed_config`），记录 diff/author/approved_by，支持回滚；
   - 原子写：先写新版本，校验 YAML/schema/能力字段，再切换 active。
2. `AiEndpoints.tsx`：
   - 预设选择、测速按钮、健康趋势、配置 diff、回滚；
   - 路由预览：给定 route_key/租户，展示候选端点与降级顺序；
   - 变更需 step-up（涉及密钥/平台配置）。
3. 网关：
   - 健康状态、熔断、`max_concurrency` 回填维持不变；新增测速结果只读展示。

**改动原因（重点）**。

- **运维效率**：端点切换/扩容是高频运维动作，手工改 YAML 易错。
- **可回滚**：配置错误导致全租户不可用时，需要一键回到上一版本。
- **容量闭环**：测速与健康数据支撑 `max_concurrency` 回填（PERF 轨道）。

**业务流程适配**。

- 本地化租户：本地 vLLM/llama.cpp 端点预设，快速切换。
- 云/本地混合：按租户路由预览，避免把本地租户误路由到云端（`ff_local_only`）。
- 故障演练：端点熔断/回滚演练纳入 OPS。

**验收（机检）**。

- 配置 schema/能力字段校验失败 → 拒绝保存；旧版本仍 active。
- 回滚后路由与上一版本一致；审计记录完整。
- 测速不产生业务调用、不计租户配额。
- 密钥只存引用；导出配置不含明文。

**回滚**。

`ff_endpoint_ops=off` 回 YAML 手工维护；版本表保留。

---

## 5. G4 团队与记忆

> 共同背景：NovaCRM 的「AI 数字员工」目前是**被动函数**——由事件/定时器触发，触发什么就做什么；M0 与子 Agent 是 hub-and-spoke、深度≤1。开源 AI Agent 的 Agent Teams/协调器展示了另一种形态：共享任务板、空闲认领、租约与消息协议。G4 把「被动触发」补成「主动认领」，把「显式记忆抽取」补成「自动抽取 + 后台固化」，但写入权限仍然不变。

### 5.1 CC16 Agent 任务板与自治认领（P0 · W4）

**现状与证据**。

- `ai/config/trigger_rules.yaml`：21 行触发规则（事件/ cron），`strength=inferred` 只允许 READ/派生层写入，`daily_cap` 每租户每日上限。
- `ai/config/agents.yaml`：M0 + 9 子 Agent，`max_effect` 与 `skills` 已登记；`ai/delegation.py` 深度≤1、一次一张卡、fanout 已有。
- 没有共享任务板：任务由触发规则直接派给某个 Agent，Agent 不能「看到池子里还有什么」「我空闲了去认领」。
- `infra/lease.py` 已有定时任务租约 + fencing token，可复用。

**开源 AI Agent 参照**。

- `TaskCreateTool/TaskUpdateTool/TaskGetTool/TaskListTool`：文件持久化任务图，含状态、依赖、输出。
- `TeamCreateTool/TeamDeleteTool`、`InProcessTeammateTask`、`SendMessageTool`：Agent 团队、异步邮箱、请求-响应协议。
- `coordinator/coordinatorMode.ts`：空闲扫描 + 自动认领，不需要 lead 逐张派卡。

**社区最佳实践**。

- 工作队列 + visibility timeout / lease（SQS、Celery、Temporal）：认领有租约、超时重投、幂等结算。
- Claim-check：任务负载只放指针，大对象进对象存储。
- DDD/流程编排：任务有状态机与依赖，事件驱动推进。
- 多 Agent 协作研究（A2A、AutoGen）：显式消息协议优于共享内存。

**落地改动**。

1. 数据模型：
   - `ai_agent_task`：`tenant_id`、`task_key`（幂等）、`role`、`skill_id@version`、`priority`、`status`（`queued|claimed|running|waiting_human|done|failed|cancelled`）、`deps[]`、`lease_owner`、`lease_until`、`attempts`、`sla_due`、`payload`（只放指针/小字段）、`parent_task_id`；
   - `ai_agent_task_event`：`task_id`、`seq`、`kind`（`created|claimed|renewed|settled|failed|released`）、`actor`、`payload`；
   - 两表 FORCE RLS；`task_key` 唯一约束防重复派发。
2. `server/ai/team/board.py`（新）：
   - `enqueue(task)`：幂等入队（`task_key` 冲突返回既有任务）；
   - `claim(agent_id, roles, limit)`：按优先级 + SLA + 依赖满足度领取；用 `SELECT ... FOR UPDATE SKIP LOCKED` + 租约，保证多 worker 不重复认领；
   - `renew/complete/fail/release`：租约续期、幂等结算、失败重投（最多 3 次，指数退避）；
   - `reap_expired()`：租约过期重投（scheduler 周期任务）。
3. 工具面：
   - `task.claim`、`task.complete`、`task.fail`（CONFIRM_WRITE 或内部编排工具，模型不得自动调用；由 M0/worker 调用）；
   - `task.list`（READ）供 M0 查看队列。
4. 调度：
   - `scheduler` 周期把 `trigger_rules` 的 inferred 任务入板；`worker` 按 `queue_class` 消费；
   - Agent 空闲时由 M0/协调器认领，而不是被动等事件；
   - 复用 `infra/lease.py` 的 fencing token，防止「旧租约持有者」写入；
   - **后台任务通知注入**：长任务（投标解析/批量抽取）继续在 worker 运行，完成后通过 `ai_agent_task_event` + WS `ai.stream.*` 通知 M0/用户；Agent 在等待期间可继续认领其他任务（对齐 s08），通知事件不另建 run。
5. 治理：
   - `inferred` 任务仍然只允许 READ/派生层写入；写业务数据必须生成 Plan（`CONFIRM_WRITE`）；
   - 每个认领任务执行仍创建 `agent_runs` 行（`parent_task_id`/`run_id` 关联），派生数据回填 `run_id/model`，保证审计与成本归因不断链；
   - 日限额沿用 `daily_cap`；新增租户级并发上限；
   - 任务板事件独立于 run 事件流，避免污染 `ai_run_events` 闭集；
   - UI：`AiTeam.tsx` 增加「任务板」Tab（队列/认领/进行中/失败/重试）；App 只读 + 认领确认。
6. 可选：一个极简 `SendMessage` 等价物——任务间通过 `ai_agent_task_event` 留言，不做共享内存；先不做复杂协议（A2A 全量另立决策）。

**改动原因（重点）**。

- **主动覆盖**：触发器只覆盖「已知事件」；任务板让 Agent 在空闲时扫描「到期未跟进/待评估/待复核」，补齐覆盖空洞。
- **可运营**：队列、SLA、重试、租约让「数字员工团队」可被管理，而不是一堆散落的 cron。
- **成本可控**：日限额 + 租约 + 去重 + 只读默认，避免「自治」变成成本黑洞。

**业务流程适配**。

- 线索：每日巡检入板，A1 按空闲度认领，避免固定时间一次性打满。
- 商机：阶段停滞/到期未跟进入板，A3 认领并产出建议卡。
- 投标：截止日期倒排任务（解析→分册→校对），依赖关系明确。
- 回款：逾期提醒/对账任务入板，A9 认领。

**验收（机检）**。

- 并发认领：10 个 worker 同时 claim，同一任务只被一个认领（`SKIP LOCKED` + 租约）。
- 租约过期重投；fencing token 阻止旧持有者结算。
- `task_key` 幂等：重复事件不产生重复任务。
- `inferred` 任务不能直接写业务表（测试断言）。
- 日限额、并发上限生效；失败 3 次进 `failed` 并可人工重试。
- RLS 双租户隔离；任务板事件可折叠。
- 双端：PC 任务板完整；App 只读 + 认领确认。

**回滚**。

`ff_agent_task_board=off` 回触发器直派；任务板表保留只读。

---

### 5.2 CC17 技能自创建（skillify）（P1 · W4）

**现状与证据**。

- `server/ai/evolution/drafts.py` 已有 `ai_skill_draft`：`skill_id/base_version/base_body_sha/proposed_body_md/rationale/intent(fix|optimize)/source_refs/status`。
- `verify_sources()` 强制草案关联真实 `run_ids`/`eval_gate_ids`；`guard_frontmatter()` 禁止草案改治理字段。
- 但技能创建仍是平台专属：没有「从一次成功流程生成新技能」的入口；`intent` 只有 fix/optimize。

**开源 AI Agent / 邻近项目参照**。

- 开源 AI Agent 内置 `skillify` 技能：把一次工作流固化为可复用技能。
- Hermes：任务完成后自主创建技能，并在使用中改进；Qwen Code Auto-Skills。
- `ai_skill_draft` 的现有治理链（EV1 paired replay、G1 lint、candidate→gray→active）可直接复用。

**社区最佳实践**。

- 「程序性记忆」：把成功轨迹沉淀为可复用过程，而不是只存事实记忆。
- 技能质量门：新技能必须有 golden/eval 用例，否则只是 prompt 堆积。
- 治理字段不可由模型生成：author/approved_by/max_effect/tools_allow 必须人工签署。

**落地改动**。

1. `server/ai/skillify/miner.py`（新）：
   - 输入一次成功 run（`ok=true` 且人工采纳/无撤销；证据来自 `ai_run_events` 工具轨迹，不是 OTel trace）；
   - 挖掘：意图、工具序列、参数模式、用户纠正、验收结果、证据键；
   - 产出 `SkillDraft`：新 `skill_id`（domain 前缀）、正文（步骤/检查清单/反例）、`intent=create`、`source_refs={run_ids, eval_gate_ids}`；
   - **frontmatter 由平台模板生成**，模型只写正文；`max_effect/tools_allow/data_classes` 取源 run 的最小值，后续人工可收紧不可放宽。
2. `ai/evolution/drafts.py`：`INTENTS` 增加 `create`；`ai_skill_draft` 增加 `source_kind=trace|failure`、`trace_run_id`；复用现有审核链。
3. 流程：
   - 用户在 Copilot/AiTeam 点「把这套流程存为技能」→ 生成草案；
   - 平台管理员审核正文与 golden 用例 → 导出标准 PR 进 Git → CI G1 lint → candidate → EV1 paired replay → gray → active；
   - 与现有「机器产草案、人批准、机器执行发布」完全一致。
4. 质量门：
   - 草案必须带 ≥3 条 golden 用例（输入/期望工具序列/验收断言）；
   - 新技能在 gray 阶段与基线对比，严格增益才可 active；
   - 重复技能检测：与现有技能正文/工具序列相似度 >0.9 → 建议合并而非新建。
5. UI：`AiTeam.tsx` 运行详情增加「存为技能」；`AiGovernance.tsx` 增加草案列表与审核；App 只读。

**改动原因（重点）**。

- **自进化闭环用户化**：EV1–EV9 已能改技能，但「新建技能」仍靠平台；让成功经验可沉淀，才能越用越强。
- **质量可控**：复用既有 lint/paired replay/灰度，不引入「模型自己发技能」的失控路径。
- **知识资产化**：销售/投标的最佳实践从「个人经验」变成「平台技能」。

**业务流程适配**。

- 投标：把一次高分技术分册的写法沉淀为技能。
- 销售：把某类客户的跟进节奏沉淀为技能。
- 运营：把配置审计/新人向导流程沉淀为技能。

**验收（机检）**。

- 草案 `source_refs` 必须能在 `ai_run_events`/`ai_eval_gate` 核实（复用 `verify_sources`）。
- frontmatter 治理字段由平台生成，模型正文不得包含；`guard_frontmatter` 通过。
- 新技能必须带 ≥3 条 golden；未过 G1/EV1 不得 active。
- 相似度 >0.9 触发合并建议。
- 双端：PC 可发起/审核；App 只读。

**回滚**。

`ff_skillify=off` 关闭入口；`ai_skill_draft` 数据保留。

---

### 5.3 CC18 记忆自动抽取与后台固化（P1 · W4）

**现状与证据**。

- `modules/memory/extract.py::extract_candidates()`：LLM 输出候选（mem_key/value_text/evidence/anchor_refs），最多 5 条。
- `modules/memory/models.py::AgentMemory`：`status=0 proposed / 1 active`，`trust_level`、`evidence`、`source_taint`、`acl_epoch`、`obj_principals` 已具备。
- `modules/memory/digest.py`：确定性聚合摘要；`ai/working_memory.py`：会话窗口。
- 但记忆只在显式调用 `memory.extract` 时产生；没有「回合结束自动抽取」，也没有「按时间/会话数后台固化」。

**开源 AI Agent 参照**。

- `src/services/extractMemories`：回合结束用 forked agent 抽取 durable memory，共享主会话 prompt cache，不阻塞用户。
- `src/services/autoDream`：时间 + 会话数 + 锁三重门控的后台记忆固化，作为 forked subagent 执行。
- `src/services/SessionMemory/prompts.ts`：固定模板（Current State/Task/Errors & Corrections/Learnings/Key results/Worklog），限长 12k token。

**社区最佳实践**。

- 生成式记忆（Generative Agents）：记忆流 + 反思 + 检索，定期固化。
- LangMem / Mem0：抽取→去重→合并→失效的流水线；候选需置信与来源。
- 记忆投毒防护：外部内容不得直接成为高信任记忆；候选必须带 evidence 与 taint。

**落地改动**。

1. `server/ai/context/memory_extract.py`（新）：
   - run 成功结束后，异步 forked agent 调用（复用主会话上下文/缓存，不新建用户会话，不阻塞回复）抽取候选；
   - 仅当会话包含「决策/偏好/纠正/承诺」时触发，避免每轮都抽；
   - 输出直接写 `agent_memory(status=0)`，带 `evidence`/`source_taint`/`anchor_refs`；
   - 去重：同锚点 + 同 `mem_key` + 高相似 → 合并为 revision，不新增 active。
2. `server/ai/memory/consolidate.py`（新）：
   - 定时任务（默认每天一次），门控：距上次 ≥24h、新增会话数 ≥N、`infra/lease.py` 锁；
   - 对同一锚点的多条 L2 软知识做「确定性聚合 + 可选 LLM 反思」，产出 `ai_memory_digest`；
   - 反思结果只作摘要展示，不改写 `agent_memory`（沿用 MEMORY §11）。
3. 会话记忆模板（业务版）：
   - 当前目标/阶段、客户与项目画像要点、已确认事实与决策、错误与用户纠正、待办、关键结果、下一步；
   - 限长、固定章节，供压缩后重注入（CC3）。
4. 复核入口：
   - `Memory.tsx` 的「待确认记忆」已有；增加「自动抽取候选」来源标注与批量确认；
   - 外部来源记忆默认 `trust_level=0/1`，必须人工确认才 active。
5. Flag：`ff_memory_autoconsolidate` 三态；shadow 只记录候选，不写 active。

**改动原因（重点）**。

- **越用越懂**：销售偏好、客户决策链、投标教训如果每次都要手动抽取，记忆永远是空的。
- **减少重复上下文**：固化后的摘要可替代长历史，降低 token 成本。
- **安全**：候选 + evidence + taint + 人工确认，避免自动记忆把外部内容洗成高信任事实。

**业务流程适配**。

- 客户 360：自动记住关键人偏好、拒绝条件、决策链。
- 投标：记住废标原因、评分偏好、常用条款。
- 销售：记住跟进节奏与承诺事项。

**验收（机检）**。

- 自动抽取只写 `status=0`，不直接 active；人工确认后才 active。
- 外部来源候选 `source_taint≥1`、`trust_level≤1`；L3/L4 不入共享摘要。
- 去重/合并走 revision 链，不出现双 active（沿用 CAS）。
- 固化任务有 lease，重复执行幂等；失败不阻断主流程。
- 成本：抽取调用计入 `llm_calls`，shadow 不影响租户配额。

**回滚**。

`ff_memory_autoconsolidate=off` 回显式 `memory.extract`；候选数据保留。

---

## 6. G5 运维与工作区

### 6.1 CC19 托管配置、签名快照与 killswitch 演练（P2 · W4）

**现状与证据**。

- `server/api/routes/flags.py`：Flag 清单与三态、租户/平台 scope、敏感开关 step-up、GATE-2 机检。
- `infra/llm_gateway.py::_kill_switch_active`：模型调用层 kill switch；事件分发/触发执行层也有开关（项目记忆中的三层 kill switch）。
- `ai/config/model_endpoints.yaml`/`model_routes.yaml`：配置随代码发布，缺运行时签名快照与回滚。
- 部分开源 Agent 的 managed settings 每小时轮询 `/api/agent/settings`，危险变更阻塞对话框，6+ 紧急开关；这是**反例与正例混合**：机制可借，强制退出不可取。

**社区最佳实践**。

- 配置即代码 + 签名：配置快照签名、版本、ETag、回滚。
- Kill switch 演练：定期演练，确保「一键止血」真的可用（OPS 设计已有演练记录传统）。
- Fail-safe defaults：配置拉取失败时使用本地最后可用版本，不阻塞启动。

**落地改动**。

1. `server/infra/managed_config.py`（新）：
   - 配置快照：`ai_managed_config`（scope、version、payload、signature、etag、active）；
   - 签名：HMAC-SHA256（标准库 `hmac`/`hashlib`），平台密钥签名、服务端共享密钥校验；密钥只存 `$REF:`/KMS 引用，不落明文；如需非对称签名，按 TECH §1 登记后再升级；
   - 拉取：启动 + 周期（默认 5 分钟）拉取；ETag 不变不下载；失败用本地最后版本；
   - 回滚：`POST /ai/gov/managed-config/rollback`，step-up + 双人确认。
2. 覆盖范围（先小后大）：kill switch、AI flags 默认值、端点路由权重；不覆盖业务规则、不覆盖权限表。
3. Killswitch 演练：
   - 每季度一次：关闭 `ff_tools`/`ff_auto_write`/模型端点，验证「业务照跑、AI 降级可见」；
   - 演练记录入 `docs/build/ALERT_DRILL_RECORD.md`（沿用既有传统）。
4. UI：`AiGovernance.tsx` 增加配置版本/签名状态/回滚；App 只读。

**改动原因（重点）**。

- **事故响应**：配置错误/模型异常时，需要秒级止血与回滚，而不是等发版。
- **企业信任**：签名配置证明「平台没有偷偷改租户行为」。
- **可控**：只覆盖 AI 开关与路由，不碰业务权限，避免「远程配置成为后门」。

**验收（机检）**。

- 签名校验失败 → 拒绝应用，保留旧版本并告警。
- 回滚后 flags/路由与上一版本一致；审计完整。
- 拉取失败不阻塞启动；本地最后版本可用。
- 演练记录：三层 kill switch 均能在 1 分钟内生效（测试环境）。
- 配置不能包含可执行代码/任意 URL。

**回滚**。

`ff_managed_config=off` 回 DB/YAML 直读；快照表保留。

---

### 6.2 CC20 草稿工作区：每 run 隔离与发布前 diff（P2 · W4）

**现状与证据**。

- `ai/runlog/artifacts.py::store_artifact()`：按 `name` 版本递增写 `ARTIFACT_WRITTEN`，工件名全局（run 内）。
- 没有「本次 run 的隔离草稿区」；投标分册/报告草稿可能直接写到共享命名空间，半成品与已发布版本混在一起。
- 开源 AI Agent 的 worktree isolation：每个任务独立目录，互不污染。

**社区最佳实践**。

- 工作区隔离（git worktree / sandbox）：任务级目录，发布前合并。
- 草稿 → 审核 → 发布的制品生命周期（DAM/ CMS 常见）。
- 对象存储前缀隔离 + 生命周期清理：`workspace/{tenant}/{run}/`，TTL 清理。

**落地改动**。

1. `infra/storage` 约定前缀：`workspace/{tenant_id}/{run_id}/`；`store_artifact` 支持 `workspace` 参数；工件指针仍走 `ARTIFACT_WRITTEN`。
2. 草稿工作区：
   - 每次 run 的投标/报告草稿写入自己的工作区；
   - 发布时从工作区「提升」到正式工件命名空间（复制 + 指针事件 + 审计）；
   - 发布前 diff：工作区版本 vs 已发布版本，必须人工确认；
   - TTL：未发布工作区默认 14 天清理（可配置），清理留审计。
3. API/UI：
   - `GET /ai/workspaces/{run_id}` 列出草稿；
   - 报告/投标页面显示「草稿区 / 已发布」两个来源；
   - 发布按钮走既有报告发布治理（`approved` 才可外发）。
4. 权限：工作区继承 run 的 tenant/membership；跨成员不可见；发布提升需要发布权限。

**改动原因（重点）**。

- **防污染**：半成品不会混入正式工件，避免「误把草稿当发布版」。
- **可回退**：工作区可整体丢弃，不影响已发布版本。
- **多任务并行**：同一用户/团队可同时准备多个投标，互不覆盖。

**业务流程适配**。

- 投标：每个项目一个工作区，分册反复修改，发布时统一提升。
- 报告：周报/月报草稿区，复核后发布。
- 邮件：草稿区预览，发送仍走人工。

**验收（机检）**。

- 工作区路径含 tenant/run，跨租户/跨 run 不可读写。
- 发布提升生成新版本指针与审计；未批准不可发布。
- TTL 清理不删除已发布工件；清理有审计。
- 双端：PC/App 均能看到草稿/已发布来源。

**回滚**。

`ff_draft_workspace=off` 回全局工件命名；工作区数据保留。

---

## 7. 落地计划与验收门

### 7.1 波次与交付

| 波次 | 交付 | 出口标准 |
|---|---|---|
| **W1** | CC1、CC2、CC8、CC9 | `make gate` 全绿；prompt token 中位数 -30%；无 >4k 无指针；拒设计数/原因测试；会话索引 RLS 双租户 + 重建 |
| **W2** | CC3、CC5、CC6、CC7、CC10 | 压缩数字/引用保留 ≥0.95；3 次失败熔断；只读并发 p95 -25%；plan run 零写；suspend/resume；双端 ToolCard parity |
| **W3** | CC4、CC11、CC12、CC13、CC14、CC15 | nonce 注入测试；L4 零入 prompt；未签名包拒绝；Hook fail-closed；MCP scope/egress；端点回滚 |
| **W4** | CC16、CC17、CC18、CC19、CC20 | 任务板无重复认领/租约 fencing；技能草案溯源；记忆候选不 direct active；托管配置签名/回滚；工作区隔离 |

### 7.2 测试矩阵

| 层 | 覆盖 | 命令 |
|---|---|---|
| 单元 | 每个 CC 项的纯逻辑（catalog/governor/compactor/scheduler/plan/denial/board） | `pytest -m "not db"` |
| 契约/静态 | 事件闭集、manifest 字段、flags 注册、Hook 注册、包 manifest、AST 边界 | `make gate`（`check_contracts.py`/`check_architecture.py`） |
| DB/RLS | 新表 RLS、双租户隔离、租约并发、会话索引重建 | `pytest -m db` |
| 评测 | G1 红线、G3 golden、paired replay、压缩保留率 | `make gate-full` / eval 脚本 |
| 性能 | 工具并发、会话搜索、压缩延迟、任务板吞吐 | `tools/perf` / 基准脚本 |
| 双端 | 页面/组件 parity、计划卡/Todo/提问卡/任务板/包市场 | `check_page_parity.py` / `check_component_parity.py` / vitest |
| E2E | chat→plan→approve→execute；ask_user→answer→resume；package install→run；task claim→settle | Playwright / App E2E |

### 7.3 文档与机检联动

| 触达点 | 动作 |
|---|---|
| `TECH_DESIGN.md §6` | 复用 `ai_run_context`（按需加列）；登记 `ai_task_plan`、`ai_task_plan_step`、`ai_session_index`、`ai_package*`、`ai_agent_task*`、`ai_hook_config`、`ai_managed_config` |
| `TECH_DESIGN.md §1` | 依赖零新增；如签名需额外库，先在 §1 登记（优先标准库） |
| `BUILD_CONTRACTS.md` | C-01 增 `one_line/deferred/concurrency_safe/ui`；C-02 增 `run_mode`；C-07 增 manifest 字段；C-10 增 3 个事件 kind（20→23） |
| `AI_DESIGN.md §14` | 增补「CC1–CC20 详细方案见本文」的交叉引用 |
| `AI_SKILLS_DESIGN.md §5` | 渐进披露实现与 CAC 装配器回链 |
| `AI_TOOLS_MCP_DESIGN.md` | 结果治理、并发调度、Hook、MCP resources/per-agent |
| `AI_EVAL_DESIGN.md` | 压缩质量、计划模式、任务板、包评测、技能自创建的门禁 |
| `scripts/check_contracts.py` | 事件闭集、manifest、flags、包 manifest、Hook 注册、元工具例外 |
| `scripts/check_architecture.py` | assembler/hooks 不得 import `modules.*`；prompt 构造不得绕过 assembler |
| `README.md` | 核心特性/八点对照按波次更新（渐进披露、计划模式、任务板、技能包） |

### 7.4 迁移与回填

1. **Alembic**：每个新表一个迁移；`migrations/env.py` 导入；RLS 策略与索引同迁移。
2. **会话索引回填**：上线时按 `ai_session_events` 全量投影一次；之后增量；可重复执行（幂等）。
3. **计划/任务板**：新表从空开始，不回填历史 run；历史 run 只读。
4. **包市场**：先把现有 35 个技能中的 1–2 个域（如 `bid.*`）打成「平台包」试点，验证 loader/签名/评测，再扩。
5. **Flag 默认**：全部 off；shadow 先跑 7 天；on 按租户灰度（先内部租户，再试点租户，再全量）。

### 7.5 关键验收门（fail-closed）

- **G1 红线**：CC1/CC2/CC3/CC4/CC6/CC7/CC12/CC13/CC16 上线前必须跑红线集，越权/注入/密级不回退。
- **G3 golden**：CC1/CC3/CC4/CC6/CC11/CC17 涉及产出质量，必须过 golden；压缩保留率不足不得 on。
- **G4 灰度**：CC3/CC4/CC12/CC16/CC18 涉及行为变化，按租户灰度并观察 7 天。
- **双端 parity**：所有用户可见能力必须 PC/App 同波次；`check_page_parity`/`check_component_parity` 红则阻断。
- **成本**：CC5/CC16/CC18 新增调用必须计入 `llm_calls`；不得绕过成本闸三层。

---

## 8. 不变式与风险

### 8.1 全程不可削弱的不变式

| 不变式 | 出处 | 本方案保护 |
|---|---|---|
| 权限四源交集权威在 `kernel.declare_effect` | `AI_TOOLS_MCP §4.2`〔D17〕 | CC5/CC8/CC13/CC16 只调用不复制判定；Hook 不得改 effect |
| `ToolRegistry.call` 是工具执行唯一咽喉 | `AGENTS.md §2` | CC5 调度器仍逐工具走 `call`；CC13 只在 PRE/POST 插桩 |
| `RunRecorder`/`SessionEventRecorder` 是事件唯一写入咽喉 | runlog 设计 | CC6/CC7 只新增 kind；CC9 索引是投影；CC16 任务板独立账本 |
| fail-closed：审批无应答即 deny、判不出即空 | `AI_DESIGN §1` | CC7 超时降级；CC13 Hook 异常 deny；CC12 未签名拒绝 |
| `modules/`/`rules/` 禁止 import `ai/` | 架构机检 | 新组件全在 `ai/`/`infra/`；业务触点只经 API |
| 新表 `tenant_id` + FORCE RLS | `TECH §2` | 所有新表逐表 RLS 集成测试 |
| L4 永不进入 prompt/报告/评测集 | `AI_SECURITY` | CC4 装配器 + L4 扫描；CC7/CC18 禁止 L3/L4 |
| 确定性规则不耗配额 | 〔R3〕 | CC1/CC2/CC3 的确定性部分零模型调用；CC16 inferred 只读 |
| 成本口径单一事实源 `llm_calls` | 成本闸三层 | CC3/CC18 摘要/抽取调用照常记账 |
| 依赖未登记即不可引入 | `TECH §1` | 全程零新增（签名优先标准库） |

### 8.2 主要风险与对策

| 风险 | 概率 | 对策 |
|---|---|---|
| 渐进披露导致模型漏用技能 | 中 | M0 预加载 Top-N + `tool.search` + golden 对比；shadow 观察「未加载导致失败」率 |
| 工具结果落盘扩大敏感数据面 | 中 | 租户/run 路径隔离；`artifact.get` 再鉴权；L3/L4 不落明文；TTL 清理 |
| 压缩丢数字/引用 | 中 | 数字/引用保留率门禁；3 次失败熔断；shadow 对比；off 可回退 |
| CAC 装配器迁移引入回归 | 中 | 先 shadow 双跑；manifest 对比；golden parity；一个周期 legacy 适配器 |
| 工具并发导致写冲突 | 低 | 只读 + `concurrency_safe` 才并行；写工具独占；锁与幂等不变 |
| 计划模式增加交互摩擦 | 中 | 只对复杂意图自动开启；用户可跳过；计划卡可一键批准 |
| AskUser 被滥用打断 | 低 | 每 run ≤2 次；超时降级；问题模板限制 |
| 包市场供应链风险 | 中 | 声明式无代码 + 平台签名 + 审核 + 安装授权 + eval + kill switch |
| Hook 性能/异常 | 低 | 200ms 超时；异常 deny；总耗时预算；禁用网络 |
| MCP 外部数据外泄 | 中 | egress 白名单 + scope + per-agent + taint + 审计 |
| 任务板成本失控 | 中 | 日限额 + 租约 + 去重 + 只读默认 + 失败熔断 |
| 记忆投毒 | 中 | 候选 + evidence + taint + 人工确认 + trust 分级 |
| 会话索引与事件不一致 | 低 | 投影可重建；对账任务；索引只读 |
| 双端不同步 | 中 | 同波次交付；parity 机检阻断 |
| 远程配置成为后门 | 低 | 只覆盖 AI 开关/路由；签名；双人回滚；不碰权限 |

---

## 9. 社区最佳实践对照

| 实践来源 | 相关 CC | 采用点 |
|---|---|---|
| Anthropic《Building effective agents》 | CC6、CC16 | 计划-执行适合可分解任务；自治只用于探索型任务；简单组合优先 |
| Anthropic《Effective context engineering for AI agents》 | CC2、CC3、CC4、CC18 | compaction、结构化笔记、子代理上下文隔离、稳定前缀 |
| Anthropic Agent Skills 规范 | CC1、CC12 | L1/L2/L3 渐进披露；技能包声明式分发 |
| OpenAI Agents SDK / Responses API | CC5、CC7、CC10 | 并行工具调用、interrupt/HITL、工具结果规范化 |
| LangGraph checkpoint / time-travel | CC3、CC6、CC9 | 事件溯源 + 投影 + 任意点恢复；计划审批检查点 |
| MCP 规范 2026-07-28 | CC14 | resources/prompts、OAuth 2.1、工具注解、传输协商 |
| OWASP Agentic Top 10（ASI02/ASI06） | CC2、CC4、CC8、CC13 | 工具滥用防护、上下文投毒防护、拒绝原因、Hook fail-closed |
| SLSA / sigstore / in-toto | CC12 | 包 manifest 哈希、签名、来源证明 |
| AG-UI / generative UI 白名单 | CC6、CC7、CC10 | 计划卡、提问卡、工具卡只用白名单组件 |
| OpenTelemetry GenAI semantic conventions | CC4、CC5、CC15 | prompt/模型/工具/端点的标准化观测字段 |
| 12-Factor + 云 KMS 引用模式 | CC15、CC19 | 配置与凭证分离；配置版本化/签名/回滚 |
| SQS visibility timeout / Temporal | CC16 | 任务租约、超时重投、幂等结算、fencing |
| Generative Agents / LangMem | CC18 | 记忆流 + 反思 + 定期固化 + 候选去重 |

---

## 10. 业务流程适配总表

| 业务环节 | 现有痛点 | 对应 CC | 落地后 |
|---|---|---|---|
| 线索 → 立项 | 触发式评估覆盖有空洞；缺字段靠猜 | CC16、CC7 | 任务板主动认领巡检；缺关键字段时提问 |
| 商机推进 | 多源查询串行、慢；长会话丢失上下文 | CC5、CC3、CC9 | 只读并行；压缩后保留计划/证据；会话可恢复 |
| 投标 | 直接生成分册、返工多；长模板挤占上下文 | CC1、CC6、CC11、CC20 | 按需加载投标技能；先计划后起草；逐词采纳；草稿工作区 |
| 合同/回款 | 审批预审信息不全；拒绝原因不透明 | CC7、CC8、CC13 | 提问补全；拒绝原因可执行；Hook 做合规检查 |
| 报告/周报 | 缺失写成 0；草稿整段重写 | CC3、CC11、CC18 | 压缩保留数字；hunk 采纳；记忆沉淀口径 |
| 客户 360 | 多表/知识/记忆串行；历史会话找不回 | CC5、CC9、CC18 | 并行查询；会话搜索；自动记忆关键人偏好 |
| 采集/情报 | 外部原文进 prompt 无边界；注入风险 | CC4、CC14 | Z8 untrusted + nonce；MCP 外部源 taint |
| 行业包交付 | 靠改代码/堆 overlay | CC12 | 声明式包 + 签名 + 安装授权 |
| 数字员工运营 | 被动触发、不可管理 | CC16 | 队列/SLA/租约/重试/看板 |
| 自进化 | 只能改技能，不能新建 | CC17 | 成功流程一键沉淀为技能草案 |
| 移动外勤 | 等待久、长任务无法跟 | CC5、CC7、CC9 | 并行提速；提问卡；会话续接 |
| 平台运维 | 端点/配置变更风险 | CC15、CC19 | 预设/测速/回滚；签名配置/演练 |

---

## 11. 追溯与修订

### 11.1 调研输入与证据

- 公开可验证的开源 AI Agent 实践与项目文档（仅作机制研究，不复制实现）。
- 通用机制参考：渐进披露、上下文压缩、工具调度、插件/技能包、生命周期 Hook、任务板、技能沉淀、会话检索与端点治理等公开实践。
- NovaCRM 现状：`server/ai/skills/`（35 个 SKILL.md）、`server/ai/config/tool_registry.yaml`（38 工具）、`server/ai/config/agents.yaml`（11 Agent）、`server/ai/runners/multi_step.py`、`server/ai/tools/pipeline.py`、`server/ai/tools/registry.py`、`server/ai/runlog/`、`server/api/routes/ai_sessions.py`、`docs/design/AI_DESIGN.md §14`、`docs/design/AI_SKILLS_DESIGN.md §5`。

### 11.2 文档与契约联动

- 新增/修改表必须同步 `TECH_DESIGN.md §6`；新增 flag 必须登记 `server/api/routes/flags.py`；新增事件 kind 必须递增 `BUILD_CONTRACTS.md §3.10a` 主版本。
- 每个 CC 项落地后在 `CHANGELOG.md` 记录迁移 ID 与测试结果；波次登记入 `docs/build/BUILD_ITERATIONS.md`；验收记录入 `I{n}_ACCEPTANCE.md`。
- 包市场、任务板、Hook 的平台运营面需同步 `OPS_DESIGN.md`（演练、限额、回滚）。

### 11.3 实施状态（2026-12-13）

| 编号 | 后端/契约 | 测试 | 双端 UI | 说明 |
|---|---|---|---|---|
| CC1 | ✅ catalog/search/skill.load/deferred | ✅ 单测 | 工具透明面已有 | `tool.search` 命中后激活，权限不放松；长尾工具（config.write/mail.draft/collision.apply/agent_wait/agent_interrupt）标 `deferred`，`ff_skill_catalog=on` 时执行 run 首轮不注入 |
| CC2 | ✅ result_governor/artifact.get/TTL | ✅ 单测 | 工具卡展示摘要 | 大结果落盘 + file_ref；`ff_tool_result_governor=off` 回 4k 截断（指针字段仅在开启时出现） |
| CC3 | ✅ compactor + 重注入 + 防膨胀闸 | ✅ 单测（数字/引用保留 ≥0.95） | — | 确定性压缩无重试路径（单次纯函数）；LLM 摘要失败回落确定性摘要；`ff_context_compact=on` 才启用，off 保持旧行为 |
| CC4 | ✅ assembler（Z0–Z8/nonce/L4/预算） | ✅ 单测 + 契约机检 | — | 实现下沉 `infra/context_assembler.py`（modules 禁 import ai），`ai/context/assembler.py` 为统一入口别名；chat.assistant / router.classify / 计划 run / KB 答案 / 报告叙事 / 洞察草案均经装配器；shadow 只写 manifest 不改 prompt，on 装配失败拒跑（KB/报告/洞察回退 legacy） |
| CC5 | ✅ scheduler + `ff_tool_parallel` | ✅ 单测 | — | 只读并发、写独占、有序回填、兄弟中止；执行 run 按 flag 解析注入 `parallel_mode`（off/shadow/on） |
| CC6 | ✅ ai_task_plan 表/服务/API | ✅ 单测 + db | ✅ PlanCard/TodoList（PC/App） | 批准创建执行 run（parent_run_id） |
| CC7 | ✅ ask_user 工具/事件/答案 API | ✅ 单测 + db（suspend→answer→续跑→timeout） | ✅ QuestionCard（PC/App） | 挂起落 `context.pending_question`；回答注入目标续跑；超时 degraded 并关闭计划；`ff_ask_user=off` 时不暴露工具（ASK.DISABLED） |
| CC8 | ✅ 拒绝原因/计数熔断 | ✅ 单测 | 运行详情展示原因 | `ff_denial_budget=off` 关闭计数与提醒；执行 run 按 flag 注入 |
| CC9 | ✅ ai_session_index/列表/搜索/标题 | ✅ 单测 + db | ✅ 历史侧栏 + 恢复/fork（PC/App） | 索引是事件表投影，可重建 |
| CC10 | ✅ ToolSpec.ui/build_tool_component | ✅ 单测 | ✅ ToolCard（PC/App） | 未知工具兜底、HTML 键拒绝 |
| CC11 | ✅ 词级 diff/apply/provenance | ✅ 单测 | ✅ DiffView（PC/App 投标分册） | hunk 采纳/拒绝，重构逐字一致 |
| CC12 | ✅ manifest/签名/安装/回滚/退役/准入/命令 | ✅ 单测 + db（退役回退/准入/命令） | ✅ 生态面板市场（PC 安装/回滚/卸载；App 安装）+ Copilot 快捷指令（双端） | 声明式包、无代码、HMAC 验签；`resolve_skill` 按已安装包做准入（`ff_package_only` 时无包=全拒，且禁止租户 overlay）；approve 机检 hooks 必须已注册、MCP 必须已审批；退役包即时撤销准入，同租户安装回退上一版本（无上一版则撤销），平台包仅平台运营可退役 |
| CC13 | ✅ Hook 注册表/管线/租户配置 API | ✅ 单测 | ✅ 生态面板启停（PC）；App 只读 | 6 事件、fail-closed、post_checkers 补齐 |
| CC14 | ✅ MCP resources/prompts/per-agent | ✅ 单测 | ✅ Settings per-agent 授权面 | 两段闸 + scope + agent grant；`ff_mcp_resources=off` 时 resource/prompt 工具返回 `MCP.DISABLED`（回 mcp.call 试点面） |
| CC15 | ✅ 预设/测速/导出/路由预览/配置快照 | ✅ 单测 | ✅ 端点运营面板 | YAML 应用仍走发布流程（配置即代码）；`ff_endpoint_ops=off` 时运营端点 403 `AI.DISABLED` |
| CC16 | ✅ ai_agent_task 表/board/API/retry/触发器入板 | ✅ 单测 + db（并发认领/重试/入板消费） | ✅ 任务板 Tab（认领/回收/重试）；App 只读+认领 | SKIP LOCKED + 租约 + fencing + 事件折叠 + 租约回收；`ff_agent_task_board=on` 时触发事件先入板再派发（run_id 回填） |
| CC17 | ✅ miner + 落库（intent=create/trace_run_id） | ✅ 单测 + db（含审核/导出） | ✅ 运行记录「存为技能」+ 治理台审核 | 发布仍走 PR/G1/EV1/gray |
| CC18 | ✅ 信号门控/候选合并/固化门控 | ✅ 单测 | ✅ 待确认页批量确认 | 固化作业按 24h+5 会话门控，只重建摘要不改写记忆 |
| CC19 | ✅ managed_config/签名/回滚/API | ✅ 单测 | ✅ 治理台配置版本面板 | `ff_managed_config=off` 时查询/发布/回滚 403；publish/rollback 需 step-up；rollback 双人确认；演练记录见 `docs/build/ALERT_DRILL_RECORD.md` |
| CC20 | ✅ workspace 前缀/草稿/提升/TTL/API | ✅ 单测 | ✅ 生态面板草稿来源（PC/App） | 报告生成落 run 级草稿、发布时提升（`report.workspace_promote` 审计）；投标 AI 分册起草落工作区、审定保存时提升；`store_artifact(workspace=True)` 落 `workspace/{tenant}/{run}/` 前缀；TTL 14 天只清工作区 |

> 说明：CC15 的 YAML 应用仍由 Git 发布流程执行（DB 只做签名快照/回滚建议），这是「配置即代码」的刻意取舍，
> 不是未实现项；CC17 golden 期望值需人工补全（质量门要求），草案落库/审核/导出已闭环。
>
> 验证边界（2026-12-13 本地实施环境）：`make gate` PASS（825 passed / 4 skipped / 88 deselected，含静态机检）、
> `make db-tests` PASS（88 passed，含 CC6/CC7/CC12/CC16/CC17/CC19 与 Plan 确认审计锁回归）、
> `make web-check` PASS（tsc + 17 vitest + build）、`make mobile-bundle` PASS、
> `schema-check` PASS（116 表缺列 0）、`verify_catalog` PASS。
> 活栈业务链（nginx :80 + 代码热载最新版本）：主干 E2E 30/30、Copilot 提案→确认 26/26
> （`ff_stepup_grant` on/off 各跑一遍，含逐笔授权码路径）、I5 计划/审批 31/31、
> I6 投标链 57/58（唯一失败为语音转写未单独同意，属隐私同意态）、
> I7 RLS/集团 170/181（失败项为 LLM 离线 503、分区维护环境与测试顺序耦合，非本批功能）。
> G1 红线集 / G3 golden / G4 七日灰度依赖真实模型端点与 staging 窗口（本机未起模型），
> 属发布前运维动作，不在本次代码实施证据内。性能类指标（prompt −30%、并发 p95 −25%、搜索 p95）
> 需 `make gate-full`/perf 场景在完整栈上计量；本批次以单测锁定其结构前提（L1 体积代理、保留率、并发语义）。


### 11.4 修订记录

- v1.0（2026-12-13）：首版，CC1–CC20 全量方案；差异来源与覆盖矩阵见 §0.4；不迁移清单见 §0.3。
- v1.1（2026-12-13）：实施完成审计回填——CC7 挂起持久化/答案续跑/超时收口、CC4 chat+classify 装配、
  CC17 草案落库与审核导出、CC16 重试与租约回收作业、CC18 固化作业、CC20 TTL 清理、CC19 演练记录；
  §11.3 表格改为按当前代码/测试证据标注。
- v1.2（2026-12-13）：活栈业务验证回填——修复 Plan 确认与工具执行同事务导致的审计链 advisory lock
  自锁（确认先提交再执行；DB 回归 `test_accept_commits_before_executing_tool`）；Copilot/I5 E2E
  对齐 2026-11-28 低风险本人验收与 EV8 逐笔授权契约；§11.3 验证边界补精确计数与 E2E 结果。
- v1.3（2026-12-13）：文档去标识化——统一表述为「参考开源 AI Agent 实践」，移除具体产品名、
  来源路径与私有实现细节；文件重命名为 `AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN.md`，全部引用同步。
- v1.4（2026-12-13）：代码对齐复核——补 `ff_mcp_resources` 注册并在 off 时拒绝 resource/prompt 工具；
  CC15 flag 名统一为 `ff_endpoint_ops` 且运营端点按 flag 门控；CC19 查询/发布/回滚按 `ff_managed_config` 门控；
  执行 run 接线 `ff_skill_catalog/ff_context_compact/ff_tool_parallel/ff_tool_result_governor/ff_denial_budget/ff_ask_user`
  （off 回历史行为），长尾工具标 `deferred`；`store_artifact` 支持 `workspace` 前缀；计划执行补 `data_scope` 透传。
- v1.5（2026-12-13）：全量设计口径推进——CC4 装配器实现下沉 `infra/context_assembler.py`（modules 禁 import ai），
  `ai/context/assembler.py` 保留统一入口；KB 答案/报告叙事/洞察草案 prompt 全部接入分区装配（失败回退 legacy，契约机检覆盖）。
  CC12 `resolve_skill` 接入包准入（`ff_package_only` 无包=全拒、禁止租户 overlay），新增包退役 API（回退上一版本/撤销安装）、
  approve 时校验 Hook 已注册与 MCP 已审批，包内 commands 经 `GET /ai/packages/commands` 进入 PC/App Copilot 快捷指令。
  CC20 报告生成/发布、投标 AI 起草/审定保存接入 run 级草稿工作区与提升审计（`api/bid_workspace.py` 装配，路由零膨胀）。
- 后续修订规则：任何新增 CC 项必须先补 §0.4 覆盖矩阵与 §8.1 不变式检查；任何放宽权限的提案一律拒绝，只允许收窄。

---

## 附：一页纸执行摘要

1. **先做 W1（CC1/CC2/CC8/CC9）**：不新增权限面，直接降低 token 成本、保住工具证据、让拒绝可解释、让会话可找回。
2. **再做 W2（CC3/CC5/CC6/CC7/CC10）**：压缩、并发、计划、提问、工具卡——把「边想边写」改成「先计划再执行」，把等待变成并行。
3. **W3 做装配与生态（CC4/CC11/CC12/CC13/CC14/CC15）**：统一 CAC 守住注入边界；技能包与 Hook 打开行业包与伙伴生态，但只允许声明式、签名、可回滚。
4. **W4 做团队与记忆（CC16/CC17/CC18/CC19/CC20）**：任务板让数字员工主动认领；技能自创建让成功经验沉淀；记忆固化让 AI 越用越懂业务；托管配置与草稿工作区补齐运维与制品安全。
5. **全程不动**：模型提议、代码决定、证据留痕；四源权限、密级/污点、Plan/stepup、审计哈希链、事件流、评测门禁、成本三层、PC/App 1:1。

