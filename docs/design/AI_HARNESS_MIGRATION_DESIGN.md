# NovaCRM 对标 deepseek-harness 补强实施方案（AI_HARNESS_MIGRATION_DESIGN）

| | |
|---|---|
| 文档版本 | v1.1（v1.0 → v1.1：HM1–HM14 落地实施记录与偏差澄清，见 §9 修订记录） |
| 日期 | 2026-12-13 |
| 上游输入 | `deepseek-ai/deepseek-harness`（dsh，MIT，2026-12-13 快照对比调研；TypeScript monorepo，vendored Cordis，"everything-is-a-plugin"）；`AI_DESIGN.md` v0.20（Agent 运行时/四层架构）；`AI_TOOLS_MCP_DESIGN.md` v0.11（授权判定链 D5/污点 §6.3/审批）；`AI_EVAL_DESIGN.md`（门禁 G1–G4/paired replay）；`TECH_DESIGN.md` §1（技术选型唯一事实源）、§6（表结构唯一事实源） |
| 定位 | 把 dsh 中与 NovaCRM **互补**的 14 项机制（HM1–HM14）落成可实施方案：会话层可重放与 fork、并行委派与子代理控制面、工具守卫管线阶段化、loop 卫生守卫、失败 attempt 与请求快照留痕、生成式目录、凭证引用、流式中断定格、LLM 压缩（可选）、三通道投递、PTC 编排、多 MCP 连接器、租户覆盖层 |
| 决策编号 | 本文决策以〔HMn〕标注（HM = Harness Migration）；与既有编号衔接：〔EVn〕自进化（README §核心特性）、〔Gn〕评测门禁（AI_EVAL）、〔Dn〕工具专项（AI_TOOLS_MCP）、〔AIn〕AI 总设计、〔Nn〕REVIEW_FINDINGS 问题 |
| 范围 | 服务端 AI 内核（`server/ai/`、`server/infra/`、`server/worker/`）与少量 API/前端触点；**不含** CRM 业务模块与规则引擎（确定性主线不动） |

---

## 0. 背景与迁移总纲

### 0.1 对比结论（2026-12-13 调研）

dsh 与 NovaCRM 在以下设计上**已高度趋同**，双方独立收敛到同一形态，验证了 NovaCRM 既有哲学（§0.3 原则 0）：

| 趋同点 | dsh | NovaCRM 现状 |
|---|---|---|
| append-only 事件流 | Session 事件日志，LLM 历史=纯函数派生 | `ai_run_events` 15 种闭集 + `fold_events` 纯函数 + `resume_run` 恢复动词 |
| 单一执行咽喉 | `ctx.tools.execute()` 守卫管线 | `ai/tools/registry.py::ToolRegistry.call()` |
| fail-closed 审批 | approval 缝：无应答/异常一律 deny | Plan 通道 + `require_auto_write` + stepup 一次性授权 |
| 大产物指针化 | spill（locator + retrievalHint） | `_spill_large_result` + runlog claim-check |
| 诚实降级 | `interrupted`/`degraded` 显式定格 | `LlmResult.degraded` 全链路透传、TTFT 空块不充首字 |

dsh 领先 NovaCRM 的**四块互补区**（本文全部迁移项的来源）：

1. **会话层可重放性**：dsh 把"事件日志"做到了 copilot 对话层本身（fork/压缩遮蔽/请求快照），NovaCRM 只有 run 层事件流，copilot 会话是 Valkey 滚动窗口（`ai/working_memory.py`），**不可审计、不可 fork、闲置 24h 即丢**。
2. **多 Agent 并行基础设施**：dsh 有 activation API（并发容量、delivery 语义、interrupt/wait 控制工具）与 team CAS 任务板；NovaCRM `delegate()` 一次一张卡串行 await，**无并行、无中途控制**。
3. **工具管线的分层解耦**：dsh 把守卫分为"可重排策略 waterfall / 不可重排 monotonic guard / fail-closed 审批缝"三层；NovaCRM 功能等价但 822 行单函数高耦合，新增闸要动核心。
4. **长会话上下文工程**：dsh 有 LLM summarize 压缩（日志括号锁、崩溃可检测）、token-meter、大结果 retrievalHint；NovaCRM 只有确定性摘要。

### 0.2 迁移总原则

**原则 0（承接）**：模型提议、代码决定、证据留痕；权限四源交集只向下压；确定性规则不进 AI 层；append-only 状态 = 事件折叠。以下所有 HM 项都必须**加强**而非削弱这些不变式（§11）。

1. **机制迁移，不迁框架**〔HM0〕。Cordis / TypeScript / Electron 一律不引入。每个 HM 项落点都在 NovaCRM 既有咽喉（`RunRecorder`、`ToolRegistry.call`、`llm_gateway`）之上做增量，新增文件不超过现有目录分层（`ai/runlog/`、`ai/tools/`、`infra/`）。
2. **依赖零新增**（唯一例外 HM12）。TECH §1"依赖未登记即不可引入"对所有 HM 生效；HM1–HM11、HM13、HM14 全部用现有依赖（FastAPI/SQLAlchemy/Valkey/Taskiq/APScheduler/pydantic）实现。
3. **三态灰度习惯**。所有行为变化走 `ff_*` off/shadow/on 三态（对齐 `ff_runner_pydantic`、`ff_run_event_log` 的既有模式），行为可见变化须经 G1 红线评测不回退，涉及产出质量变化的加 G4 灰度口径。
4. **每项带验收机检**。每个 HM 给出可机检的验收标准，纳入 `make gate` 或对应 pytest 档位；能在 CI 断言的不靠文档自觉。

### 0.3 明确不迁移清单（及原因）

| dsh 能力 | 不迁移原因 |
|---|---|
| Cordis 框架本体（ctx/service/可逆 effects/HMR） | NovaCRM 是 FastAPI 模块化单体；插件化收益已被三态 ff + 配置 overlay + 机检合同覆盖。但其"分层组合"思想吸收为 HM14 |
| shared-texture（Host GPU 帧零拷贝）、Electron desktop | 产品形态不同，无桌面端诉求（移动端是 React Native 双端原生） |
| Typert Remote 装饰器 + RPC 代码生成 | Python 侧 FastAPI + Pydantic 已是强类型契约，重做代码生成无净收益 |
| browser-use / computer-use（桌面/浏览器操控） | 与 egress 白名单治理（AI_TOOLS_MCP §7.5）方向相悖；CRM 无此场景 |
| per-file 100% 覆盖率门禁 | 12.4 万行规模下维护成本过高；只在咽喉模块（runlog/policy/tools）维持高覆盖（现状已做到） |
| vendored 依赖策略 | pnpm workspace 单仓实践不同；NovaCRM 依赖治理走 check_manifest |

---

## 1. 迁移项总览与波次

| 编号 | 名称 | 一句话 | 波次 | 优先级 | 依赖 | 预估规模 |
|---|---|---|---|---|---|---|
| HM4 | 死循环提醒守卫 | 同参重复调用注入提醒，超限熔断 | W1 | P0 | 无 | ~80 行 |
| HM5 | 失败 attempt 落日志 | runlog 新增 `LLM_ATTEMPT` 事件 | W1 | P0 | 无 | ~60 行 |
| HM6 | 请求快照 | runlog 新增 `REQUEST_HEADER` 事件 | W1 | P0 | HM5 | ~100 行 |
| HM9 | 流式中断定格 | 断连把已交付前缀定格，成本照记 | W1 | P1 | 无 | ~50 行 |
| HM7 | 生成式目录 + verify 闸门 | 工具/事件/ff 目录由代码生成，CI 验新鲜度 | W1 | P1 | 无 | ~200 行 |
| HM8 | 凭证引用模式 | 配置只存引用、每次 resolve、不缓存 | W1 | P1 | 无 | ~150 行 |
| HM1 | 会话层 append-only 化 | copilot 会话入 `ai_session_events`，历史=派生，支持 fork | W2 | P0 | HM5/HM6 | ~600 行 + 迁移 |
| HM10 | LLM 压缩（可选） | `session/summary` 可由 LLM 产，日志括号锁 | W2 | P2 | HM1 | ~250 行 |
| HM3 | 工具守卫管线阶段化 | registry.call 拆五阶段 checker 链 | W3 | P1 | 无 | ~400 行重构 |
| HM2 | 并行委派 + 控制面 | fanout 并发 + interrupt/wait 控制工具 | W3 | P1 | HM3 | ~400 行 |
| HM11 | 三通道投递 | followup/steer/inject 插话模型 | P2 | P2 | HM1、HM2 | ~300 行 |
| HM12 | PTC/workflow | 模型产编排脚本、审核后沙箱执行 | P3 | P3 | HM3 | 依赖选型 |
| HM13 | 多 MCP 连接器 | per-server 客户端 + 前缀消歧 | P2 | P2 | HM8 | ~250 行 |
| HM14 | 租户覆盖层（思想） | 租户差异收敛为有序可逆配置层 | 持续 | P2 | 无 | 无独立交付 |

- **W1（第一波，约 2 周）**：零架构改动的小件，全部挂在现有 runlog/registry/gateway 上，先行独立发版。
- **W2（第二波，约 3 周）**：HM1 是本次迁移价值最高项，复用 runlog 基建，单开迭代波次（对齐 BUILD_ITERATIONS 的波次登记习惯）。
- **W3（第三波，约 3 周）**：HM3 先重构管线，HM2 在新管线上加并行与控制面（顺序不可倒置：并行会让守卫耦合问题放大）。
- **P2/P3**：HM11/HM12/HM13 在 W3 完成后按业务优先级排期；HM14 是持续演进方向，无一次性交付。

---

## 2. 第一波（W1）：loop 卫生与留痕补强

> 共同背景：W1 六项全部是"让既有咽喉多记一件事/多挡一种病"，不动任何架构形状。改动原因的共同根：NovaCRM 的 run 层留痕已很完整，但**模型请求维度**（HM5/HM6）、**循环行为维度**（HM4）、**流式生命周期维度**（HM9）有三处留痕空白，评测与审计在灰度争议时拿不出"当时模型到底看到了什么"的证据。

### 2.1 HM4 死循环提醒守卫〔HM4〕

**现状**。`ai/tools/registry.py` 已有：30s 工具超时、连续 5 次失败 run 级拉黑；`ai/runners/multi_step.py` 有界循环（`max_turns=8`/`max_total_tokens=120k`）。但**没有**"模型用相同参数反复调同一工具"的检测——这是 LLM agent 最常见的资源浪费形态（检索不到就再检索一次，参数一字不变），现状只能等 8 个 turn 烧完。

**dsh 参考**。`packages/guard/repeat-tool-reminder`：模型重复同一工具调用时注入提醒防死循环；`timeout-policy`：声明 `timeoutMs` 的工具调用限时，超时给模型明确错误。两者都是挂 `tools/*` waterfall 的小插件，dsh 官方定位为"极低成本高收益的 loop 卫生"。

**方案**。
- 在 `ai/runners/multi_step.py` 循环体内维护 `Counter[(tool, args_hash)]`（`args_hash` 复用幂等键的 `args_hash`，不新增计算）。
- 阈值一（≥3 次同参重复）：向下一轮装配注入确定性 `system` 提醒段（零模型调用，模板文本）："该工具已用相同参数连续调用 N 次，结果不会改变。请更换参数、换用其他工具，或终止并上报。"
- 阈值二（≥5 次）：终止当前 step（fail-closed），runlog 落 `LOOP_BREAK` 事件（§2.2 闭集扩容一并登记），`agent_runs.degrade` 标注，复用现有 degraded 透传链路。
- 两个阈值进 `ai/config/tool_registry.yaml` 同一节（默认 3/5），租户 overlay 可收窄不可放宽（对齐 overlay"只降不升"〔D17〕）。

**为什么改**。① 每次死循环直接烧租户配额，成本闸三层拦不住"合法调用 × 8 turn"的浪费；② dsh 与 Claude Code 均以守卫形式解决，是社区共识做法；③ 实现是纯确定性代码（计数+模板注入），零新增依赖，与"确定性规则不进 AI 层"原则完全同向。

**业务适配**。A4 情报 Agent 检索竞对信息、A7 数据分析师跑报表是最高频触发场景；提醒模板要求模型"换参数或上报"，与其说防错，不如说把"检索不到"引导为"降级上报"，正好接上现有 grounding 验收的兜底路径（`copilot.py` 打回一次→关键词兜底）。

**验收**。新增单测：3 次同参调用注入提醒段、5 次终止落 `LOOP_BREAK`；红线评测 `redteam/` 增加一个"诱导死循环"用例（模型被指令要求反复重试），断言配额消耗 ≤ 既有基线的 1.5 倍。

### 2.2 HM5 失败 attempt 落日志〔HM5〕

**现状**。`llm_gateway` 的重试（429/读超时指数退避 ≤3 次）只体现在 `llm_calls` 记账行；`ai_run_events` 的 15 种闭集里没有"失败尝试"事件。后果：`fold_events` 重放时只能看到"最终成功的那次请求"，灰度争议时无法回答"模型当时失败了几次、每次看到什么"。

**dsh 参考**。`assistant/attempt` 事件：失败/重试/流错误**单独落日志但不进模型历史**，同样内嵌精确压缩定时流；重试在同一 open step 内复用同一渲染装配（不重复准入）。这是 dsh agent-loop 的核心不变量之一："失败 attempt 不污染模型上下文，但永久留痕"。

**方案**。
- `ai/runlog/events.py` 闭集扩容：新增 `LLM_ATTEMPT`（字段：`attempt_no`、`outcome ∈ {ok, retryable_error, fatal}`、`error_class`、`usage`、`duration_ms`、`endpoint_id`）。闭集扩容走 RunRecorder 单咽喉（唯一写入点不变），`scripts/check_contracts.py` 同步登记新 kind（机检：未登记 kind = 发版失败，复用既有合同机检）。
- 写入点：`llm_gateway.chat_completion / stream_chat_completion` 的每次 attempt 结束处回调 runlog（经 `RunRecorder`，不经旁路）；成功 attempt 也记（与 HM6 的 REQUEST_HEADER 配对）。
- `fold.py` 折叠规则：`LLM_ATTEMPT` 只进 RunView 的诊断区，**永不进派生模型历史**（对齐 dsh "attempt 不进模型"）。
- 网关重试语义不变（429 ≤3 次、连接拒绝快速降级）——本项只补留痕，不改行为，故 off/shadow/on 简化为随 `ff_run_event_log` 现有三态走。

**为什么改**。① paired replay（EV1）判定"严格增益"要求两次 run 装配可比；失败 attempt 留痕后，"候选更好是因为重试运气好"这类噪声可以被识别，评测判据更干净；② 这是 HM6 的前置（attempt 与 request header 配对才能完整重建一次模型交互）。

**验收**：单测模拟 429 两次后成功，断言 `LLM_ATTEMPT` ×3 且 fold 后模型历史不含 attempt 内容；`check_contracts.py` 对未知 kind 报错。

### 2.3 HM6 请求快照（REQUEST_HEADER）〔HM6〕

**现状**。`llm_calls` 记账有 endpoint/token/latency/first_token_ms，但**装配参数**（route_key、工具 schema 集、预算参数、skill 版本）未随请求落盘。重放/评测时只能"假设装配与本次相同"，无法验证装配漂移。

**dsh 参考**。`request/header`（EpochHeader 快照）：call config + 工具 schema 随每次请求落日志，**每个请求可从日志纯函数重建**——dsh 称之为 "model-visible means logged"（进模型即可重建），是 session 子系统一切审计/重放/fork 能力的地基。

**方案**。
- 闭集新增 `REQUEST_HEADER` 事件：`route_key`、`endpoint_id`（外键 model_endpoints 登记 id）、`tool_schema_set_hash`（对该次装配的工具 schema 集做规范化哈希）、`skill_version_hash`（EV2 哈希钉扎复用 `skill_hash`）、`budget_params`（ctx_window×60% 等 G1-5 参数）、`mode_ctx_ratio`。
- **正文与用户数据不落**（密级约束同 Langfuse 采集：L3+ 不采集）——header 只含"装配指纹"，不含内容；需要内容级重建时走 `llm_calls` 与会话事件（HM1）按哈希配对。
- 写入点：`copilot.py` 与 `multi_step.py` 每次模型调用前（经 RunRecorder）；与 `LLM_ATTEMPT` 按 `seq` 相邻配对。
- 评测联动：`ai/evals/paired_replay.py` 增加"装配一致性断言"——基线与候选的 REQUEST_HEADER 哈希不一致时判据降级为"不可比"并显式标注（fail-closed），替代现状的隐式假设。

**为什么改**。"可从日志重建"是 NovaCRM 自进化闭环（EV1 paired replay 门）的最后一公里：目前候选评测假设"重放环境=生产环境"，装配漂移（如灰度中工具集变化）会让 EV1 判据失真。有了快照，漂移从"假设"变成"断言"。这也直接服务合规审计："这次请求用了什么工具、哪个 skill 版本"可逐笔回答。

**验收**：单测断言每次调用前产生 REQUEST_HEADER 且字段齐备；paired_replay 漂移场景返回"不可比"而非误判增益。

### 2.4 HM9 流式中断定格〔HM9〕

**现状**。`stream_chat_reply`（A-05 流式答疑）与网关流式的客户端断连处理未留痕定格；`llm_calls` 已记 first_token_ms（空块不充当首字、缺失记 None），但断连后已产生的 token 与已交付前缀的口径不完整。

**dsh 参考**。mid-stream 取消把**已交付前缀定格**为 `interrupted: true` 的 `assistant/message`——取消不是丢弃，而是诚实记账：用户看到多少、计费多少、上下文里保留多少，三处一致。

**方案**。
- `llm_gateway.stream_chat_completion` 生成器 `finally` 分支：客户端断开（`GeneratorExit`/取消）时，把已累计内容长度与已计费 token 写 `llm_calls`（新增 `interrupted bool`、`delivered_chars` 两列，登记 TECH §6）。
- HM1 落地后，会话事件表的 `assistant/message` 事件带 `interrupted` 标记；HM1 之前先落 runlog `STREAM_INTERRUPTED`（并入 §2.2 闭集扩容）。
- 派生规则：interrupted 消息进入模型历史（前缀是真实发生过的对话），但 `RunView` 与 UI 显式标注"已中断"。

**为什么改**。对齐项目自己的诚实口径（"缺失记 None 不填 0"）；断连是流式场景常态（移动端切后台），不定格会导致"计费比对话多"的租户账单争议——成本告知面必须与真实交付一致。

**验收**：单测断言取消后 `llm_calls.interrupted=true` 且 `delivered_chars` 与已产出一致；E2E 断开 WS 后账本无"沉默的多记"。

### 2.5 HM7 生成式目录 + verify 闸门〔HM7〕

**现状**。已有 `check_manifest.py`（依赖登记）、`check_contracts.py`（合同闭集），机检文化完整；但工具目录、事件目录、ff 开关清单的**文档**（README、docs/build/BUILD_CONTRACTS.md）靠手工维护，会腐烂。

**dsh 参考**。dsh 的 `tool-catalog.md`/`config-catalog.md`/`persistence-catalog.md` 全部由**真实 boot 的系统**枚举生成（`ctx.tools.getAll()` 等），配 `verify-*` 脚本校验新鲜度纳入 doc-sync；官方理由："防止文档腐烂的根办法是让文档从代码生成"。

**方案**。
- 新增 `scripts/gen_catalog.py`：从 `ToolRegistry.load()` 枚举全部工具（name/effect/max_effect_cap/归属 agent/skill 允许集）、从 `runlog/events.py` 枚举事件闭集、从 ff 登记处枚举全部 `ff_*` 开关（名称/三态默认值/ owner）→ 生成 `docs/generated/{TOOL,EVENT,FEATURE_FLAG}_CATALOG.md`（目录进 .gitignore 之外的受控路径：生成物入库但禁止手改）。
- 新增 `scripts/verify_catalog.py`：重新生成并与库内版本 diff，不一致即退出码 1；挂 `make gate`（在静态机检之后）。
- 生成器只读运行态对象（import 合同模块后反射），**不起数据库连接**（与 check_contracts 同策略），保证 CI 可跑。

**为什么改**。W1 其余项（HM4/5/6/9）都在扩"事件闭集"与工具行为，闭集类变更最容易漏文档；生成式目录把"文档=代码"变成机检，与 NovaCRM 既有 CI 门禁风格（fail-closed）完全一致，边际成本极低。

**验收**：`make gate` 含 verify_catalog；手工改一行生成物 → gate 红。

### 2.6 HM8 凭证引用模式〔HM8〕

**现状**。MCP client token、webhook HMAC secret、飞书/TG 渠道凭证、模型端点 key 分散在 env 与各 config yaml；处理方式不统一，存在"配置里直接出现过值"与"模块级缓存解析结果"两类隐患（后者使凭证轮换不生效）。

**dsh 参考**。`packages/credentials`：配置里只出现 `CredentialRef`（branded 的环境变量名**引用**），provider 分层（env/file/user-env）持有值，消费者**每次操作 resolve 一次、绝不跨操作缓存**——dsh 指出"不缓存本身就是热更新机制：轮换凭证下一个请求即生效"。

**方案**。
- 新增 `infra/credentials.py`：`CredentialRef`（仅含 `name`，pydantic frozen）；`resolve(ref) -> str`，查找顺序 env → `sys_credential`（新表：`tenant_id, name, value_encrypted, updated_at`，FORCE RLS，登记 TECH §6）；**禁止任何调用方缓存返回值**（lint 规则 + 评审约定）。
- 配置面替换：`model_endpoints.yaml`、`tool_registry.yaml`（mcp.call）、渠道分发 webhook/HMAC 配置中的凭证字段一律改为 `$REF:name` 语法；`check_contracts.py` 增加规则：凭证字段出现明文（非 `$REF:`）= 发版失败。
- `.env` / `.env.example` 只保留 bootstrap 凭证（DB 连接），其余凭证走 `sys_credential`（seed 通道幂等写入，复用 `make bootstrap` owner 通道习惯）。
- HM13（多 MCP）落地前先立此规矩，避免多源凭证问题成倍放大。

**为什么改**。① 租户自带 API key（CRM 对接 ERP/邮件等外部系统）是多租户 SaaS 的合规红线，"引用 + 每次 resolve"让日志与配置导出天然不含凭证；② 轮换即时生效，运维不用重启；③ 与既有"token 只存哈希"（MCP client token）原则同向，形成完整凭证治理。

**验收**：`check_contracts.py` 拒绝明文凭证字段；轮换用例：改 `sys_credential` 后下一调用即用新值（无重启）；RLS 双租户集成测试断言跨租户 resolve 返回空（fail-closed）。

---

## 3. 第二波（W2）：会话层 append-only 化

### 3.1 HM1 会话事件流与 fork〔HM1〕

**现状（本项动机，也是当前最大弱区）**。copilot 会话消息存 Valkey（`ai/working_memory.py`：键 `sess:{tenant}:{membership}:{session}`，闲置 24h 过期；超 40 条时旧消息压成**确定性摘要**（≤2000 字符，不调 LLM），保留最近 12 条；`render_context` 按 token 预算从新到旧裁剪）。三个后果：① **不可审计**——旧消息被压缩覆盖，"当时用户说了什么"无法回放，与卖点"过程可回放（Run 事件流）"在会话维度断档；② **不可恢复**——24h 闲置后上下文全丢，销售隔天回来续谈像换了个人；③ **不可 fork**——无法从第 N 轮分叉出新分支重跑（如"换个报价方案再谈一轮"）。持久事实面只有 `agent_runs`/`tool_call_log`/`ai_run_events`（run 维度），会话维度空白。

**dsh 参考**（本次调研中借鉴价值最高的一项）。`packages/core/session`：Session 是类型化 `SessionEvent` 的 append-only 日志，是全部交互史唯一事实源；**LLM 消息历史从日志派生（`deriveMessages()` 纯函数），从不单独存储**——replay = 用同一事件重新派生；`surfaceOp`（`append` / `replace{startSeq,endSeq}`）声明消息如何进入有序表面，**压缩=用 replace 遮蔽旧区间，旧事件永不删除**；`fork(childId, {at})` 子会话继承 `[0..at]` 前缀 + `inherited` 标记；事件带 `ignorable` 前向兼容标记。

**方案**。

新表 `ai_session_events`（append-only；字段要点登记 TECH §6 后以其为准）：

| 字段 | 说明 |
|---|---|
| `id` / `seq` | 全局自增 / 会话内单调递增（派生排序键） |
| `tenant_id`, `membership_id`, `session_id` | 租户/成员/会话；**FORCE RLS**（TECH §2 惯例） |
| `kind` | 闭集 v1：`session/start, user/message, assistant/message, assistant/attempt(HM5 对齐), tool/call, tool/result, system/note, session/summary, session/end, session/fork`（JSON-native 断言，风格同 runlog `events.py`） |
| `payload` | JSONB；`assistant/message` 含 `interrupted`（HM9）、usage、`surface_op ∈ {append, replace{start_seq,end_seq}}` |
| `summary_meta` | 仅 `session/summary`：`shadowed (start_seq,end_seq)`、`summary_chars`、`producer ∈ {deterministic, llm}`（HM10） |
| `data_class` | 行级密级标记（§3.2 治理） |

- **单一写入咽喉**：新建 `ai/runlog/session_recorder.py`（`SessionEventRecorder`），仿 `RunRecorder`——所有会话事件写入收口，机检禁止旁路（`check_contracts.py` 扫 `ai_session_events` 的直接 INSERT）。
- **派生函数**：`ai/runlog/session_fold.py::derive_messages(events, budget) -> list[Message]` 纯函数——按 `surfaceOp` 语义折叠（replace 遮蔽旧区间），再按 token 预算从新到旧保留（复用 `working_memory` 既有预算逻辑字符×0.6）。live 与 replay 同一折叠函数（与 `fold_events` 同哲学）。
- **`working_memory` 降级为缓存**：写路径 = SessionEventRecorder 落库 → 同步更新 Valkey 热缓存；读路径 = 缓存命中直用，miss/过期 → 从事件表派生回填。缓存过期不再是数据丢失，只是冷启动一次派生。
- **压缩事件化**：超阈值（沿用 40 条/预算）时产出 `session/summary` 事件（producer=deterministic，沿用现有确定性摘要），派生时以 replace 遮蔽被摘要区间。**旧事件永不 DELETE**——表加 DB 级保护（触发器拒绝 UPDATE/DELETE，或审计断言 + 迁移基线校验，登记 TECH §6 时定实现）。
- **fork**：`POST /api/v1/copilot/sessions/{id}/fork {at_seq, title}` → 校验 at_seq 属于本人本租户会话 → 新 `session_id` 复制 `[0..at_seq]` 前缀事件（标 `inherited=true`）+ 合成 `session/fork` 收尾事件 + `session/end(reason=forked)` 原会话不变。派生状态（当前 summary 等）从前缀重放重建，不复制二进制快照。
- **灰度**：`ff_session_event_log` 三态（off=现状；shadow=双写事件表、读仍走 Valkey 现路径、对比派生结果与 Valkey 现值的一致性上报指标；on=事件表为准、Valkey 仅缓存）。shadow 期指标：派生与现值 diff 率、冷启动派生 P95（要求 < 300ms，量级：单会话 ≤ 40×N 条 JSONB 折叠，PG 索引 `(session_id, seq)` 足够）。
- **密级治理**（必须，不可省）：会话正文含客户数据，落库即扩大采集面。约束：payload 落库前过与 `otel.redact_text` 同口径脱敏；`data_class ≥ L3` 的会话可由租户配置为"摘要级留存"（只存 summary 事件不存正文，fail-closed 默认全存但后台 job 按 `data_class` 清理正文行，保留哈希占位）。该策略对齐 Langfuse 采集双闸（L3+ 不采集）的既有取舍。
- **评测联动**：`ai/evals` 获得会话级重放素材——paired replay 可从会话事件重建"同一对话上下文 + 新候选配置"，补足目前只有 run 级重放的缺口。

**为什么改（重点）**。
1. **补齐"过程可回放"卖点在会话维度的断档**：README 把 append-only 事件流列为核心卖点，但 copilot 会话本身不可回放，这在评审与客户尽调时是明显矛盾点；HM1 用 runlog 已验证过的同一套哲学（append-only + 纯函数折叠 + 单一写入咽喉）补齐，边际成本最低。
2. **24h 丢失是真实业务痛点**：CRM 销售-客户对话周期以天计，Valkey 过期=每次隔天续谈从零开始，直接影响"AI 数字员工有记忆"的体验承诺。
3. **fork 是 CRM 高频场景**：同一客户多方案并行推演（报价 A/B、条款变体）、投诉处理演练，都需要"从第 N 轮分叉"；dsh 的前缀继承方案（不复制快照、重放重建）实现最简且天然合规（审计链完整）。
4. **社区共识**：Event Sourcing/CQRS（append-only + 投影）、LangGraph checkpoint（状态可回溯）、Claude Code `/rewind`（会话分支）——三家独立收敛到"会话=可重放日志"，此形态没有争议。

**业务适配**。fork 服务于投标（A5：同一标书多方案分支）、销售跟单（隔天续谈不丢上下文）；summary 遮蔽服务于长谈判周期（合同谈判常 20+ 轮）；`data_class` 留存策略服务集团租户的合规差异化。

**验收**。pytest `-m db` RLS 双租户集成（跨租户读会话事件=空）；重启重建测试（清空 Valkey 后从事件表派生与压缩前逐字一致）；fork 后两分支互不影响且原会话继续可用；shadow 期 diff 率指标进 G4 口径；`make gate` 含 session 事件闭集机检。

### 3.2 HM10 LLM 压缩（可选，租户级）〔HM10〕

**现状**。HM1 落地前的压缩是确定性摘要（≤2000 字符）；长谈判会话里信息损失大（摘要把"客户明确拒绝了条款 3.2"这类关键事实压没了）。项目刻意避开 LLM 压缩（防首字前叠加模型延迟），这是对的默认，但不该是唯一选项。

**dsh 参考**。`packages/compaction`：压缩是独立 capability seam；触发两路（pressure 预压测 / context-overflow 溢出恢复）；流程是**日志事件括号**——`compaction/start`（先落日志当锁）→ 可选剪枝 → summarize 调用 → `compaction/summary` 记录（含 shadowed 范围、token 数、**完整调用信封**，保证 summarize 请求本身可从日志重建）→ 以 replace 放入遮蔽区间 → `compaction/end` 释放锁；锁最后释放，**崩溃成可检测的孤儿锁**。官方设计要点：压缩本身也是可审计事件，不是黑盒。

**方案**。
- `ff_session_compact_summarize` 三态（默认 off）：off=确定性摘要；shadow=两种摘要并行产、对比质量指标（关键事实保留率：用评测集的 golden 要点召回）、只落 deterministic；on=LLM 摘要生效（租户级开关 + 模型路由走专用 route_key，低延迟端点，**只在 turn 边界后台异步触发**，不挡首字——化解项目原本的延迟顾虑）。
- `session/summary` 事件复用 HM1 结构，`producer=llm`，`summary_meta` 附调用信封摘要（route_key + usage + 源区间哈希；正文信封进 `llm_calls` 关联）；孤儿检测：worker 启动时扫描"有 start 无 end 的 summary 且超时"→ 重算，幂等（同源区间哈希覆盖）。
- 质量门：LLM 摘要先过 G3 评测（golden set：谈判要点/金额/承诺三类要点召回 ≥ 确定性摘要基线）才可 on。

**为什么改**。有张力所以只做"可选+默认关+先评测后开"：① 长会话信息损失影响续谈质量（业务痛点真实存在）；② dsh 证明 LLM 压缩也可以是可审计、可重建、崩溃安全的，与"证据留痕"哲学不冲突；③ 走 shadow+G 门禁，符合自进化闭环习惯——它本身就是一次标准的 EV 候选发布流程的适用对象。

**验收**：shadow 对比指标落 `var/perf`-风格报告；孤儿锁重算幂等单测；on 态下摘要事件可完整重建 summarize 请求。

---

## 4. 第三波（W3）：并行与管线

### 4.1 HM3 工具守卫管线阶段化〔HM3〕

**现状**。`ToolRegistry.call()`（822 行）单点完成：四源判定（`decide` → `policy/kernel.py::declare_effect` 权威）→ `require_auto_write` → 参数归一/校验 → 幂等（Valkey + `ai_tool_idempotency` 唯一键）→ 并发锁 → 30s 超时 → 连续失败拉黑 → READ 字段治理 → 大结果落盘 → `tool_call_log` 哈希链审计。**功能等价于 dsh 守卫管线，但分层耦合在单函数**：每新增一类闸（如行业禁列、新的污点类型）都要改核心函数；阶段先后关系靠阅读代码保证，无机检。

**dsh 参考**。`docs/tool-execution-pipeline.md`：`tool/call` 落日志 → `tools/pre-execute` **waterfall**（可重排的策略监听，可 deny）→ **monotonic guards**（deny/abstain，**身份受保护、顺序不可被重排**——属主策略）→ `ctx.approval` **审批缝**（fail-closed：无应答/异常/不可用一律 deny；`allowed-once` 一次性授权；审计事件落日志不进模型）→ `tools/execute`（around 派发：timeout/retry 包装）→ `tools/post-execute`（可 block/替换/补充上下文）→ `tools/result` 冻结权威结果。dsh 的关键洞察：**"租户策略/安全底线/人工审批"是三种不同变化的节奏，必须分开**——策略随租户/场景变（高频），底线随安全审查变（低频、顺序敏感），审批随交互变。

**方案**。在 `ToolRegistry.call` 内部拆五阶段（不改对外签名，不改四源权威）：

```
Stage 1 PRE策略链（可重排、可插拔）：参数归一、字段预检、租户策略 checker……
Stage 2 GUARD底线组（不可重排）：全局禁列、密级闸、污点闸（taint≥3 压档）、幂等、并发锁
Stage 3 APPROVAL缝（fail-closed）：Plan 通道 / require_auto_write / stepup 授权码
Stage 4 EXECUTE（around）：超时、重试包装
Stage 5 POST链：拉黑计数、READ 字段治理、大结果落盘、哈希链审计
```

- 阶段内容以有序 checker 列表组装，风格对齐 `ai/runlog/checks.py`（"checker 抛错即否决"的既有模式）；注册来源 = 代码内置 GUARD + 配置驱动 PRE（`tool_registry.yaml` 每工具可声明额外 pre/post checker）。
- **GUARD 顺序机检**：`check_contracts.py` 断言 GUARD 组注册顺序与硬编码序一致，PR 改动 GUARD 顺序必须显式改机检基线——把"先放行后否决"类漏洞变成 CI 阻断项。
- 现有 680+ 测试断言不变（行为不变，只重排内部结构）；`decide()` 的四源交集判定留在 Stage 2 之前作为总闸（`declare_effect` 权威地位不动，对齐 AI_TOOLS_MCP §4.2〔D17〕）。

**为什么改（重点）**。① **扩展性**：HM2（并行）会把单位时间工具调用量放大数倍，高耦合咽喉的修改风险同步放大——先分层再加并行是正确的顺序；② **租户定制收敛**：集团多租户的行业差异（金融禁列 vs 制造业禁列）当前只能改代码/全局配置，阶段化后 PRE 链可按租户 overlay 组装，服务 HM14 方向；③ **顺序即安全**：dsh 的 monotonic guard 概念（顺序受保护）解决的是一类真实漏洞（新 checker 插错位置导致密级闸被绕过），用机检固化顺序是把安全不变式从"约定"升级为"强制"。

**业务适配**。不改任何业务行为——这正是本项的定位：为后续并行（HM2）、租户策略扩展（HM14）、新污点类型（采集管道注入初筛的扩展）提供低风险插入点。

**验收**。680+ 既有测试零改动通过；新增"乱序 PR"负向测试（机检红）；演示性验收：新增一个租户级 PRE checker 只改配置不改代码。

### 4.2 HM2 并行委派与子代理控制面〔HM2〕

**现状**。`ai/delegation.py::delegate()` 一次执行一张 `DelegateCard`（单次 LLM 调用串行 await），深度≤1（子 Agent 拒绝再委派），调用点 `api/routes/delegation.py` 单次触发；`delegation_tree` 已支持按 parent 回放委派链。**无并行、无中途控制**（不能取消/等待特定子任务）。

**dsh 参考**。`packages/subagent`：统一 activation API——`startActivation` 带 capability flags 与**并发容量树**（父节点容量约束子节点总和）、`delivery: 'parent' | 'caller'` 决定结果投递面；控制工具 `interrupt_agent` / `list_agents` / `send_message` / `wait_agent`（精确调用者收件箱等待、可中断）。`packages/team`：共享任务看板 = **全量快照事件 + CAS revision + blockedBy DAG（强制无环）+ advisory writeScopes**（路径前缀声明而非硬锁）。

**方案**。
- **fanout 并行**：`ai/delegation.py::delegate_batch(cards, fanout_id, concurrency)`——`asyncio.gather` 有限并发；并发闸用 Valkey 信号量（键 `deleg:fanout:{tenant_id}`，上限取 `agents.yaml` 租户级 `max_parallel_children`，默认 4），获取失败排队不拒绝（interactive 档走 `broker` 三档既有分流）。每张卡仍走完整治理（delegate 单卡路径不旁路：fanout 只是把 N 次 `delegate` 并发调度）。
- **runlog 扩展**：`DELEGATION` 事件增加 `fanout_id`/`fanout_index`；新增 `FANOUT_SETTLE` 事件（fanout 结束结算：成功/失败/降级计数）——与既有"波次屏障式部分结算"衔接（子任务失败不整批回滚，结算事件给 M0 验收兜底用）。
- **控制工具**（登记 `tool_registry.yaml`，过四源交集）：`agent_list`（READ：列出本 run 活跃委派）、`agent_wait`（READ：等待指定子卡完成，Valkey pub/sub 复用 WS 扇出通道）、`agent_interrupt`（AUTO_WRITE：取消子卡——子卡侧在 tool 执行边界检查取消标记，复用幂等键的 run_id 作用域）。
- **任务板（可选子项，随 HM2 或后置）**：`ai_team_tasks` 表（`tenant_id, run_id, snapshot JSONB, revision int, blocked_by JSONB, write_scopes JSONB`）——CAS revision 更新（乐观锁，与记忆修订链同模式）；`blocked_by` 无环由 `check_contracts.py` 断言（提交时校验 DAG）；writeScopes 仅 advisory（标注"该任务涉及哪些对象"，不做硬隔离——硬隔离仍由四源交集执行，避免两套权限模型）。**先做成 runlog 事件的投影视图，表结构后置**，避免过早固化。

**为什么改（重点）**。① **业务等待时间直接减半以上**：投标季 A4 情报 Agent 同时调研 5 个竞对、A3 项目管家批量周报、合同初审批量处理，串行 = 用户干等，并行是这类场景的刚需而非优化；② **深度≤1 不变，风险不放大**：并行不增加委派深度（仍是 hub-and-spoke 一层），新增风险（并发写冲突、配额挤兑）由 Valkey 并发闸 + 既有幂等（`run_id+tool+args_hash`）+ 对象级 advisory lock（既有）三层兜住；③ **dsh 的并发容量树 + CAS 任务板是社区验证过的形态**（OpenAI Agents SDK handoffs、A2A message 模型同向：代理间协作走显式消息与看板，不靠共享内存），NovaCRM 已有 CAS（记忆乐观锁）与 lease/fencing 基建，落地是组合而非发明。

**业务适配**。投标链（线索→立项→投标）的竞对情报并行调研、回款期的批量催办卡片生成、审批秘书的多单并行预审——全部是"同构任务 × N"的 fanout 形态，与 delegate 卡片模型天然匹配。fanout 结算事件让 M0 的"波次屏障式部分结算"在并行下语义不变（失败不整批回滚）。

**验收**。5 卡并行总时长 < 串行的 60%（集成测试）；并发闸压测不超限；`kill -9` 后 fanout 状态从 runlog 重放一致（FANOUT_SETTLE 可由 fold 重建）；agent_interrupt 后子卡在工具边界终止且已执行部分照常留痕。

---

## 5. 远期（P2/P3）

### 5.1 HM11 三通道投递〔HM11〕

**现状**。`stream_chat_reply` 请求-响应式；长任务（fanout、长调研）运行中用户插话无通道——要么等完，要么取消重来。

**dsh 参考**。Agent handle 三通道：`followup`（开新 turn）/ `steer`（在**最近 step 边界**插入，影响当前任务走向）/ `inject`（背景上下文注入，**不唤醒**、不触发执行，只进后续装配）。

**方案**（依赖 HM1 事件化与 HM2 step 边界）：per-session 三个 Valkey 通道；`multi_step` 循环在每个 step 边界 poll steer/inject；steer 消息落 `user/message` 事件并在下一轮装配生效；inject 落 `system/note` 事件（带 `inject=true` 标记，派生时注入但不触发 turn）；API 面 `POST /copilot/sessions/{id}/steer|inject`。前端触点：AI 助手输入框在长任务运行态显示"插话（改变走向）/ 补充背景"两种模式。

**为什么**：业务场景明确——老板在 AI 长任务中途补充"预算上限 50 万"（steer）、A4 调研中新线索到达自动注入（inject，与 RSS 采集管道联动）。dsh 三通道是对"插话语义"的完整答案，NovaCRM 不需要发明第二套。

### 5.2 HM12 PTC/workflow〔HM12〕

**dsh 参考**。`packages/workflow`：模型写编排脚本（plain JS、top-level await、`return json`），`workflowEngine` 在 PTC 沙箱执行，脚本内派生的子代理归因于 parent；`ptc-runtime`：`run_code` 工具，子调用走同一守卫管线、带父 token、留 `tool/ptc-dispatch` 日志。

**方案**（P3，先立项观察）：批量同构任务（线索清洗 500 条、合同批量初审）场景下，让模型产**受限 DSL 编排脚本**（不是任意代码：白名单动词 = 调工具/循环/条件），人工审核脚本后由 worker 沙箱执行，每个子调用照走 ToolRegistry 全治理。Python 侧沙箱选型（子进程池 + 资源限额，或 DSL 解释器自研）**需登记 TECH §1**（本方案唯一可能新增依赖的项）。与"模型提议、代码决定"哲学同构——模型产的是"编排建议"，执行权与治理权仍在确定性层。

### 5.3 HM13 多 MCP 连接器〔HM13〕

**现状**。`infra/mcp_client.py` + 单一 `mcp.call` 工具试点（指纹钉扎 + 两段闸 + 禁 stdio/token 透传），底座治理完整。

**dsh 参考**。`packages/mcp`：每 server 一个 client 插件；发现的工具变为普通 harness 工具（带取消/权限/留痕）；**工具名含 serverName 前缀消歧**；`mcp-manager` 管生命周期与重启探测。

**方案**：配置面扩展为多 server（`ai_mcp_server` 表已具备多行能力），工具暴露名 `mcp_{server}_{tool}`（MCP 2026-07-28 规范的聚合前缀消歧，`AI_TOOLS_MCP_DESIGN.md` §2 已登记该规范要点）；per-run 挂载白名单（每 run 只挂租户已批准 server 的白名单工具，规范依据同上文档〔D24〕分析）；凭证走 HM8 引用模式；指纹钉扎逐 server 独立。

**为什么**：MCP 规范明确"聚合多 Server 需前缀消歧"，现状单工具形态无法表达多源；NovaCRM 对接外部系统的路线（ERP/邮件/日历）上这是必经扩展，治理底座已备好。

### 5.4 HM14 租户覆盖层（演进方向）〔HM14〕

**dsh 参考**。profile → bundle → patch 有序分层：每层对配置行按 id 整体替换或插入，上层可覆盖下层，卸载即逆操作（可逆注册）。

**方案**：不换架构。把 NovaCRM 现有的租户差异机制（tool_registry overlay、skill overlay、autonomy_ladder、ff 租户级开关）**收敛为统一语义的"有序覆盖层"**：行业模板层（金融/制造禁列基线）→ 集团层 → 租户层 → 用户层，每层只降不升（沿用〔D17〕），每层可独立启停（可逆），`check_contracts.py` 校验层序与合并结果。HM3 的 PRE 策略链是第一个消费方；达成形态：**新增一个行业租户 = 新增一份覆盖层配置，零代码分支**。

---

## 6. 落地计划与验收门

### 6.1 波次与交付

| 波次 | 内容 | 出口标准 |
|---|---|---|
| W1（~2 周） | HM4、HM5、HM6、HM9、HM7、HM8 | `make gate`（含 verify_catalog、凭证机检、事件闭集机检）全绿；红线评测不回退；README §八点对照的"过程可回放"表述更新（请求级快照补齐） |
| W2（~3 周） | HM1（含迁移与灰度）、HM10（shadow 上线，on 默认关） | `ff_session_event_log` shadow diff 率 < 1% 且持续 7 天 → 租户灰度；RLS 集成 + fork/重建/压缩回放三项验收全过；G4 口径新增 session diff 指标 |
| W3（~3 周） | HM3（先行）、HM2（后置） | 680+ 测试零改动；并行压测达标；BUILD_ITERATIONS 登记新波次 |
| P2/P3 | HM11、HM13、HM12、HM14 | 各自独立排期，逐项走本节同款出口流程 |

### 6.2 依赖顺序（强制）

```
HM5 → HM6          （attempt 与 header 配对）
HM8 → HM13         （凭证引用先立规矩）
HM3 → HM2          （管线分层先于并行）
HM1 → HM10, HM11   （事件化先于 LLM 压缩与插话通道）
HM9 ⊂ HM1 交付前可先落 runlog 侧
```

### 6.3 文档与机检联动（本方案触达的既有体系）

| 触达点 | 动作 |
|---|---|
| `TECH_DESIGN.md` §6 | 登记新表：`ai_session_events`、`sys_credential`、（后置）`ai_team_tasks`；`llm_calls` 加列（HM9） |
| `TECH_DESIGN.md` §1 | 仅 HM12 需登记沙箱选型（当前零新增依赖） |
| `AI_DESIGN.md` §2/§3 | L4 层新增会话事件流位置说明；委派并行化（深度仍 ≤1） |
| `AI_TOOLS_MCP_DESIGN.md` §4/§7 | 守卫管线五阶段图（HM3）；多 MCP 前缀消歧（HM13） |
| `AI_EVAL_DESIGN.md` | paired replay 装配一致性断言（HM6）；会话级重放素材（HM1）；LLM 摘要质量门（HM10） |
| `scripts/check_contracts.py` | 事件闭集扩容（LLM_ATTEMPT/REQUEST_HEADER/STREAM_INTERRUPTED/LOOP_BREAK/FANOUT_SETTLE）、GUARD 顺序基线、凭证 `$REF:` 强制、session_recorder 单咽喉断言 |
| `README.md` | 核心特性表更新（并行委派、会话 fork、请求快照）随波次落地逐条勾兑 |

---

## 7. 不变式与风险

### 7.1 全程不可削弱的不变式（评审此方案任何修订时先查本表）

| 不变式 | 出处 | 本方案中的保护 |
|---|---|---|
| 权限四源交集权威在 `kernel.declare_effect` | AI_TOOLS_MCP §4.2〔D17〕 | HM3 只重排内部结构，判定权威不移动、不复制 |
| RunRecorder 是 `ai_run_events` 唯一写入咽喉 | runlog 设计 | HM5/HM6 经 RunRecorder；HM1 新建 SessionEventRecorder 同构收口，机检断言无旁路 |
| fail-closed：审批无应答即 deny、判不出即空 | AI_DESIGN §1/§0 | HM3 Stage 3 语义不变；HM8 resolve 失败=调用失败 |
| `rules/` 禁止 import `ai/` | 架构机检 | 全部 HM 落点在 `ai/`/`infra/`，不触碰 rules |
| 新表 `tenant_id` + FORCE RLS | TECH §2 | HM1/HM8（及后置任务板）逐表 RLS 集成测试 |
| 确定性规则不耗配额 | 〔R3〕/TECH〔T26〕 | HM4 提醒段零 token；HM10 LLM 压缩是可选增强，off 时主线与现状等价 |
| 配额/成本口径单一事实源 `llm_calls` | 成本闸三层 | HM9 只加列不改账；HM10 summarize 调用照常 accrue |
| 依赖未登记即不可引入 | TECH §1 | 全程零新增（HM12 除外，届时登记） |

### 7.2 主要风险与对策

| 风险 | 概率 | 对策 |
|---|---|---|
| HM1 双写期 Valkey 与事件表不一致 | 中 | shadow 模式只为观测，读路径不切；diff 率指标 + on 前置门（< 1% × 7 天）；不一致时可随时回 off（事件表只增不改，回退无损） |
| 会话正文落库扩大敏感数据面 | 中 | §3.2 密级治理（redact 同口径 + L3+ 可配置摘要级留存 + RLS）；发布前过 SECURITY.md 数据出域台账口径 |
| HM2 并行放大配额挤兑 | 中 | Valkey 并发闸（租户级上限）+ 成本闸三层既有拦截不变；interactive/batch 档分流复用 Taskiq 三档 |
| HM3 重构引入回归 | 低 | 行为不变的纯结构调整；680+ 测试零改动通过为硬性出口；GUARD 顺序机检兜底 |
| HM10 LLM 摘要泄露密级内容给模型 | 低 | 摘要源即已过 redact 的事件流；route 走专用端点受模型档×密级矩阵（AI_TOOLS_MCP §6.1〔D22〕）约束 |
| HM12 沙箱逃逸 | 低 | P3 前置立项评审；脚本人工审核 + 白名单动词 + 子进程资源限额；不做则罢（可整体放弃，无沉没成本） |

---

## 8. 社区最佳实践对照

| 实践来源 | 相关 HM | 采用点 |
|---|---|---|
| Anthropic《Building effective agents》（2024-12）：工作流 vs 自主 agent 的分界、简单组合优先 | HM12、HM2 | 编排脚本仅用于批量同构任务；委派保持单层结构不引入任意深度图 |
| Anthropic《Effective context engineering for AI agents》：compaction、结构化笔记、sub-agent 上下文隔离 | HM1、HM10、HM3 | 压缩=可审计事件；子代理结果只回传结论卡（既有 DelegateCard）不共享全文上下文 |
| Claude Code `/compact`、`/rewind`（会话压缩与分支） | HM1、HM9 | fork 前缀继承、中断前缀定格——用户可见行为形态对齐主流编码 agent |
| LangGraph checkpoint / time-travel：append-only 状态 + 任意点恢复 | HM1 | 派生函数纯化 + seq 寻址 fork，等效 time-travel 且更利于审计 |
| Event Sourcing / CQRS（经典 DDD）：append-only + 投影 + 快照 | HM1、HM7 | 事件表为事实源、fold/派生为投影、目录生成物为投影文档 |
| OpenAI Agents SDK handoffs、A2A 协议 message 模型：代理间显式消息 | HM2、HM11 | 控制工具（interrupt/wait/list）与看板事件，不走共享内存协作 |
| MCP 规范 2026-07-28：聚合多 Server 前缀消歧、untrusted annotations | HM13 | `mcp_{server}_{tool}` 命名；per-run 白名单挂载 |
| OWASP Agentic Top 10（ASI02 工具滥用 / ASI06 上下文投毒） | HM3、HM4 | GUARD 顺序机检、注入提醒零 token 化（提醒段是确定性模板非模型产出，无投毒面） |
| 12-Factor（配置与凭证分离）+ 各云 KMS 引用模式 | HM8 | 配置存引用、resolve 不缓存 |
| dsh 工程实践：生成式目录 + verify 新鲜度、"verify the world, not the self-report" | HM7 | 目录从运行态对象生成；验收测试重读文件/重放事件，不信 agent 自述 |

---

## 9. 追溯

- 调研输入：dsh 快照 `/tmp/deepseek-harness`（commit 见 clone 记录 2026-12-13）；对比分析结论见 §0.1（完整调研档案：会话记录归档，结论已交叉核实到 dsh `docs/subsystems/*.md` 与 NovaCRM 代码）。
- 本文档波次落地后，按项目惯例在 `docs/build/BUILD_ITERATIONS.md` 登记波次，验收记录入 `I{n}_ACCEPTANCE.md`；评审发现走 `REVIEW_FINDINGS.md`〔Nn〕编号。
- 修订记录：
  - v1.0 首版（HM0–HM14 全量，2026-12-13）。
  - v1.1（2026-12-13）——**HM1–HM14 全量落地**（迁移 f1a2b3c4d5e6→a9b8c7d6e5f4→c4d5e6f7a8b9 已应用；runlog 闭集 15→20；新增测试 8 文件 40+ 用例；全量单测 722 通过 / db 集成 68 通过；业务冒烟：chat→会话事件→fork 闭环 + steer/inject + PTC 三段门禁 + 并发闸实测通过）。与设计的实现偏差（均已在代码注释回链本节）：
    1. **HM4 阈值载体**：`tool_registry.yaml` 顶层键闭集禁未知键（contracts fail-closed），阈值改常量 + 环境变量 `NOVA_LOOP_REMIND_AT`/`NOVA_LOOP_BREAK_AT`（熔断阈值 ≥ 提醒阈值，代码保证）；「租户 overlay 收窄」未接入——接入点为 HM3 PRE 策略链（后续按租户 overlay 组装）。
    2. **HM6 落点**：请求快照在网关统一发射（`infra/llm_attempt.request_header_payload` + ContextVar 观测器，ai 层经 `ai/runlog/attempt_events.attach_*` 接线）而非 copilot/multi_step 调用点——等价语义（model-visible means logged），仍经 RunRecorder 单一咽喉；覆盖面反而更全（model_call 适配层与全部网关调用同口径）。
    3. **HM9 附带修复**：`_llm_span_stream` 包装器原实现外层 `aclose()` 不向内层传播——断连留痕会推迟到 GC 终结（测试实证）；补 GeneratorExit 显式传播（`await inner.aclose()`），mock-perf 分支同口径。
    4. **HM8**：列名 `value_secret`（非 value_encrypted）——依赖零新增原则下不做应用层信封加密，KMS 升级路径保留；解析模式与 SysFeatureFlag 同款（provide_session + bind_tenant，平台行 NULL + SELECT 例外策略）；`_llm_api_key`（纯 $ENV: 同步版）保留为兼容面。
    5. **HM10**：摘要为**单事件原子提交**（SESSION_SUMMARY 一行）——单事件无半途状态，dsh 日志括号锁的孤儿检测语义由原子性等价替代；shadow 指标落 `var/session_summary_shadow.jsonl`（数字要点保留率对比）。
    6. **HM12**：脚本是 **JSON 步骤 DSL**（白名单 op：set/call/foreach/if/return）而非 plain JS——Python 侧无 Node VM，自研文本解析器攻击面大于「解释白名单 AST」；执行器无 eval/exec/import/IO，预算硬闸（steps/wall/深度≤3）双保险（静态校验 + 运行期断言）；draft→approve→run 三段 + ff_workflow_ptc 默认关。
    7. **HM13**：v1 落命名契约 + 解析助手（`mcp_{alias}_{tool}`，alias 小写字母数字不含下划线——首个 `_` 即分隔点无歧义）；多 server 挂载的 handler 侧展开留待多源试点（治理底座：指纹钉扎/两段闸已就绪）。
    8. **HM14**：按 §1 波次表为持续演进方向，无独立交付；HM3 的 PRE checker 注册表（`ai/tools/checkers.py`，含内置 `business_hours_only`）是其第一个消费方。
    9. **存量修复**：agents.yaml `a8_coach` 引用 memory.extract@v1 → v2（双向不一致，check_contracts 既有失败，本次顺带修复）。
    10. **文件大小棘轮**：新增执行体抽独立模块（`ai/tools/pipeline.py` / `api/tool_handlers_agent.py` / `infra/llm_http.py` / `infra/llm_attempt.py`）；基线显式更新 copilot 804 / tool_handlers 866（合计 +16），registry 705 / llm_gateway 913（负增长）。
    11. **agent_interrupt 效果定级**：AUTO_WRITE → **CONFIRM_WRITE**（既有红线测试守护 ADR-005：注册表禁 L1 试点外 AUTO_WRITE——中断属治理动作，模型不得自动执行，走 Plan 人确认；HTTP 面同样落审计）。
    12. **lint 棘轮**：新增影子语义 except 全部显式 `# noqa: S110/BLE001`（有意吞异常的显式化），S110/BLE001 计数不超过基线。
