# NovaCRM AI 系统设计（AI_DESIGN）

| | |
|---|---|
| 文档版本 | v0.1 |
| 日期 | 2026-11-14 |
| 上游文档 | `PRD.md` v0.18（§5.7 AI Agent 团队、§5.12 知识中心、§7 AI 行为规范） |
| 下游文档 | `TECH_DESIGN.md`（数据模型/多租户）、`OPS_DESIGN.md`（部署/计费） |
| 范围 | Agent 运行时架构、M0 调度协议、Tool Registry/Plan 协议、记忆系统、知识中心 RAG、模型路由、框架选型、Eval 体系、观测运营 |

---

## 1. 设计目标与约束（承接 PRD 原则）

1. **AI-first**：默认 AI 自动执行（L1），人工仅两类点位（对外商务、审批把关）；自动化率/人工介入率为核心指标。
2. **模型提议、代码决定、证据留痕**：LLM 只产建议/草稿/决策，状态迁移/权限/幂等/审计由确定性代码执行。
3. **业务代码永不进 AI 层**（四层架构）：L1 业务数据层 / L2 Tool Registry / L3 策略护栏 / L4 Agent 层。
4. **框架可替换**：业务代码只依赖 AgentRunner/工作流统一接口；换框架 = 新增 1 个 runner/适配文件。
5. **一切可观测**：每次运行入 `agent_runs`，token/成本按租户记账。

---

## 2. 运行时总体架构

```
┌──────────────────────────  L4 Agent 层  ──────────────────────────┐
│  M0 主 Agent（调度）                                              │
│  ├─ 意图分类器（结构化输出）→ 子 Agent 注册表路由                    │
│  ├─ TaskCard 下发 / 结果验收 / 重试兜底 / 升级人工                  │
│  └─ 全局上下文管理（会话压缩、跨链路状态、记忆调度）                  │
│  子 Agent：A1 线索 A2 立项 A3 项目管家 A4 情报 A5 投标              │
│           A6 审批秘书 A7 数据分析师 A8 销售教练 A9 运营管家          │
│  运行时底座：Pydantic AI v2（单步决策）                             │
│   ├─ pydantic-graph（多节点编排：管道/并行/中断恢复）                │
│   ├─ DeepAgents 类（仅 A4 深度调研实验位）                          │
│   └─ 框架适配器（AgentRunner 实现，每个框架 1 个文件）               │
└───────────────┬──────────────────────────────────────────────────┘
                │ ToolSpec 调用（唯一通道）
┌───────────────▼──────────────────────────────────────────────────┐
│  L3 策略护栏：Tool Gateway（Effect 分级判定/预算/幂等/审计）          │
│  L2 Tool Registry：框架无关 ToolSpec 注册表                        │
│  L1 业务数据层：CrmService / 领域校验 / 权限过滤 / 事务（永不改）     │
└──────────────────────────────────────────────────────────────────┘
支撑设施：事件总线（ARQ）· 记忆服务 · 知识中心 RAG · LLM 网关（LiteLLM）
        · agent_runs 记账 · Eval 回归 · OTel 观测
```

**关键规则**：M0 不直接写业务数据；子 Agent 是唯一写执行者（经 Gateway）；人只在审定点与卡片验收出现。

---

## 3. 核心接口定义（框架无关，Python 签名级）

### 3.1 AgentRunner（框架适配的唯一接缝）

```python
class AgentId(StrEnum):
    M0 = "m0"; A1_LEAD = "a1_lead"; A2_ESTABLISH = "a2_establish"
    A3_PROJECT = "a3_project"; A4_INTEL = "a4_intel"; A5_BID = "a5_bid"
    A6_APPROVAL = "a6_approval"; A7_ANALYST = "a7_analyst"
    A8_COACH = "a8_coach"; A9_OPS = "a9_ops"

class RunContext(BaseModel):
    tenant_id: str
    actor_user_id: str | None      # 以谁的身份（原则2）
    task: TaskCard
    memory_scope: MemoryScope      # 记忆读写授权范围
    locale: str = "zh-CN"

class AgentRunner(Protocol):
    agent_id: AgentId
    async def run(self, skill: SkillRef, ctx: RunContext) -> AgentResult: ...
```

- `AgentResult` 统一为 `BaseModel` 子类（每个 Skill 一个 result_type），带 `confidence`、`citations`、`needs_human_reason`。
- 官方实现：`PydanticAIRunner`（Pydantic AI v2）；后续可加 `LangGraphRunner`、`DeepAgentsRunner`（各 1 文件）。

### 3.2 TaskCard（M0 与子 Agent 之间的任务契约）

```python
class Budget(BaseModel):
    max_turns: int = 8
    max_total_tokens: int = 120_000
    timeout_s: int = 480
    max_writes: int = 0            # 默认禁写；子 Agent 按需声明

class TaskCard(BaseModel):
    task_id: UUID
    tenant_id: str
    origin: Literal["event", "user", "agent"]   # 事件触发/用户委托/Agent 委派
    event_type: str | None                      # 对齐 PRD 触发器矩阵枚举
    assignee: AgentId                           # M0 路由结果
    goal: str                                   # 自然语言目标
    context_refs: list[ObjRef]                  # 对象引用（id+type，不内联大对象）
    skill: SkillRef                             # 期望执行的技能
    budget: Budget
    acceptance: AcceptanceSpec                  # 输出 schema id + 校验规则
    deadline: datetime | None
    trace_id: str                               # 串联 agent_runs / OTel
```

### 3.3 ToolSpec（L2 注册表条目）

```python
class Effect(StrEnum):
    READ = "read"                       # 只读，L1 自动
    AUTO_WRITE = "auto_write"           # 自动写（白名单），事后卡片+可撤销
    CONFIRM_WRITE = "confirm_write"     # 必须走 Plan 人确认
    FORBIDDEN = "forbidden"             # AI 永不授予（删除/审批决定/导出/角色管理）

class ToolSpec(BaseModel):
    name: str                            # 如 lead.evaluate, contract.draft_plan
    description: str                     # 给模型看的 API 文档式描述（参数/边界/错误码）
    input_model: type[BaseModel]
    effect: Effect
    required_permission: str             # 映射 PRD 权限矩阵
    idempotency_key_field: str | None    # 写工具必须声明
    rate_limit: str | None
    handler: ToolHandler                 # 薄适配器：幂等→调 L1 服务→审计→返回
```

**自治矩阵到 Effect 的映射**（PRD §5.7.4）：
| PRD 操作 | Effect |
|---|---|
| 查询/列表/搜索/知识检索 | READ |
| 建卡/建任务/写跟进/自动字段更新（强值保护字段除外）/阶段自动联动 | AUTO_WRITE |
| 金额字段修改、审批提交/撤回、对外发送、报告与标书定稿 | CONFIRM_WRITE |
| 删除、审批决定、导出、角色/组织管理 | FORBIDDEN |

### 3.4 Tool Gateway（L3 判定流程，确定性代码）

```
子 Agent 请求工具 → Gateway：
 1. 权限判定：执行人权限 ∩ Agent 能力配置 ∩ 白名单（三层交集，PRD 3.4）
 2. Effect 判定：READ→放行；AUTO_WRITE→执行后强制出卡（可撤销窗口）；CONFIRM_WRITE→生成 Plan；
    FORBIDDEN→拒绝并返回结构化错误码
 3. 预算检查：本次运行 Budget 扣减（tokens/turns/writes）
 4. 幂等：写工具校验 idempotency_key（重复请求返回原回执）
 5. 执行：调 L1 服务（事务、校验、权限过滤都在 L1）
 6. 审计：tool_call_log（who=agent, on_behalf=actor, before/after, 耗时）
```

### 3.5 Plan 协议（CONFIRM_WRITE 路径）

```python
class Plan(BaseModel):
    plan_id: UUID
    tenant_id: str; created_by: AgentId; on_behalf: str
    op: Literal["record.create","record.update","lead.establish","comment.create",
                "task.record_outcome","task.create","approval.submit","approval.withdraw",
                "suggestion.decide","mail.draft"]
    target: ObjRef
    diff: list[FieldDiff]            # field, before, after
    reason: str                      # AI 理由
    status: Literal["pending","accepted","modified","rejected",
                    "expired","stale","superseded"]
    expires_at: datetime             # 24h
    base_version: str                # 目标对象版本号，用于 stale 检测
```

- 状态机：`pending → accepted|modified|rejected`；`pending → expired（24h）`；目标对象 `base_version` 变化 → `stale`（拒绝直接执行，需 AI 重新生成）；同对象同字段新 Plan → 旧 Plan `superseded`。
- 执行：accepted 后仍走 Gateway 完整链（权限/幂等/审计），执行主体是系统代码。

---

## 4. M0 调度协议

### 4.1 入口与感知

- **用户入口**：APP/PC 助手对话（A8 场景）、问一问 → `user_request.received` 事件（带页面上下文、语音转写文本）。
- **事件入口**：业务事件总线。事件表 `domain_events(event_id, tenant_id, event_type, actor, payload_ref, occurred_at)`；触发器矩阵（PRD 5.7.5，12 类）配置化：`trigger_rules(event_type → agent_id, skill, filter, schedule)`；每日任务用 APScheduler 产出合成事件（每日 8:00 信号扫描、9:00 备料、月度绩效）。

### 4.2 调度循环

```
事件/请求 → M0：
 1. 感知：拉取事件/请求 + 相关对象轻量摘要（不内联大对象）
 2. 意图分类：结构化输出 → {intent, assignee, skill, priority, budget_override?}
    （分类器小模型快档；低置信度 → 关键词规则兜底，参照 industrial-data-agent 路由双保险）
 3. 路由校验：assignee 的 agentOn 开关、套餐能力、当前配额 → 不满足则降级/挂起（恢复补跑）
 4. 下发 TaskCard（预算：默认 8 turns/120k tokens/8min；写任务 max_writes 按技能声明）
 5. 子 Agent 执行（内部 tool-loop，全部工具经 Gateway）
 6. 验收：acceptance.schema 校验 + citations 非空 + grounding 抽查（关键结论逐字比对工具返回）
    → 不合格：打回一次（附不合格原因）→ 仍失败：标记 failed + 通知
 7. 聚合：产出→卡片（Inbox）/自动执行（AUTO_WRITE 已在 Gateway 完成）/报告；写 agent_runs
 8. 升级人工：CONFIRM_WRITE 生成 Plan 待确认；异常/低置信 → 审定点通知
```

### 4.3 失败与重试策略

| 故障 | 处理 |
|---|---|
| 模型超时/限流 | 网关层自动切 fallback 模型（见 §8）；连续 3 次 → 任务级换路 |
| Schema 解析失败 | Pydantic AI 内建重试（2 次）→ 仍失败记 failed |
| 工具拒绝（权限/幂等冲突） | 不重试，直接产出「受限说明」卡片——这是**正确行为**不是故障 |
| 子 Agent 崩溃 | M0 重建 TaskCard 重派（≤2 次，指数退避）→ 升级人工 |
| 配额耗尽 | 非时效任务挂起队列，充值/次日恢复补跑；时效任务直接 failed+通知 |

### 4.4 DeepSeek Harness / Super-agent 评估（已实测源码，2026-11-15）

**评估对象**：`deepseek-ai/deepseek-harness`（dsh，MIT，v0.2.2-rc.3 开发者预览，TS/Cordis monorepo，49.1 万行）+ `dsh-superagent-prototype`（早期评估对象）。

**结论：不进入主链；设计思想吸收为主收益；外挂 Runtime 仅限 A4 旁路实验候选。**

| 路径 | 判定 | 依据（实测证据） |
|---|---|---|
| A. 整体替代 Pydantic AI 层 | ✗ 不可行 | ①TS/Cordis 与 Python 四层架构断层，业务工具需全部 MCP 远程化，Gateway 的 Effect 判定/幂等/审计/事务被推出进程边界；②**无多租户**（单 Home 单用户，identity 仅匿名 UUID，每租户一 Node 进程不可运维）；③无 Effect 四级治理（guard 仅 315 行提醒+超时）；④无长期记忆/结构化输出契约/租户记账；⑤开发者预览明示破坏性变更（session 格式已迁移 4 代，单版本 13 个破坏点） |
| B. 外挂 Agent Runtime（Python↔子进程 JSON-RPC SDK，工具走 MCP streamable-http） | △ 仅限 A4 旁路实验 | `python/` = 子进程驱动 SDK（1,447 行）**非 Python runtime**；MCP 桥接 ToolSpec 可行但做不到四层交集权限；每实例隔离 Home + 锁步 rc 版本跟进 ≈ 2–4 周级工程+持续成本。适用：A4 深度调研这类"网页/文档/子代理 fan-out"旁路任务（dsh 的 subagent/workflow/browser-use 是强项，失败不伤主链） |
| C. 设计思想吸收 | ✓ 主收益 | 见 §14 增补条目 |

**机制映射（dsh 实测补充）**：

| dsh 机制 | 映射到本系统 | 采纳方式 |
|---|---|---|
| Router 事件监控/Trigger 判定/Thread 路由/授权（Super-agent 报道） | §4.1 触发器规则引擎 + TaskCard 路由 | 设计参考（自研配置化规则） |
| session log = 模型可见上下文的唯一事实源 + deriveMessages 派生投影 | `agent_runs` 组织方式：先记 log，UI/历史/重放均为投影 | 设计参考 |
| compaction 契约：旧跨度→单条摘要、原文留存可确定性重放、token 压力自动触发 | §6.3 互证（两家实现一致，方向确认） | 一致 |
| tools/pre-execute allow/deny/ask 决策 waterfall | Gateway 拒绝路径 | 设计参考 |
| workflow 脚本 parallel()/pipeline()，agent() 失败返回 null 由脚本决策 | M0 验收打回/兜底语义 | 设计参考 |
| guard 两件套（重复调用提醒+工具超时策略） | 并入 Gateway | 设计参考 |
| subagent delivery: parent/caller 两态 | TaskCard 结果回传两态 | 设计参考 |
| RFC5545 schedule 投递为普通消息 | 触发器矩阵定时类 | 设计参考 |

**参数改写设计裁决**（两参照冲突）：dsh 官方刻意不支持参数改写（"history, audit, UI, and execution must agree"），Claude Code 的 PreToolUse 支持 updatedInput 改写。**NovaCRM 裁决**：自研 Gateway 保留注入能力，但仅限**系统字段**（tenant_id/幂等键/执行身份），不改模型语义参数；审计同时记录「模型原始输出参数」与「注入后执行参数」，保证一致性可追溯。

**Spike 验证点**（2–3 人日，波次 2 前）：
①获取 dsh-superagent-prototype 源码，确认 Router/Worker 与 dsh 的 bundle 关系（dsh 仓内无 superagent 痕迹，为最大未知）；
②`DeepSeekHarness` Python SDK 隔离 Home 跑通 READ-only 任务，验证事件流重组 agent_runs 的完整度；
③MCP streamable-http 桥接 Pydantic ToolSpec 的延迟与 `${credential:REF}` 凭证模板是否满足租户 BYOK；
④workflow fan-out 对 A4 深度调研的质量增益 vs Node 运行时+版本跟进成本；
⑤锁步 rc 升级实际破坏面（upgrade-guide 抽 2 版对照）。
结论写入本文档附录；若 ②–④ 运维成本高于收益，则 B 路径降级为纯设计参考。

**接入退路确认**：若未来接 dsh，正确形态 = 新增 1 个 `DshRunner`（AgentRunner 实现）+ 1 个 MCP Server（业务工具零改动），满足选型红线，无沉没成本。

## 5. 子 Agent 规格（A1–A9）

> 通用约定：每个子 Agent = `agent_id + Skill 集（Markdown）+ 工具集 + 记忆 scope + 模型档位 + KPI`。Skill 文件放 `ai/skills/<agent_id>/<skill>.md`：角色、方法论（判定表/流程）、输出 schema 说明、边界与禁令；纯 Markdown+占位符，非程序员可调（企业知识注入租户可改）。

| Agent | Skills（首批） | 输出 schema（result_type） | 工具（Effect） | 模型档位 | 关联 PRD |
|---|---|---|---|---|---|
| A1 线索专员 | lead.evaluate / lead.dedupe_suggest / pool.audit | LeadVerdict（判定/评分/下一步/置信度/citations） | lead.read(R) lead.write(AW) dedup.search(R) | 快档 | 触发器 #1/2/12 |
| A2 立项专员 | establish.run（撞单校验→建档→关联→补全的 pydantic-graph 管道） | EstablishResult（客户/项目 id、撞单状态） | customer.write(AW) project.write(AW) dedup.cross_tenant(R) enrich.fetch(R) | 快档 | 5.1/5.3 |
| A3 项目管家 | project.daily_brief / project.stage_sync / task.prepare / task.debrief / payment.remind | DailyBrief / StageSyncResult / Debrief | project.read/write(AW) task.write(AW) | 快档 | 5.3/5.5/触发 #3 |
| A4 情报分析员 | intel.company_profile / intel.signal_scan / intel.competitor（DeepAgents 实验位） | IntelCard（带来源链接） | web.search(R) enrich.fetch(R) kb.write(AW) | 长文档档+深度调研实验 | 触发 #7/8 |
| A5 投标助理 | tender.parse_notice / bid.draft_section / bid.checklist / bid.quote_hint / report.win_loss_draft | TenderParse / SectionDraft（citations 必须） | kb.search(R) tender.write(AW) bid.read/write(AW) doc.generate(AW) | 长文档档 | 5.10/触发 #11 |
| A6 审批秘书 | approval.pre_review / approval.material_check / approval.remind | PreReview（同意/有条件/拒绝/补材料+先例+风险） | contract.read(R) kb.precedent(R) | 快档 | 5.4/触发 #4 |
| A7 数据分析师 | qa.nl2sql / report.weekly / anomaly.scan / target.alert | QAAnswer（SQL+图表建议+解读）/ WeeklyReport | sql.ro_query(R，安全层) report.read(R) | 快档+长上下文 | 5.8 |
| A8 销售教练 | coach.chat / coach.voice_note / coach.guide | CoachReply（带数据引用）/ StructuredNote | 全量（权限交集内，按对话动态解析） | 快档，长会话压缩 | 5.7.2 |
| A9 运营管家 | ops.onboard_guide / ops.config_audit / ops.quota_alert / kb.manual_qa | OpsHint / ManualAnswer | config.read(R) config.write(AW，管理员授权) kb.search(R) | 快档 | 5.0/5.12 |

**M0 自身**：`router.classify`（意图分类）+ `accept.verify`（验收），快档模型，无业务写工具。

### 5.1 记忆 scope（每个 Agent 的记忆授权）

| Agent | 情景记忆 | 语义记忆（长期） |
|---|---|---|
| A1 | 线索事件流 | 来源渠道效果统计 |
| A2 | 立项操作记录 | 客户-项目映射 |
| A3 | 项目事件流/任务历史 | **项目档案画像**（业主偏好/决策链/历史承诺） |
| A4 | 调研会话 | 竞对知识库（写入知识中心） |
| A5 | 标书版本历史 | 模板库/竞对报价库 |
| A6 | 审批记录 | **先例库**（同租户已决审批摘要） |
| A7 | 问答历史 | 指标口径定义 |
| A8 | 会话（压缩）+ 用户偏好 | 用户常用视图/话术 |
| A9 | 配置变更记录 | 手册库（只读） |

---

## 6. 记忆系统设计

### 6.1 三层记忆

| 层 | 载体 | 生命周期 | 压缩策略 |
|---|---|---|---|
| 工作记忆 | 运行进程内 + Redis（会话窗口） | 单任务/单会话 | **token 预算制分层防线**（吸收 Claude Code，见 §6.3） |
| 情景记忆 | `agent_runs` + 业务时间线表 | 永久（append-only） | 不压缩，按需检索 |
| 语义记忆 | 客户/项目画像字段 + `agent_memory` 向量表 + 知识中心 | 永久，可更新 | 画像 upsert + 强值保护 |

### 6.2 语义记忆实现

```sql
agent_memory (
  id, tenant_id, agent_id, scope_type,   -- 'customer'|'project'|'user'|'tenant'
  scope_id, key, value_text,
  embedding vector(1024),                -- bge-m3
  confidence numeric, source_run_id,
  updated_at, PRIMARY KEY(tenant_id, agent_id, scope_type, scope_id, key)
)
```

- **写入规则（历史强值保护，代码强制）**：`confidence >= 现值置信度` 或现值为空才写；字段在租户保护字段清单内 → 降级为「更新建议卡片」；任何覆盖留版本（旧值不删）。
- **读取规则**：M0/子 Agent 取记忆 = scope 过滤 + 向量 top-k（k=5）+ 时间衰减；全部经权限过滤。
- **mem0 / Letta 评估结论**：接口先抽象为 `MemoryStore`（get/put/search），v1 用上表自研实现；波次 3 用真实数据对 mem0 做对比 spike（抽取质量/成本/租户隔离改造量），达标才替换实现——接口不变。

---

### 6.3 工作记忆压缩：token 预算制分层防线（吸收 Claude Code 实现）

轮数制不可靠（一条 kb.search/SQL 结果可达数万 token），改用 **token 预算制**：

```
有效窗口 = 模型窗口 − min(预留输出, 20k)
压缩阈值 = 有效窗口 − buffer(按任务标定)
每轮循环前依次尝试（成本递增）：
  1) 消息裁剪（会话级删除废弃分支）
  2) microcompact：旧工具结果按 TTL 清理（超时缓存必过期），只保留最近 N 条
  3) 达阈值 → 全量压缩（结构化模板，见下）；失败熔断（连续 3 次停试）
  4) 超硬阈值 → 直接报错（不再压）；API 报超长 → 被动压缩兜底
```

- **压缩模板**（业务化 9 节）：用户诉求 / 已确认事实与决策 / 客户-项目画像要点 / 错误与用户纠正 / 已执行操作 / 全部用户消息 / 待办 / 当前工作 / 下一步（要求逐字引用最近对话防漂移）。
- **压缩后恢复**：摘要注入 + transcript/完整数据可回查的引用 + 重注入关键状态（当前 Plan 列表、待确认卡片、可用工具清单）。
- **熔断与递归保护**：压缩子任务自身不再触发压缩。

## 7. 知识中心 RAG 实现（kb 服务）

### 7.1 数据模型

```sql
kb_source(id, tenant_id, kind)          -- manual|tenant_kb|bid_lib|competitor
kb_doc(id, source_id, title, uri, version, status)         -- 幂等：uri+version
kb_chunk(id, doc_id, seq, chunk_text, embedding vector(1024),
         tsv tsvector, meta jsonb)      -- meta: 页码/章节/表格结构
kb_qa_log(id, tenant_id, question, answer_ref, citations, feedback, created_at)
```

### 7.2 入库流水线（pydantic-graph 管道）

```
上传/同步 → 解析（PDF: pypdfium2+布局启发；Word: python-docx；MD/HTML 直读；
            复杂表格：结构化抽取启发式 v1，RAGFlow 式深度解析 P2 实验位）
        → 清洗 → 分块（语义边界 512–1024 tok，重叠 15%，保留章节路径）
        → 向量化（bge-m3 @ Ollama，批量）→ 写 chunk（embedding+tsv）→ 入库日志
幂等：doc.uri+version 已存在则跳过；失败分块可单块重跑
```

### 7.3 检索服务（内部 API：`kb.search(query, tenant, scope, k)`）

```
① 预处理：query 改写（同义词/缩写，小模型，可选）→ 向量 + 关键词双路
② 双路召回：pgvector cosine top-20 ∪ tsv rank top-20
③ 融合：RRF（reciprocal rank fusion）
④ 权限过滤（SQL 级强制注入）：tenant_id + 库级 scope + 角色
⑤ 重排：小模型 cross-encoder 或按 meta 启发式（可选，P2）
⑥ 输出：top-k（k=5）chunk + 出处（doc/章节/页码）
⑦ 兜底：top1 归一化分 < τ(0.35) → 返回「知识库中没有相关内容」（禁止编造）
```

- 消费方：A5 三库/标书、A6 先例、A4 竞对、A9 手册、问一问路由的知识分支、审批预审引用。
- 知识问答与 NL 问数的意图分流由 M0 意图分类完成（数据问题 → A7；知识 → kb；操作 → 手册）。

---

## 8. LLM 网关与模型路由

### 8.1 路由表（配置化，`ai/model_routes.yaml`）

| 路由键 | 主模型 | fallback 链 | 说明 |
|---|---|---|---|
| `router.classify` | deepseek-chat（structured） | glm-4-flash | M0 意图/验收，低延迟小输出 |
| `*.evaluate`（A1/A3/A6 快决策） | deepseek-chat | glm-4.7 → 降级规则提示 | 结构化输出+重试 |
| `chat.assistant`（A8） | deepseek-chat | glm-4.7 | 长会话，压缩后上下文 |
| `doc.long`（A5 标书/报告、A4 深度调研） | GLM 旗舰档 | deepseek-reasoner | 长输出高质量 |
| `extract.batch`（采集管道） | ollama/qwen2.5:7b（本地，零边际成本） | 升级 deepseek-chat 复核 | 置信度 <0.8 升级 |
| `embed` | local/bge-m3（Ollama） | — | 1024 维 |
| `asr` | 云 ASR（阿里/腾讯，待选） | 本地 Whisper | APP 语音 |
| `vision`（名片/文件 OCR） | 多模态档（GLM-4V 类，待定） | — | P1 |

### 8.2 网关职责（LiteLLM 前置薄封装）

- 租户级路由与 **BYOK 预留**（租户 key 覆盖平台 key，P2）
- 统一重试/超时/熔断（连续 3 次失败切 fallback；全挂 → 任务挂起）
- **记账**：每次调用写 `llm_calls(tenant, route, model, tokens_in/out, cost, latency, run_id)` → 汇入 `agent_runs` 与套餐配额（OPS）
- 敏感词/合规过滤钩子（出站）

---

## 9. Eval 体系（Agent 上线与迭代门禁）

### 9.1 资产组织

```
ai/evals/
  ├─ datasets/<agent>/<skill>.jsonl      # golden case：输入上下文 + 期望要点
  │    （每 skill ≥20 例；从真实运行抽样 + 人工构造边界例）
  ├─ graders/keyword.py                  # 确定性评分：关键字段/枚举/数值区间
  ├─ graders/llm_judge.py                # LLM 评分：要点覆盖/幻觉检查（0.8 阈值）
  └─ README.md                           # 各数据集口径
```

### 9.2 评分与门禁

- **双评分**：keyword（必须全过）+ llm_judge（≥0.8）；**grounding 检查**：结论引用必须逐字出现在工具返回/kb chunk 中（沿 manufacturing-triage-agent）。
- **门禁**：①Skill/Prompt/模型路由/框架任何变更 → CI 跑 mock 模型全集（快）；②合并前 nightly 跑真模型抽样（10%）；③回归通过率 < 95% 禁止发布。
- **线上回归**：采纳率/打回率/失败率从 `agent_runs` 聚合，周报给运营；指标恶化自动告警。

### 9.3 数据集冷启动

- 波次 1：手工构造 + 种子租户真实数据脱敏抽样；
- 每个新 Agent 上线前置条件：golden set ≥20 例 + 双评分全过。

---

## 10. 观测与运营闭环

```
run 维度：agent_runs(id, tenant_id, agent_id, skill, task_id, trigger,
          status, turns, tool_calls jsonb, tokens_in/out, cost, model,
          latency_ms, error, created_at)
链路维度：trace_id 贯穿 OTel（M0→子 Agent→Gateway→L1→LLM 网关）
运营指标（自动聚合，周报）：
  自动化率 = AUTO_WRITE 执行数 / (自动+人工确认数)
  人工介入率、卡片采纳率、打回率、grounding 拦截率、
  每租户成本/token、各模型降级率
告警：失败率>5%、单 Agent 连续失败、成本日环比+50%、配额 80%/100%
```

---

## 11. 框架选型结论（对应 PRD 5.7.6 能力清单）

| PRD 能力需求 | 选型 | 状态 |
|---|---|---|
| 1 单步结构化决策 | **Pydantic AI v2** | 定案（原生甜区） |
| 2 多节点编排+持久化 | **pydantic-graph**（管道：采集/立项/标书分册） | 定案 |
| 3 长程规划+子任务 | **DeepAgents 类**，仅 A4 深度调研实验位 | 实验（波次 2） |
| 4 HITL 中断/恢复 | 自研状态机（agent_runs + Plan 表，框架无关） | 定案 |
| 5 多 Agent 角色协作 | Pydantic AI delegation（A6 先例会诊场景 P2） | 预留 |
| 6 分层记忆 | 自研 pgvector 方案（§6）；mem0 对比 spike 波次 3 | 定案+实验 |
| 7 深度解析 RAG | 自研 kb 服务（§7），RAGFlow 解析思路 P2 实验 | 定案+实验 |
| 8 MCP | 客户端：接外部 MCP 工具（地图/企业信息）；服务端：CRM MCP Server（P2，供外部 Agent） | P1 客户端/P2 服务端 |
| 9 语音/多模态 | 云 ASR + 多模态模型路由 | P1/P2 |
| 10 护栏治理 | 自研 Gateway（§3.4） | 定案 |
| 调度骨架 | 自研 M0（§4）+ dsh/Super-agent **已实测评估**：不进主链；思想吸收为主收益；A4 旁路实验候选（B 路径） | 定案（2026-11-15）+spike 验证 |

---

## 12. 与 PRD/波次映射（交付检查单）

| 波次 | AI 交付物 |
|---|---|
| W1 | Agent 骨架（M0+注册表+TaskCard）、Gateway/Tool Registry 骨架、agent_runs/llm_calls 记账、LLM 网关、触发器引擎、Eval 脚手架（无业务 Agent） |
| W2 | A1/A2/A3/A6 上线（评估/立项/管家/预审）、Plan 引擎、A8 助手（文本）、知识中心 RAG 基建+手册/企业知识问答、招标文件解析、记忆 v1、golden set 首批、**Super-agent spike 结论** |
| W3 | A4（含 DeepAgents 实验）/A5 全量/A7/A9、采集管道（本地模型+升级链）、NL 问数、语音/OCR、经营周报、mem0 对比 spike、Eval 全量门禁、配额计费联动 |

---

## 13. 开放问题

| # | 问题 | 归属 |
|---|---|---|
| 1 | 云 ASR 供应商与成本（阿里/腾讯/讯飞） | OPS+AI_DESIGN |
| 2 | 多模态模型选档（GLM-4V vs Qwen-VL vs 云 OCR 组合） | AI_DESIGN spike |
| 3 | 竞对知识库的合规边界（爬取 vs 人工沉淀） | 业务+法务 |
| 4 | M0 意图分类准确率兜底阈值（初始 0.7，运行数据校准） | 运行期 |
| 5 | Super-agent spike 结论（调度内核可复用性） | spike 产出 |

---

## 14. Claude Code 实现思想吸收清单（源码调研 2026-11）

> 参考：`~/dev/Github/claude-code-source-code`（生产级 agent harness）。只吸收思想，不引入编码域机制。

| # | Claude Code 机制 | 吸收进 NovaCRM | 落点 |
|---|---|---|---|
| 1 | token 预算制分层压缩（四层防线+熔断+递归保护） | 工作记忆压缩重设计 | §6.3 |
| 2 | 压缩模板固定结构+逐字引用+压缩后重注入关键状态 | A8 长会话 | §6.3 |
| 3 | Skill frontmatter `when_to_use` 限长（~250字）+ 渐进披露（目录预算=窗口1%） | Skill 组织 | §5 通用约定 |
| 4 | 子 Agent 上下文隔离：只读子 Agent 省略全局指令/环境快照（省 Gtok 级） | TaskCard 增加 `slim_context` 标记（A1/A6/A7 只读任务） | §3.2 |
| 5 | 工具结果落盘+preview（超 50k 落盘给摘要+引用，不截断） | kb.search/sql.ro_query 大结果 | §7.3/§3.4 |
| 6 | 工具接口自带元数据：isReadOnly/isConcurrencySafe/默认按“写”处理 | ToolSpec 补 `concurrency_safe` 字段 | §3.3 |
| 7 | PreToolUse 可改写工具参数（updatedInput） | Gateway 自动注入 tenant_id/idempotency_key/身份，模型不碰 | §3.4 |
| 8 | deny 必带 reason 回给模型 + 同类连续 3 次拒绝上报 M0 降级 | Gateway 拒绝路径 | §3.4 |
| 9 | synthetic tool_result 保证 tool_use/result 配对 | 中断/重试恢复 | §4.3 |
| 10 | streaming fallback：重试前 tombstone 孤儿消息 + 丢弃半截流 | LiteLLM fallback 链 | §8.2 |
| 11 | 行为塑造靠工具结果文本（回执文案/nudge/恢复指令） | 验收打回原因带“怎么补”；卡片回执文案规范 | §4.2 |
| 12 | 固定模板+禁止注水+阈值异步更新的会话记忆 | A8 SessionMemory | §6 |
| 13 | session log = 模型可见上下文唯一事实源 + 派生投影（dsh） | agent_runs 先记 log，UI/历史/重放均为投影 | §10 |
| 14 | compaction 原文留存可重放契约（dsh，与 §6.3 互证） | 压缩后原文可回查 | §6.3 |
| 15 | workflow agent() 失败返回 null、由编排脚本决策（dsh） | M0 打回/兜底语义 | §4.2 |

**不照搬**：编码域工具全套、prompt cache 字节级工程（多模型缓存语义不同，只留“动态内容移出稳定前缀”原则）、27 种 Hook 全集（Gateway 只需 5–6 种）、交互式 UI/tmux/语音形态、具体阈值数值（按 NovaCRM 重新标定）。

---
变更记录：v0.3（2026-11-15）——§4.4 重写为 DeepSeek Harness 实测评估（三路径判定：不进主链/思想吸收/A4 旁路候选；参数改写裁决；spike 五验证点）；§14 增补 13–15 条；§11 选型表更新。v0.2（2026-11-14）——§6.1 压缩改 token 预算制、新增 §6.3 与 §14（Claude Code 吸收清单）；v0.1 初稿。
