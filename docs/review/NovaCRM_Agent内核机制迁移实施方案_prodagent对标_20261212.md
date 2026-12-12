# NovaCRM Agent 内核机制迁移实施方案（prodagent 对标）

| | |
|---|---|
| 文档版本 | v1.0 |
| 日期 | 2026-12-12 |
| 定位 | 把对标项目 prodagent 的可迁移机制（事件流、恢复语义、确定性测试、回放观测等）逐项落到 NovaCRM，覆盖功能实现 / 技术架构 / 工程化 / 业务流程适配 |
| 对标来源 | `~/dev/Github/prodagent`（教学型 Agent 运行时内核：约 1800 行净代码、运行时零三方依赖、测试全离线；内核 14 文件，六部件 = Plan / Run / Scheduler / EventLog / Bus / BlobStore） |
| 关系 | 目标态仍以 `docs/design/**` 与 `docs/build/**` 为准；本文只给「机制移植」的落地方案，不推翻任何既有决策；验收逐条对接 `make gate` / `make gate-full`；波次衔接 `BUILD_ITERATIONS.md` 的 W2/W3（README Roadmap 口径） |
| 约束 | 未登记即不可引入（`check_manifest.py`）；`ai/` 与 `modules/` 分层红线（`check_architecture.py`）；契约变更需 `contract_version` 递增；fail-closed 默认；新能力有 feature flag 且默认关闭（BUILD_ITERATIONS DoD 第 8/10 条） |

> **命名说明**：本文机制项编号 `M1–M10`、实施阶段编号 `S0–S5` 是**本方案专用编号**，与 BUILD_ITERATIONS 的 `I0–I9`、PRD/README 的波次 `W1/W2/W3`、`NovaCRM_全局改进实施方案_20261209.md` 的工作包 `W0.x/W1.x/W2.x` **均不是同一套**，勿混用。

---

## 0. 结论摘要

1. **迁移 10 项机制（M1–M10），全部有落点、有验收、有回滚；明确不迁移 3 项（§14）**。
2. 核心增量只有一件：**给每次 AI run 建 append-only 事件流 `ai_run_events` + 单一折叠入口 `RunRecorder.apply`（M3）**——它同时解决 NovaCRM 现在的四个短板（中断即丢、无重放、多步难测、回放靠拼查询），其余 9 项要么是它的前置（M1/M2/M10），要么是它的消费方（M4/M5/M6），要么是防御性增强（M7/M8/M9）。
3. 实施分 6 个阶段（S0–S5，合计约 17–20 人日），事件流走 **off/shadow/on 三态 flag**（复用 `ff_runner_pydantic` 已验证的灰度法），`on` 之前影子对账必须连续 7 天全绿。
4. 不引入 prodagent 的 BSP 调度内核本身，不替换 Pydantic AI v2 编排——只移植**机制范式**（事件折叠、replay 恢复、控制/数据分离），理由见 §14。

---

## 1. 对标背景与互补性判断

### 1.1 prodagent 六部件一览

| 部件 | 职责 | 关键实现 |
|---|---|---|
| Plan | 静态步骤蓝图（Node/Edge/Channel + reducer） | `src/kernel/graph.py:67,93`；`channels.py:49`（reducer 必须纯函数） |
| Run | 一次执行的状态账本，**唯一变异咽喉 `apply()`** | `src/kernel/run.py:321`——live 提交与 replay 走同一函数 |
| Scheduler | BSP 波次调度：就绪集合 → 并发 → 屏障统一结算 | `src/kernel/scheduler.py:227,278-311` |
| EventLog | 只追加事件流，状态 = 事件折叠，可重放 | `src/kernel/eventlog.py`；`replay.py:30`（重放不含任何调度器/LLM 代码） |
| Bus | 旁观 / **裁决门（fail-closed）** / 有界订阅（背压） | `src/kernel/bus.py:97,115,131` |
| Interrupt / BlobStore / trace | 停下等人（resume = replay + 喂值）/ 大产物外存指针事件 / 父子 Run 因果树 | `scheduler.py:173`；`blob.py:70,125`；`trace.py:59` |

### 1.2 NovaCRM 现状四个短板（代码证据）

| # | 短板 | 证据 |
|---|---|---|
| a | **中断恢复不健壮**：`execute_plan` 同步一锤子执行，失败只能整批重开新 Plan；worker 超时落终态无重试/重放 | `server/ai/plan_service.py:631-745`、`:634`；`agent_runs.status` 只有 0-5 枚举无过程事实 |
| b | **无可重放事件流**：全 `server/` 无 EventLog/replay 实现；留痕分散在 `agent_runs.tool_calls` JSON、`ai_plan` diff、`sys_audit_log` 哈希链——审计可取证，但**无法按事件折叠重建一次 run 的完整决策轨迹** | Grep `EventLog|replay\(` = 0 命中 |
| c | **LLM 测试无确定性框架**：单测靠 monkeypatch `chat_completion` 返回固定值，无法按调用序列返回不同响应，`multi_step` 循环路径难测 | `server/tests/test_pydantic_ai_runner_units.py:13-21`；`server/ai/runners/multi_step.py:55-117` |
| d | **编排回放靠拼查询**：Langfuse 只有每次 LLM 调用的 generation span；非 LLM 步骤（工具执行、验收打回、委派）无 span 化；`delegation_tree` 仅一层 | `server/infra/llm_gateway.py:40-103`；`server/ai/delegation.py:91-100` |

### 1.3 互补性判断：为什么是「机制移植」而不是「框架替换」

- **哲学同源**：NovaCRM 的「模型提议、代码决定、证据留痕」与 prodagent 的「控制与数据分离（Goto/Send 只做控制、写数据走 `STATE_DELTA` 事实）」「resume 是 (events, value) 的纯函数」是同一套思想；prodagent 相当于这套思想的**最小参考实现**。
- **体量与定位差异**：prodagent 是零依赖单进程 asyncio 的教学内核；NovaCRM 需要网关路由/熔断/配额、Taskiq 分布式任务、多租户 RLS、四源权限治理——整体替换既不必要也不可行。
- **正确姿势**：把 prodagent 验证过的**机制**（事件折叠、单一变异咽喉、重放恢复、波次结算、裁决门、指针事件、脚本化假 LLM）逐个移植到 NovaCRM 现有的载体（`agent_runs` / `ai_plan` / `llm_gateway` / Taskiq）上。

---

## 2. 设计原则

1. **机制取 prodagent，策略留 NovaCRM**：不搬图调度与节点模型；只搬「事件为事实源、状态由折叠产生、恢复是纯函数」三类机制。
2. **影子先行，三态灰度**：一切改变执行语义的机制（M3/M4）复用 `ff_runner_pydantic` 的 `off/shadow/on` 三态验证法（`server/ai/runners/dispatch.py:27-67`），`on` 的门槛是影子对账连续 7 天全绿，与 runner 转正同标准。
3. **事件流与审计链分工，不建双链**：`sys_audit_log` 哈希链继续独占**合规取证**（对人工/监管）；`ai_run_events` 只做**执行重建**（对机器：replay / 恢复 / 回放 / 归因）。事件流不建第二套哈希链，靠 `UNIQUE(run_id, seq)` + append-only 权限保证完整性——避免两链漂移时无法判定谁是真相。
4. **fail-closed**：`on` 之后事件写入失败 = 该步动作不提交（与 GATE-0「判定异常等价拒绝」同一原则）；checker 抛错 = 否决该事件（prodagent `bus.py:131-141` 语义）。
5. **分层红线不破**：新模块全部落在 `server/ai/runlog/`（属 `ai/`），不触碰 `rules/`（规则引擎继续禁 import `ai/`）。
6. **确定性优先**：所有新测试默认离线（沿用 `pytest.ini` 的 `-m "not db"` 内存档 + `conftest.py` 拒网配置），LLM 一律走脚本化假 LLM（M1）。

---

## 3. 迁移项总览

| ID | 机制 | 优先级 | 阶段 | 改动面 | 解决的短板 |
|---|---|---|---|---|---|
| M1 | ScriptedLlm 脚本化假 LLM | P0 | S1 | 新增 `server/tests/fakes/scripted_llm.py` + 改造既有单测 | c |
| M2 | CI 双种子（PYTHONHASHSEED） | P0 | S0 | `.github/workflows/ci.yml` + `.woodpecker.yml` | c（确定性） |
| M3 | `ai_run_events` 事件流 + `RunRecorder.apply` 单一咽喉 | P1（核心） | S2–S3 | 新模块 `server/ai/runlog/` + 1 张表 + 1 个迁移 | a、b |
| M4 | resume = replay + 喂值的恢复语义 | P1 | S3 | `plan_service.py` 执行链改造 + scheduler 恢复作业 | a |
| M5 | 波次屏障式部分结算（多意图不再整批回滚） | P1 | S3 | `copilot.py:389-485` 提案段 | a |
| M6 | `build_trace` 因果树 + 非 LLM 步骤 span | P1 | S4 | `runlog/trace.py` + API + P42 前端 + Langfuse span | d |
| M7 | 裁决门（事件级 fail-closed）+ 有界订阅背压 | P2 | S5 | `runlog/` + `ws/` 扇出 | b、d |
| M8 | 大产物外存 + 指针事件 | P2 | S5 | 工具结果落盘统一走 SeaweedFS + `ARTIFACT_WRITTEN` | b |
| M9 | 并发写歧义防线（AmbiguousWrite 语义） | P2 | S5 | `runlog/fold.py` + 提案结算校验 | a |
| M10 | 事件 JSON-native 边界断言 | P2 | S2 | `runlog/recorder.py` 一行防线 | b（数据质量） |

---

## 4. M1 · ScriptedLlm 脚本化假 LLM（P0）

### 4.1 现状与证据

单测对 LLM 的替身是「一锤子 monkeypatch」：`server/tests/test_pydantic_ai_runner_units.py:13-21` 给 `chat_completion` 打桩返回固定 `_Res`。这导致：

- 无法表达「第 1 轮返回 tool_calls、第 2 轮返回结构化 JSON」的**多轮序列**，`MultiStepRunner` 的 tool_calls 回填 / 预算耗尽 / 空结果分支只能覆盖到骨架级（`multi_step.py:77-117`）；
- 传入的 messages 没有被记录断言，「模型收到了什么上下文」无法回归（prompt 改动悄悄漏进上下文无测试可见）；
- G2 golden nightly 依赖真模型（`server/scheduler/main.py:641`），CI 无法跑编排路径的回归。

### 4.2 prodagent 参照

`src/runtime/llm.py:17` `ScriptedLlm`：按序弹出脚本项（`str` = 文本 / `ToolCall` = 工具调用 / `LlmReply` 原样返回）；记录 `messages_seen` 供断言；脚本耗尽返回 `"(script exhausted)"` 而非抛错（fail-visible）；`on_delta` 离线模拟流式。测试与示例全部注入它，实现完全离线 + 确定。

### 4.3 社区最佳实践对照

- **VCR 式录制/回放**（vcrpy、respx）：适合 HTTP 层回放，但生成式输出用录制会固化模型版本；脚本式（LangChain 的 `FakeListChatModel`、Pydantic AI `TestModel`/`FunctionModel`）才是编排回归的主流——**NovaCRM 用脚本式**，理由：测试意图显式（每个用例声明每轮期望），且与 `ff_runner_pydantic` 的双跑对比测试天然兼容。
- Pydantic AI 官方 `TestModel` 覆盖 `PydanticAIRunner` 路径（S1 同步补）；`ScriptedLlm` 覆盖 legacy 网关路径与 `MultiStepRunner`——两套替身、一个约定。

### 4.4 落地改动

新增 `server/tests/fakes/scripted_llm.py`（约 120 行，零新增依赖）：

```python
@dataclass(frozen=True)
class ScriptItem:  # text | tool_calls | structured
    kind: str
    payload: object

class ScriptedLlm:
    """按序弹出脚本项；记录收到的 messages 供断言；耗尽返回哨兵而非抛错。"""
    def __init__(self, script: list[ScriptItem], *, record_to: list | None = None): ...
    async def __call__(self, tenant_id, route_key, messages, **kw) -> GatewayResponse:
        self.messages_seen.append(deepcopy(messages))   # 断言入口
        item = self._script.pop(0) if self._script else ScriptItem("text", "(script exhausted)")
        ...  # 按构造 GatewayResponse 形状返回（tokens/degraded 字段可注入）
```

接入点（已有现成注入口，不需要改生产代码）：

- `MultiStepRunner(llm_call=scripted)`——`multi_step.py:41` 已有 `llm_call` 参数；
- `run_skill(backend="legacy")` 单测——monkeypatch 换成注入 scripted；
- `PydanticAIRunner` 单测——用 Pydantic AI `TestModel`（S1 补一对用例）。

改造用例（新增 6 组，全部离线）：

1. 多轮序列：第 1 轮 `tool_calls` → 第 2 轮结构化 JSON，断言 `tool_trace` 与最终 `data`；
2. turns 预算耗尽 → `degraded=True` + `needs_human_reason` 非空；
3. 工具抛异常不拖垮 run（`multi_step.py:109-110` 分支）；
4. `messages_seen` 断言：system prompt 含 skill 指令、user 含 goal、tool 消息含结果 digest；
5. 脚本耗尽（多轮数 > 脚本数）→ 哨兵文案进入 content 且测试显式期待；
6. shadow 双跑：同一 scripted 喂 legacy 与 pydantic 两路径，断言 `ai_runner_shadow_pair` 对比字段可对齐。

### 4.5 改动原因（为什么必须做）

- M3 的对账断言、M4 的恢复语义、M6 的因果树**全部依赖可确定性重放的 run**——没有脚本化 LLM，这些机制测不了；
- 红线评测要求确定性断言（BUILD_ITERATIONS I0「禁 LLM judge 判红线」），编排路径的红线用例同样需要确定的多轮替身；
- 成本：golden 回归从 nightly 真模型降为 CI 内 0 成本。

### 4.6 业务流程适配

「线索 → 立项 → 投标 → 合同 → 回款」链路里编排最重的是 A5 投标（`tender.parse` → 清单 → 分册草稿多步）与 A2 立项（撞单校验 → 建档事务）。M1 落地后这两条链路的编排回归可进 `make gate`，投标分册生成逻辑改动不再依赖真模型冒烟。

### 4.7 验收（机检）

- `pytest server/tests -m "not db"` 全绿且测试进程**无任何出网**（沿用 `conftest.py:26-27` 拒网断言）；
- `grep -r "monkeypatch.*chat_completion" server/tests` 的新增用例为 0（存量逐步替换，允许 1 个版本过渡）；
- scripted 的 `messages_seen` 断言至少覆盖 M0 意图识别与 MultiStepRunner 两条路径。

### 4.8 回滚

纯测试基建，无生产影响；删文件即回滚。

---

## 5. M2 · CI 双种子守护确定性（P0）

### 5.1 现状与证据

`ci.yml` 与 `.woodpecker.yml` 的 server gate 只跑单种子。Python 的 `set/dict` 迭代序在跨进程间不稳定，事件折叠类代码（M3 的 `fold`）一旦依赖迭代序，本地绿 CI 红或反之——这类 bug 在事件溯源代码里出现后极难定位（症状是「重放结果偶尔不一致」）。

### 5.2 prodagent 参照

`.github/workflows/ci.yml:27-42`：同一测试矩阵用 `PYTHONHASHSEED=1` 与 `PYTHONHASHSEED=42` 各跑一遍，防 set 迭代序泄漏进控制流。

### 5.3 社区最佳实践对照

`PYTHONHASHSEED` 固定是 CPython 官方推荐的确定性测试手段；事件溯源/DST（决策服务）类代码库（如 Temporal 的历史重放测试）普遍用「多种子 + 禁哈希依赖 lint」双保险。

### 5.4 落地改动

- `ci.yml` server gate job 的 matrix 增加种子维度（1 / 42 两值）；
- `.woodpecker.yml` 同步（Woodpecker 两步复用同一容器，成本 ≈ 2×）；
- M3 落地后，`fold` 的对账断言测试必须在两种子下都跑。

### 5.5 改动原因

M3/M4/M5 全部依赖「同样的事件序列 → 同样的折叠结果」。种子不定，这个性质无法在 CI 里证明。0.5 人日换掉一整类难定位的 flaky，是本方案性价比最高的一项。

### 5.6 业务流程适配

间接：保证「审批前重判」「恢复期重放」这类安全相关计算**每次结果一致**——不一致即错误。

### 5.7 验收（机检）

- CI 两种子 job 全绿；`make gate` 本地默认种子不变；
- 新增一条防御断言进 `check_architecture.py` 之外的静态检查不必要——种子 job 本身即机检。

### 5.8 回滚

删 matrix 维度即回滚。

---

## 6. M3 · `ai_run_events` 事件流 + `RunRecorder` 单一咽喉（P1 · 核心）

### 6.1 现状与证据

一次 AI run 的过程事实现在只有三个「摘要快照」：`agent_runs` 行（status 0-5、`tool_calls` JSON、tokens）、`ai_plan` 行（diff/状态）、`sys_audit_log`（哈希链）。问题：

- **中间过程不可重建**：意图被验收打回几次、每个提案的判定链结果、工具调用的入参出参摘要、委派的子 run 关系——拼不出来，`agent_runs.tool_calls` 是 run 结束时一次性写回的 JSON，不是过程事实；
- **崩溃即丢**：status=0（运行中）的行在 worker 崩溃后永远停在 0，不知道死在哪一步；
- **三处 trace_id 同值**（`copilot.py:235-239`、B-G03）目前只在 `agent_runs` / `llm_calls` / OTel span 间对齐，缺一个把这些点串成**因果序列**的载体。

### 6.2 prodagent 参照

- `src/kernel/eventlog.py`：`Event` 冻结事实（seq/run_id/kind/parent_id/ts）；`apply_event` 纯折叠；
- `src/kernel/run.py:321` `Run.apply`：**live 提交与 replay 走同一函数**，两边永不漂移——这是整个机制的灵魂；
- `backends/file_store.py:39`：append-only jsonl，写入前断言 JSON-native（M10）；
- `replay.py:30`：重放代码不含调度器/body/LLM，`for ev: run.apply(ev)` 即重建。

### 6.3 社区最佳实践对照

- **Event Sourcing（Fowler / MartinFowler.com）**：append-only 事件为事实源，状态是折叠视图。本方案的取舍是**混合式**：`agent_runs`/`ai_plan` 等摘要表保留（查询友好、兼容现有页面），`ai_run_events` 为过程事实源——即 CQRS 的「事实流 + 读模型」，不搞纯 ES 全量重建（纯 ES 对 CRM 这种强关系型业务是过度设计，社区共识：ES 用于行为审计/重放/归因，不用于替代关系模型）。
- **Temporal durable execution**：事件历史即真相、崩溃后从历史重放恢复。M4 直接借鉴该语义。
- **Outbox 模式**：NovaCRM 已有 `DomainEvent` outbox（`copilot.py:500-506`）。分工见 §6.6，事件流**不替代** outbox。

### 6.4 落地改动

**新模块 `server/ai/runlog/`（全部属 `ai/` 分层，不触碰 `rules/`）**：

| 文件 | 职责 |
|---|---|
| `events.py` | 事件 kind 枚举（v1 共 15 种，见下）+ `Event` 冻结 dataclass + payload schema |
| `recorder.py` | `RunRecorder.append(run_id, kind, payload)` **唯一写入入口**（单一咽喉）：事务内 `INSERT ... SELECT coalesce(max(seq),0)+1` + `UNIQUE(run_id, seq)` 兜底 + JSON-native 断言（M10）+ fail-closed 开关（flag=on 时写失败即抛） |
| `fold.py` | `fold_events(events) -> RunView` 纯函数：从事件序列折叠出 RunView（status / intents / proposals / tool_calls / plans / delegations / artifacts / eval_verdict）；**不 import 网关、不 import 业务模块**，保证 replay 无副作用 |
| `trace.py` | `build_trace(events) -> SpanTree`（M6 用，父子 run 因果树） |
| `checks.py` | 事件级裁决 checker 链挂载点（M7 用） |

**事件 kind（v1，15 种）**：

```
RUN_STARTED / RUN_COMPLETED / RUN_FAILED / RUN_INTERRUPTED / RUN_RESUMED
INTENT_CLASSIFIED / INTENT_VERIFIED
PROPOSAL_CREATED / TOOL_CALLED / TOOL_RESULT
PLAN_LIFECYCLE(from,to)
DELEGATION(child_run_id,target_agent)
ARTIFACT_WRITTEN(uri,version,mime,size)
EVAL_VERDICT(ok,needs_human_reason,confidence)
STATE_DELTA(摘要级状态变更)
```

payload 约定：入参/结果只存 **digest（sha256 前 16 位）**，大对象指针化（M8）——事件流是「决策轨迹」，不是数据副本，控制体积与脱敏面（密级正文不进事件）。

**表 `ai_run_events`（新迁移，命名对齐既有风格，如 `c5e8b2a9f4d7_m3_run_events.py`）**：

```sql
id            BIGINT PK            -- 雪花/序列，沿用 agent_runs.id 风格
tenant_id     BIGINT NOT NULL      -- TenantMixin；FORCE RLS 同 agent_runs 口径
run_id        BIGINT NOT NULL      -- → agent_runs.id
parent_run_id BIGINT NULL          -- 委派链（D-06 同源）
seq           INT NOT NULL         -- run 内单调递增
kind          VARCHAR(32) NOT NULL
payload       JSONB NOT NULL DEFAULT '{}'
trace_id      VARCHAR(32) NOT NULL -- B-G03 第四处同值（事件流侧）
gmt_create_time TIMESTAMPTZ NOT NULL DEFAULT now()
UNIQUE (run_id, seq)
INDEX (tenant_id, run_id, seq)
INDEX (trace_id)
```

- append-only：应用角色只授 `INSERT/SELECT`，无 `UPDATE/DELETE`（数据库权限层保证，不靠应用自律；与「只改状态不删数据」的审计哲学一致）；
- 保留策略：热表 90 天，超期归档为 jsonl（`{s3_prefix}/run_events/{date}/run_{id}.jsonl` 到 SeaweedFS）由 scheduler 日作业执行，归档动作本身落 `sys_audit_log`；
- RLS：完全套用 `agent_runs` 的 FORCE RLS 模板（ADR-007 / I7 口径）。

**写入点改造（最小侵入）**：

| 现有位置 | 增加的事件写入 |
|---|---|
| `copilot.py:192 run_copilot` 入口/出口 | `RUN_STARTED` / `RUN_COMPLETED|RUN_FAILED|RUN_INTERRUPTED` |
| `copilot.py:296` 意图识别后 | `INTENT_CLASSIFIED` |
| `copilot.py:87-116 _verify_intents` 验收后 | `INTENT_VERIFIED`（打回一次 :309-313 前后各一条） |
| `copilot.py:389-485` 每个提案产出 | `PROPOSAL_CREATED` |
| `delegation.py:40-88` 委派发起/验收 | `DELEGATION` |
| `plan_service.py:445/549/631/745` Plan 创建/决定/执行成/败 | `PLAN_LIFECYCLE` |
| `registry.call` 工具执行前后 | `TOOL_CALLED` / `TOOL_RESULT` |
| `multi_step.py` 每轮循环 | `TOOL_CALLED`/`TOOL_RESULT`（替代 tool_trace 的只存内存） |

**flag：`ff_run_event_log`（off/shadow/on，默认 off）**——与 `ff_runner_pydantic` 同构（`dispatch.py:27-67` 模式）：

- `off`：不写事件（现状）；
- `shadow`：双写——事件流写入但不驱动任何行为；`agent_runs`/`ai_plan` 仍为唯一真相；
- `on`：事件流为 run 过程的**事实源**；`agent_runs.status` 等摘要字段改为「由 `fold_events` 驱动更新」（摘要表降级为读模型）；事件写入失败 = 该动作不提交（fail-closed）。

**影子对账（S2 的验收核心）**：scheduler 日作业 `runlog_reconcile`：对昨日全部 run 跑 `fold_events`，断言 `RunView.status == agent_runs.status`、proposals 数 == `ai_action` 行数、plans 数 == `ai_plan` 行数；偏差 > 0 即告警（接 OPS §4.2 告警清单的作业失败类）。**连续 7 天全绿才允许 `on`**。

### 6.5 改动原因（重点）

1. **这是其余机制的公共依赖**：M4 的「resume = replay + 喂值」没有事件流就是空话；M6 的因果树就是事件流的投影；M1 的确定性测试需要事件流来断言「同样的输入 → 同样的事件序列」。
2. **审计链与事件流的分工是刻意的**：哈希链回答「谁在什么时候改了哪条业务数据」（合规取证，面向人）；事件流回答「这轮 run 为什么走到这一步」（执行重建，面向机器）。不建双链的理由：两链一旦内容重叠，漂移时无法仲裁谁是真相；事件流用 `UNIQUE(run_id,seq)` + 权限级 append-only 已足够防篡改防重排。
3. **摘要表降级为读模型是渐进的**：`on` 之前行为零变化（shadow 只写不读），`on` 之后 `agent_runs` 仍保留——前端 P42/P43、治理台查询路径不变，只是其 status 列的更新来源从「函数内赋值」变为「折叠驱动」，消除「表状态与实际过程不一致」的整类 bug。

### 6.6 四类留痕载体的分工（本方案后为固定口径）

| 关注点 | 载体 | 服务对象 | 保留 |
|---|---|---|---|
| 合规取证（谁改了什么业务数据） | `sys_audit_log` 哈希链 | 人工审计 / 监管 | 长期 |
| 执行重建（run 为什么走到这步） | `ai_run_events` | 机器：replay / 恢复 / 回放 / 归因 | 热 90 天 + S3 归档 |
| 对外通知 / 触发 | `DomainEvent` outbox | 下游订阅者 | 随 outbox 现状 |
| 模型观测（prompt/成本/延迟） | `llm_calls` + Langfuse span | 排障 / 评测工作台 | 随现状 |

### 6.7 业务流程适配

- **审批中心（P18）**：Plan 卡片可关联 run 的过程事实，「AI 为什么提这个案」从黑盒变为可展开序列（INTENT_CLASSIFIED → PROPOSAL_CREATED → PLAN_LIFECYCLE）；
- **AI 治理台（P44）**：止血恢复后，受影响 run 可按事件流判定「停在哪一步」，而不是全部标失败重跑；
- **投标链路（A5）**：`tender.parse` 属 `file_broker` 600s 超时任务（`worker/main.py` PARSE_TIMEOUT_S=600），跨 worker 崩溃的过程丢失是真实痛点，事件流+M4 重臂直接覆盖；
- **评测归因**：G4 的 7 天滚动偏离（`evals/gates.py:132-173`）触发 rollback 隔离后，事件流让「哪类意图/哪个工具变差」可按 kind 直接聚合，不用人工翻 Langfuse。

### 6.8 验收（机检）

1. 任意 run 结束后：`fold_events(全部事件).status == agent_runs.status` 且各段计数对齐（影子期每日对账作业 + CI 内一条固定 fixture 断言）；
2. `RunView` 折叠为纯函数：`fold.py` 模块 import 列表无 `infra.llm_gateway` / `modules.*`（静态检查断言，可挂进现有 gate 脚本）；
3. 同 run_id 并发 append 不产生重复 seq（CI 内并发夹具，两种子各跑——联动 M2）；
4. flag=on 时：注入事件写入失败 → 该步工具调用/提交整体失败且 `ai_action` 无半成品行（fail-closed 断言）；
5. 归档作业：伪造 91 天前事件 → jsonl 落 SeaweedFS 且热表清空、`RUN_STARTED` 仍可从归档重放（归档完整性断言）。

### 6.9 回滚

- `shadow` 阶段：flag 置 off，零行为影响；
- `on` 阶段：flag 回 shadow → 摘要表更新来源还原为函数内赋值；表数据保留不删（append-only 本身就是回滚友好的）；Alembic downgrade 仅删表，须在演练环境先跑（BUILD_ITERATIONS DoD 第 10 条）。

---

## 7. M4 · resume = replay + 喂值 的恢复语义（P1）

### 7.1 现状与证据

- `execute_plan`（`plan_service.py:631-745`）同步执行，`execution_failed` 只能「走新 Plan 重来」（:634 注释口径）；
- Plan 等待 = `ai_plan` 行 pending（无执行流挂起），批准后从零开始执行；
- worker 任务体 `_run_isolated`（`worker/main.py:96+`）超时/异常落业务终态，但**无重试/重放**；
- Plan 过期是惰性判定（`plan_service.py:481-487`），scheduler 无兜底作业（注释「随 I7」未兑现）。

### 7.2 prodagent 参照

`src/kernel/scheduler.py:173`：`resume = replay(事件流) + 喂值 + 提交一条 RESUMED 事实`，「resume 是 (events, value) 的纯函数」；崩溃恢复走**同一入口**（RUNNING 态重臂在飞节点，at-least-once，`scheduler.py:201-209`）。没有第二套恢复动词。

### 7.3 社区最佳实践对照

Temporal / Cadence 的 durable execution：恢复 = 读历史 + 校验 + 继续，历史即真相；LangGraph `interrupt()` + `Command(resume)` 同构（prodagent README 对比表）。共同点：**恢复必须先重放校验（世界可能已变），再喂值继续**——NovaCRM 现有的 `_recheck_preconditions`（`plan_service.py:490-519`）+ 字段级 stale（`:522-546`）正是「喂值时重新校验」的现成实现，语义完全兼容，本方案是把它们**从「批准时的校验」升级为「任何恢复路径的唯一闸门」**。

### 7.4 落地改动

新增 `server/ai/runlog/resume.py`，唯一入口：

```python
async def resume_run(run_id, *, value: ResumeValue, resumed_by: str) -> RunView:
    events = load_events(run_id)                     # 热表，缺段从归档拉
    view = fold_events(events)                       # 纯折叠
    if view.status != SUSPENDED and view.status != RUNNING_TIMEOUT:
        raise ResumeError("NOT_RESUMABLE")
    await recheck(view, value)                       # 复用 _recheck_preconditions + 字段级 stale
    recorder.append(run_id, "RUN_RESUMED", {...})    # 先落事实
    await taskiq_submit(run_id, value)               # 再提交执行
```

三条恢复路径**全部走它**：

| 路径 | 触发 | 喂值 value |
|---|---|---|
| Plan 批准 | `accept_plan`（:549-609）后 | 确认人/op/字段快照（现状 payload） |
| 失败重试 | `RUN_FAILED`/`PLAN_EXECUTION_FAILED` 后（重试上限 2 次 + 指数退避，记入 STATE_DELTA） | 重试上下文 |
| 崩溃重臂 | **新 scheduler 作业**（每 5min）：扫「事件流最后一事件 < now-超时 且 run 无终态事件」→ 重臂 | 空（幂等重放） |

配套：

- **at-least-once 的安全网已有**：工具幂等键 `run_id + tool + args_hash`（GATE-1，24h 持久化）——重臂重复执行不会产生重复副作用，本方案直接依赖它，不另建幂等；
- **Plan 过期兜底作业**（顺手补上 7.1 的欠账）：scheduler 增加每 30min 的 `_lazy_expire` 批量作业，读时惰性判定保留为双保险；
- `agent_runs.status=4`（挂起）与事件流的 `RUN_INTERRUPTED` 语义对齐：挂起原因进事件 payload，不再靠猜。

### 7.5 改动原因（重点）

1. **业务上最贵的丢失是执行中的丢失**：投标解析、批量抽取这类 600s 级任务崩溃后，现在只能整单重开（用户重传/重跑全流程）；重臂把「从断点继续」变成默认行为。
2. **单一恢复入口消除「第二套恢复逻辑」**：NovaCRM 现在批准走一条路、超时走另一条、崩溃无人管——三条路径行为不一致正是「中断恢复不健壮」的根源。prodagent 的核心洞察是**没有第二套恢复动词**，本项目照搬该不变式。
3. **重试有上限且全程留痕**：`RUN_RESUMED`/`STATE_DELTA` 事件让「这个 run 重试过几次、为什么」可审计，避免重试风暴（与网关「429/超时指数退避 ≤3 次」同一节制度量）。

### 7.6 业务流程适配

- **审批场景**：审批人 24h 内批准 → run 从挂起点继续，前置重判保证期间数据变了会 `stale/blocked`（不信任旧提案）——现有语义保留，只是多了过程事实；
- **投标场景**：招标文件解析 worker 被杀 → 5min 内被重臂作业发现 → 幂等重跑解析（`content_sha` 幂等已有），用户无感；
- **集团撞单仲裁（I7）**：仲裁等待期本质是长挂起，事件流挂起原因 + 恢复入口直接复用。

### 7.7 验收（机检）

1. 崩溃重臂：CI 夹具 kill 掉执行中任务 → 重臂作业触发 → 幂等键保证副作用恰好一次（`TOOL_CALLED` 两条 + 业务副作用一条）；
2. 恢复必重判：挂起期间把对象改掉 → resume 抛 `STALE`，不执行；
3. 重试上限：3 次失败后 run 终态 `failed`，事件流含 3 条 `RUN_RESUMED` + 递增退避间隔；
4. 双入口不可用：直接调用 `execute_plan` 绕过 resume 的路径在 flag=on 下被拒绝（执行必须由事件驱动——`check_architecture.py` 加一条 AST 断言：`execute_plan` 仅可被 `resume.py` 与 API 显式人审路径调用）。

### 7.8 回滚

flag 化（复用 `ff_run_event_log` 的 on/off 档）：回 off 即还原「批准即执行、失败即终态」现状；重臂作业独立开关 `ff_run_rearm`（默认 off）。

---

## 8. M5 · 波次屏障式部分结算（P1）

### 8.1 现状与证据

M0 一次对话可拆出多意图（`copilot.py:296` 结构化 JSON），每意图过 ToolSpec 闸产提案（:389-485）。提案落库在一个事务段内，中途失败整批回滚——用户看到「全部失败」，不知道哪个意图本可成功。

### 8.2 prodagent 参照

`src/kernel/scheduler.py:281-286`：**失败先停 Run，但已启动节点照样结算成事实**——波次屏障作为一致性边界，屏障内的结果要么成事实要么成失败事实，不存在「悄悄蒸发」。

### 8.3 社区最佳实践对照

Saga 模式（部分完成 + 补偿）：NovaCRM 的 `undo_action`（`plan_service.py:830-864`）已是补偿思想；M5 把「部分可见」补上。批处理语义同 Spring Batch 的 chunk commit-interval：粒度到意图即可，不必到工具。

### 8.4 落地改动

- `run_copilot` 的提案段改为 **per-intent 独立结算**：每意图产 `PROPOSAL_CREATED` 或 `INTENT_VERIFIED(rejected=...)` 独立事实 + 独立 `ai_action`/`ai_plan` 行（各自己的事务）；
- run 收尾统一 `EVAL_VERDICT`，payload 含部分成功清单 `{ok:[...], rejected:[...], failed:[...]}`；
- 前端 P42/P66 卡片按意图粒度展示（现状卡片已是 per-proposal，主要是后端不再整批回滚）。

### 8.5 改动原因

「模型提议、代码决定」的对立面是「一荣俱荣一损俱损」：一次 5 意图对话里 1 个意图的工具超时不应吞掉另外 4 个已产出的提案。部分结算让审批人看到的是**真实意图粒度**的结果，也让 G4 归因（M6 消费方）能区分「意图拆得差」与「某个工具不稳」。

### 8.6 业务流程适配

A3 项目管家一次简报交互常触发「建任务 + 写跟进 + 更新阶段」三意图：现在阶段更新失败会连坐前两个；改后「建任务/写跟进」提案照常进审批，阶段更新单独标失败并给原因——销售不会被一次网络抖动卡住整个闭环。

### 8.7 验收（机检）

1. 3 意图、第 2 意图工具抛错 → `ai_action` 存在 2 行成功提案 + 失败意图有独立失败事实（无整批回滚）；
2. `EVAL_VERDICT` payload 的分段清单与 `ai_action` 行数一致（对账断言）；
3. 两种子下重复跑同一 scripted 序列（M1），事件序列逐位一致（确定性断言，联动 M2）。

### 8.8 回滚

行为开关并入 `ff_run_event_log` 的 on 档（事件驱动结算本来就是 M3 的一部分）；回 shadow 即还原单事务整批语义。

---

## 9. M6 · `build_trace` 因果树 + 非 LLM 步骤 span（P1）

### 9.1 现状与证据

- 回放靠 DB 拼查询：`delegation_tree`（`delegation.py:91-100`）按 `parent_run_id` 查一层；
- Langfuse 只有 LLM generation span（`llm_gateway.py:40-103`），工具执行/验收/委派无 span；
- P42「Agent 运行记录」页只有列表 + status，无法展开「这轮 run 里发生了什么」。

### 9.2 prodagent 参照

`src/kernel/trace.py:59`：每个 Event 自带 run_id/parent_id，按 run 分组、从 `RUN_STARTED` 读父链，拼成 Span 树；`render_trace:120` 缩进渲染。playground 的「一个账本、五种折叠」——trace 瀑布只是同一事件流的又一投影，**不需要新的数据采集**。

### 9.3 社区最佳实践对照

- OTel GenAI 语义约定（`gen_ai.*`）：NovaCRM 已在用（网关 span）；补充点是非 LLM 步骤用普通 span（`nova.agent.tool` / `nova.agent.verify` / `nova.agent.delegate`），与 gen_ai span 同 trace_id——这正是 B-G03「三处同值」的自然延伸；
- LangGraph Studio / Langfuse 的 run waterfall：树形 + 时间轴是编排回放的标准形态。

### 9.4 落地改动

- 后端：`runlog/trace.py` 的 `build_trace(events)` 输出 `{nodes:[{kind,ts,duration,run_id,parent_run_id,payload_digest}], children:{...}}`；API `GET /api/v1/ai/runs/{id}/trace`（鉴权同 P42 现有 run 查询权限口径，跨租户不可见由 RLS 保证）；
- 前端：P42 详情加「因果瀑布」折叠面板（React 19 + shadcn 现有组件，时间轴用简单 div 条形，不引入图表库——与 §0.4「ECharts 按需」的全局改进决策一致）；
- Langfuse：`runlog/instrument.py` 在工具执行/验收/委派三类事件落点打普通 span（flag=on 才启用，避免 shadow 期双写观测面）。

### 9.5 改动原因

可观测回放是评测归因（G4 rollback 后定位）与客服排障（用户报「AI 提案错了」→ 支持人员看因果树定位是意图/工具/数据哪层错）的共同依赖；且它**零额外采集成本**——数据已经在 `ai_run_events` 里，只差投影。

### 9.6 业务流程适配

- **AI 治理台（P44）**：止血事件回放——某租户止血前后 run 的因果树对比；
- **AI 质量看板 / G4**：rollback 隔离的 run 集合可按因果树聚合统计「失败集中在哪类节点」；
- **审批中心**：审批人点开 Plan 来源 run 的因果树，看到「意图 → 提案 → 判定链各源结果」的完整链路（判定链各源结果本就在 `PROPOSAL_CREATED` payload）。

### 9.7 验收（机检）

1. API 返回的树节点数 == 事件数（1:1 投影，无聚合丢失）；
2. 委派深度 2 的夹具 run：树含子 run 子树且 parent 关系正确；
3. 前端 Playwright 视觉回归快照（纳入现有 web build 流程）；
4. Langfuse span 与事件一一对应（shadow 期不启用，on 期抽样对账）。

### 9.8 回滚

只读投影，删 API/前端面板即回滚；Langfuse span 开关独立。

---

## 10. M7 · 裁决门（事件级 fail-closed）+ 有界订阅背压（P2）

### 10.1 现状与证据

- 权限四源交集在 `registry.decide`（`tools/registry.py:175-201`）单点收口，但它裁决的是**工具调用**；run 过程产生的事件（含 payload 里的摘要/digest）没有独立闸；
- WS 扇出（`ws/`，Valkey pub/sub）无显式背压策略，慢消费者场景靠 Valkey 缓冲兜底。

### 10.2 prodagent 参照

`src/kernel/bus.py`：三类消费者——`fire` 观察者（异常吞掉）；`check` **裁决门**（任一否决即挡、checker 自身抛错 = 否决，fail-closed，:131-141）；`subscribe` 有界队列（:97），`on_full="block"` 背压回传 / `"drop"` 丢帧计数。

### 10.3 社区最佳实践对照

- 裁决门 = 「事故前闸门」（fail-closed interceptor 链），与 NovaCRM 现有「判定异常等价拒绝」原则同构，只是作用面从工具扩到事件；
- 背压双策略（block/drop + 计数）是 Reactive Streams 标准做法；对「卡片推送」类消费者 drop + 计数告警，对「审批触发」类消费者 block（宁可慢不可丢）。

### 10.4 落地改动

- `runlog/checks.py`：`register_event_checker(fn)` 链；`recorder.append` 在写入前过链，任一抛错 = 该事件拒绝 + 告警计数 + run 标 `degraded`。首批 checker 两个：
  1. **密级 checker**：payload 含 L4 密级上下文的 run 不落明文摘要（复用 `redact_text` 既有脱敏，事件流默认只存 digest 已缓解，这是第二道）；
  2. **止血 checker**：`ai_kill_switch` 开启后拒绝 `PROPOSAL_CREATED` 类事件落库（止血语义从「AI 不再执行」延伸到「AI 不再产生新提案事实」）；
- WS 扇出：订阅侧加 `maxsize + on_full` 参数，`notification` 类 drop + `ws_drop_total` 计数进告警（OPS §4.2），审批触发类 block。

### 10.5 改动原因

「从外面看得见、拦得住」是 prodagent Bus 的设计目标，对应 NovaCRM 的治理诉求：治理台要能**在事件层**否决与拦截，而不是只能事后翻表。止血 checker 尤其重要——现状止血只挡执行，提案事实继续累积，恢复后治理台会看到「止血期间 AI 还在提案」的误解性记录。

### 10.6 业务流程适配

集团租户（I7）的集团 AI 治理（P64）可直接复用 checker 链挂载点：集团级 checker（如「跨子公司数据不进事件摘要」）无需改核心代码。

### 10.7 验收（机检）

1. checker 抛错 → 事件不落库、`degraded` 标记 + 告警计数 +1；
2. 止血开启 → `PROPOSAL_CREATED` 落库数 = 0（构造用例）；
3. WS 慢消费者：drop 策略下 `ws_drop_total` 增长且连接不断；block 策略下生产者感知背压。

### 10.8 回滚

checker 链清空即回滚（注册制，零侵入）；WS 参数默认值维持现状（不设 maxsize 时行为不变）。

---

## 11. M8 · 大产物外存 + 指针事件（P2）

### 11.1 现状与证据

I4 契约已有「工具结果 >50k 字符落盘给摘要 + 引用」（BUILD_ITERATIONS §7），但落盘点分散在各工具实现，落盘记录不在统一事实源里。

### 11.2 prodagent 参照

`src/kernel/blob.py:70,125`：字节进 BlobStore，事件只记指针（`ARTIFACT_WRITTEN`: filename/version/uri/mime/size）；版本号 = 现存最大 + 1（删中间版本不覆盖）；工件库 = 指针事件的折叠。

### 11.3 社区最佳实践对照

「claim check」模式（EIP 企业集成模式）：消息里带引用、载荷外置——与 NovaCRM SeaweedFS（S3）载体完全吻合。

### 11.4 落地改动

- 统一入口 `runlog/artifacts.py`：`store_artifact(run_id, name, content) -> ArtifactRef`（落 SeaweedFS `{tenant}/{run_id}/{name}#v{n}`，版本 = 同名最大 + 1）+ `ARTIFACT_WRITTEN` 指针事件；
- 各工具的「>50k 落盘」改造为调用该入口；`fold_events` 的 RunView 含 `artifacts[]` 折叠；
- P42 因果树里 `ARTIFACT_WRITTEN` 渲染为可下载引用（下载走现有文件鉴权链）。

### 11.5 改动原因

分册草稿、解析全文、批量抽取结果这类产物目前「落盘了但没有事实」——归档/清理/引用全靠约定。指针事件让工件库成为事件流的折叠视图，版本严格递增保证「引用的版本」永远存在且可追溯。

### 11.6 业务流程适配

投标场景最直接：分册 v1/v2/v3 的每次 AI 草稿产出成为版本化工件，P29 版本对比的「AI 草稿来源」可直接引用工件指针。

### 11.7 验收（机检）

1. 同名工件两次写入 → 版本 1、2，删除 v1 后 v2 仍可解析（版本不重排断言）；
2. `ARTIFACT_WRITTEN` 的 uri 均过文件鉴权（匿名 GET = 404 夹具）；
3. 归档作业不动 S3 工件（90 天清的是事件，不是产物）。

### 11.8 回滚

入口函数保留、调用点还原为各工具自存即回滚；已存工件与指针事件无需清理。

---

## 12. M9 · 并发写歧义防线（P2）

### 12.1 现状与证据

`ai_plan` 层已有「同对象同 op 旧 pending 置 superseded」（`plan_service.py:453-462`）；但 run 层的并发写（Taskiq 并行批次、多意图并行工具调用）没有同对象互斥——两个 run 同时改同一商机阶段时只靠 DB 乐观锁兜底，冲突表现为 `UNDO.CONFLICT` 类事后错误。

### 12.2 prodagent 参照

`src/kernel/channels.py:122`：`last` 通道同波多写直接抛 `AmbiguousWrite`——**歧义在结算期显式失败，而不是依赖调度顺序的隐式 last-write-wins**。

### 12.3 社区最佳实践对照

写入意图预占（write intent）+ 结算期冲突检测是 OT/CRDT 之外的通用轻量方案；PostgreSQL 语境下等价于「advisory lock on (object, op)」+ 显式冲突错误。

### 12.4 落地改动

- `fold.py` 结算期检查：同一 run 内两个 `PROPOSAL_CREATED` 指向同 (object, op) 且均非 superseded → 标 `degraded` + 告警（显式暴露歧义，不静默）；
- 跨 run 并发：`PLAN_LIFECYCLE(created)` 落库时对 (object, op) 取 advisory lock，同对象已有 pending/执行中 Plan → 新 Plan 直接 `superseded`（复用现有语义，只是从「读时比较」升级为「写时锁比较」，消除竞态窗口）。

### 12.5 改动原因

歧义写是「部分结算（M5）」带来的一类新暴露面：多意图独立结算意味着两个意图可能同时提案改同一对象——必须在结算期显式失败而不是靠顺序。superseded 语义保留，竞态窗口关闭。

### 12.6 业务流程适配

销售与 AI 并发编辑同一商机（销售拖看板改阶段 + AI 简报同时提案阶段推进）→ AI 提案显式 superseded 并在卡片注明「与人操作冲突」，而不是事后 UNDO.CONFLICT 报错——体验与审计都更清晰。

### 12.7 验收（机检）

1. 并发夹具：两 run 同对象同 op 提案 → 一个成功一个 superseded，无两条 pending（竞态用例，两种子跑）；
2. 同 run 内歧义 → `degraded` 标记 + 告警计数。

### 12.8 回滚

advisory lock 移除即回滚（回读时比较）；fold 检查是只读增强。

---

## 13. M10 · 事件 JSON-native 边界断言（P2）

### 13.1 现状与证据

`agent_runs.tool_calls` 是 `JSON` 列（`ledger.py:45`），写入处未见序列化断言——`Decimal`/`datetime`/自定义对象靠 `default=str` 静默转字符串，恢复出「repr 化的数据」（`multi_step.py:25,111` 已有两处 `default=str`）。

### 13.2 prodagent 参照

`backends/file_store.py:19`：写入前断言 JSON-native（先 `dumps` 后 `loads` 深度一致），拒绝 live 对象悄悄变 repr——这保证重放折叠出的状态与写入时的语义一致。

### 13.3 社区最佳实践对照

pydantic v2 的严格序列化（`model_dump(mode="json")`）或手写 round-trip 断言是事件溯源库的标准边界（kafka-es、EventStore 客户端均如此）。

### 13.4 落地改动

`recorder.append` 与 `runlog/artifacts.py` 落盘前执行 `_assert_json_native(payload)`：`json.dumps(payload, ensure_ascii=False)` → `loads` → 与原对象结构一致（允许 `Decimal→str` 的**显式**转换器，禁止 `default=str` 兜底）。不合规即抛 `EventPayloadNotJsonNative`（fail-closed，flag=on 时）。

### 13.5 改动原因

事件流的价值在「重放得到与当时一致的状态」；`default=str` 的静默 repr 化会让 `Decimal("12.30")` 变回字符串 `"12.30"`，金额类字段的折叠比较（M9 冲突检测、对账断言）会因此失真。这条是 5 行代码守住整条机制的数据质量底线。

### 13.6 业务流程适配

回款/报价金额出现在提案 payload 时（digest 之外的摘要字段），保证折叠视图与审批时看到的一致。

### 13.7 验收（机检）

1. `Decimal`/`datetime`/`set` 三类夹具 payload → 断言抛错或经显式转换器通过；
2. 既有 `tool_calls` JSON 写入点在 flag=shadow 期出现断言失败 → 对账作业报告（不阻断，shadow 期只观测）。

### 13.8 回滚

断言降级为告警（shadow 语义）即回滚。

---

## 14. 明确不迁移项与理由

| prodagent 机制 | 不迁移理由 |
|---|---|
| **BSP 调度内核整体替换**（Plan 图 + 波次调度 + Channel 全套） | 教学实现（零依赖单进程 asyncio）；NovaCRM 编排是「意图 → 提案 → 确认 → 执行 → 验收」的业务流，Pydantic AI v2 + Taskiq 已承载且 `ff_runner_pydantic` 在转正路上；图执行模型与审批流模型不匹配。**只取其机制（事件折叠/单一咽喉/屏障结算），不取其内核** |
| **playground 网页版**（1426 行单文件前端，一个账本五种折叠） | 「一个账本、五种折叠」的思想已由 M6 吸收（因果瀑布 = 事件流投影）；单文件零构建前端与 NovaCRM 的 React 19 + shadcn 工程栈冲突 |
| **`_MAX_RUN_DEPTH=8` 的深度护栏** | NovaCRM `MAX_DEPTH=1`（`delegation.py:26`，子 Agent 不得互调）比它更严且已有业务定案（ADR：委派深度 ≤1）；仅当未来放开子 Agent 互调时再引入「depth 由父计算」的结构递归阻断（`run.py:159-181` 模式），本文档仅登记为未来预案 |

---

## 15. 实施阶段（S0–S5）与依赖

```mermaid
graph LR
  S0[M2 CI双种子 0.5d] --> S1[M1 ScriptedLlm 2d]
  S1 --> S2[M3事件流shadow+M10断言 5d]
  S2 --> S3[M3转on+M4恢复+M5部分结算 5d]
  S3 --> S4[M6因果树+span 3d]
  S2 --> S5[M7裁决门+M8指针+M9歧义 3d]
```

| 阶段 | 内容 | 预估 | 出口条件（未达不进下一阶段） |
|---|---|---|---|
| S0 | M2 | 0.5d | CI 两种子 job 全绿 |
| S1 | M1 | 2d | 6 组 scripted 用例全绿、无出网；`make gate` 不变红 |
| S2 | M3 影子 + M10 + 迁移 | 5d | 影子对账作业上线，连续 **7 天** 偏差 = 0（三张对齐：RunView↔agent_runs / ai_action / ai_plan）；RLS 断言通过（`-m db` 档） |
| S3 | M3 转 on + M4 + M5 | 5d | §6.8/§7.7/§8.7 机检全绿；`ff_run_event_log=on` 先灰度试点租户 3 天再全量；`execute_plan` 的 AST 断言进 gate |
| S4 | M6 | 3d | trace API + P42 瀑布上线；Playwright 快照纳入 CI |
| S5 | M7/M8/M9 | 3d | §10.7/§11.7/§12.7 机检全绿 |

- **与既有波次的关系**：S0/S1 可立即开工（测试与 CI 基建，不占 W2/W3 业务范围）；S2–S5 对齐 README Roadmap 的 **W2**（编排纵深与判定器试点同期），其中 M7 的集团级 checker 预留与 **W3** 外部 MCP 接入的治理面合并验证；
- **依赖既有项**：M4 依赖工具幂等键（GATE-1 已有）与 Valkey 告警口径（I7）；M6 依赖 P42 页面（I1 已有）；事件流 RLS 依赖 RLS 模板（I7 口径已在 `agent_runs` 上实现）——均不引入新的外部依赖，`check_manifest.py` 无需登记新条目。

## 16. 风险登记与回滚

| 风险 | 等级 | 缓解 | 回滚 |
|---|---|---|---|
| 事件流写放大（每 run 约 20–50 事件，QPS 高峰写入压力） | 中 | payload 只存 digest；热 90 天 + 归档；写入批量合并（同事务多条） | flag off |
| 影子对账长期不全绿（历史 run 无法折叠） | 中 | 对账仅针对 shadow 开启后的新 run；存量 run 白名单排除 | 保持 shadow 延后转 on |
| `on` 后事件写入失败阻断业务（fail-closed 过严） | 中 | 网关类基础设施故障有既有降级预案（Valkey 拒端口演练模式）；事件写失败与 DB 写失败同源（同一 PG），不新增独立故障域 | flag 回 shadow |
| 重臂作业与人工操作竞态（人正在看失败 run 手动重开时作业重臂） | 低 | 重臂前检查 `agent_runs` 有无新 run 引用；重臂事件显式标注 `resumed_by=rearm_worker` | `ff_run_rearm` off |
| 双前端（P42 瀑布）视觉回归成本 | 低 | 单面板独立快照，不触全局基线 | 删面板 |

## 17. 验收汇总与门禁对接

新增机检项并入 `make gate`（红 = 阻断合并）：

1. `fold` 纯函数静态断言（import 面检查）；
2. `execute_plan` 调用面 AST 断言（flag=on 期）；
3. CI 两种子 job；
4. scripted 用例无出网（沿用 conftest）；
5. S2 起的对账 fixture（固定事件序列 → 固定 RunView）。

新增运行时告警（并入 OPS §4.2 告警清单文件）：对账偏差 > 0、事件写入失败计数、ws_drop_total、重臂作业连续失败。

## 18. 文档与 ADR 登记（实施前动作）

按项目惯例，开工前在 `docs/build/BUILD_DECISIONS.md` 登记两条 ADR（**2026-12-12 已登记：ADR-056 / ADR-057**——本方案成文时编号建议 ADR-040/041 已被早期实施记录占用，实际登记顺延至 ADR-056/057）：

- **ADR-056**：run 过程事实源 = `ai_run_events`（事件流管执行重建、哈希链管合规取证、outbox 管通知、Langfuse 管模型观测，四载体分工固定）；
- **ADR-057**：恢复语义统一为 `resume = replay + 喂值`，全项目不得有第二套恢复动词；`ff_run_event_log` 三态灰度复用 runner 转正标准。

同步更新（**已落笔**）：`BUILD_TRACEABILITY.md`（v0.8，§5.5 新增核销段）、`BUILD_CONTRACTS.md`（v0.2：C-10 `RunView` 契约 + §3.10a 事件流契约）、`AI_DESIGN.md` §观测（四载体分工表，随实施批次回写）、本文档状态随阶段推进更新。

## 19. 变更记录

- v1.0（2026-12-12）：首版。基于 prodagent 全量对标调研（内核 14 文件机制走查 + NovaCRM `server/ai|infra|worker` 现状走查，关键断言经源码抽查核验）形成 M1–M10 迁移项、S0–S5 实施阶段、3 项不迁移决定。
