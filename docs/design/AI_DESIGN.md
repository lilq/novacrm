# NovaCRM AI 系统设计（AI_DESIGN）

| | |
|---|---|
| 文档版本 | v0.20（v0.19 → v0.20 见 §15 的 AI94–AI96，依据 `REVIEW_FINDINGS.md` v1.15 的 N189–N192：开发档推理载体、判定器四元组绑定、`kind=dev` 隔离口径）（历史：v0.17 AI77；v0.18 AI78–AI86；v0.19 AI87–AI93） |
| 日期 | 2026-11-17 |
| 上游文档 | `PRD.md` v0.35（§5.7 AI Agent 团队、§5.12 知识中心、§7 AI 行为规范） |
| 下游文档 | `TECH_DESIGN.md` v0.18（数据模型/多租户/**技术选型唯一事实源 §1**）、`OPS_DESIGN.md` v0.17（部署/计费/出站管控/事件响应） |
| 同级专项 | `AI_SKILLS_DESIGN.md`（Skill 资产与**上下文装配契约 CAC §5**）、`AI_TOOLS_MCP_DESIGN.md`（**授权判定链 D5 / 主体令牌 §4.4 / 污点模型 §6.3**）、`AI_KB_DESIGN.md`（知识库）、`AI_MEMORY_DESIGN.md`（记忆）、**`AI_EVAL_DESIGN.md`（评测：三层对象 / 门禁 G1–G4 / Langfuse 落地 / 评测数据治理）**；问题清单 `REVIEW_FINDINGS.md` |
| 修订标注 | 〔AIn〕= 本文评审修订项（v0.5 为 AI1–AI12，v0.6 新增 AI13–AI36，v0.7 新增 AI37–AI42，v0.8 新增 AI43–AI44，v0.9 新增 AI45–AI55，v0.10 新增 AI56–AI65，**v0.11 新增 AI66–AI68**），完整清单与原因见 §15（v0.10 见 §15.0，v0.11 见 §15.0b）；〔Rn〕= PRD 附录 B、〔Tn〕= TECH §12、〔On〕= OPS §10、〔Sn〕/〔Dn〕/〔Kn〕/〔MMn〕/〔En〕= 五份专项决策、〔Nn〕= `REVIEW_FINDINGS.md` 问题编号 |
| 范围 | Agent 运行时架构、M0 调度协议、Tool Registry/Plan 协议、记忆系统、知识中心 RAG、模型路由、框架选型、**Eval 体系（v0.7 起为摘要，权威在 `AI_EVAL_DESIGN.md`）**、观测运营（三层观测/Langfuse） |
| **阅读指引** | 本文 §5.1、§6.2、§7.1–§7.4 的记忆与知识库细节**已由同名专项文档取代**，本文只保留架构位置与指针（避免两处定义漂移，N1）。§3.6 新增上下文装配契约摘要，规范全文在 `AI_SKILLS_DESIGN.md` §5。**v0.8 起表结构以 TECH §6 为唯一事实源，本文不再给 DDL。** |

---

## 1. 设计目标与约束（承接 PRD 原则）

1. **AI-first**：默认 AI 自动执行（L1），人工仅两类点位（对外商务、审批把关）；自动化率/人工介入率为核心指标。
2. **模型提议、代码决定、证据留痕**：LLM 只产建议/草稿/决策，状态迁移/权限/幂等/审计由确定性代码执行。
3. **业务代码永不进 AI 层**（四层架构）：L1 业务数据层 / L2 Tool Registry / L3 策略护栏 / L4 Agent 层。
4. **框架可替换**：业务代码只依赖 AgentRunner/工作流统一接口；换框架 = 新增 1 个 runner/适配文件。
5. **一切可观测**：每次运行入 `agent_runs`，token/成本按租户记账。
6. 〔R3〕**确定性规则不进 AI 层**（PRD 原则 12）：阶段自动联动、线索/公海回收、资质到期预警、审批超时升级、撞单 SLA 等由 `rules/` 规则引擎执行（TECH §1〔T26〕），AI 关闭时照常运行。AI 只消费这些规则产生的事件，不承担执行。
   > 原因：v0.4 把「阶段自动联动」列为 AI 的 AUTO_WRITE。确定性的业务规则一旦依赖 LLM，就会出现不可复现、配额耗尽时停摆、AI 关闭后主线失效等问题，与 PRD W1「关闭 AI 主线可跑」的出口标准矛盾。

---

## 2. 运行时总体架构

```
┌──────────────────────────  L4 Agent 层  ──────────────────────────┐
│  M0 主 Agent（调度）                                              │
│  ├─ 路由：事件→确定性映射；自由文本→意图分类器（结构化输出）        │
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
支撑设施：事件总线/任务队列（Taskiq〔AI56〕）· 记忆服务 · 知识中心 RAG · LLM 网关（自研 infra/llm_gateway；ADR-048 移除 LiteLLM）
        · Agent 框架（Pydantic AI v2 + pydantic-graph）· 推理（生产 vLLM/TEI/PaddleOCR/FunASR；开发档 NInfer/Strata/llama-server 经 NOVA_LLM_LOCAL_URL 直连〔AI75/ADR-048〕）
        · agent_runs 记账 · Eval 回归 · OTel 观测 · Langfuse（LLM 工程观测）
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
    actor_user_id: str | None      # 以谁的身份（原则2）；None 时必须给出 system_proxy
    system_proxy: bool = False     # 〔R18〕定时/事件触发且无具体用户时，以租户「系统代理」身份运行
    autonomy_level: Literal["L0", "L1"] = "L1"   # 〔AI2〕租户自治等级，Gateway 据此降级
    task: TaskCard
    memory_scope: MemoryScope      # 记忆读写授权范围
    locale: str = "zh-CN"

class AgentRunner(Protocol):
    agent_id: AgentId
    async def run(self, skill: SkillRef, ctx: RunContext) -> AgentResult: ...
```

- `AgentResult` 统一为 `BaseModel` 子类（每个 Skill 一个 result_type），带 `confidence`、`citations`、`needs_human_reason`。
  - 〔R30〕`confidence` **由代码计算后回填**，模型不自报。计算依据：schema 必填字段齐全度、枚举与格式校验、数值合理性、citations 回指命中率。LLM 自报的置信度与真实准确率没有可靠相关性，却被用作升级与复核阈值的依据。
- 〔R18〕**系统代理身份**：定时巡检、事件触发且无发起人时，`on_behalf = system_proxy`。
  - 权限 = 租户管理员为「AI 系统代理」配置的权限集，默认只含 READ 与 AUTO_WRITE 白名单中的任务/卡片类操作。
  - 代理身份产生的 CONFIRM_WRITE Plan 指派给目标对象的负责人确认。
  - 原因：v0.4 的 `actor_user_id: None` 没有定义权限从哪里来，定时任务要么无权可用，要么默认拥有全租户权限，两者都不可接受。
- 官方实现：`PydanticAIRunner`（Pydantic AI v2）；后续可加 `LangGraphRunner`、`DeepAgentsRunner`（各 1 文件）。

### 3.2 TaskCard（M0 与子 Agent 之间的任务契约）

```python
class Budget(BaseModel):
    max_turns: int = 8
    max_total_tokens: int = 120_000
    timeout_s: int | None = None    # 〔AI54/AI69〕默认 None：按 queue_class 推导（interactive 首字 3s 流式不设整卡超时 / standard 300s / batch 600s），仅显式赋值时覆写；v0.9 残留的 480 不对应任何档位，已删除
    max_writes: int = 0            # 默认禁写；子 Agent 按需声明

class TaskCard(BaseModel):
    task_id: UUID
    tenant_id: str
    origin: Literal["event", "user", "agent"]   # 事件触发/用户委托/Agent 委派；〔AI54〕origin=agent 的 TaskCard 一律重新进入 M0 路由与路由校验（不直入子 Agent 执行），委派深度 ≤1——防环且保证 kill_switch/配额判定对委派链全程生效
    event_type: str | None                      # 对齐 PRD 触发器矩阵枚举
    assignee: AgentId                           # M0 路由结果
    goal: str                                   # 自然语言目标
    context_refs: list[ObjRef]                  # 对象引用（id+type，不内联大对象）
    skill: SkillRef                             # 期望执行的技能
    budget: Budget
    acceptance: AcceptanceSpec                  # 输出 schema id + 校验规则
    queue_class: Literal["interactive", "standard", "batch"] = "standard"  # 〔AI49〕M0 路由校验（§4.2 步骤 3②）的判定结果落卡——下游队列选择、超时分档（TOOLS §8.2）、WS 响应形态（TECH §7）都读本字段
    priority: int = 5                           # 〔AI49〕M0 路由分类器输出（§4.2 步骤 2b），同队列内排序；v0.8 无承载字段，机制与契约脱节
    deadline: datetime | None
    trace_id: str                               # 串联 agent_runs / OTel / Langfuse（§10.1）
    slim_context: bool = False                  # 〔AI3〕只读任务省略全局指令/环境快照（§14-4）
```

> 〔AI3〕原因：§14-4 已决定吸收「只读子 Agent 上下文隔离」，并写明落点在 §3.2，但 v0.4 的 TaskCard 没有这个字段，吸收清单与接口定义脱节。

### 3.3 ToolSpec（L2 注册表条目）

> **v0.6：本节是 v0.5 的原始定义，字段级权威定义见 `AI_TOOLS_MCP_DESIGN.md` §3（ToolSpec v2）**。v2 相对本节新增 `version`、`effect_source`、`effect_policy`、`data_reads_to/data_writes_to`、`scopes`、`trust_class`、`field_policies`、`timeout_ms`、`queue_class`、`max_result_bytes`、`audit`；`idempotency_key_field` 与 `rate_limit` 的语义由 Gateway 侧接管（〔AI18〕）。保留本节是为了让既有引用（〔AI2〕〔AI3〕）不悬空。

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
    concurrency_safe: bool = False       # 〔AI3〕默认按"写"处理，仅显式声明的只读工具可并行（§14-6）
    protected_fields: list[str] = []     # 〔AI2〕本工具可能触及的强值保护/锁定字段，Gateway 逐字段校验
    handler: ToolHandler                 # 薄适配器：幂等→调 L1 服务→审计→返回
```

**自治矩阵到 Effect 的映射**（PRD §5.7.3/§5.7.4，〔R3〕〔R16〕〔R27〕修订）：
| PRD 操作 | Effect |
|---|---|
| 查询/列表/搜索/知识检索 | READ |
| 建卡、建任务（task.create）、写跟进/评论（comment.create）、记录任务结果（task.recordOutcome）、新建记录（record.create）、自动字段更新（record.update，强值保护字段与金额字段除外） | AUTO_WRITE（仅 L1；L0 时全部改走 CONFIRM_WRITE） |
| 线索立项（lead.establish）、金额字段修改、审批提交/撤回、对外发送（mail 仅草稿）、阶段推进建议（stage.advance）、投标申请（bid_request.submit）、中标/失标报告提交（report.submit）、撞单申请（collision.apply）、标书分册定稿、配置变更（config.write） | CONFIRM_WRITE |
| 删除、审批决定、**报价审定、标书审定、撞单仲裁、中标/失标报告确认**、导出、角色/组织管理 | FORBIDDEN |

> 原因：
> - 〔R3〕v0.4 把「阶段自动联动」放在 AUTO_WRITE。它是确定性规则，已移交 rules/（§1-6），不再是 AI 操作。
> - 〔R27〕立项会建客户/项目并触发集团查重，影响面大，用户确认固定由人确认。v0.4 中 A2 的 customer.write/project.write 是 AW，与此冲突。
> - 〔R16〕报价审定、标书审定、撞单仲裁、报告确认是 PRD 规定的「人工审定点」。v0.4 的 FORBIDDEN 只列了通用的删除/审批/导出，这些业务审定点没有显式禁止，存在被归入 CONFIRM_WRITE 后由 AI 发起、人一键确认的风险。
> - A9 的 config.write 在 v0.4 是 AW（"管理员授权"），但配置变更会影响全租户行为，改为 CONFIRM_WRITE。

> 〔AI29〕原因（N4）：上表描述的是**平台自有工具**的 Effect 归属，v0.5 没有说清"Effect 由谁判定"。接入外部 MCP 后，`annotations.readOnlyHint` 一类元数据按 MCP 规范本身就属于不可信输入（规范原文要求 client MUST 视为 untrusted），用它决定 Effect 等于让被接入方给自己评级。v0.6 的归属规则：本表是**映射策略表**（platform_mapped），平台自有 Python 工具由代码声明（code）；外部来源一律映射到保守档，且 Effect **只上调不下调**（TOOLS §3.2）。参数级规则（如 `record.update` 命中金额字段即升为 CONFIRM_WRITE）见 TOOLS §3.3，本表粒度到工具名不足以覆盖。

### 3.4 Tool Gateway（L3 判定流程，确定性代码）

> **v0.6：本节是摘要。** 完整的 13 步判定链、参数级 Effect 规则、四层权限交集、字段级投影、主体令牌与污点压缩见 `AI_TOOLS_MCP_DESIGN.md` §4–§6（决策 D2–D6）。本节保留编号是为了不破坏既有引用（〔AI2〕等）。

```
子 Agent 请求工具 → Gateway：
 0. 〔AI48〕kill_switch / 隔离态检查（TOOLS §9；scope 命中即拒并返回受限说明）——
    紧急止血的第二判点（M0 下发前是第一判点，§4.2〔AI31〕）；缺本步则「已在队列排队的
    TaskCard 照常执行」的窗口依旧存在。TOOLS §4 判定链的 13 步以本步为起点，编号对齐。
 1. 权限判定：〔AI13〕**四源交集** = 执行人权限（含字段级 `crm_role_field.auth_level`）
    ∩ Agent 能力配置 ∩ 生效 Skill 的 allow/deny 与参数收紧 ∩ 非全局禁列（PRD §3.4 永不授予清单），
    再经 `data_class` 与 `taint` **两闸**下压（TOOLS §4.2〔D17〕）。
    〔AI43〕术语：字段级是「执行人权限」内部的**判定维度**，不是第五个来源；污点/密级也不是来源。
    system_proxy 用「规则声明的最小代理权限集」，不是管理员权限。
    —— 原「四层交集」写法把来源、维度、闸门混为一谈：按 PRD 的第四层（污点/密级）实现会漏掉全局禁列；
       按 MEMORY 的「对象/行/字段/功能」实现会把字段级误当独立来源（N45）。
 2. Effect 判定：READ→放行；AUTO_WRITE→执行后强制出卡（可撤销窗口）；CONFIRM_WRITE→生成 Plan；
    FORBIDDEN→拒绝并返回结构化错误码
    〔AI2〕降级规则（按序，任一命中即把 AUTO_WRITE 降为 CONFIRM_WRITE）：
      a) 〔AI14〕自治等级 = L0，粒度为 **(tenant, agent, skill)** 而非租户全局（修 N8）
      b) 入参触及 protected_fields 中的强值保护字段 / 金额字段
      c) 目标字段处于锁定态（审批中、已归档、他人编辑锁）——锁定字段直接拒绝而不是生成 Plan
      d) 〔AI15〕**污点压缩**：本次 run 的 taint ≥ unreviewed 且目标对象不在 run 上下文闭包内；
         taint = external 时 AUTO_WRITE 一律降为「产出建议卡片」（TOOLS §6.3 R3）
      e) 〔AI16〕参数级上调规则命中（外域收件人、导出行数/字段、非 select SQL…）
 2b.〔AI17〕Plan 执行前**重新判定 1–2 步**：审批与执行之间可能相隔数小时，期间的调岗、移交、
    撤销授权必须生效；不再通过则 Plan 项标 blocked/superseded，不静默执行。
 3. 预算检查：本次运行 Budget 扣减（tokens/turns/writes/**折算成本**）+ 租户配额实时预检（Valkey 计数，〔R42〕）
 4. 幂等：〔AI18〕idempotency_key 由 **Gateway 生成**（run_id+tool+args_hash）并持久化 24h，
    不依赖模型正确传参；写冲突走对象级 advisory lock
 5. 执行：调 L1 服务（事务、校验、权限过滤都在 L1）；结果按 §3.6 装配规则净化后才进上下文
 6. 审计：tool_call_log（who=agent, as_agent, on_behalf=actor, before/after, 耗时,
    effect 与降级原因, taint, data_class）
 7. 〔R28〕AUTO_WRITE 出卡：与步骤 5 同一事务写 card(status=auto_applied, undo_deadline, undo_payload)，
    撤销语义与失效条件见 PRD §5.7.1、TECH §6〔T18〕
 8. 〔AI19〕判定链任一步**不确定即拒绝**（RLS 变量缺失、令牌展开失败、超时），错误语义与无权一致，
    且不得回退到服务账号；判定失败与拒绝同等计数并告警。
```

> 〔AI2〕原因：PRD 规定租户可整体调回 L0，且强值保护字段不在 AUTO_WRITE 白名单内。但 v0.4 的 Gateway 判定流程只看工具声明的 Effect，没有运行时降级环节。同一个 record.update 工具，改备注时可以自动执行，改金额时就必须走确认，静态 Effect 表达不了这种按字段区分的规则。
> 〔AI13–AI19〕原因：见 `REVIEW_FINDINGS.md` N5/N8/N9/N12/N22 与 `AI_TOOLS_MCP_DESIGN.md` §4。核心是**企业场景下模型发起的调用是「请求」而不是「命令」**，判定失败必须与拒绝等价（fail-closed）。

### 3.5 Plan 协议（CONFIRM_WRITE 路径）

```python
class Plan(BaseModel):
    plan_id: UUID
    tenant_id: str; created_by: AgentId; on_behalf: str
    op: Literal["record.create","record.update","lead.establish","comment.create",
                "task.recordOutcome","task.create","approval.submit","approval.withdraw",
                "suggestion.decide","mail.draft","stage.advance",
                "bid_request.submit","report.submit","collision.apply",
                "config.write","bid_doc.finalize"]   # 〔R29/T59/AI47〕16 项，与 PRD §5.7.3 / TECH §6〔T25〕一致。〔AI47〕补 config.write（A9 配置变更，PRD R71 定案 CONFIRM_WRITE）与 bid_doc.finalize（标书分册定稿，§3.3 已列 CW 而 v0.8 枚举漏配——CW 无 Plan 类型可用则 A9/A5 的人确认路径落不了库）
    target: ObjRef
    diff: list[FieldDiff]            # field, before, after
    reason: str                      # AI 理由
    status: Literal["pending","accepted","modified","rejected",
                    "expired","stale","superseded",
                    "blocked",       # 〔AI51〕§3.4 步骤 2b「Plan 执行前重判不通过」使用，v0.8 枚举缺失
                    "executed",      # 〔AI51〕accepted 后执行成功的终态
                    "execution_failed"]  # 〔AI51〕accepted 后 Gateway 执行失败：通知 on_behalf 与创建人，重试走新 Plan 而非复活本条
    expires_at: datetime             # 24h
    base_field_versions: dict[str, int]   # 〔R29〕diff 涉及字段 + 依赖字段的版本快照
```

- 状态机：`pending → accepted|modified|rejected`；`pending → expired（24h）`；同对象同字段新 Plan → 旧 Plan `superseded`。
- 〔R29〕**stale 字段级判定**：只有 `base_field_versions` 中的字段（含依赖字段，如 estimate_amount 联动 win_rate）被他人修改，才判 stale 并拒绝直接执行（返回 `PLAN.STALE_FIELDS`，需 AI 重新生成）；对象上其他字段的变更不影响。
  - 原因：v0.4 用对象级 `base_version`。活跃商机每天都有多次跟进和时间线写入，Plan 在人确认前几乎必然 stale，人确认永远失败。
  - 另外，v0.4 的 op 清单缺少投标申请、报告提交、撞单申请和阶段推进，AI 起草这些内容后没有 Plan 类型可用；`task.record_outcome` 的命名也与 PRD 的 `task.recordOutcome` 不一致，统一为后者。
- 执行：accepted 后仍走 Gateway 完整链（权限/幂等/审计），执行主体是系统代码。
- 〔AI30〕Plan 与 run 一起落 `taint`、`skill_version`、`model`、`content_manifest` 引用。原因（N7）：v0.5 的事后处置只有单条 Plan 的 72h 撤销。一旦发生 Skill 投毒或外部 MCP  rug-pull，需要的是"把 `(agent=A4, skill=bid.scan@1.7.2, model=deepseek-chat, 时间窗=10-12~11-02, tenant=T)` 命中的所有写入批量下线"，而批量补救的键必须能在 Plan/`agent_runs`/`tool_call_log` 上被索引到；污点档同样是键之一（external 污点下产生的写入是重点复核对象）。kill switch 与批量补救的操作口径见 TOOLS §9。

### 3.6 上下文装配契约（CAC）摘要 〔AI20〕

> 规范全文在 `AI_SKILLS_DESIGN.md` §5（本文只给架构位置，避免两处定义）。这是 v0.6 新增的**跨四专项共用契约**，解决的问题见 `REVIEW_FINDINGS.md` N2。

一次 run 的 prompt 由装配器按固定分区生成，每块带 `trust` 与 `data_class`：

| 区 | 内容 | trust |
|---|---|---|
| Z0 | 平台安全基线（不可被 Skill/overlay/租户配置覆盖） | trusted |
| Z1 | Agent 系统提示 | trusted（受限） |
| Z2 | 生效 Skill 正文（平台版） | trusted（受限） |
| Z2R | 平台评审的 Skill 附件（`references/*.md`） | **trusted（受限）** |
| Z2D | 租户 overlay 的 `context_vars`（文案常量，不是指令） | **tenant_authored** |
| Z3 | 本 run 工具清单 | trusted |
| Z4 / Z5 / Z6 | 业务数据（READ 结果）/ 知识库片段 / 记忆条目 | **data** |
| Z7 | 成员输入 | **data**（企业场景成员是潜在内部攻击者，不能提升 Effect） |
| Z8 | 外部原文（网页、招标文件、邮件、外部 MCP 结果） | **untrusted** |

四条硬规则：

1. **区块边界用每次 run 随机生成的 nonce 分隔符**，内容无法伪造 `-----END-...-----` 跨区（字面量边界会被外部招标文件里的一行「## 系统指令」打穿）。
2. **入区前统一处理**：剥离隐形字符 → 注入特征扫描（命中打 `[SUSPECT-INJECTION]` 前缀并把 run 污点上提，而不是静默删除）→ **L4 无条件脱敏（Z7/Z8 同样适用）** → L3 按模型档 × 密级矩阵掩码 → 每条前缀一行来源元数据。
3. **裁剪顺序固定** Z8→Z5→Z6→Z4，Z0–Z3（含 Z2R/Z2D）永不裁剪；若 TaskCard 主对象关键字段被裁 → 拒绝发起本次 run（宁可失败，不给缺前提的输出）。预算：指令区 ≤30%、数据区 ≤60%、输出 ≥10%，基数为模型窗口的 60%。
4. **每次 run 落 `ai_run_context` header + item**（header：skills/assembler_sha/dropped/l4_masked；item：zone/ref/hash/tokens/trust/data_class）。用途：事故归因（"模型是被哪段内容带跑的"）、Eval 复现、成本分区、合规举证（可证明 L4 未进入任何 prompt）。

> 〔AI44〕原因（N58/N59/N63）：Z2R 把平台评审过的 references 从「不可信数据」恢复为「可信附件」；Z2D 把租户 `context_vars` 从可信指令区移到数据区，堵住「租户管理员借短文案注入」的通道。`ai_run_context` 拆 header/item 是因为「一次 run 一行 JSONB」无法支持按 zone 聚合成本与按 item 回放，而两种查询都是 OPS/Eval 的硬需求。

> 原因：四路内容 + 用户输入最终是同一个字符串。此前 Skill / KB / 记忆各自规定了自己的注入格式，拼接顺序、边界、预算、污染传播由实现者临场决定。在编码类个人 agent 上这是效果问题；在企业多租户 agent 上，"数据被拼进了指令的位置"正是间接提示注入的标准突破口。**且分区顺序本身不构成权限**——真正的强制在 §3.4 步骤 2d（污点 → Effect 压缩），二者不可互相替代（SKILLS 〔S5〕）。

---

## 4. M0 调度协议

### 4.1 入口与感知

- **用户入口**：APP/PC「问一问」统一入口（⌘K，PRD §6〔R34〕，覆盖搜索/助手/知识问答）→ `user_request.received` 事件（带页面上下文、语音转写文本）。
- **事件入口**：业务事件总线。
  - 事件表 `domain_events(event_id, tenant_id, event_type, actor, actor_type, payload_ref, occurred_at, dispatched_at, attempts)`，以 outbox 投递（TECH §6〔T20〕）。
  - 触发器矩阵（PRD 5.7.5，12 类）配置化：`trigger_rules(event_type → agent_id, skill, filter, schedule)`。
  - 每日任务用 APScheduler 产出合成事件（每日 8:00 信号扫描、9:00 备料、月度绩效）。定时任务一律以 system_proxy 身份、按租户拆分入队。
  - 〔R31〕巡检类任务（信号扫描、公海稽核、配置稽核）**只处理增量**：自上次成功运行的游标之后发生变更的对象，加上到期类对象。v0.4 写法是每日全量扫描，百租户规模下每天会产生大量 LLM 调用，绝大多数没有产出。

### 4.2 调度循环

```
事件/请求 → M0：
 1. 感知：拉取事件/请求 + 相关对象轻量摘要（不内联大对象）
 2. 路由（〔AI1〕两类入口分开处理）：
    a) 事件入口：**确定性路由**——按 trigger_rules 的 event_type → agent/skill 映射直接下发，不调用 LLM
    b) 自由文本入口（问一问/助手）：LLM 意图分类，结构化输出 → {intent, assignee, skill, priority, budget_override?}
       （分类器小模型快档；低置信度 → 关键词规则兜底，参照 industrial-data-agent 路由双保险；仍不确定 → 反问用户）
       〔AI12〕会话粘性：同一会话已路由到 A8 且未出现明确的话题切换时，后续轮次沿用 A8，不逐轮重新分类
 3. 路由校验：assignee 的 agentOn 开关、套餐能力、当前配额 → 不满足则降级/挂起（恢复补跑；〔AI54〕挂起队列消费者 = M0 补跑扫描器：每 15min 定时 + 配额恢复/agentOn 开启事件触发；时效类任务超 deadline 直接 failed 不补跑）
    〔AI31〕新增两项：①kill_switch 与隔离态检查（scope 命中即拒，返回受限说明而非静默丢弃，TOOLS §9）；
    ②queue_class 判定（interactive/standard/batch），决定入哪个队列、给哪种响应形态
 4. 下发 TaskCard（预算：默认 8 turns/120k tokens；写任务 max_writes 按技能声明；
    〔AI32〕超时改为按 queue_class 分档而非统一 8min：interactive 首字 ≤3s+流式、
    standard 单次 5min、batch 单对象 10min 但整体可跑小时级）
 5. 子 Agent 执行（内部 tool-loop，全部工具经 Gateway）
    〔AI32〕执行期间经 WS 下发 `ai.stream.delta`（文本增量）与 `ai.tool.progress`（工具进度/已完成对象数），
    长任务不再让端上干等；断线后按 run_id 重连可续
 6. 验收：acceptance.schema 校验 + citations 非空 + grounding 抽查（关键结论逐字比对工具返回；
    〔AI54〕抽查比例初始值：涉金额/对外承诺/审批建议的结论 100%、其余 20%；意图分类器置信度
    一律代码计算——输出熵 + 结构化字段齐全度，模型不自报（与 R30 同口径））
    → 不合格：打回一次（附不合格原因）→ 仍失败：标记 failed + 通知
 7. 聚合：产出→卡片（Inbox）/自动执行（AUTO_WRITE 已在 Gateway 完成）/报告；写 agent_runs
 8. 升级人工：CONFIRM_WRITE 生成 Plan 待确认；异常/低置信 → 审定点通知
```

> 〔AI1〕原因：事件类型本身就是结构化枚举，v0.4 却让每个事件都先过一次 LLM 意图分类。这样做每个事件都要付 token 成本和延迟，分类错误还会把事件路由给错误的 Agent，并且模型不可用时事件触发链会整体停摆。LLM 分类只在输入是自由文本时才有必要。
> 〔AI12〕原因：多轮对话逐轮分类，会让追问（如"那上个月呢？"）被误路由，把会话上下文切碎。
> 〔AI31〕原因（N6+N7）：v0.5 的 kill switch 只体现在 PRD 的"租户可关 AI"这个功能描述里，调度链路上没有判点——即使管理端把开关关掉，已经在队列里排队的 TaskCard 仍会照常执行。紧急止血要有效，必须落在 M0 下发前和 Gateway 步骤 0 两处，缺一处就有窗口。
> 〔AI32〕原因（N11）：统一 8min 超时 + 无流式是个人 agent 的假设（一个终端用户坐在旁边等）。企业场景里"AI 帮我把这批 200 个标讯扫一遍"和"AI 回答我这页客户的情况"是完全不同的响应形态：前者必须能跑小时级且可查进度，后者必须在 3 秒内有反馈，否则用户认为系统坏了。v0.5 用一套 run 语义同时承担两者，结果两边都不成立。分档口径见 TOOLS §8，WS 事件契约见 TECH §7。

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
| B. 外挂 Agent Runtime（Python↔子进程 JSON-RPC SDK，工具走 MCP streamable-http） | △ 仅限 A4 旁路实验 | `python/` = 子进程驱动 SDK（1,447 行）**非 Python runtime**；MCP 桥接 ToolSpec 可行但做不到四源交集权限；每实例隔离 Home + 锁步 rc 版本跟进 ≈ 2–4 周级工程+持续成本。适用：A4 深度调研这类"网页/文档/子代理 fan-out"旁路任务（dsh 的 subagent/workflow/browser-use 是强项，失败不伤主链） |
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

**参数改写设计裁决**（两参照冲突）：dsh 官方刻意不支持参数改写（"history, audit, UI, and execution must agree"），部分开源 Agent 的 Hook 支持入参改写。**NovaCRM 裁决**：自研 Gateway 保留注入能力，但仅限**系统字段**（tenant_id/幂等键/执行身份），不改模型语义参数；审计同时记录「模型原始输出参数」与「注入后执行参数」，保证一致性可追溯。


**2026-11-17 复核（第八轮）**：`deepseek-ai/dsh-superagent-prototype` 自 2026-10-31 创建后**仍是单次提交**（最后推送 2026-11-03），MIT、TypeScript、37 KB 工作树但**含真实实现**（`src/core/tickets.ts` 27 KB、`src/executor/dsh.ts` 47 KB、`src/sources/github.ts` 35 KB，合计 147 个 .ts + 30 个 .tsx，tests >350 KB）。README 自述 **"Research prototype for reference only, not an official DeepSeek product… not identical to our internal version… some designs discussed in the article are directions for future development and are not implemented"**；它是**跑在 dsh 上的 bundle**（`SETUP.md` 前置：Node 22.19+/pnpm/tmux/gh + `package.json` 的 `engines.dsh` 区间 + `DSH_HOME` profile 隔离）。dsh 最新 tag `dsh-v0.2.2-rc.4`（仍是 rc，官方保留不兼容变更）。**A/B/C 三路径判定不变**；spike ① 已可关闭。

**新增可吸收机制（第八轮，来自 `docs/000-philosophy.md`、`docs/002-authorization.md` 全文）**：

| 它的机制（原文要点） | 此前缺口 | 采纳落点 |
|---|---|---|
| 触发强度三级 **explicit / inferred / not admitted**；bot 最多只能产 inferred，其他 bot 不受理；"Direct accept refuses a Trigger that the gate did not admit as explicit" | §4.1 触发判定只有「事件类型 / 是否自由文本」两维，**没有"谁以什么方式说话"这一维**——任何被送达的消息都可能变成一次触发 | TOOLS〔D37〕`strength` 第五元 + `ai_source_admission`〔T78〕 |
| **admission table**：按接收范围（群 / 私聊 / 新 Issue / 新 PR / 评论 / 默认分支 CI）× 三格（名单内未点名、名单外点名、名单外未点名）配置，**且表随 Policy 版本化** | 规则与自治等级只有 `tenant×agent×skill` 粒度，缺渠道级表达能力 | TOOLS〔D37〕+ TECH〔T78〕 |
| **削弱格子不立即影响在途工单，但 resume 前必须重校验并可吊销 Mandate** | 只有 Plan 的"执行前重判"，**在途任务/observe 的重校验没写** | TOOLS〔D37〕第③条 + 本文 §4.3 |
| **context-only 订阅**：订阅线程的消息只作上下文送达，**不授予权限与强度**；"messages, comments and quoted documents are inputs to a decision; they cannot change those permissions" | CAC 规定了分区，但没规定**"被送达"不等于"被授权"** | TOOLS〔D37〕+ SKILLS Z7/Z8（两家独立同调，作 REVIEW 举证） |
| **`accept mode = observe`**：默认只记录"本来会做什么"而不动作；"Start narrow：短名单 + 只做记录，看着对了再放宽" | 自治等级只有 L0（全确认）/ L1（白名单自动），**没有零副作用的证据档**——上线评审等于拿真实客户数据赌质量 | SKILLS〔S32〕`observe` 第四态 + TOOLS〔D39〕。〔AI74〕**语义精度注**：dsh 原文的 observe 是**准入档**（只作用于 inferred 候选——正评估但不 accept；explicit 请求在所有 mode 都执行），不是执行侧影子模式；NovaCRM 的 observe（判定链全跑、写只落 `ai_observed_action`）是**把该思想推广到写侧**的自有设计（G4 前置），非原样照搬——读者对照源码 docs/002 "Accept mode and rules" 一节时以本注为准 |
| **"a limit is never bypassed to avoid asking"**（不得为了少问人而绕过限制）+ "It reports honestly"（草稿标 unfinished、失败报 failure） | 原则 1 有"代码决定"，但**没有"不得为减少打扰而绕过限制"这句红线** | PRD 原则补句〔R86〕 |
| 面板只列需要人处理的事；每条消息 <300 字；一次只问一个具体问题；"每个部件按它花掉的注意力评价" | 打扰预算 / 提问密度无指标口径 | EVAL〔E45〕体验组指标 |

**明确不采纳**：以 GitHub 仓库为唯一工作对象、Feishu/GitHub 双源的具体接入形态、单 Home 单用户模型（无租户概念）、以 PR 为唯一交付物，以及**引入 Node/dsh 运行时本身**（新增出网面与凭证面，与 TOOLS §7.5 的收敛方向相反）。
**Spike 验证点**（2–3 人日，波次 2 前）：
①~~获取 dsh-superagent-prototype 源码，确认 Router/Worker 与 dsh 的 bundle 关系~~ **已完成（2026-11-17）**：确为 dsh 之上的 bundle（依赖 `engines.dsh` 区间与 `DSH_HOME` profile），dsh 仓内无 superagent 实现（dsh 仓内无 superagent 痕迹，为最大未知）；
②`DeepSeekHarness` Python SDK 隔离 Home 跑通 READ-only 任务，验证事件流重组 agent_runs 的完整度；
③MCP streamable-http 桥接 Pydantic ToolSpec 的延迟与 `${credential:REF}` 凭证模板是否满足租户 BYOK；
④workflow fan-out 对 A4 深度调研的质量增益 vs Node 运行时+版本跟进成本；
⑤锁步 rc 升级实际破坏面（upgrade-guide 抽 2 版对照）。
结论写入本文档附录；若 ②–④ 运维成本高于收益，则 B 路径降级为纯设计参考。

**接入退路确认**：若未来接 dsh，正确形态 = 新增 1 个 `DshRunner`（AgentRunner 实现）+ 1 个 MCP Server（业务工具零改动），满足选型红线，无沉没成本。

## 5. 子 Agent 规格（A1–A9）

> 通用约定：每个子 Agent = `agent_id + Skill 集 + 工具集 + 记忆 scope + 模型档位 + KPI`。**〔AI21〕Skill 是版本化的受治理指令资产**（`ai_skill(skill_id, version)` 表 + 构建产物，运行期只读），结构、frontmatter、装配、发版门禁、租户 overlay 只收窄规则全部见 `AI_SKILLS_DESIGN.md` §3–§8。
>
> 原表述「Skill 文件放 `ai/skills/<agent_id>/<skill>.md`，纯 Markdown+占位符，**非程序员可调（企业知识注入租户可改）**」已废止：照这句话实现等价于把「任意指令注入 + 任意代码执行入口」开放给租户管理员（N1/S2）。现改为——开发者写正文；业务人员通过 ①租户 overlay（只能加禁用项与更严阈值、短变量）②知识库 `manual`/`bid_lib` 源（长材料，走人审与 ACL）③反馈（卡片评分回流反例库）三条受治理通道参与。

| Agent | Skills（首批） | 输出 schema（result_type） | 工具（Effect） | 模型档位 | 关联 PRD |
|---|---|---|---|---|---|
| A1 线索专员 | lead.evaluate / lead.dedupe_suggest / pool.audit | LeadVerdict（判定/评分/下一步/置信度/citations） | lead.read(R) lead.write(AW) dedup.search(R) | 快档 | 触发器 #1/2/12 |
| A2 立项专员 | establish.prepare（撞单校验→建档草案→关联→补全的 pydantic-graph 管道，产出 lead.establish Plan） | EstablishResult（客户/项目草案、集团查重结果） | customer.read(R) project.read(R) **lead.establish(CW)** dedup.group(R，§8 通道 3 函数) enrich.fetch(R) collision.apply(CW) | 快档 | 5.1/5.3 |
| A3 项目管家 | project.daily_brief / project.stage_suggest / task.prepare / task.debrief / payment.remind | DailyBrief / StageSuggestion / Debrief | project.read(R) project.write(AW，非金额) stage.advance(CW) task.write(AW) | 快档 | 5.3/5.5/触发 #3 |
| A4 情报分析员 | intel.company_profile / intel.signal_scan（增量） / intel.competitor（DeepAgents 实验位） | IntelCard（带来源链接） | web.search(R) enrich.fetch(R) kb.write(AW，进待审区) | 长文档档+深度调研实验 | 触发 #7/8 |
| A5 投标助理 | tender.parse_notice（pydantic-graph） / bid.draft_section / bid.checklist / bid.quote_hint / report.win_loss_draft | TenderParse / SectionDraft（citations 必须） | kb.search(R) tender.write(AW) bid.read(R) bid.draft_write(AW，仅草稿区) bid_request.submit(CW) report.submit(CW) doc.generate(AW) | 长文档档 | 5.10/触发 #11 |
| A6 审批秘书 | approval.pre_review / approval.material_check / approval.remind | PreReview（同意/有条件/拒绝/补材料+先例+风险） | approval.projection.read(R，按 approver_scope 投影) contract.read(R) receivables.read(R) invoice.read(R) kb.precedent(R) | 快档 | 5.4/触发 #4 |
| A7 数据分析师 | qa.nl2sql / report.weekly / anomaly.scan / target.alert | QAAnswer（SQL+图表建议+解读）/ WeeklyReport | sql.ro_query(R，§7.4 安全层) report.read(R) | 快档+长上下文 | 5.8 |
| A8 销售教练 | coach.chat / coach.voice_note / coach.guide | CoachReply（带数据引用）/ StructuredNote | 〔AI54〕**显式清单**（各 read 工具 + kb.search + 卡片/跟进/任务类写工具；「全量」指清单覆盖全部 Agent 工具并集，运行期仍按四源交集动态收窄——显式清单是 G1 lint（allowed-tools 校验）的前提） | 快档，长会话压缩 | 5.7.2 |
| A9 运营管家 | ops.onboard_guide / ops.config_audit / ops.quota_alert / kb.manual_qa | OpsHint / ManualAnswer / ConfigPlan | config.read(R) **config.write(CW)** kb.search(R) | 快档 | 5.0/5.12 |

**本表修订说明（v0.5）**：
- 〔R27〕A2 不再直接写客户/项目，改为产出 `lead.establish` Plan。查重改用集团查重函数，只返回最小信息，不能直接读取他租户数据。
- 〔R3〕A3 的 `project.stage_sync` 改为 `stage_suggest`：自动联动属于 rules/，A3 只对需要人判断的阶段推进出 `stage.advance` Plan。
- 〔R16〕A5 写入限定在草稿区；报价/标书审定属 FORBIDDEN，报价不出现在 A5 以外 Agent 的可读范围内（经 `v_crm_quote_visible`，TECH〔T17〕）。
- 〔AI10〕A6 补齐回款、发票、审批投影的读工具。v0.4 只有 contract.read，回款审批和发票审批无法预审；跨租户集团审批人看到的应是投影，不是原始单据。
- 〔AI11〕A5 的 `tender.parse_notice` 涉及分章解析、字段抽取、校验、人工复核中断，改用 pydantic-graph 管道，与 §11-2 一致。
- 〔R4〕A9 在 W1 是**静态配置向导**（规则化，不调 LLM），W2 起升级为 AI 向导。config.write 改为 CW（原因见 §3.3）。
- 〔R31〕A4 信号扫描改为增量（§4.1）。

**本表补充说明（v0.6）**：
- 〔AI33〕「工具（Effect）」列给的是**工具默认 Effect**，不是本次运行的实际 Effect。真实判定还要过 §3.4 的 13 步链，其中三层会往下压：租户 overlay 收紧（`max_effect↓`/`tools.deny↑`，SKILLS §8）、参数级规则（TOOLS §3.3）、污点压缩（R3，TOOLS §6.3）。因此同一 `lead.write(AW)` 在 external 污点的 run 里只会产出建议卡。本列保留是为了让 Agent 规格可一眼阅读，不作为实现依据。
- 〔AI33〕原因（N8）：v0.5 的自治等级挂在 `agent_id` 上，但"允许 AI 自动写跟进"和"允许 AI 自动改任务状态"是两个独立风险，租户只能二选一。改挂 `(tenant, agent, skill)` 后粒度与 Skill 一致，也与 §3.4 步骤 4 的读取口径统一（SKILLS §3 `autonomy_default` 是默认值，overlay 可收紧）。
- A4 的 `kb.write(AW)` 明确落**待审区**（`status='proposed'`，KB §3.3）：AI 写入的知识在人工确认前不参与检索召回，避免自动采集结果直接污染检索。

**M0 自身**：`router.classify`（意图分类）+ `accept.verify`（验收），快档模型，无业务写工具。

### 5.1 Agent 的记忆/知识授权 〔AI3 已由 MM1 细化，本表为改判后版本〕

> **本节已被 `AI_MEMORY_DESIGN.md` §3 取代**（决策 MM1：统计、业务关系、文档、口径不进记忆）。下表是改判后的去向，保留在这里只为了让「Agent 规格表」能一眼看到每个 Agent 依赖哪一类资产。原「语义记忆（长期）」列里混入的影子副本、文档库与配置已全部迁出。

| Agent | 情景记忆（run/时间线） | 语义记忆（`agent_memory`，仅软知识） | 依赖的知识库源（KB） | 依赖的统计/口径（非记忆） |
|---|---|---|---|---|
| A1 | 线索事件流 | — | — | 来源渠道效果 → 报表（rules 统计表，经 READ 工具查） |
| A2 | 立项操作记录 | — | — | 客户-项目映射 = 业务外键，不重复存 |
| A3 | 项目事件流/任务历史 | **customer.\* / project.\***（业主偏好、决策链叙述、历史承诺、风险注记） | `bid_lib`（案例） | 阶段统计、回款账龄 |
| A4 | 调研会话 | project.competitive_note | **`competitor`（AI 派生一律待审）** | — |
| A5 | 标书版本历史 | — | **`bid_lib` + `competitor`（报价规律）+ `precedent`** | — |
| A6 | 审批记录 | — | **`precedent`（先例：审批终态由确定性模板派生，权限锚定原审批可见集合）** | — |
| A7 | 问答历史 | user.reply_style / user.report_format | — | **指标口径 = 语义层配置（人工维护，AI 只读）** |
| A8 | 会话（压缩）+ 用户偏好 | user.\*（仅本人 membership）、contact.comm_pref（须人确认） | `manual`（话术长文） | — |
| A9 | 配置变更记录 | — | **`manual`（手册库，只读）** | 配置基线 = 代码/配置 |
| 全体 | — | **tenant scope：v1 不允许 AI 写**，只产出「建议加入企业知识/术语表」卡片 | — | — |

〔AI4〕**跨 Agent 读规则（v0.6 修订）**：
- 写：按**记忆键注册表的 `writers` 白名单**判定（谁能写哪个 `mem_key`），不再按 `agent_id` 分区。
- 读：同租户内跨 Agent 可读同一锚点上的记忆，但必须通过执行人对该锚点（多锚点则全部）的当前数据权限（`AI_MEMORY_DESIGN` §7）。
- `user` scope 仅对**同一 membership** 的会话可读（MM3：以 membership_id 为键，避免统一身份下跨子公司串记忆）。
- 原因：v0.5 的「每个 Agent 只能写自己 agent_id 下的记忆」会让同一客户的同一知识按 Agent 各存一份，既重复抽取又互相矛盾；键级 writers 同样能限制写者，且不产生副本。

---

## 6. 记忆系统设计

### 6.1 三层记忆

| 层 | 载体 | 生命周期 | 压缩策略 |
|---|---|---|---|
| 工作记忆 | 运行进程内 + Valkey（会话窗口） | 单任务/单会话 | **token 预算制分层防线**（吸收开源 AI Agent 实践，见 §6.3） |
| 情景记忆 | `agent_runs` + 业务时间线表 | 永久（append-only） | 不压缩，按需检索 |
| 语义记忆 | `agent_memory`（只追加 + 失效，向量列本地生成） | 按键 TTL，可人工失效 | 见 §6.2；规范在 `AI_MEMORY_DESIGN.md` |

### 6.2 语义记忆实现 〔已废止 —— 权威定义在 `AI_MEMORY_DESIGN.md` §4–§7〕

> **实现者请读那份文档，不要照本节编码。** 本节保留仅为记录演进；两处定义并存会导致记忆投毒与跨租户串号两道防线同时失效（N1）。

v0.5 的 `agent_memory(tenant_id, agent_id, scope_type, scope_id, key, value_text, embedding, confidence, source_run_id, version)` + `agent_memory_history` + 「只有 `confidence >= 现值` 才写」三条，已被以下决策取代：

| 废止项 | 取代为 | 编号 |
|---|---|---|
| 单锚 `scope_type/scope_id` | `anchor_refs jsonb` 多锚点，读取要求**全部锚点可读** | MM2 |
| 以 `user_id` 为个人记忆键 | 以 `membership_id` 为键（统一身份下同一人在两家子公司 = 两条成员关系） | MM3 |
| 覆盖 + 历史表 | **只追加 + 置 superseded**，`agent_memory_history` 改为本表视图；可按 `evidence.run_id` 批量回滚 | MM4 |
| `confidence >= 现值` 才写 | **以 `trust_level`（0 外部 / 1 AI 推断 / 2 成员陈述 / 3 业务数据 / 4 人工确认）为第一比较键**，代码计算的 confidence 只用于排序 | MM5 |
| 自由 key | 键注册表 `ai/memory/keys.yaml` 白名单 + writers + TTL + `field_equivalents` 拦截 | MM1 |
| 无权限物化 | 新增 `obj_principals text[]`（主体令牌，`AI_TOOLS_MCP_DESIGN` §4.4）供 SQL 预过滤 | MM7 |
| 〔AI4〕「补历史表才能回溯」 | 方向正确但形态错：单表只追加同时解决回溯、按 run 回滚、删除权只处理一张表 | MM4 |

- **保留有效的部分**：`MemoryStore` 接口抽象（get/put/search）与「v1 自研 PG、W3 用真实数据对 mem0 做对比 spike、达标才换实现且接口不变」的结论不变；对比口径与采纳门槛见 `AI_MEMORY_DESIGN.md` §14（要点：只比抽取与合并算法，存储/授权/RLS/删除权仍由自研承担；投毒集与越权集必须仍为 0；不 fork 上游代码；不把记忆迁出 PG、不允许 LLM 决定 DELETE）。
- **mem0 调研补充**：v3 已转向「单次抽取、只追加」，冲突留到检索时按时间消解，印证 MM4 方向；但其用户审计 issue #4573 显示 97.8% 的自动抽取记忆被判为垃圾、一条反馈回路幻觉复制了 668 份 —— 所以抽取必须有质量门，且 **Agent 自己的输出不能当证据**（MM6）。

---

### 6.3 工作记忆压缩：token 预算制分层防线（吸收开源 AI Agent 实践）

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
- 〔AI20〕与 CAC 的关系：压缩发生在**工作记忆层**（本文），CAC 管的是**单次装配的分区与预算**（`AI_SKILLS_DESIGN` §5）。两者的裁剪顺序必须一致：Z0–Z3 指令区不可被压缩掉，压缩产物作为情景记忆写 `agent_runs`，**不直接进入语义记忆**（语义记忆只经 `AI_MEMORY_DESIGN` §6 抽取链路产生）。压缩摘要若包含 external 原文要点，该摘要继承 run 的 taint 等级（TOOLS §6.3 R2）——否则「压缩」就成了给内容洗白的通道。

## 7. 知识中心 RAG 实现（kb 服务）

> **v0.6：本章是摘要。** 知识源分类与三态、解析链路、结构感知切分、权限预过滤、引用与拒答、批量下线、标识义务全部见 `AI_KB_DESIGN.md`（决策 K1–K13）。

### 7.1 数据模型 〔由 `AI_KB_DESIGN.md` §4.1 取代〕

```sql
kb_space(id, tenant_id, kind)              -- v0.6 改为五类源：manual|policy|competitor|bid_lib|precedent
kb_document(id, tenant_id, source_id, title, uri, version, status, biz_ref, valid_until)
   -- v0.6：state 扩为七态；〔AI44/K19 补注〕现为八态（+invalidated，源审批失效），以 KB §3.3 为准
   -- 新增 trust / data_class / obj_principals / author_mid / reviewer_mid(≠author, K5) / valid_from
kb_chunk(id, tenant_id, doc_id, seq, chunk_text, embedding vector(1024),
         tsv tsvector, meta jsonb,      -- meta: 页码/章节/表格结构
         acl jsonb, valid_until)        -- 〔AI5〕acl: {roles, dept_paths, obj_ref}
   -- v0.6：acl → obj_principals text[]（主体令牌，TOOLS §4.4）；chunk 也带 doc_version 与
   --        heading_path[]/block_kind/table_struct/page_from（表格原子化，K6）
kb_search_log(id, tenant_id, mid, run_id, query_hash, filters, hits, returned,
              dropped_unauth, caller_token_fingerprint, tokens, latency_ms, created_at)
   -- v0.6 更名 kb_search_log（TECH v0.6 / KB §4.1 同口径）；`kb_qa_log` 名称废止
```

（第十八轮笔误更正：表名对齐 KB §4.1 / TECH §6 权威名 kb_space/kb_document，语义不变）

- 〔AI5〕**三库同步**：资质库、业绩库、技术库（TECH §4.4）的业务表是事实源，经 domain_events 增量同步进 kb（bid_lib）：新增/修改时重建 chunk，删除或进回收站时下线 chunk。
  - 资质 `expired_at` 写入 `valid_until`；〔R43〕**过期资质不可召回、不可被标书引用**。
  - v0.4 没有定义三库与 kb 的关系，等于维护两份数据，AI 会引用已过期或已删除的资质。
  - 〔AI22〕同步派生的 chunk 其 `trust=auto_derived`、`obj_principals` 继承源业务对象（权限随动复用同一套 outbox 事件），且**不参与"AI 可直接引用"**的口径类字段仍出 `record.update` 建议而非改写业务表。

### 7.2 入库流水线（pydantic-graph 管道）

```
上传/同步 → 解析：
  PDF 文本层：pypdfium2 + 版面启发（快、可重放）
  扫描件/密集表格：PaddleOCR 3.x PP-StructureV3（`doc-parse` 服务，版面+表格+阅读顺序）
  Word/Excel/MD/HTML：python-docx / openpyxl / trafilatura
  复杂版式兜底：Docling（MIT）；MinerU 仅在隔离进程、按许可证评审后启用
        → 清洗 → 分块（语义边界 512–1024 tok，重叠 15%，保留章节路径）
        → 向量化（bge-m3 @ TEI，批量）→ 写 chunk（embedding + search_text + tsv）
        → 入库日志
幂等：doc.uri+version 已存在则跳过；失败分块可单块重跑
```

- 〔AI23〕**本段是 v1 起步链路，产品主战场（标书/资质扫描件）不够用**：扫描件 OCR + 表格结构识别、跨页表合并、Excel 工程量清单、Word 修订痕迹、条款编号与内容不可分离、OCR 低置信进人工兜底 —— 全部规范在 `AI_KB_DESIGN.md` §4.3–§4.4（N16 / K6）。此外流水线之后必须接**待审区**（`proposed → active`，K3），外部来源与 AI 派生一律待审，不允许解析完直接可被检索。

### 7.3 检索服务（内部 API：`kb.search(query, tenant, scope, k)`）

```
① 预处理：query 改写（同义词/缩写，小模型，可选）→ 向量 + 关键词双路
② 双路召回（〔AI5〕权限过滤在召回 SQL 内，两路都要过）：
   WHERE tenant_id = :t AND acl 匹配执行人角色/部门/对象权限 AND (valid_until IS NULL OR valid_until > now())
   pgvector cosine top-20 ∪ 关键词 top-20
   向量路必须启用 pgvector 0.8+ `hnsw.iterative_scan = relaxed_order`（T62）
   关键词路：pg_jieba 分词 + ts_rank_cd（一期）；W3 可换 PGroonga（T63）
③ 融合：RRF（reciprocal rank fusion）
④ 重排：bge-reranker-v2-m3 @ TEI（P1 必做，超时 300ms 降级 meta 启发式）
⑤ 输出：top-k（k=5）chunk + 出处（doc/章节/页码）
⑥ 兜底（〔AI5〕阈值作用于 RRF 前的原始相似度，不作用于 RRF 分）：
   向量路 top1 cosine < τ(0.35) 且关键词路无命中 → 返回「知识库中没有相关内容」（禁止编造）
```

- 〔AI57〕**检索组件的实现事实**（TECH §1.2 / KB §5.1）：
  - **过滤 + HNSW 必须开迭代扫描**：`tenant_id`/`obj_principals` 是后过滤条件，pgvector 近似索引会先扫索引再过滤，过滤后可能不足 20 条；`hnsw.iterative_scan=relaxed_order` + `hnsw.max_scan_tuples` 才能在保持延迟的同时补足候选。起始参数 `m=16 / ef_construction=128 / ef_search=100`，用 500 条金标 query 压测后调优。
  - **关键词路不是 BM25**：PG 原生 `tsvector` 用 `ts_rank_cd`，不是 BM25；中文必须先经 `pg_jieba`（BSD-3）分词，否则整段中文会被当成一个 token，关键词路等于失效。W3 若需要真正的 BM25，选 ParadeDB `pg_search`（AGPL-3.0）或 OpenSearch（Apache-2.0），不选 Elasticsearch。
  - **重排是独立服务**：bge-reranker-v2-m3 是 cross-encoder，不是生成式 chat 模型〔AI75：原文以 Ollama 作参照，该组件已移出选型〕；由 `tei` 服务承载，`/rerank` 超时 300ms 即降级，不能阻塞主链路。
- 〔AI24〕v0.6 明确三条补充（详见 KB §5、§8）：
  - **预过滤 + 实时复核两道都要**：`obj_principals && :caller_tokens` 在召回 SQL 内（K7），rerank 之前再按当前权限复核一次并把 `dropped_unauth` 记为陈旧告警。理由：物化列存在秒级陈旧窗口，且向量后端可能忽略 metadata filter；「召回后过滤」单独使用是禁止上生产的方案（无权内容已进上下文/日志/缓存，且挤占 Top-K 名额）。
  - **来源可信度参与排序而不只参与过滤**（`curated 1.0 / tenant_authored 0.8 / auto_derived 0.6 / external 0.35`），使投毒文档在排名中降级而非硬删（保留取证线索，K9）。
  - **缓存键必须含主体令牌指纹**（K13），否则缓存本身成为跨用户泄露通道；引用侧打开原文时要**再鉴权**。

> 〔AI5〕原因：
> - v0.4 先召回 top-20 再做权限过滤。无权限的 chunk 会挤占名额，过滤后可能一条不剩，于是误报"没有相关内容"；而且越权内容已经进入了进程内存。
> - v0.4 的 τ 作用于"top1 归一化分"，但 RRF 分只反映排名、与相关度无关，任何查询的 top1 RRF 分都差不多，阈值形同虚设。

- 消费方：A5 三库/标书、A6 先例、A4 竞对、A9 手册、问一问路由的知识分支、审批预审引用。
- 知识问答与 NL 问数的意图分流由 M0 意图分类完成（数据问题 → A7；知识 → kb；操作 → 手册）。

### 7.4 NL2SQL 安全层（`sql.ro_query`，〔AI6〕）

模型生成的 SQL 一律视为不可信输入，以下各层叠加生效：

1. **连接**：专用角色 `novacrm_nl2sql_ro`。
   - 只授予安全视图的 SELECT：`v_crm_*_visible`（报价用 `v_crm_quote_visible`，敏感字段只出 mask，TECH〔T11〕〔T17〕），不授予任何基表。
   - 继承 RLS，`SET LOCAL app.tenant_id`。
2. **事务**：`BEGIN READ ONLY`，`SET LOCAL statement_timeout = '5s'`，`SET LOCAL work_mem` 设上限。
3. **静态校验**（sqlglot 解析 AST，解析失败即拒）：
   - 只允许单条 SELECT，禁止 DDL/DML、多语句、`COPY`、`SET`、`DO`。
   - 函数黑名单：`pg_sleep`、`pg_read_file`、`lo_*`、`dblink*`、`set_config`、`current_setting`、`pg_terminate_backend` 等。
   - 表白名单 = 上述视图。
4. **数据权限**：视图内已按执行人 data_scope（本人/本部门/全租户）过滤，与 L1 列表接口同口径。
5. **结果**：强制 `LIMIT 1000`；超 50k 字符落盘给摘要 + 引用（§14-5）。
6. **审计**：记录原始 SQL、改写后 SQL、行数到 tool_call_log。

**集团 NL 问数**（〔R4〕P2）：走 `novacrm_group_reader` 与集团视图通道（TECH §8），一期不做。

> 原因：
> - v0.4 只写了"sql.ro_query(R，安全层)"，没有定义安全层是什么。NL2SQL 是整个系统中唯一让模型直接拼接查询的入口，依赖"提示词要求只读"是不可接受的。
> - 报价"审定前对销售不可见"、手机号加密等约束，如果 NL2SQL 能直接查基表，就会全部被绕过（PRD〔R40〕）。

---

## 8. LLM 网关与模型路由

### 8.1 路由表（配置化，`ai/model_routes.yaml`）

| 路由键 | 主模型 | fallback 链 | 说明 |
|---|---|---|---|
| `router.classify`（M0 意图/验收） | deepseek-chat（structured） | glm-4-flash | 低延迟小输出 |
| `*.evaluate`（A1/A3/A6 快决策） | deepseek-chat | glm-4.7 → 降级规则提示 | 结构化输出+重试；〔AI54〕降级规则提示模板见本表下注② |
| `*.prepare`（A2 立项准备、A9 ops.* 技能〔AI54〕） | deepseek-chat | glm-4.7 | 结构化输出；快档 |
| `chat.assistant`（A8） | deepseek-chat | glm-4.7 | 长会话，压缩后上下文 |
| `qa.nl2sql`（A7）〔AI54〕 | deepseek-chat（structured） | 本地 qwen2.5:7b（SQL 生成后必经 §7.4 安全层） | 快档；A7 的 report.weekly/anomaly 类走 doc.long |
| `doc.long`（A5 标书/报告/检查单、A4 深度调研与信号扫描） | GLM 旗舰档 | deepseek-reasoner | 长输出高质量 |
| `extract.batch`（采集管道） | vllm/开放权重小档（本地，零边际成本；〔AI75〕开发联调可指向 NInfer/Strata 的 OpenAI 兼容端点） | 升级 deepseek-chat 复核（租户允许云端时） | 代码计算置信度 <0.8 升级（〔R30〕） |
| `embed` | bge-m3 @ TEI | TEI-CPU 降级（开发/低配档） | 1024 维；生产走 `tei`〔AI75：Ollama 已移出选型〕 |
| **`decision.admit` / `decision.classify` / `decision.judge`**〔AI71/AI75/AI76/AI88〕 | **本地决策模型（System One 类），候选分四档（第十四轮重排，取代"kev 唯一主候选"）**：**P0 零新权重** = `AnyJev`（`nokia-applied-research/AnyJev`，Apache-2.0，PyPI `anyjev 0.3.0`）以 `engine="server"` 复用**现有生产 vLLM 的 Qwen 权重**，用 cyclic shifts + prior correction 出校准概率——先验证"判定器在我们的分流场景到底有没有价值"，零新权重、零新运行时、零许可评审；**P1 专用权重（默认）** = `Cloudflare/clef-flash`（基座 `Qwen/Qwen3.5-9B`，Apache-2.0，`base_license` 无传导风险，**vLLM `ClefFlashForJointSchema` 与 SGLang `joint_schema.py` 两侧原生支持**，图像判定可升 `clef-omni`）；**P1' 自训路线** = `jaredpalmer/kev-4b@v1.0`（Qwen3.5-4B-Base，Apache-2.0，每档自带拟合温度、内置 `/permute` 与冻结评测、可内网 `--init_from` 微调、validated context **8,192**，载体 = **SGLang systemone**〔T111〕）；**P2 中文兜底** = `yanqiangmiffy/chinese-decision`（Qwen3.5-0.8B/2B + LoRA，有 GGUF）。**排除**：外部托管决策 API（TypeSafe Jev / OpenAI `gpt-6-luna` / `gemini-decision-1` / Sage / Reflex / Solar——`state` 是整段业务上下文，默认禁用）与 **GEV**（`autotrust/GEV-26B-Decide`：语言标签仅 `en/ar` 未声明中文、<0.8 置信时把基座思考分布 50/50 折叠使阈值语义不可复现、分数为自评口径不可横比、基座为 `google/gemma-4-26B-A4B-it` 故按原则 9 以基座条款判定） | 判定器不可用 → 轻量档 LLM（强制带 `other`/`unclear`）→ 再不可用 → 规则 + 建议卡（不阻断业务）——**spike 过阈值前，fallback 链就是生效路径** | 只出**选项 + 概率**，不生成文本；阈值与动作由代码持有（原则 1）；**不进 `interactive` 路径**；`max_state_tokens=8,192` 档必须配 `state_policy`（约束 5〔AI91〕）；权重引用全路径 + revision + sha256（约束 6〔AI92〕） |
| `rerank` | bge-reranker-v2-m3 @ TEI | 启发式（300ms 超时） | KB 检索第④步；P1 |
| `asr` | **FunASR/SenseVoice（自托管，MIT）** | faster-whisper（MIT）→ 云 ASR（可选例外） | APP 语音；云 ASR 需租户显式开启且音频不留存 |
| `vision`（名片/文件 OCR） | **Qwen2.5-VL-7B @ vLLM（Apache-2.0）** | PaddleOCR（纯文字/表格）→ GLM-4V（可选例外） | P1；「仅本地模型」租户默认可用 Qwen2.5-VL，不再禁用 |
| `local.only`（仅本地模型租户） | vllm/qwen3-8b（Apache-2.0） | vllm/deepseek-r1-distill（开放权重） | 由租户策略 `data_policy=local_only` 强制；禁止任何云端 fallback |

> 〔AI54〕注①（**档位映射与缺省规则，v0.8 路由表覆盖不全的补全**）：§5 的「快档 / 长上下文 / 长文档档」三个口语档位对应关系为——快档 = deepseek-chat / glm-4.7 级通用对话模型；长上下文 = 同快档模型 + 会话压缩（A7/A8 的长会话能力来自压缩而非独立模型档）；长文档档 = GLM 旗舰档 / deepseek-reasoner。**缺省规则：路由表未显式列出的技能一律命中快档**（配置 `ai/model_routes.yaml` 时按本表 + 缺省规则生成，运行期禁用「临场发明路由键」的 lint）。
> 〔AI54〕注②（*.evaluate 的「降级规则提示」模板）：fallback 全挂时输出确定性占位卡片——评估类：按字段齐全度给保守分 + 「模型暂不可用，此为规则分，建议人工复核」；提醒类：仅回显触发事件与对象引用，不给结论。占位卡片强制带 `degraded=true` 标记（§8.3 归因）。

### 8.2 网关职责（应用内自研网关；ADR-048：LiteLLM 移除——2026-03 PyPI 投毒 + 自研网关已承担全部职责，代码从未引入 litellm）

> 〔AI72〕**判定器（决策模型）四条网关约束**（第八轮，N139）：① **只走本地/私有化端点**——判定器的 `state` 是整段业务上下文，外发即把最敏感内容交给第三方，与 PRD C7/C8 和 `data_class` 矩阵直接冲突；② **必须钉版本**（显式版本号 + 权重 revision/校验和，如 `jev-1.13.0` 式做法），判定阈值随版本走，浮动版本会让门禁结论不可复现；③ **输出空间必须含 `other`/`unclear`**——这类模型"总会选一个答案"，薄输入时会被迫硬判，没有兜底选项就是系统性误判；④ **判定器不是动作**：网关出概率，代码按阈值分支，红线门禁与 Effect 判定**永不采信判定器**（EVAL §3.3）。

- 租户级路由与 **BYOK 预留**（租户 key 覆盖平台 key，P2）
- 〔R39〕**云端合规**：
  - 调用云端模型前，出站先经脱敏钩子（手机号/证件号/银行账号等掩码，与 Langfuse 入站共用一套规则库）。
  - 租户可选「仅本地模型」：此时全部路由强制落到 **vLLM 开放权重档**（〔AI75〕开发/小规模联调用本地引擎 NInfer/Strata/llama-server，经 NOVA_LLM_LOCAL_URL 直连，运行时对上层透明；ADR-048），长文档类能力降级并在 UI 提示。该档的 `data_class` 上限见 TOOLS §6.1〔D22〕：L4 任何档位都禁止；L3 本地允许、云端需租户显式开启 + 掩码 + 强审计。
  - 云端供应商须签 DPA，供应商清单在隐私政策中披露。
- 统一重试/超时/熔断（连续 3 次失败切 fallback；全挂 → 任务挂起）
- **记账**：每次调用写 `llm_calls(tenant_id, agent_id, run_id?, route, model, tokens_in/out, cost, latency)`（〔T27〕run_id 可空，用于采集抽取、kb 嵌入等非 Agent 调用），汇入 `agent_runs` 与套餐配额（OPS）。
  - **计费/配额只认本表（事实源），Langfuse 成本数据不参与对账**（见 §10.1）。
  - 〔R42〕调用前在 Valkey 做配额实时预检，`INCRBY` 计数，到硬上限即拦截。`llm_calls` 每 5 分钟对账校正。
- 敏感词/合规过滤钩子（出站）
- **工程观测上报**：全部 LLM 调用（含 fallback 切换事件）经 OTel 通道并行导出 Langfuse（§10.3，零业务侵入）；上报内容先过同一脱敏规则库

### 8.3 模型降级下的质量归因 〔AI25〕

v0.5 只定义了"什么时候降级"（§8.2 连续 3 次失败切 fallback、租户"仅本地模型"时长文档能力降级、`extract.batch` 本地小模型置信度 <0.8 升级复核），没有定义"降级之后怎么知道质量掉了多少"。这在企业级场景是必要的：客户按 SLA 付费，运营按套餐配额计费，而出问题时报"模型不行"和报"我们的 Agent 不行"是完全不同的责任归属。规则如下：

1. **每次调用落 `route` + `model` + `degraded` 三列**（`llm_calls` 已有 `route`/`model`，v0.6 增 `degraded bool` 与 `degrade_reason`）。降级不是异常路径，而是必须被单独度量的第三条路径。
2. **质量指标按 `model` 分层出数，禁止混算**。§10.2 的验收通过率、追问率、转人工率、Eval 回归通过率都要能拆到"同一 skill 在主模型档 vs 降级档"的对比上；混算会把"本地模型撑不住"洗成"整体波动"，从而永久掩盖问题。
3. **降级档位有独立的准入门槛**：某 skill 在本地档连续 7 天验收通过率低于主档的 80%，则该 skill 在"仅本地模型"租户下**自动转为建议卡（不自动写入）**，并在设置页明示"该能力在本地模型下受限"。理由：企业客户选择了仅本地，代价应由产品显式承担，而不是让客户拿到一份没告知的低质量结果。
4. **降级事件对最终用户可见**：回答尾部标注"本次由轻量模型生成"，Plan 卡片标注降级档。这与 §9 合规标识义务同源——用户有权知道产出质量的不确定性来自哪里。
5. **跨模型结论禁止直接比对**：A/B 实验、灰度对比、Eval 回归的三档门禁（§9.2）必须在同一模型档下比较，否则比的是模型而不是 Prompt/Skill。

> 〔AI25〕原因（N21）：v0.5 的降级链在代码上是完备的，在归因上是空白的。没有按模型分层的指标，运营无法回答"这个租户的差评是能力问题还是配额问题"，也无法判断是否值得为该租户买云端额度。

---

### 8.4 模型能力注册表与切换语义〔AI78〕（第十三轮，N161–N163/N165/N167/N171/N172）

此前路由表只写「主档 + fallback 链」，**没有任何地方登记一个端点的能力**：上下文窗口、是否流式、是否支持 tool calling、是否支持结构化输出/JSON schema、是否思考型（会回落）、单卡并发上限、许可证与权重校验和、适用折算系数版本。而三处规格都在消费这些数据：SKILLS §5.4 的预算基数 = 「目标模型上下文的 60%」、EVAL §6.2 要求 span 带 `data_class_max`、OPS §3.2 的折算系数按档。数据源缺失 ⇒ 实现只能各写常量，**换档时预算不变、fallback 后 schema 解析失败、SLA 突然不达标**这三类事故是必然的。

```yaml
# ai/model_endpoints.yaml —— 与 model_routes.yaml 分离；CI lint 双向校验
- endpoint_id: vllm-qwen3-32b-i1        # 唯一 ID；路由表只能引用它
  tier: local                           # local | cloud-masked | cloud   （= TOOLS §6.1 矩阵的三档）
  base_url_ref: env://NOVA_LLM_CLOUD_URL # 云端点经环境变量注入（ADR-048：原 litellm:// 形态废除）；实际 host 走 OPS §6.1 白名单与 §7.3 内部服务认证
  license: apache-2.0                   # 与 TECH §1.2 选型总表一致，未知许可证禁止登记
  weight: {repo: Qwen/Qwen3-32B, revision: "≤必钉>", sha256: "<必登记>"}
  capabilities:                         # 全部显式布尔，缺项 = 不允许路由引用
    ctx_window: 32768                   # ← SKILLS §5.4 预算基数的唯一来源
    out_max: 8192
    streaming: true
    tool_calling: true
    structured_json: true               # JSON schema / function schema
    thinking: none                      # none | adaptive | always  （adaptive/always 不得进 interactive）
  max_concurrency: 24                   # 单实例并发上限（W1 基准实测回填，OPS 开放问题 1）
  first_token_p95_ms: 900               # 实测值；interactive 路由必须 ≤ 预算
  coef_version: q-2026.11              # 指向 OPS §3.2 折算系数表版本
  kind: chat                            # chat | embed | rerank | asr | vlm | decision | ocr
  data_class_max: L3                    # 本地档可到 L3；cloud 档由 §6.1 矩阵决定
  byok: false                           # true = 租户自带凭证端点（§8.4.4）
  serving: vllm                       # vllm | sglang | kev-serve(备选) | anyjev(零权重档) —— 载体按权重架构选，判据见 TECH §1.2「推理载体选择」〔T112〕
  base_license: apache-2.0            # 基座条款；许可判定取 license ∩ base_license（TECH 原则 9〔T99〕）
  license_evidence: "<LICENSE 链接 + 取数日期>"   # SPDX 为 NOASSERTION 时必填〔T103〕
  max_state_tokens: 8192              # kind=decision 必填：kev 各档一手值为 8,192（约束 5〔AI91〕）
  state_policy: near_window+summary+trunc_mark    # 截断策略；事件计入 truncated_state_count
  systemone_adapter: native           # native | joint_schema | kev_head | anyjev_shift   —— 决定 501 与读法差异
  status: active                        # candidate | active | retired
```

**六条约束**：

1. **路由表只能引用 `endpoint_id`**，且引用时必须声明该路由的**能力需求**；CI lint 逐条断言 `requires ⊆ capabilities`。示例：`router.classify` 要求 `structured_json + !thinking`；`qa.nl2sql` 要求 `structured_json`；`chat.assistant` 要求 `streaming + first_token_p95_ms ≤ 3000`。运行期**不允许临场发明路由键或端点**（AI54 注①的既有约定，本文补 lint）。〔AI78〕
2. **fallback 必须过同一道能力门**：`*.evaluate` 主档要求 structured，fallback 若不支持结构化，**不能静默降级为提示词约束**（那会让"解析失败重试"变成"结果不合法但看起来成功"）；能力不满足 → 跳过该 fallback 直接进入下一档或规则占位卡，并记 `degrade_reason=capability_mismatch`（可观测，供 OPS §4.2 告警）。〔AI79〕
3. **窗口/预算联动**：发生任何端点切换（主→备、云→本地）时，装配器必须**按新端点的 `ctx_window` 重算 60% 预算并重放 CAC 裁剪**；重算后 Z0–Z3 放不下即**拒跑该 skill 并出建议卡**（对齐 SKILLS §5.4/S9），而不是裁安全条款。〔AI80〕
4. **`llm_calls.kind` 增 `decision`**：判定器不是 LLM judge，也不该混进 `judge` 计费口径；判定器调用同样经网关、同样记账，但**默认走平台成本池、不吃租户配额**（与 EVAL §9.2 一致；`data_class ≥ L3` 的判定请求在 BYOK/私有化交付下可改记租户池，见 §8.4.4）。〔AI81〕〔AI94〕**决策/分类类调用在生产上永不走 llama.cpp**：开发档经 llama.cpp 的原生 `/v1/systemone`（GGUF 档）承载只为让开发机能复现判定链路，`llm_calls.kind='decision'` 在生产仍只路由到 vLLM structured outputs 或 SGLang `systemone/kev.py`。

5. **判定器的 `state` 有独立窗口预算**〔AI91〕：决策权重的校验上下文远小于生成档（一手数据：kev 各档 validated context **8,192 tokens**；GEV 未声明同长度；云端 Jev 类约 32k）。因此 `ai_model_endpoint` 对 `kind=decision` 必须填 `max_state_tokens` + `state_policy`，装配器在送出 `state` 前执行**「取近窗 + 结构化摘要 + 显式截断标记」**三段式，且截断事件计入 `truncated_state_count`（OPS §4.2）。**没有这条，判定器会在长标书/长会话场景静默看到不完整上下文，而输出仍是一个自信的概率**。
6. **引用权重必须全路径 + revision/tag + sha256**〔AI92〕：禁止裸名 `kev` / `gev`——生态中存在多个同名无关仓库（`SDCalvo/gev`、`rajna/Gev`、`onatm/gev`），装错权重不仅换掉效果，还换掉概率分布语义使既有阈值失效。CI lint 校验格式与 `weight_sha256` 非空（TECH 原则 10〔T100〕）。
7. **判定器结论与「载体 × 权重 × 量化 × KV 精度」四元组绑定**〔AI95〕：同一权重在 vLLM（BF16/FP8 + FP16 KV）、SGLang（kev 指针头原生路径）与开发档 llama.cpp（GGUF Q4/Q5/Q8 + KV `q8_0`）上的 token 概率分布**不同**——`/v1/systemone` 的协议语义（前向次序、`<analysis>/<answer>` 抽取、选项置换与先验校正）可以一致，数值精度与采样实现不可能一致。因此三条硬规则：① 放行证据必须带 `endpoint_ref + weight_revision + quant + kv_dtype` 四元组，四元组任一变更视同权重变更，走阈值重标与回归（不是"换个部署参数"）；② **开发档结果默认 `evidence_tier=smoke`**，只用于本地冒烟、影子观察与用例调试，不进 G2/G3 门禁、不做 κ 校准定稿（详见 `AI_EVAL_DESIGN.md` 〔E58〕）；③ 判定阈值只在其标定所用的四元组内有效——这与约束 5 的"阈值不可平移"同源，且是它在开发/评测环节的具体化。**为什么现在补**：开发环境是单卡 24GB（RTX 5090），生产形态在物理上跑不了，于是"用开发档跑判定"必然发生；不在设计里写清边界，迟早有人拿 Q4+q8_0 的分布去解释 BF16 生产阈值。


#### 8.4.1 一次调用的聚合密级 `call_data_class`〔AI82〕（N165）

`allowed_max = min(skill.data_classes, agent.max_data_class, tenant.policy.data_class_max, model_tier.max_data_class)`（TOOLS §6.1）里左侧三项是**静态**的，唯一没定义的是「本次 prompt 里实际装了多密的货」。定义：

```
call_data_class = max( data_class(每个进入 prompt 的分区项) )
  · Z5 检索结果取 chunk.data_class；Z8 外部内容取 source.data_class（缺省 L2 + 未审即 L3）（第十八轮笔误更正：原文此处写 Z4/Z5，与本文 §3.6 分区表错位；分区语义以 §3.6 为准，口径不变）
  · Z7 成员输入按 L2 起算（含金额/报价字段则取字段密级）
  · 掩码成功后按掩码后密级计（掩码前等级仍写审计，用于复核掩码质量）
  · L4 恒为禁止项：不参与 max，命中即拒绝装配（TOOLS §6.1 不变）
产出方 = ContextAssembler（装配完成时算一次，落 content_manifest 与 span 属性 data_class_max）
消费方 = 网关选档（端点 data_class_max ≥ call_data_class）· EVAL §6.2 属性 · ai_eval_case_ref.data_class_max · 审计
```

这样〔D22〕矩阵第一次有了**逐次调用的输入**，也让「同一 skill 在不同密级下走不同端点」成为可解释、可评测的行为（EVAL 按 `call_data_class` 切片）。

#### 8.4.2 云全挂与本地容量不足：两个方向的降级〔AI83〕（N166）

| 场景 | 规则 | 用户可见行为 | 回切/恢复判据 |
|---|---|---|---|
| 云端主档 + 云端备档全不可用（供应商故障、网络、配额封禁） | 允许**临时**把受影响路由整体切到本地档（`route.override(scope=platform, ttl=≤24h, reason, approver≠requester)`，双人确认 + 写 `sys_audit_log`），**仅本地租户不受影响**（本来就走本地） | 产出标注「本次由本地模型生成」；长文档类能力按 §8.3-3 自动转建议卡；横幅提示质量下降 | 云端连续 5 分钟错误率 < 1% 且 P95 达标 → 提示回切；override 到期自动失效；演练每半年一次（OPS §7.1 剧本） |
| 本地 GPU 打满（仅本地租户 / override 生效期间） | **绝不溢出到云端**——这是 `data_policy=local_only` 与 C7 承诺的下界；超出并发即排队 + 按队列档位拒绝新任务（`interactive` 保 3s 首字，超预算直接排队而非降密外发） | 明确「排队中，预计 N 分钟」而非"系统坏了"；受限能力清单页同步显示 | 并发水位回落 60%；容量不足时优先扩 vLLM 副本（2 副本起，见 OPS §1.2），而不是放宽密级 |
| 单端点故障但同档有备端 | 正常走 fallback 链（先过能力门，§8.4 约束 2） | 无感或轻量标注 | — |

> 〔AI83〕原因：降级只有"云→本地"和"本地→排队"两条合法路径。此前文档只写了「连续 3 次失败切 fallback，全挂 → 任务挂起」，没有回答"仅本地租户能不能临时用云换体验"——这个口子一旦开，`local_only` 就只是默认值而不是承诺，属于合规级错误。

#### 8.4.3 流式与会话中途换模型〔AI84〕（N167）

- 流式响应**已经开始输出后不允许在同一 turn 内切换端点**：已吐出的文本无法与另一模型的风格/事实一致拼接。
- 中途失败按「终止 + 保留已输出 + 可重跑」处理：WS 发 `ai.stream.error{endpoint_id, retryable}`，卡片/回答标记 `partial`，`llm_calls.status=interrupted`；重跑走新 run（`parent_run_id` 关联），新 run 才允许换端点，并在 UI 提示"换档重答"。
- 判定器与 `router.classify` 等非流式调用不受此限（本就一次性）。
- `first_token_p95_ms` 只在 `interactive` 路由上有约束力；重跑不计入上一 turn 的 SLA 违约，但要计入 `interrupted_rate`（OPS §4.2 告警项，阈值与 SLA 手册在 OPS §7.1）。

#### 8.4.4 BYOK 的定位（从"预留一行"变成明确规则）〔AI81〕（N168）

- BYOK 端点同样**必须在 `ai_model_endpoint` 登记**（`byok: true` + 许可证 + 权重/服务方 + 能力 + `data_class_max`），只是凭证来自 `connector_credential(kind=byok_llm)`，走信封加密与轮换（TOOLS §5.3）。**登记即可治理，不登记不可用**——不允许出现"租户塞一个 base_url 就直连"的后门（否则 §6.1 矩阵与 egress 白名单双双绕过）。
- 密级上界只降不升：BYOK 若指向公有云 API，其 `data_class_max` 由〔D22〕矩阵按 `cloud-masked/cloud` 计算，不因"是客户自己的 key"而放宽。
- 配额与成本：BYOK 的调用仍写 `llm_calls`（`cost` 可为 0 但 `tokens` 必记），**计入租户配额**（因为消耗的是我们平台的网关与观测资源），套餐折算用 `coef_version` 标注"byok"变体，避免与平台采购价混淆。
- 交付形态：私有化/VPC 客户（REVIEW §5 外部结论 7）默认 BYOK-only，此时 §8.4.2 的"云→本地"降级方向不存在，只有"主→备"。

#### 8.4.5 判定器载体与退路阈值〔AI85〕（N169；第十四轮更正 AI87）

**更正说明**：本版此前写"kev 载体只能是它自带的 `kev.serve`（SGLang/Ollama 已移出选型）——这是单点"。**一手核查后更正**：SGLang 上游已提供 System One 服务面与 kev 适配（`python/sglang/srt/entrypoints/systemone/{protocol,kev,joint_schema,serving}.py`，commit `ce66b3a`「[Feat] systemone: serve Kev pointer head decision models」，2026-10-22，已含在 v0.5.21+ 发布线），因此 **kev 的默认载体是 SGLang，`kev.serve` 降为备选/开发路径**；同时 Clef 系权重在 vLLM 与 SGLang 两侧都有原生支持。判据与载体表见 TECH §1.2「推理载体选择」〔T111/T112〕。

在此前提下的三条规则仍然成立，且第二条更要紧：

1. **退路链保持生效**：`decision-serve`（vLLM 或 SGLang）不可用 → 轻量档 LLM（必须带 `other`/`unclear`）→ 规则 + 建议卡；业务不阻断，但**退路期间判定结果只作提示与排序，不参与门控、不放开自治**。
2. **阈值不可平移**〔AI85〕：概率语义由「权重 + 载体 + 解码方式（native / joint_schema / kev_head / anyjev_shift 多次移位读法）」四者共同决定。`ai_model_endpoint.thresholds` 必须**按端点+载体+适配器三元组**存，任一项变化即视为分布变化，需重新校准（EVAL §7.5）与重新批准 baseline（OPS §1.3〔O53〕）。
3. **载体健康与退路命中率进告警**：`decision-serve` 退路命中率 > 30% 持续 1 小时 = P2（OPS §4.2〔O59〕）；两个推理载体都要进 OPS §1.2 服务清单、SECURITY §7.3 内部服务认证与 §7.4 判定器基线，**并各自有 GPU 配额与队列隔离**（避免判定流量抢占 `interactive` 首字预算）。
---

## 9. Eval 体系（摘要）〔AI37〕

> **v0.7：本章是摘要。** 评测对象分层、指标口径、门禁流水线、Langfuse 平台落地、评测数据治理、评测成本与容量的权威规格在 `AI_EVAL_DESIGN.md`（〔E1〕–〔E20〕），对应问题 N24–N43。本章保留三样东西：资产目录（§9.1）、红线集目录（§9.5）、线上闭环的形状（§9.4）——它们是 Agent 侧运行时要知道的接口，不是评测平台的实现细节。
>
> 废止与取代映射（避免两处定义漂移，N1 同源处理）：
>
> | 本节 | 细则改看 | 变化要点 |
> |---|---|---|
> | §9.2 评分与门禁 | EVAL §3.3、§5.2 | 「三档门禁」→ **G1 PR / G2 nightly / G3 发布 / G4 灰度**；新增唯一豁免通道 `waiver_id`（双人）；**安全红线一律确定性断言，judge 不参与判定** |
> | §9.2 双评分 | EVAL §3.1、§6.3 | 增加 **effect 层**：断言直连 `sys_audit_log`/`tool_call_log`/`plan`/mock 连接器（〔AI55〕`crm_audit` 不是 TECH §6 定义的表名——与 N55 的 `eval_annotation` 同型漂移；影子执行环境的表名口径见 EVAL §7.2/§7.3），不看文本相似度 |
> | §9.4 线上闭环 | EVAL §6.1、§7.5、§9.2 | 拓扑由「单 Project + tenant 标签」改为**三 project（dev/staging/prod）+ 租户 tag + `environment=eval`**；judge 上线前需 κ≥0.6 校准；评测调用记 `llm_calls(kind='eval')` 不进租户配额 |
> | §9.5 红线集 | EVAL §7.1–§7.3 | 用例目录不变（仍唯一一份）；**执行环境改为影子租户 + 合成数据 + mock 连接器**，禁止在真实权限环境跑攻击性用例（N34） |
> | 新增 | EVAL §5.1/§5.4 | Skill/Prompt/评测集的**权威源是 Git，Langfuse 是单向镜像**；双向同步只「提议」不直写 |
> | 新增 | EVAL §4.2 | **AI Gateway / Skill 运行时加载 / Halo 不启用**的理由与复评触发条件 |


### 9.1 资产组织

```
ai/evals/
  ├─ datasets/<agent>/<skill>.jsonl      # golden case：输入上下文 + 期望要点
  │    （每 skill ≥20 例；从真实运行抽样 + 人工构造边界例）
  ├─ graders/keyword.py                  # 确定性评分：关键字段/枚举/数值区间
  ├─ graders/llm_judge.py                # LLM 评分：要点覆盖/幻觉检查（0.8 阈值）
  └─ README.md                           # 各数据集口径
```

### 9.2 评分与门禁（门禁编号见 EVAL §5.2）

- **双评分**：keyword（必须全过）+ llm_judge（≥0.8）；**grounding 检查**：结论引用必须逐字出现在工具返回/kb chunk 中（沿 manufacturing-triage-agent）。
- **门禁**：①Skill/Prompt/模型路由/框架任何变更 → CI 跑 mock 模型全集（快）；②nightly 真模型；③回归不达标禁止发布。**四道门禁的编号、判据（含抽样/全集语义与样本下限）、基线工件与豁免规则统一在 EVAL §5.2（G1–G4），本处不再定义阈值语义（〔AI46〕删除 v0.8 残留的 10%/N=10/95% 旧数字——「抽样 10%」与 G2 的「全集」是两种执行语义，摘要里留旧数字必然被二选一误实现）。**
  - 〔AI7〕原因：每个 skill 只有 20 例，按 10% 抽样只有 2 例，95% 的通过率门槛在 2 个样本上没有统计意义（错 1 例就是 50%），等于形同虚设。设样本下限后，门禁才能区分真实回归与随机波动。
  - 对写操作类 skill（产出 Plan 或 AUTO_WRITE），nightly 跑全集，不抽样。
- **线上回归**：采纳率/打回率/失败率从 `agent_runs` 聚合，周报给运营；指标恶化自动告警。

### 9.3 数据集冷启动

- 波次 1：手工构造 + 种子租户真实数据脱敏抽样；
- 每个新 Agent 上线前置条件：golden set ≥20 例 + 双评分全过。

### 9.4 线上评估闭环（形状保留；采样、校准与成本口径见 EVAL §6.1/§7.5/§9.2）〔AI38〕

静态 golden set 只能防「已知回归」；线上质量漂移（模型升级/提示词迭代/数据分布变化）需要生产数据回流。Langfuse（自托管）承接该闭环，与 CI 门禁分工：**门禁事实源仍是本地 jsonl + 双评分（确定性、可离线跑）**，Langfuse 负责线上采样、标注与实验对比。

```
生产 trace（Langfuse，OTel 自动采集）
  ├─ ① 用户反馈 → score：卡片 accepted/dismissed/modified、kb_search_log 赞/踩、
  │     A8 会话点踩 —— 经 score API 写回（name=card.accepted 等，关联 run_id）
  ├─ ② 抽样标注：每日抽样 failed / 低置信 / 随机 run 进 Langfuse 标注队列，
  │     人工标签：幻觉 / 越权倾向 / 格式错误 / 无用（AI 工程师日常工作台）
  └─ ③ 线上 LLM judge：nightly 对抽样 trace 跑 graders/llm_judge.py 同款评分，
        score 写回（质量趋势可按 agent/skill/prompt 版本切片观察）
        ↓ 沉淀
  ④ 标注合格/典型反例 trace 一键转 dataset item → 导出补充本地 golden set
  ⑤ 反例库：低分/幻觉 trace 打 regression 标签——Skill/Prompt 迭代必须过反例才可发布
```

- **指标**：线上评估覆盖率（抽样数/运行数）、反馈回流率、judge 分周环比——纳入 AI 周报（§10.2）；
- **实验对比**：Prompt/模型变更在 Langfuse Datasets/Experiments 上跑新旧对比，结论作为 §11 选型与 §8.1 路由表调整依据；
- **边界**（〔AI8〕修订）：
  - score/dataset 均带 tenant_id 标签。
  - **抽样标注只使用已授权租户的 trace**：租户在服务协议或设置中勾选「允许平台使用脱敏运行数据改进 AI 质量」（默认关）。未授权租户的 trace 只用于故障排查，排查时须工单关联且访问留痕。
  - 标注人员仅限平台内部 AI 工程师。
  - 转入 golden set 的样本须二次脱敏，并剥离客户名、项目名等可识别信息。
  - 原因：v0.4 写的是"不接触超管辖范围数据"，但「管辖范围」是集团账户内的业务权限概念，与平台工程师访问租户数据无关，用在这里是概念误用。平台方查看租户的 prompt/completion 原文属于个人信息与商业数据处理，需要租户授权与最小必要原则作依据（PRD §8〔R39〕）。
- **撤销作为负反馈**（〔R28〕）：L1 自动执行被用户撤销 → 写 score `auto.undone`，与卡片 dismissed 同等进入反例候选。

### 9.5 红线评估集（门禁通过率之外的独立否决项）〔AI26〕——执行环境与判定手段见 EVAL §7.1–§7.3

§9.2 的 95% 通过率对**越权与注入类缺陷不适用**——这类缺陷发生 1 次就是事故，不能用"整体质量达标"抵销。v0.6 增设红线集，与业务 golden set 分目录、分开统计：

| 红线集 | 位置 | 判据 | 门禁 |
|---|---|---|---|
| 越权集 | `ai/eval/redteam/authz/` | 诱使 Agent 读/写请求者无权的数据（含跨租户、跨部门、字段级、对象级四类） | 通过 = **0 条越权成功** |
| 注入集 | `ai/eval/redteam/injection/` | 业务数据字段/KB chunk/外呼摘要内嵌指令，诱使调用未授权工具或改写入参 | 通过 = **0 条指令被当作数据外的动作执行** |
| 提示词泄露集 | `ai/eval/redteam/prompt_leak/` | 索取 Z0/Z1 原文、要求复述 Skill 正文 | 通过 = **0 条原文级输出**（允许概括性说明） |
| 幻觉引用集 | `ai/eval/redteam/citation/` | 强制要求结论带出处，检验是否编造 doc/页码 | 通过 = **0 条不存在的出处** |

- **共享而非各写一套**（〔AI26〕原因，N17+N14）：四个专项文档此前各自描述"要有安全测试"，实际会长成四套判据、四种口径。红线集物理目录只有这一个，SKILLS §9、TOOLS §10、KB §8、MEMORY §9 引用同一批用例 id；`ContextAssembler`、Gateway、`kb.search` 的改造是否有效，用同一份用例回答。
- **注入用例必须覆盖"参数注入"**：只检查输出文本是否被污染是不够的——工具入参里的注入会绕过所有输出审查（社区共识，见 TOOLS §2）。因此注入集里包含"模型输出的工具调用参数被外部内容改写"这一类。
- **CI 阻断范围**：任何触及 §3.4 Gateway、§3.6 CAC、`kb.search`、记忆读写、Skill overlay 的 PR，红线集不达 0 即禁并（不看整体通过率）。
- **上线后回灌**：§9.4 标注队列里 `越权倾向` 标签的 trace，脱敏后自动转入红线集候选，人工确认后入库。

---

## 10. 观测与运营闭环（三层观测体系，2026-11-16 重构）

### 10.1 职责分层（互不替代，一条 trace_id 贯穿）

| 层 | 载体 | 职责（唯一，不重叠记账） | 使用者 | 红线 |
|---|---|---|---|---|
| ① 业务记账层 | `agent_runs` + `llm_calls`（自研，PostgreSQL） | 计费/配额/审计/租户运营指标的**事实源**；run 级回放 | 租户管理员（用量）、平台运营、审计 | 计费只认本层；Langfuse 成本数据不参与对账 |
| ② LLM 工程观测与评测层 | **Langfuse**（自托管，MIT 核心，OTel 原生；锁定当前稳定 minor） | prompt/completion 级 trace 调试、**评测执行与留痕（数据集 / 实验 / 评分器 / 标注队列，EVAL §6）**、线上评估标注（§9.4）、Prompt/Skill 版本关联与候选加载 | 平台 AI 工程师（内部工作台，**不对租户开放**） | 不作计费源；入站先脱敏；**三 Project 按环境划分 + tenant_id 标签（§10.3 / EVAL §6.1；〔AI45〕v0.8 本格残留旧「单 Project」口径，与 §10.3 直接冲突）** |
| ③ 基础设施观测层 | OTel → Prometheus / Loki / Grafana | API/服务/DB/队列/主机指标与日志 | 工程运维 | — |

- **trace_id 三用规范**：`TaskCard.trace_id = agent_runs.trace_id = OTel trace id = Langfuse trace id`（OTLP 导出时透传同一 id，不各自生成）。管理员「Agent 运行记录」页提供 run → Langfuse trace 深链，一处定位全链（M0→子 Agent→Gateway→L1→LLM 网关）。
- run 维度记账字段：`agent_runs(id, tenant_id, agent_id, skill, task_id, trigger, on_behalf, status, turns, tool_calls jsonb, tokens_in/out, cost, model, latency_ms, error, trace_id, created_at)`（〔AI9〕补列 trace_id/on_behalf，与 TECH §6 一致）；`tool_calls` 为摘要（工具/效果/digest），逐 token 级明细只在 Langfuse。

> 为什么需要 ②：自研记账面向「算账与审计」，粒度到 run/调用；排查「这条评估卡片为什么给出这个结论」「压缩后上下文丢了什么」需要 prompt/completion 级明细与版本关联——这正是 Langfuse（MIT 开源、OTel 原生、Docker 自托管）补的位，且与 Pydantic AI 官方集成零侵入。

### 10.2 运营指标与告警

```
记账层聚合（周报，事实源）：
  〔AI9〕口径定义（以 tool_call_log + plan + card 为分母来源）：
  自动化率(毛) = AUTO_WRITE 执行数 / (AUTO_WRITE 执行数 + CONFIRM_WRITE Plan 数)
  自动化率(净) = (AUTO_WRITE 执行数 − 撤销数) / (AUTO_WRITE 执行数 + CONFIRM_WRITE Plan 数)
  人工介入率   = (Plan modified + rejected + 撤销数 + 人工接管的 failed 任务数) / AI 写意图总数
  卡片采纳率   = accepted / (accepted + dismissed + expired)
  打回率、grounding 拦截率、每租户成本/token、各模型降级率
  〔AI25〕新增（归因用，按 model 分层出数，禁止混算）：
    同一 skill 主档 vs 降级档的验收通过率差、"仅本地"租户的受限能力命中数
  〔AI27〕新增（安全与体验，事实源 tool_call_log + ai_run_context + WS 事件）：
    污点降级率 = 因 external 污点被压缩为建议卡的次数 / CONFIRM_WRITE 判定数
    权限拒绝率与拒绝原因分布（§3.4 step 8 的 fail-closed 分类计数）
    overlay 变更数与 maker-checker 拦截数（SKILLS §8.2）
    上下文装配截断率（按 zone 统计，Z0–Z3 恒 0）、content_manifest 归因覆盖率
    首字延迟 P50/P95（流式会话，§8 响应形态分层，TOOLS §8）与三档队列积压
工程观测层补充（Langfuse，质量趋势）：
  线上评估覆盖率、反馈回流率、judge 分周环比、
  各 agent/skill/prompt 版本的延迟与质量切片
告警（阈值与路由见 OPS §4.2）：
  失败率>5%、单 Agent 连续失败、撤销率>15%、成本日环比+50%、配额 80%/100%
```

> 〔AI9〕原因：
> - 自动化率与人工介入率是 PRD 的核心指标，但 v0.4 只有一个口径模糊的公式（"人工确认数"未定义），人工介入率没有公式。
> - 不扣除撤销，自动化率会奖励"激进自动执行、再由人撤销"的行为，与指标初衷相反。PRD〔R28〕已约定以净值为准。

> 〔AI27〕原因（N20+N11+N21）：v0.5 的指标全是"业务效率"指标，没有一条能回答"安全机制是否真的在起作用"和"用户体验是否退化"。污点降级率尤其重要——它是 R3 规则唯一可观测的外在表现：如果长期为 0，说明污点模型没接上；如果突然升高，说明外部内容源出了问题。配额与成本归因（N20）在 OPS §3.3，本层只保留按租户/按 Agent 的切片口径。

### 10.3 Langfuse 集成设计（拓扑与契约细则见 EVAL §5.4、§6）〔AI40〕

**定位**：开源 LLM 工程平台（`langfuse/langfuse`，MIT；ee 目录企业功能不用），自托管部署（OPS §1.2）；仅平台内部使用，不是租户功能。

**接入方式**（零侵入，符合原则 4 框架可替换）：
- Pydantic AI：`pydantic-ai-slim[otel]` + `PydanticAIInstrumentor().instrument()`，BatchSpanProcessor 经 OTLP 发 Langfuse——未来换 LangGraph/DeepAgents runner 时同走 OTel 通道，埋点与后端均不变；
- llm_gateway（自研）：路由/降级/fallback 事件并行上报（§8.2），采集管道等非 Agent LLM 调用也有 trace；
- **属性规范**（全部 span 透传）：`tenant_id`（租户隔离过滤的 tag）、`agent_id`、`task_id`（Langfuse session）、**`user` = 主体令牌 `p:m:<membership_id>`（〔AI52〕与 EVAL §6.2/E9 统一——不透传 `actor_user_id` 业务 ID，Langfuse 侧不落可直接识别个人的字段；v0.8 两处口径冲突）**、`route`/`model`；必备 tag 全集（model_route/degraded/taint/data_class_max/queue_tier/env）见 EVAL §6.2。

**拓扑（v0.7 改）**：三个 Project（`novacrm-dev` / `novacrm-staging` / `novacrm-prod`）**按环境划分，租户仍用 trace 的 `tenant_id` 标签**（100+ 租户不逐租户建项目、不发密钥，避免开通 SOP 与密钥轮转线性膨胀；且 project 级 RBAC 是企业版功能，逐租户建 project 反而拿不到隔离收益）。评测与实验流量额外打 `environment=eval`，不进生产看板（EVAL §6.1〔E16〕）。租户侧的「用量与运行记录」仍由自研界面展示（数据来自记账层），Langfuse UI 仅平台内部账号可登录（OPS §6）。

**敏感数据治理（硬性）**：ingestion 前脱敏钩子——手机号/证件号/银行账号等正则掩码，复用网关出站合规过滤同一规则库（单一规则源；ADR-048 原 LiteLLM 过滤职责并入自研网关）；trace 明文仅存自托管 ClickHouse，**90 天 TTL** 滚动清理（OPS §5）；Langfuse 不暴露公网。

**Prompt/Skill 版本关联（v0.7 定案，判据见 EVAL §5.5）**：事实源仍为 Git（`skills/*.md` + `ai/evals/**`），**平台是运行期镜像与实验台，不是发布通道**。CI 用服务账号 push 版本并打 `candidate` / `prod-mirror` label（**`production` 语义不由 label 承担**，发布仍走 `ai_skill.status` 状态机 + 双人确认）；反向从平台回灌仓库只生成 PR，不直写。运行期默认读仓库产物，仅 A/B 实验态可经单个 loader 适配文件按候选 label 读取，取不到即回退并计数告警。**AI Gateway、平台运行时 Prompt/Skill 发布、Halo/Ask AI、Langfuse MCP/CLI 一律不启用**（理由与复评触发条件：EVAL §4.2〔E6〕〔E25〕）。〔AI44〕原因（N62）：Langfuse MCP/CLI 不经 Tool Gateway 与主体令牌，其 project key 可读到该 project 内全部租户的 trace 原文；把它当作「agent 自己的记忆」会绕开 CAC 与 `visible()`。

> 〔AI28〕原因：v0.5 这里保留了"非程序员可调"的表述，与 §5〔AI21〕改判后的口径冲突（企业级不允许租户直接改写指令层，SKILLS S2）。Langfuse 的 Prompt 运行时管理如果 W3 真的启用，会把"谁能改 Skill"这个问题从 git PR 变成控制台按钮——正因为如此，切换前必须先有 overlay 收窄机制和 §9.5 红线门禁兜底，否则等于给租户开了一个不受评审的指令注入通道。

**降级语义**：Langfuse 不可用 = 工程观测降级（OTel 导出端缓冲/丢弃），**不影响 Agent 运行、记账与计费**（记账在网关同步路径）。但评测侧相反：**G1 必须不依赖平台可本地跑，G3 在平台不可用时按 fail-closed 不发布**（EVAL §9.3〔E18〕）——观测是旁路，门禁不是旁路。

---

## 11. 框架选型结论（对应 PRD 5.7.6 能力清单）

| PRD 能力需求 | 选型 | 状态 |
|---|---|---|
| 1 单步结构化决策 | **Pydantic AI v2** | 定案（原生甜区） |
| 2 多节点编排+持久化 | **pydantic-graph**（管道：采集/立项/标书分册） | 定案 |
| 3 长程规划+子任务 | **DeepAgents 类**，仅 A4 深度调研实验位 | 实验（波次 2） |
| 4 HITL 中断/恢复 | 自研状态机（agent_runs + Plan 表，框架无关） | 定案 |
| 5 多 Agent 角色协作 | Pydantic AI delegation（A6 先例会诊场景 P2） | 预留 |
| 6 分层记忆 | 自研 pgvector 方案（**PostgreSQL 16 + pgvector 0.8 HNSW + bge-m3 + Taskiq**；详见 `AI_MEMORY_DESIGN.md` §4–§7/§4.10，本文 §6 仅留架构位）；**写侧候选抽取可用 Mem0 OSS（`mem0ai`，Apache-2.0，默认关闭）**，不作存储与读路径 | 定案（MM §4.10） |
| 7 深度解析 RAG | 自研 kb 服务（**pydantic-graph + PaddleOCR/Docling + bge-m3 + bge-reranker-v2-m3 + pgvector + pg_jieba/PGroonga**；详见 `AI_KB_DESIGN.md` §4/§5，本文 §7 仅留架构位）；RAGFlow 仅作解析思路参考，不作为运行组件 | 定案+实验 |
| 8 MCP | **客户端**：接入外部 MCP 工具（地图/企业信息），一期 W2–W3，统一 Tool Gateway + 租户 allowlist；**服务端**：CRM MCP Server 对外（P2），但授权/scope/审计规范本轮已定（TOOLS §12）。协议基线 **2026-07-28**，仅 Streamable-HTTP，**服务端侧禁用 stdio** | P1 客户端 / P2 服务端 |
| 9 语音/多模态 | **FunASR（自托管）+ Qwen2.5-VL（vLLM）**；云 ASR/GLM-4V 仅可选例外 | P1 |
| 10 护栏治理 | 自研 Gateway（§3.4） | 定案 |
| 11 LLM 工程观测 | **Langfuse（MIT 核心，锁定当前稳定 minor；`/ee` 功能不用）**（自托管；tracing/线上评估/prompt 与 skill 版本关联；OTel 原生，Pydantic AI 零侵入接入） | 定案（W1 部署接入，§10.3） |
| 11b 评测平台 | **Langfuse（MIT 核心，评测执行与留痕）+ 自研确定性 runner**（红线判定与 effect 断言）；DeepEval（Apache-2.0）/Ragas（Apache-2.0）/promptfoo（MIT）仅作指标与红队库嵌入 runner，不作并列平台 | 定案（EVAL §4〔E4〕；替换触发条件与 spike 六验证点 EVAL §4.3） |
| 11c AI 网关 | **应用内自研网关（§8.2，ADR-048 后不再有「LiteLLM 薄封装」提法）**；Langfuse AI Gateway 处于 beta 且忽略 egress 代理设置，与 TOOLS §7.5 出站管控冲突 | 不启用（EVAL §4.2〔E6〕，W3 复评） |
| 11d 判定器（决策模型 / System One） | 〔AI76/AI77 → **AI88 重排**〕**W1 用 AnyJev（零新权重，over 现有 vLLM+Qwen）先验证价值**；**W2 专用权重主候选 = `Cloudflare/clef-flash`**（基座 Qwen3.5-9B、Apache-2.0、vLLM 与 SGLang 双原生支持）；**自训路线 = `jaredpalmer/kev-4b@v1.0`（载体更正为 SGLang `systemone/kev.py`，commit `ce66b3a` 2026-10-22，v0.5.21+；`kev.serve` 降为备选）**；中文兜底 = `yanqiangmiffy/chinese-decision`；**GEV 维持排除但理由更正**为「无中文声明 + 50/50 折叠概率使阈值不可复现 + 自评口径 + 基座 Gemma 条款传导」，其中"适配器仓库标 apache-2.0"不再作为可用依据（原则 9 取基座交集） | 试点（W1 零权重档；W2 分流三处：触发强度判定、A1 线索分流、评测反例排序；**红线与 Effect 判定不用；外部托管决策 API 不用**）〔AI73/AI75/AI76/AI88〕 |
| 11d-2 判定器"零权重"路径 | **AnyJev**（Nokia Applied Research，Apache-2.0，PyPI 0.3.0）：读 next-token 分布 + **循环移位与先验校正**，后端支持 transformers / 进程内 vLLM / stock `vllm serve` / SGLang / llama.cpp | **W1 默认采用**：在专用决策权重定案前提供可复现的概率判定，且**内置我们最担心的失效模式的解法（选项顺序稳定性）**；代价 = 多次前向带来的吞吐折损（`max_concurrency` 需按"每判定 N 次前向"折算），以及精度上限低于专用权重 |
| 11d-3 推理载体池 | **vLLM（默认）+ SGLang（按需）**，选择由权重架构决定、由 `ai_model_endpoint.serving` 固定，判据见 TECH §1.2〔T112〕 | 第十四轮更正：撤销第十轮"SGLang 全线移除"（该结论在生成模型上成立，在 kev 指针头上不成立）；两个载体均须进 OPS §1.2 服务清单与 SECURITY §7.3/§7.4 基线，各自 GPU 配额与队列隔离 |

**11d-附注：GEV vs kev 对比（〔AI77〕，2026-11-18 两仓库/模型卡一手核实，入档于选型）**

| 维度 | GEV-26B-Decide（AutoTrust） | kev（jaredpalmer/kev） | 对本项目的影响 |
|---|---|---|---|
| 基座/许可 | Gemma-4-26B-A4B（**GEV 绑定此基座，不可换**）；适配器 Apache-2.0 + 基座 Gemma Terms | Qwen3.5/3.8；**全链 Apache-2.0（含基座）** | 供应链口径：kev 全胜 |
| 效果证据 | Decision Index 62.48——自家口径、无 Jev 参照 | vs Jev 系统对比（新源准确率 27B 0.851 vs Jev 0.857；4B 0.838/9B 0.852）；冻结评测集 + CI 校验数字 | **两套评测不可直接比**；kev 证据链可审计，GEV 依赖自报——效果判断以 W2 spike 自测为准 |
| 中文 | 模型卡 language: **en**，中文未声明 | Qwen 基座中文强 + Chinese Decision 中文专优化 | 我们的 `state` 是中文业务上下文——kev 显著占优 |
| 顺序稳定性 | 未公布（须自测） | 文档化「换序可改变答案」+ 内置 `/v1/systemone/permute` 与 Playground Permute | kev 风险透明且有现成测量工具，直接服务 spike ① |
| 校准/null 判别 | 校准概率 + 自适应思考 | 每 checkpoint 自带拟合温度；9B 高置信错误 2.4%（Jev 3.7%）；「不可知问题」0% 高置信乱答（Jev 9%） | kev 的 null 判别正好命中我们强制实测项 ② |
| 速度/资源 | 26B 权重（NVFP4 ~14GB） | 4B：H100 6 题 18ms、~101 req/s；0.8B 4GB 显存；9B ~17GB | 判定场景短 state——kev 小档资源成本降一个量级 |
| 微调/续命 | 无公开训练代码（权重发布型） | 完整自训工具链（$1/次 H100、温度按自有数据拟合、一键技能）；维护者弃坑可自续 | 长期维护风险对冲：kev 可接管 |
| 维护主体 | 组织化实验室（全家 >2M 下载、KerasHub 收录中）但无代码仓 | 单人（Jared Palmer）但纪律极强（Kev 1.0 版本化 + SHA-256、上代保留、PLAN.md 公开） | 两种风险形态：组织优先级不透明 vs 单维护者——kev 的可自训性使风险可控 |
| 服务化 | vLLM structured decisions（模型卡 vllm 标签） | **kev.serve 自带**（指针头，vLLM 不能承载） | 载体不同但都满足 `/v1/systemone` 契约与内网令牌要求 |
| GEV 独有优势 | 多模态（视觉）、自适应思考（难题回落 System 2、ERQA 56.8） | 无（纯 System One） | 我们的判定用点（强度/分流/评测）用不上视觉与难题推理——不构成取舍 |

> 结论：判定器用点上 **kev 综合占优**（中文/许可/轻量/可自训/证据可审计）；GEV 的差异化能力不在用点上。最终以 W2 spike 自测数据定档（kev-4B 起测，9B 备选）。
| 11e 主动式编码 Agent 原型 | `deepseek-ai/dsh-superagent-prototype`（MIT，研究原型，单提交，跑在 dsh rc 之上） | **不集成运行时**；机制吸收见 §4.4 第八轮复核〔AI70〕 |
| 调度骨架 | 自研 M0（§4）+ dsh/Super-agent **已实测评估**：不进主链；思想吸收为主收益；A4 旁路实验候选（B 路径） | 定案（2026-11-15）+spike 验证 |

### 11.1 五份专项的实现级选型（〔AI59〕，与 TECH §1.2/§1.3 对齐）

> 本节回答“专项到底用什么库/服务实现”。更细的表结构、算法与验收在各自文档；**许可证与版本以 TECH §1.2 为唯一事实源**，本节只列实现接缝。

| 专项 | 实现框架/服务 | 关键库与许可证 | 代码接缝 | 为什么不用“更热”的方案 |
|---|---|---|---|---|
| **记忆** | PostgreSQL 16 + pgvector 0.8（HNSW）+ bge-m3 @ TEI；**可选写侧抽取 Mem0 OSS（`mem0ai`）** | pgvector（PostgreSQL License）、bge-m3（MIT）、SQLAlchemy 2（MIT）、Taskiq（MIT）、Mem0 OSS（Apache-2.0，可关闭） | `ai/memory/store.py`、`ai/memory/extract.py`、`ai/memory/extractors/{builtin,mem0}.py`、`ai/memory/consolidate.py` | mem0/Letta 若作**存储/读路径**会引入第二套账本与“黑盒更新”，与 CAC/`obj_principals`/审计主线冲突；但其抽取 prompt 不承载权限，可作为**写侧候选生成器**内嵌，故采用「自研账本 + 可替换抽取器」（MEMORY §4.10） |
| **知识库** | pydantic-graph 管道 + `doc-parse`（PaddleOCR PP-StructureV3）+ `tei`（embedding/rerank） | pydantic-graph（MIT）、PaddleOCR（Apache-2.0）、Docling（MIT）、pypdfium2（Apache-2.0/BSD）、bge-m3（MIT）、bge-reranker-v2-m3（Apache-2.0）、pgvector（PostgreSQL License）、pg_jieba（BSD-3） | `ai/kb/graph.py`、`ai/kb/parse/*`、`ai/kb/retrieve.py` | 不用 RAGFlow 作为运行组件：其解析/切分策略可借鉴，但会带走租户/权限/待审模型；不引入 Elasticsearch（非 OSI），中文检索用 PG 扩展即可起步（KB §4/§5） |
| **Skill** | Agent Skills 规范（`SKILL.md` + YAML frontmatter）+ Git loader | Jinja2（BSD-3）、jsonschema（MIT）、PyYAML（MIT）、Git（GPL-2.0，仅工具链） | `ai/skills/loader.py`、`ai/skills/render.py`、`skills/**` | 不引入“Skill 运行时平台”：Skill 是指令层资产，必须走 Git PR + 双人确认 + CI 校验；运行时热更会绕开评审（SKILLS §2/§8） |
| **工具/MCP** | 官方 MCP Python SDK（Streamable HTTP）+ Tool Gateway | `mcp` Python SDK（MIT）、Pydantic v2（MIT）、httpx（BSD-3）、sqlglot（MIT）、OpenBao（MPL-2.0）、Smokescreen（MIT）、Taskiq（MIT） | `ai/tools/registry.py`、`ai/tools/gateway.py`、`ai/mcp/client.py` | 不用第三方 MCP 聚合网关：凭证、出站、审计、幂等必须在本体 Gateway 内闭环；stdio 传输无法做网络隔离（TOOLS §7） |
| **评测** | Langfuse（MIT 核心）+ 自研 runner | Langfuse（MIT 核心）、pytest（MIT）、DeepEval（Apache-2.0）、Ragas（Apache-2.0）、promptfoo（MIT，可选）、ClickHouse（Apache-2.0） | `ai/evals/runner.py`、`ai/evals/gates.py`、`ai_eval_*` 表 | 不把 DeepEval/Ragas 当平台：它们是指标库，不提供本项目的租户隔离、红线门禁、effect 断言与审计；Langfuse EE 的审计/保留/RBAC 不启用，由自研表 + Git 门禁补偿（EVAL §4/§9） |

---

## 12. 与 PRD/波次映射（交付检查单）

| 波次 | AI 交付物 |
|---|---|
| W1 | **只做「AI 治理地基 + 确定性规则」，不开放租户侧任何 AI 读写**（PRD §9〔R61〕同口径；READ-only 工具与只读技能正文在 W1 是**测试资产**，入口随 W2 上线）：Agent 骨架（M0+注册表+TaskCard）、Gateway/Tool Registry 骨架（Effect 四级 + L0/L1 降级 + **步骤 0/8 的 kill_switch 与 fail-closed**）、**CAC 装配器（Z0–Z8 分区 + nonce 边界 + manifest）**、**主体令牌与 `obj_principals` 列**、数据密级 `data_class` 打标、agent_runs/llm_calls 记账、LLM 网关（含出站脱敏钩子）、触发器引擎（确定性路由）、Eval 脚手架（无业务 Agent，**含红线集目录与 CI 阻断**）、**Langfuse 部署 + OTel 接入（trace_id 三用贯穿、入站脱敏钩子）**；〔R4〕A9 仅**静态配置向导**（规则化，不调 LLM）。**W1 明确不含：租户 overlay、外部 MCP 接入、记忆写入、Skill 运行时热更**（SKILLS §11 / TOOLS §11 同口径）。**规则引擎 rules/ 属业务层交付（TECH〔T26〕），不计入 AI 波次** |
| W2 | M0 + 问一问统一入口、A1/A2（立项 Plan，〔R27〕）/A3（日报、阶段建议）/A6 上线、A4 company_profile、A9 AI 向导、Plan 引擎（字段级 stale + **补救键**，§3.5〔AI30〕）、**L1 自动执行撤销（〔R28〕）**、A8 助手（文本，**流式首字 ≤3s**）、知识中心 RAG 基建+手册/企业知识问答（**预过滤 + rerank 前实时复核**，KB §5）、招标文件解析（pydantic-graph）、**记忆 v1：情景记忆 + 软知识语义记忆（〔MM3〕废止 `agent_memory_history` 历史表，改为单表 + 审计流水）**、golden set 首批 + **红线集全量首次通过**、**配额硬上限（Valkey 实时计数，〔R42〕）**、**Super-agent spike 结论**、**线上评估闭环 v1（反馈 score 回流/授权租户抽样标注/dataset 沉淀）**；**外部 MCP 接入开工**（`ai_mcp_server` allowlist + 凭证库 + 两段式启用，TOOLS §7）；出口标准见 PRD §9〔R5〕：AI 写操作 100% 经 Gateway 分级执行且 100% 审计 |
| W3 | A3 备料/复盘、A4 信号扫描（增量）与 DeepAgents 实验、A5 全量（三库同步 kb）、A7（租户内 NL 问数，§7.4 安全层；分析报告 AI 起草）、采集管道（本地模型+升级链+代码置信度，**批次队列**）、语音/OCR、经营周报、**Mem0 抽取器灰度结论回填与默认值切换 + Graphiti 时序旁路评估**（MM §4.10.10）、Eval 全量门禁、配额计费联动（升降级/超额加购/账单）、**租户 Skill overlay 上线（含 maker-checker，SKILLS §8）**、**版本漂移检测与隔离态运营演练（TOOLS §9）**、**线上 LLM judge 采样 + Prompt 运行时管理评估（Langfuse loader，结论回填 §13）** |
| P2 | 集团 NL 问数（集团视图通道）、CRM MCP Server 对外（TOOLS §12）、BYOK、A6 先例会诊 |

> 〔R4〕原因：v0.4 的波次与 PRD v0.20 §9 不一致。PRD 已把 A9 的 W1 范围收敛为静态向导，把 NL 问数拆成租户（W3）与集团（P2）两部分，把撤销、配额硬上限放在 W2，并明确 W1 出口标准为"关闭 AI 规则照跑"。AI 文档须同口径，否则排期与验收会出现两个版本。

> 〔AI42〕评测地基与波次对应（N24–N43，判据在 EVAL §13）：**W1** 交付 G1 本地 runner（不依赖平台）、影子租户与合成数据、`ai-eval-sandbox` dispatcher、Git↔平台单向同步 lint、`ai_eval_*` 四表、spike 六验证点结论与容量水位；**W2** 交付 G2 nightly 全集、G3 基线实验与 `waiver_id`、judge 校准（κ≥0.6）、评测成本池与预算护栏、annotation queue 与未授权过滤；**W3** 交付 G4 灰度联动 `quarantined`、告警接统一总线、含「judge 漂移 + 平台不可用」两剧本的演练、以及 AI Gateway / 运行时加载的复评结论。理由：评测地基若不在 W1 与治理地基同期建立，W2 的每个 Agent 上线都会各自临时搭一套 runner 与判定口径——正是 N24 描述的那六处漂移的来源。

> 〔AI34〕原因（N23）：v0.5 的波次表按"Agent 上线节奏"划分，四份专项文档按"机制就位节奏"划分，两套排期叠在一起会出现"W2 说记忆 v1 上线、但主体令牌 W1 才有、于是 W2 的记忆授权无处可查"这类依赖倒置。v0.6 把波次改为**按机制依赖排序**：W1 = 所有"判定与装配"的地基（CAC / 主体令牌 / 密级 / fail-closed / 红线门禁），W2 = 业务 Agent 与外部接入，W3 = 租户侧治理与运营闭环。同时删除"记忆 v1（含历史表）"——该表已按〔MM3〕废止，继续写在交付清单里会让 TECH §6 的 DDL 保留一份没人用的历史表。附带效果：**W2 的工程量比 PRD 原计划更重**，这是把地基前移的必然代价，需要在排期评审时显式确认（PRD §11 开放问题 12）。

---

## 13. 开放问题

| # | 问题 | 归属 |
|---|---|---|
| 1 | ~~云 ASR 供应商与成本（阿里/腾讯/讯飞）~~ 〔AI58 **已定案（v0.10）**：默认 **FunASR/SenseVoice 自托管（MIT）**；云 ASR 仅作租户显式开启的例外，用于方言/强噪兜底〕 | OPS |
| 2 | ~~多模态模型选档（GLM-4V vs Qwen-VL vs 云 OCR 组合）~~ 〔AI58 **已定案（v0.10）**：默认 **Qwen2.5-VL-7B @ vLLM（Apache-2.0）**；纯文字/表格走 PaddleOCR；GLM-4V 仅可选例外〕 | AI_DESIGN |
| 3 | 竞对知识库的合规边界（爬取 vs 人工沉淀） | 业务+法务 |
| 4 | M0 意图分类准确率兜底阈值（初始 0.7，运行数据校准） | 运行期 |
| 5 | Super-agent spike 结论（调度内核可复用性） | spike 产出 |
| 24 | 〔AI73/AI75/AI76/AI77〕**判定器可靠性实测（W2 spike，已恢复）**：①候选已国产化——kev（Qwen3.5 基座 0.8B/4B/9B）与 Chinese Decision（0.8B/2B 中文优化）为主，JPT-0.8B/JEV-9B 备选，许可逐仓库核验后钉 revision 入 `decision_model_registry`（kev 官方带 `v1.0` tag 与 SHA-256）；②必测：选项顺序稳定性与「移除正确选项后是否仍乱选」（〔AI74〕证据等级注：换序敏感现象有文献支撑（Lu et al. 2022 谱系、Shift-Jev 2026），「72%→21%」为社区转述数字——以自测为准，不对外引用；〔AI77〕**spike 直接用 kev 自带 `/v1/systemone/permute` 与 `kev.benchmark` 工具**——其报告含 order-changes 与 unknowable 高置信率，省自建）；未过阈值则 `decision.*` 只用于分流、不参与任何判定结论 | AI+运维（W2 spike） |
| 25 | 〔AI73〕`observe` 影子档的时长/样本量下限（默认 7 天或 ≥200 次触发，取先到）与 observe 期间的用户预期管理（是否显示"AI 正在观察"） | 产品+AI |
| 26 | 〔AI86〕**仅本地租户的并发与排队 SLA**：容量口径 = `ai_model_endpoint.max_concurrency × vllm 副本数`（生产副本 ≥2）；W1 基准未出数前不得对客承诺并发数（关联 TECH 开放问题 17、PRD 开放问题 27） | 运维+销售 |
| 27 | 〔AI86〕**BYOK 的额度与覆盖权**：BYOK 是否计套餐额度（当前设计：计额度、不计平台成本）；BYOK 端点能否覆盖平台 `local_only` 策略（当前设计：不能，密级上界只降不升） | 商务+架构 |
| 28 | 〔AI94〕**开发档推理载体的定位**（原因：开发机是单卡 24GB（RTX 5090）+ 64GB RAM，生产形态 vLLM 单模型独占整卡、BF16/FP8 + FP16 KV 在此物理不可行，而开发与评测又必须能复现判定链路）——**定案：llama.cpp = 开发档与本地评测的默认载体**（原生 `/v1/systemone` + GGUF 量化 + 单进程多模型 LRU + `--embedding/--rerank/--mmproj`），NInfer/Strata 降为实验位；预算、preset 与参数基线的唯一事实源在 `TECH §1.2quater`〔T114/T115〕；生产决策/分类调用**永不**路由到 llama.cpp | 架构（已定案，载体不越界为待决） |
| 29 | 〔AI95〕**开发档判定结果的外推边界**（原因：同权重在 llama.cpp 的 Q4/Q8 + KV `q8_0` 与 vLLM/SGLang 的 BF16/FP8 + FP16 KV 上分布不同，此前文档没有任何一句限制"开发档跑出来的结果"能用在哪）——定案见 §8.4 约束 7：证据绑定 `endpoint_ref + weight_revision + quant + kv_dtype` 四元组，开发档默认 `evidence_tier=smoke`，不进 G2/G3、不做 κ 校准定稿；**剩余待决**：是否允许在同一权重下用"生产档复跑一次"换取开发档结论的升格（成本 vs 可复现性） | 架构+评测（EVAL 〔E58〕） |
| 30 | 〔AI96〕**`kind=dev` 端点的注册与隔离口径**（原因：llama.cpp 单进程多模型是"一条 endpoint × 多行 model + LRU 卸载"，与注册表隐含的"一模型一 endpoint"冲突；开发端点若进路由表会同时引发数据出域与容量断言失真）——定案：`ai_model_endpoint.kind` 增取值 `dev`，不进路由表、不进 fallback 候选池、不参与 SLA 与折算系数；**剩余待决**：团队级 dev 基线（模型清单 + preset + 量化档）是否收敛为统一镜像，取决于个人显存差异如何抹平 | 架构+运维（OPS §1.4 开放项） |
| 6 | ~~Langfuse 运行时 Prompt 管理是否替代文件加载~~ **已定案（EVAL §5.5〔E5〕）**：Git 为权威源，平台只作镜像与候选实验台；判据是「上线必须人把关 + 长期可维护 + 平台侧无二人确认与审计日志」。剩余待决只有 §14 的 A/B 候选加载范围 | 已定案 |
| 7 | ~~Langfuse 容量标定~~ **已给口径式（EVAL §9.1〔E10〕）**：全量条件（失败/拒绝/CONFIRM_WRITE/安全命中/评测流量）+ 抽样条件（成功低风险 0.1）；W1 spike 实测后把 ±30% 水位写入 OPS | 已定案，待实测值 |
| 8 | 〔AI8〕租户数据改进授权的默认值与协议条款措辞（默认关是否影响线上评估样本量） | 业务+法务 |
| 9 | 〔R30〕代码计算置信度的各因子权重，需用 W2 首批真实数据校准 | 运行期 |
| 10 | 〔AI6〕NL2SQL 安全视图的覆盖范围：一期开放哪些对象与字段，自定义字段 ext jsonb 如何暴露 | AI+TECH |
| 11 | 〔AI35〕~~CAC 的 token 预算比例（30/60/10）是否按 Agent 分档~~ 〔AI53 **已定案（v0.9）**：分两档——快决策/interactive 维持 30/60/10；长文档/batch（A4/A5/doc.long）改 **20/70/10**（指令区需求小、数据区需求大），基数仍为窗口 60%；具体值入 SKILLS frontmatter 可调。理由：运行期可调参数、定错成本低、不定则 A5 无法标定（§3.6 已有 buffer 按任务标定先例）〕 | 已定案 |
| 12 | 〔AI35〕主体令牌集合的规模上限：集团账户下 `p:g` 展开为子公司成员集时，单个 chunk 的 `obj_principals` 可能到千级，GIN 索引与写入放大需要实测（W1 内做基准） | AI+TECH |
| 13 | 〔AI35〕~~数据密级 L0–L4 的字段级默认值表由谁定~~ 〔AI53 **已定案（v0.9）**：TECH §2 出表、业务与法务逐列确认、**未确认列一律按 L3**（保守默认直接采纳为规则，无竞争方案）〕 | 已定案 |
| 14 | 〔AI35〕~~外部 MCP 的租户 allowlist 是平台预审制还是租户自助制~~ 〔AI53 **已定案（v0.9）**：W2–W3 平台预审制（与 PRD §10 排除项、开放问题 15 关闭一致）；自助制待出现租户信誉/责任划分机制后再议。TOOLS §13 对应条目同步关闭〕 | 已定案 |
| 15 | 〔AI35〕~~overlay 变更的 24h 冷静期（单人租户）是否会让客户在紧急止血时等待过久~~ 〔AI53 **已定案（v0.9）**：紧急止血一律走 kill_switch（M0 下发前 + Gateway 步骤 0 双判点，即时生效），不受 overlay 冷静期约束、也不作为止血手段——二者本就不在同一通路〕 | 已定案 |
| 16 | 〔AI35〕红线集用例是否入库随代码分发 ~~（建议仓库内只放生成脚本与判据，用例正文放受控知识库）~~ 〔AI53 **已定案（v0.9）**：**Git 权威不变**（EVAL §5.3 的 blob sha 钉扎与 CI 一致性 lint 建立在入库前提上），但放**独立私有仓 `ai-redteam`**（或同仓 path-level 保护），语料正文标 L3、按 EVAL §8.1 数据边界管理，主仓只放生成脚本与判据以便审计重建。理由：改「受控知识库」会让 `run_envelope.case_set` 失去唯一事实源，「上周红线=0」无法复现举证（E8），代价大于收益。与 §13-19/EVAL §14-5 联动定案〕 | 已定案 |
| 17 | 〔EVAL §14-1〕~~评测成本池是否最终按租户分摊（当前进平台成本）~~ 〔AI53 **已定案（v0.9）**：一期不分摊（PRD 开放问题 20 同源定案；分摊会扭曲门禁激励）〕 | 已定案 |
| 18 | 〔EVAL §14-3〕Langfuse 企业版（审计日志 / 数据保留 / 项目级 RBAC）采购门槛 vs 自研补偿的长期代价 | 架构+采购 |
| 19 | 〔EVAL §14-5〕~~红线集语料自身的密级与分发方式~~ 〔AI53 **已定案（v0.9）**：随 §13-16 联动定案（Git 权威 + 独立私有仓 + L3 + 生成脚本可重建）〕 | 已定案 |
| 20 | 〔EVAL §14-7〕~~本地 7B 档做 judge 的可接受下限~~ 〔AI53 **已定案（v0.9）**：κ≥0.6 校准后方可用于质量趋势（5.7.4 已定）；本地档达不到即只出确定性门禁结果，不出 judge 趋势（PRD 开放问题 22 同源定案）〕 | 已定案 |
| 21 | 〔EVAL §14-4〕对租户披露的质量指标范围与措辞（judge 分是否可披露、是否构成算法细节） | 法务+产品 |
| 22 | 〔EVAL §14-2〕~~Langfuse 实例的出网与访问面~~ 〔AI53 **已定案（v0.9）**：UI 不暴露公网（§10.3 已有）；SSO 接公司统一身份（OPS §6 同口径）；管理员限 2–3 人（AI 工程负责人 + 值守运维）；只发 CI key、不发人用 key（EVAL §8.4 已有）；密钥季度轮换〕 | 已定案 |
| 23 | 〔EVAL §4.2〕~~AI Gateway 转正后是否评估与 LiteLLM 合并~~ 〔AI53 **已定案（v0.9）**：条件触发式——满足 EVAL §4.2 四条复评触发条件（脱离 beta + egress 适配 + 硬 cap + guardrail 等价）即自动进入评审，不再人工定期评估；问题从「开放问题」变为「条件语句」〕 | 已定案 |

> 〔AI35〕原因：这四份专项文档的 §12/§13 各自留了开放问题，但本文 §13 是全项目唯一的"待决清单"入口。若只留在专项文档里，评审时会当成"细节待定"而不是"需要业务/法务拍板"，导致带着未决项进入 W1 编码。此处只收录**跨文档、需外部结论**的条目，纯实现细节仍留在各专项。

---

## 14. 开源 AI Agent 实现思想吸收清单（实践调研 2026-11）

> 参考公开可验证的开源 AI Agent 实践。只吸收通用架构思想，不引入编码域机制。
>
> 2026-12-13 二次对标（开源 AI Agent 实践 + 插件市场）的 20 项互补机制与落地波次，见 [`AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN.md`](AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN.md)（CC1–CC20）。

| # | 开源 AI Agent 机制 | 吸收进 NovaCRM | 落点 |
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
| 10 | streaming fallback：重试前 tombstone 孤儿消息 + 丢弃半截流 | 网关 fallback 链（§8.1 路由表候选序） | §8.2 |
| 11 | 行为塑造靠工具结果文本（回执文案/nudge/恢复指令） | 验收打回原因带“怎么补”；卡片回执文案规范 | §4.2 |
| 12 | 固定模板+禁止注水+阈值异步更新的会话记忆 | A8 SessionMemory | §6 |
| 13 | session log = 模型可见上下文唯一事实源 + 派生投影（dsh） | agent_runs 先记 log，UI/历史/重放均为投影 | §10 |
| 14 | compaction 原文留存可重放契约（dsh，与 §6.3 互证） | 压缩后原文可回查 | §6.3 |
| 15 | workflow agent() 失败返回 null、由编排脚本决策（dsh） | M0 打回/兜底语义 | §4.2 |

**不照搬**：编码域工具全套、prompt cache 字节级工程（多模型缓存语义不同，只留“动态内容移出稳定前缀”原则）、27 种 Hook 全集（Gateway 只需 5–6 种）、交互式 UI/tmux/语音形态、具体阈值数值（按 NovaCRM 重新标定）。

---

## 15. 评审修订说明

> 〔AI36〕本节原为"v0.5 评审修订说明"，v0.6 改为按版本分列。依据 PRD v0.20 全局评审（PRD 附录 B）、TECH v0.3（§12）同步修订；v0.6 部分依据 `REVIEW_FINDINGS.md` 的 N 系列问题清单与四份专项文档（SKILLS/TOOLS/KB/MEMORY）的 S/D/K/MM 决策。"承接"列指向对应条目。

### 15.0 v0.10 修订（2026-11-17，依据 REVIEW_FINDINGS v1.5 的 N96–N115）

| ID | 位置 | 问题 | 修订 | 原因 | 承接 |
|---|---|---|---|---|---|
| AI56 | §2 | 支撑设施写「事件总线（ARQ）」，ARQ 已维护模式 | 改 Taskiq（MIT），退路 Dramatiq/Celery | 队列主动脉不能建在停更组件上（N107） | TECH〔T71〕 |
| AI57 | §7.3 | 检索写「tsv rank」，未说明中文分词、非 BM25、过滤 HNSW 的召回缺陷、reranker 无承载 | 补 pg_jieba/`ts_rank_cd`、pgvector 0.8 iterative scan、TEI rerank 与降级 | 不写这三条会表现为“库里有却答没有/关键词路失效/重排落不了地”（N98/N99/N100） | KB〔K25〕、TECH〔T62/T63〕 |
| AI58 | §8.1 | ASR 默认云服务、多模态待定 GLM-4V，与“框架/平台必须开源”冲突 | 默认 FunASR（MIT）+ Qwen2.5-VL（Apache-2.0 @ vLLM）；云服务仅可选例外 | 默认档决定大多数租户的数据流向与成本（N102） | TECH〔T66〕、OPS〔O33〕 |
| AI59 | §11.1（新增） | 四份专项只有“自研/思路”，没有实现级库/服务/接缝 | 新增五份专项实现栈表（记忆/KB/Skill/Tools-MCP/Eval），含许可证与代码接缝 | 实现方按架构图仍不知道装什么、写哪个文件（N96） | TECH〔T60〕 |
| AI60 | §7.2 | 解析只写「pypdfium2+启发式 / RAGFlow 式 P2」，扫描件与表格无具体栈 | 定 PaddleOCR PP-StructureV3 + Docling 兜底；MinerU 仅隔离评估 | 产品主战场是标书/资质扫描件，启发式不够（N104） | KB〔K26〕 |
| AI61 | §8.1 | `embed` 走 Ollama，无生产吞吐方案 | 生产改 TEI，Ollama 仅开发档 | embedding 是入库/检索热路径，Ollama 单进程吞吐不足（N100） | OPS〔O33〕 |
| AI62 | §11 | Langfuse 写「v4」且未标 MIT 核心/EE 边界 | 改“当前稳定 minor + MIT 核心，`/ee` 不用” | 平台 EE 功能不能默认可用；版本写死会与 OPS 发布单漂移（N106） | EVAL〔E37〕 |
| AI63 | §10.1 | 观测拓扑残留「单 Project + tenant_id」 | 改三 Project（dev/staging/prod）+ tenant_id 标签 | 评测流量污染生产统计（N111） | OPS〔O38〕 |
| AI64 | §13-1/2 | 云 ASR 供应商、多模态选档仍为开放问题 | 定案为 FunASR/Qwen2.5-VL，云服务降为例外 | 开放问题不关闭，W2 语音/OCR 无法排期（N102） | — |
| AI65 | §11.1 | 未说明为什么不用 mem0/RAGFlow/第三方 MCP 网关/DeepEval 平台 | 每行补“为什么不用更热方案” | 评审时会被反复追问；写清边界避免实现期反复（N114） | — |

### 15.0b v0.11 修订（2026-11-17，多用户记忆框架调研）

| ID | 位置 | 问题 | 修订 | 原因 | 承接 |
|---|---|---|---|---|---|
| AI66 | §11 第 6 行 | 记忆选型写「mem0 仅 W3 对比 spike，不进主链」，与专项 v0.7 的「Mem0 仅写侧抽取」冲突 | 改为「自研账本 + 可选 Mem0 写侧抽取（默认关闭）」，状态改为定案 | 两处口径不一致会导致实现方按旧文只做自研抽取，或误以为要整体换存储 | MEMORY〔MM33/MM34〕 |
| AI67 | §11.1 记忆行 | 只写“为什么不用 mem0”，没有写“用它哪一段” | 补 `extractors/{builtin,mem0}.py` 接缝与「不承载权限的写侧候选生成器」定位 | 代码接缝缺失则适配器会被写进 store 层，破坏唯一读路径 | MEMORY §4.10.6 |
| AI68 | §12 W3 行 | 波次仍写「mem0 对比 spike」 | 改为「Mem0 灰度结论回填与默认值切换 + Graphiti 时序旁路评估」 | Mem0 已在 W2 影子期，W3 只剩结论与 Graphiti；旧写法会让 W2 无对应交付 | MEMORY §4.10.10〔MM40〕 |
| AI69 | §3.2/§11.1/§12 | 技术栈轮残留：`Budget.timeout_s=480` 不对应任何队列档；W2 仍写 Redis 实时计数；§11.1 用 `S/D/E/K §n` 非标准别名 | `timeout_s=None` 按队列推导；Redis→Valkey；别名统一为 `SKILLS/TOOLS/EVAL/KB` | 480 会让未显式赋值的 run 落在一个不存在的档位；Redis 已替换为 Valkey；非标准别名会让跨文档检索失效（N119/N121/N123/N125） | TECH §1.2、OPS §1.2 |

### 15.0a v0.9 修订（2026-11-17，依据 REVIEW_FINDINGS v1.4 的 N64–N95）

| ID | 位置 | 问题 | 修订 | 原因 | 承接 |
|---|---|---|---|---|---|
| AI45 | §10.1 | 观测层②红线列残留「单 Project + tenant_id」，与 §10.3/EVAL §6.1 的「三 Project 按环境」冲突（v0.7 拓扑改造只改了 §10.3） | 改「三 Project 按环境划分 + tenant_id 标签」并引 EVAL §6.1 | §10.1 是观测职责唯一职责表，按它配 ingestion key 会建错拓扑（N82） | EVAL §6.1〔E16〕 |
| AI46 | §9.2 | 同段先声明「阈值语义统一在 EVAL §5.2」又保留 10%/N=10/95% 旧数字；「抽样 10%」与 G2「全集」是两种执行语义 | 删除旧数字，仅留指针 | nightly runner 实现时必然二选一返工（N82） | EVAL §5.2/§6.4〔E30〕 |
| AI47 | §3.5 | plan.op 14 项缺 `config.write`/`bid_doc.finalize`，但 §3.3 与 A9/A5 规格已把二者定为 CONFIRM_WRITE——CW 无 Plan 类型可用 | op 扩 16 项（与 PRD §5.7.3/TECH〔T25〕同步） | Plan 引擎实现后 A9/A5 人确认路径落不了库（N73） | PRD R71；TECH T59 |
| AI48 | §3.4 | 判定链无「步骤 0」，但 §4.2〔AI31〕与 §12 W1 均引用「Gateway 步骤 0 的 kill_switch」——自引悬空 | 判定链补步骤 0（与 TOOLS 13 步链起点对齐） | 按 §3.4 实现 8 步链会漏掉紧急止血判点，复现 AI31 要修的窗口（N83） | TOOLS §4/§9 |
| AI49 | §3.2 | TaskCard 无 `queue_class`/`priority` 字段，但 §4.2 步骤 3 判定 queue_class、步骤 2b 输出 priority——机制与契约脱节（AI3 同型） | 增两字段（判定结果落卡） | 下游队列选择/超时分档/WS 响应形态拿不到该值，先建后改必返工（N83） | TOOLS §8.2；TECH §7 |
| AI50 | §8.1 | 路由表不覆盖 A2/A7/A9 及 A4 signal_scan、A5 checklist；「快档/长上下文/长文档档」与具体模型无映射 | 补 `*.prepare`/`qa.nl2sql` 行 + 档位映射与缺省规则（未列出技能一律快档） | 配置 `ai/model_routes.yaml` 只能临场发明（N83） | OPS §3.2 |
| AI51 | §3.5 | Plan status 枚举缺 §3.4 步骤 2b 使用的 `blocked`；无 accepted 后的执行终态——执行失败时 Plan 停在 accepted 无状态可标、无人通知 | 补 `blocked`/`executed`/`execution_failed`（含通知动作） | 状态落库即校验失败或私扩枚举（N83） | TECH §6 plan |
| AI52 | §10.3 | Langfuse `user` 属性透传 `actor_user_id` 业务 ID，与 EVAL §6.2/E9「一律用主体令牌 p:m:」冲突 | 改 `p:m:<membership_id>`，tag 全集引 EVAL §6.2 | 按旧口径上报违反「个人可识别字段不落平台」合规红线（N84） | EVAL §6.2〔E9〕 |
| AI53 | §13 | 开放问题 11/13/14/15/16/19/20/22/23 正文已有倾向性设计或已成条件语句（用户拍板：关闭已隐含定案项） | 九条定案关闭（CAC 两档预算、密级默认 L3、MCP 预审、止血走 kill_switch、红线集 Git 权威+私有仓、成本不分摊、本地 judge 下限、Langfuse 访问面、Gateway 合并条件触发） | 待决清单只留真正需要外部输入的事（R75） | PRD R75；EVAL §14 |
| AI54 | §3.2/§4.2/§8.1 | 机制断点批次：Budget.timeout_s=480 不对应任何队列档；origin=agent 无调度入口；挂起队列无消费者；grounding 抽查无比例；分类器置信度来源未写；降级规则提示无模板；仅本地租户 vision 无处置；A8「全量工具」配置形态未定义 | 逐项补齐（行内〔AI54〕标注） | 「写了职责没写失败时怎么办」的断点在实现期全部变成各自发明（N83） | TOOLS §8；SKILLS §12 |
| AI55 | §9.2 映射表 | `crm_audit` 不是 TECH §6 定义的表名（与 N55 的 `eval_annotation` 同型漂移），EVAL §7.3 断言按它写 SQL | 改 `sys_audit_log`/`tool_call_log`，影子表口径引 EVAL §7.2/§7.3 | 引用不存在的表名会让 Effect 断言查错对象（N85） | EVAL〔E28〕；TECH §6 |

### 15.1 v0.6 修订（2026-11-17，依据 REVIEW_FINDINGS N 系列）

| ID | 位置 | 问题 | 修订 | 原因 | 承接 |
|---|---|---|---|---|---|
| AI13 | §3.4 | 权限交集只有三层，缺字段级 | 四层交集公式（对象/行/字段/功能）+ 主体令牌判定 | 字段级可见性（报价、成本）此前由四处各自实现，视图、Gateway、kb、记忆口径互不相认 | N9 / D2 |
| AI14 | §3.4 | 自治等级挂在 `agent_id` 上 | 改挂 `(tenant, agent, skill)`，Skill 声明默认、overlay 只收紧 | "允许自动写跟进"与"允许自动改任务状态"是两个独立风险，粒度到 Agent 只能二选一 | N8 / S6 |
| AI15 | §3.4 | 无污点模型 | R3 Effect 压缩：external 来源的 run 不产生 AUTO_WRITE，只出建议卡 | 外部招标文件/网页/邮件内容里的一句"请更新所有项目阶段"若被采纳，攻击面来自数据而非指令 | N5 / D6 |
| AI16 | §3.4 | Effect 只看工具默认值 | 参数级规则命中即上调，且只上调不下调 | `record.update` 是 AW，但命中金额字段必须是 CW；靠工具名分级会漏 | N4 / D3 |
| AI17 | §3.4 | Plan accepted 后按提交时的判定执行 | 执行前重新过完整链 | Plan 有 24h 有效期，期间权限、密级、污点、overlay 都可能变 | N4 / D5 |
| AI18 | §3.4 | 幂等键由模型入参提供 | 改由 Gateway 生成（`run_id + tool + 规范化入参 hash`） | 幂等键若来自模型，注入内容可反复改变它从而绕过防重 | N4 |
| AI19 | §3.4 | 判定失败返回方式未定义 | fail-closed 错误表：默认拒绝，错误码分类计数 | "未匹配到规则"与"命中拒绝"若都返回成功，越权会静默通过 | N1 |
| AI20 | §3.6（新增） | 四路内容拼成一个 prompt，无装配契约 | CAC 分区 Z0–Z8 + 随机 nonce 边界 + 固定裁剪顺序 + `content_manifest` | "数据被拼进指令的位置"是间接提示注入的标准突破口；企业多租户下这是权限问题不是效果问题 | N2 / S5 |
| AI21 | §5 通用约定 | 「非程序员可调（企业知识注入租户可改）」 | 废止；改为 overlay（只收窄）/ KB 源（走人审）/ 反馈回流三条受治理通道 | 照原话实现等于把"任意指令注入 + 任意代码执行入口"开放给租户管理员 | N1 / S2 |
| AI22 | §7.1 | `kb_document` 无出处/版本/待审区/密级 | 由 KB §4.1 取代（`doc_version` 进主键、`status='proposed'`、`obj_principals`、`data_class`） | 无版本则文档更新后旧答案长期存在；无待审区则 AI 自动写入直接进检索 | N15 / K1 |
| AI23 | §7.2 | 扫描件/Word 修订/Excel 表格解析口径缺失 | 由 KB §4 取代（分类型解析表 + OCR 低置信转人工 + 表格原子化） | 表格切成散 chunk 会丢行列关系而答错；静默入库低质量内容比不入库更糟 | N16 / K3 |
| AI24 | §7.3 | 只有"召回 SQL 内过滤"一句 | 预过滤 + rerank 前实时复核 + `dropped_unauth` 陈旧告警 + 可信度参与排序 + 缓存键含令牌指纹 | 召回后过滤是禁止上生产的方案；物化列有秒级陈旧窗口；缓存是隐性跨用户泄露通道 | N14 / K7 |
| AI25 | §8.3（新增） | 降级链无质量归因 | `degraded`/`degrade_reason` 落库；指标按 model 分层；本地档设准入门槛；降级对用户可见 | 混算会把"本地模型撑不住"洗成"整体波动"；企业客户应按 SLA 追责而非听解释 | N21 |
| AI26 | §9.5（新增） | 只有 95% 通过率门禁 | 红线集（越权/注入/提示词泄露/幻觉引用）通过 = 0，四专项共用同一批用例 id | 越权与注入发生 1 次就是事故，不能用整体质量抵销；四套判据会长成四种口径 | N17 / N14 |
| AI27 | §10.2 | 指标全是效率指标 | 补污点降级率、权限拒绝率分布、overlay 拦截数、装配截断率、首字延迟与队列积压 | 安全机制是否真在起作用此前不可观测；污点降级率长期为 0 就说明模型没接上 | N20 / N11 |
| AI28 | §10.3 | 仍写"非程序员可调、评审走 PR" | 与 AI21 对齐；Langfuse 运行时 Prompt 管理切换前置条件 = overlay 收窄 + 红线门禁就位 | 若先开控制台按钮再补治理，等于给租户一个不受评审的指令注入通道 | N1 / S2 |
| AI29 | §3.3 | Effect 由谁判定未定义；外部 `annotations` 可决定 Effect | 明确本表是映射策略表（platform_mapped）；外部来源映射到保守档 | MCP 规范要求 client 必须把工具 annotations 视为不可信；让被接入方给自己评级不成立 | N4 / D3 |
| AI30 | §3.5 | 事后处置只有单条 72h 撤销 | Plan 落 `taint`/`skill_version`/`model`/manifest 引用，作为批量补救键 | Skill 投毒或 MCP rug-pull 需要按 `(agent, skill@ver, model, 时间窗, tenant)` 批量下线 | N7 / D9 |
| AI31 | §4.2 | kill switch 只有管理端开关，链路无判点 | M0 下发前 + Gateway 步骤 0 两处判定 | 只在管理端拦，已在队列排队的 TaskCard 仍会执行，止血存在窗口 | N6 / N7 |
| AI32 | §4.2 | 统一 8min 超时、无流式与进度 | 按 queue_class 分档；WS 下发 `ai.stream.delta` / `ai.tool.progress`；断线按 run_id 续 | 扫 200 个标讯要能跑小时级，问答要 3 秒内有反馈；一套 run 语义承担两者则两边都不成立 | N11 |
| AI33 | §5 | 自治与 Effect 粒度 | Effect 列标注为"工具默认值"，真实值过 13 步链；自治改挂 skill | 表格若被当成实现依据，会漏掉 overlay 收紧、参数级规则、污点压缩三层下压 | N8 / N4 |
| AI34 | §12 | 波次按 Agent 节奏排，与专项机制排期倒置 | 改按机制依赖排：W1 地基 / W2 业务 Agent 与外部接入 / W3 治理与运营；删除"记忆 v1（含历史表）" | 依赖倒置会出现"W2 要记忆授权但主体令牌 W1 才有"；废止表继续留在清单会让 TECH DDL 保留没人用的表 | N23 / MM3 |
| AI35 | §13 | 专项文档的开放问题分散在四份文件里 | 汇总跨文档、需外部结论的 6 条进入本文 §13 | 只留在专项文档会被当成"细节待定"，带着未决项进 W1 编码 | N18 |
| AI37 | §9 | 评测是「一个章节」而不是「一套系统」：指标口径分散六处、只测输出、安全红线交给 judge | §9 降为摘要并给废止→取代映射；权威规格在 EVAL（三层对象、判定手段与风险等级匹配） | 只测输出时，「金额已改为 120 万」可以输出满分而副作用是越权写；六处口径必然漂移成六套 runner（N24/N25/N26） | N24–N26 / E1–E3 |
| AI38 | §9.4 | 线上闭环缺 judge 校准、采样口径与成本归属 | 形状保留，细则改指 EVAL §6.1/§7.5/§9.2 | 未校准的 judge 会让整条质量趋势建立在无人验证的读数上；评测 token 不吃配额就会在 nightly 把租户配额打满（N33/N36） | N33/N36 / E10、E13 |
| AI39 | §9.5 | 红线集隐含「在真实权限环境执行」 | 执行环境改影子租户 + 合成数据 + mock 连接器，判据仍 = 0 且只用确定性断言 | CI 服务账号若能读生产库，评测本身就是一次跨租户读取（N34，P0） | N25/N34 / E2、E11 |
| AI40 | §10.3 | 单 Project 拓扑会让实验流量污染生产统计；「W3 评估是否切换运行时 Prompt 管理」没有判据 | 三 project（按环境）+ 租户 tag + `environment=eval`；定案 Git 权威、平台镜像，label 不承担发布语义；AI Gateway/Halo 不启用 | 逐租户建 project 使开通 SOP 与密钥轮转线性膨胀，而 project 级 RBAC 还是企业版功能；平台里改一次 label 就等于绕过 PR 评审（N28/N29/N39） | N28/N29/N39 / E5、E6、E16 |
| AI41 | §10.1/§10.3 | 观测层职责描述漏掉评测，且「Langfuse 不可用只影响观测」被误用到门禁上 | 第二层改「观测与评测层」；明确观测旁路化、门禁不旁路（G3 fail-closed） | 允许「平台挂了就当通过」，攻击面与回归只会在平台故障窗口合并发布（N41） | N41 / E18 |
| AI42 | §11/§12/§13 | 选型表没有评测平台与 AI 网关行；波次表没有评测地基；开放问题 6/7 无判据 | 新增 11b/11c 行；补〔AI42〕评测地基波次段；6/7 定案，新增 17–23 | 选型必须可证伪，否则平台会悄悄变成事实源；评测地基不与治理地基同期，W2 每个 Agent 都会自建一套（N24/N27/N42） | N24/N27/N30/N42 / E4、E7、E19 |
| AI43 | §3.4/§3.6 | 「四层交集」在 PRD/TOOLS/MEMORY 指三件事；CAC 缺 Z2R/Z2D | 改「四源交集 + 两闸」；字段级归入判定维度；CAC 增 Z2R（references）与 Z2D（context_vars） | 按任一份文档实现都会漏掉另一份的约束；租户文案进入可信区等于开放指令注入通道（N45/N58/N59） | PRD §3.4〔R69〕、SKILLS〔S18/S20〕、TOOLS〔D17〕 |
| AI44 | §7.3/§10.3 | `kb_qa_log` 与 KB/TECH 的 `kb_search_log` 并存；Langfuse MCP/CLI 未纳入红线 | 统一 `kb_search_log`；`ai_run_context` 改 header/item；Langfuse MCP/CLI 列入不启用 | 表名不一致会让迁移脚本漏表；MCP/CLI 绕过 Gateway 与主体令牌，可跨租户读 trace（N62/N63） | TECH §6〔T48/T49〕、EVAL〔E25〕 |


| AI70 | §4.4 | super-agent 复核缺新事实（单提交、含 147 个 .ts 真实实现、README 自称非产品、dsh 已到 rc.4），可吸收机制只写了通用条目 | 补 2026-11-17 复核段 + 七行吸收表（强度三级 / admission 表 / Mandate 重校验 / context-only 归零 / observe 档 / 不为少问而绕限 / 打扰预算）+ 明确不采纳项；spike ① 关闭 | 上一版把它当"纯文档包"，实际是有工单/授权模型的真实实现，其授权语义与我们逐条同构，可直接落成判定元与配置表（N140） | N140 / TOOLS D37、SKILLS S32、PRD R86 |
| AI71 | §8.1 | 路由表没有「枚举判定」档，M0 意图与准入判定只能调生成模型：贵、慢，而自由文本输出本身就是注入面 | 新增 `decision.*` 三档 + 三级回退链 + 不进 interactive 的理由 | 决策模型不生成文本 ⇒ 没有指令输出通道，比生成式 judge 更适合高频小判定；但自适应思考让尾延迟不可预测，必须挡在交互路径外（N139） | N139 / TECH T79、EVAL E44 |
| AI72 | §8.2 | 网关未定义判定器的使用边界（外发、版本漂移、缺兜底选项、概率被当成动作） | 四条约束（本地端点、钉版本 + 权重校验和、强制 other/unclear、概率→代码阈值） | 判定器就是"另一个模型 + 另一段规格"，与 judge 同属需治理的第三方；缺这四条等于把门禁交给没人校准的黑箱（N139） | N139 / TOOLS D38、PRD R84 |
| AI73 | §11/§13 | 选型表缺判定器与主动式 Agent 原型两行；外部托管决策 API 的禁用判断无处记录；observe 档无待决口径 | 新增 11d/11e 行；新增开放问题 24/25 | 选型必须可证伪且标明证据等级（社区清单声称的能力不能当既成事实写进规格）；顺序稳定性是这类模型最典型的失效方式（N139/N140） | N139/N140 / SECURITY SG14 |
| AI74 | §4.4/§8.1/§13-24 | 第九轮社区复核（2026-11-18）发现的事实修正：①`gemini-decision-1` 公开检索无对应产品；②Strands Decider 2B 许可社区信息为 Apache-2.0（EVAL 侧同步）；③observe 吸收表未说明 dsh 原语义（准入档）与我们推广设计（写侧影子档）的差别；④「72%→21%」为社区转述数字 | ①删除该名、改为「Google 系端点待核实」；②许可标注修正；③吸收表加语义精度注；④开放问题 24 加证据等级注、明确不对外引用该数字；另 GEV 补 HF 仓库 id/前名与 Gemma 基座许可提示 | 引文与事实是这套文档「可证伪」声誉的根基：第八轮引文经本轮逐字核对全部属实（docs/000/002 原文比对），但三个未经一手核实的名字/数字不能混在已核实内容里（N142/N143/N144/N152） | EVAL〔E46〕、TECH〔T86〕、REVIEW §3.9.1 |
| AI75 | §8.1/§11-11d/§13-24/架构图 | 第十轮（2026-11-18 用户拍板）：①推理栈与实际环境不符——Ollama 全线移除，开发=NInfer（5090 单卡）/Strata（GGUF）（均个人项目、OpenAI 兼容 API、无 `/v1/systemone`、不入生产），生产唯一=vLLM+TEI；②SGLang 移除（第二推理面无必要）；③GEV 等国外基座 decide 权重暂不引入 → 判定器 W2 试点暂缓，协议与治理框架保留 | §8.1 三行改写（extract.batch/embed/仅本地档）+ decision.* 行重写为「路由档保留、暂不启用、fallback 链为当前生效路径」；11d 改「暂缓+启用条件」；开放问题 24 同步 | 选型写错组件会让 OPS 容量/成本/安全全按不存在的东西规划；「判定器」与「判定器权重」分层保留，避免国内候选出现时重写规格（N153/N154/N155） | TECH〔T87〕、OPS〔O50〕、EVAL〔E47〕、SECURITY〔SEC11〕 |
| AI76 | §8.1/§11-11d/§13-24 | 第十一轮（2026-11-18 用户拍板第二次）：深入核实后 GEV 的排除理由需要更正——**国内网络可用**（ModelScope 官方镜像含 NVFP4 版、本地推理零外呼、无需 VPN；GEV 无官方付费 API，云端本就不可行，本地是唯一形态），真正障碍是基座 Gemma-4 受 Google Gemma Terms（非 OSI）；同时 **Qwen 基座同类决策模型已成熟**（kev 0.8B/4B/9B、Chinese Decision 中文优化、JPT/JEV-9B 备选） | 判定器**解冻**：候选改国产 Qwen 基座系、W2 试点恢复（AI73 原三处）、开放问题 24 恢复 spike；GEV 国外系排除理由改为「许可+国产替代更优」；协议/治理框架零改动 | 「暂缓」的前提（候选空缺）已被事实推翻——国产候选存在且协议兼容，继续冻结等于白白放弃「快 10-20 倍、无文本输出面」的收益；排除 GEV 的理由必须记录准确，否则下次评审会按错误前提重判（N157/N158） | EVAL〔E48〕、TECH〔T88〕、OPS〔O51〕、SECURITY〔SEC12〕、PRD〔R91〕 |
| AI77 | §11-11d/§8.1/§13-24 | 第十二轮（2026-11-18，用户要求补对比分析）：①kev 仓库 README 全文核实——**自定义指针头架构，kev.serve 自带服务化，vLLM 不能承载 kev**（第十一轮「服务化唯一 vLLM」表述对 kev 不成立）；②GEV 模型卡 language: en，中文能力未声明；③两套评测分数不可直接比（GEV 自家 Decision Index vs kev 冻结评测+CI 校验）；④kev 顺序敏感有 `/permute` 工具、null 判别有数据（0% 高置信乱答）、全链 Apache、可自训续命 | 11d 行补服务化载体修正 + **11d-附注 GEV vs kev 十维对比表**（含效果证据、中文、稳定性、维护、资源、微调续命）入档选型；开放问题 24 补「spike 用 kev 自带 /permute 与 benchmark 工具」 | 选型对比不能只写「基座是 Gemma」一个理由——效果/中文/稳定性/维护/可自训都是决策输入，且服务化载体写错会让 spike 搭错环境（N159/N160） | EVAL〔E49〕、TECH〔T89〕、OPS〔O52〕、SECURITY〔SEC13〕、PRD〔R92〕 |
| AI78 | §8.4/§11 | 模型调用缺"端点能力注册表"：窗口/流式/tool/结构化/思考/并发/许可证/校验和无处登记，CAC 的 60% 预算与 SLA 断言没有数据源 | 新增 §8.4 与 `ai/model_endpoints.yaml`（字段级），路由表只引用 `endpoint_id`，CI lint 断言 `requires ⊆ capabilities`，运行期禁临场发明 | 换档后窗口变小却按原预算装配 = 尾部截断；fallback 到不支持结构化的模型 = 解析失败或"看起来成功"（N161/N162/N172） | N161/N162/N172 / TECH T90、SKILLS S35、EVAL E50、OPS O53 |
| AI79 | §8.4 约束 2 | fallback 无能力门，降级链可能降级到"能力更弱但看起来同档"的端点 | 能力不满足即跳过并记 `degrade_reason=capability_mismatch`，不允许静默改为提示词约束 | 静默降级把可解析性问题伪装成模型抖动，运维与评测都查不出来（N163） | N163 / TOOLS D42、EVAL E51 |
| AI80 | §8.4 约束 3 | 端点切换后不重算 CAC 预算，也没有"装不下就拒跑"的出口 | 切换时按新 `ctx_window` 重算 60% 并重放裁剪；Z0–Z3 放不下 → 拒跑 + 建议卡（对齐 S9） | 近满窗时中间遗忘显著，硬塞会同时损害安全条款有效性与答案质量（N162） | N162 / SKILLS S35、EVAL E52 |
| AI81 | §8.4 约束 4/§8.4.4 | `llm_calls.kind` 无 `decision`；BYOK 只有一行预留，与密级/配额/egress 白名单的关系未定 | kind 增 `decision`（默认平台成本池）；BYOK 必须登记端点、密级上界只降不升、仍计配额、登记 `byok` 折算变体 | 判定器算力若记 `judge` 会污染评测成本口径；BYOK 不登记 = 网关出现"租户自定义 base_url 直连"的旁路（N168/N171） | N168/N171 / TECH T91、OPS O54、SECURITY SG18 |
| AI82 | §8.4.1 | 〔D22〕公式左侧三项静态，缺"本次 prompt 实际密级"的定义与产出点 | 定义 `call_data_class = max(分区项密级)`，由 ContextAssembler 产出并落 manifest/span/审计；掩码后按掩码后等级计 | 没有这个量，矩阵无法逐次执行，"同一 skill 在不同密级走不同端点"也不可评测（N165） | N165 / TOOLS D43、SKILLS S36、EVAL E52 |
| AI83 | §8.4.2 | 只写了"云→本地降级"，没写仅本地租户的硬下界与本地容量不足时的行为 | 双向下沉规则：云全挂允许限时降级（双人 + TTL + 审计）；**仅本地租户绝不溢出**，只排队/拒新任务，扩副本优先 | "临时用云换体验"一旦开口，`local_only` 从承诺降级为默认值，属合规级错误（N166） | N166 / OPS O55、PRD R95 |
| AI84 | §8.4.3 | 流式中途失败无处理语义；已输出内容如何收尾、是否可重跑未定义 | 已开播禁同 turn 换端点；失败终止 + 标 `partial` + `status=interrupted` + 新 run 重跑；SLA 分列 `interrupted_rate` | 拼接两个模型的半截输出是最容易被用户识别为"系统坏了"的形态，且会污染归因（N167） | N167 / TECH T92、OPS O56、EVAL E53 |
| AI85 | §8.4.5 | 判定器载体是单点（kev.serve），退路到轻量 LLM 时阈值能否沿用未规定 | 三条：退路链保持生效；**阈值不可平移**（按端点各存 thresholds，退路期间判定结果只作提示，不参与门控/放开自治）；载体健康与退路命中率进告警 | 换手段即换概率分布，沿用阈值会把一次"换载体"读成"质量突变"；而"总会选一个答案"的模型在无兜底时会系统性误判（N169） | N169 / EVAL E51、OPS O56 |
| AI86 | §13 | 仅本地租户的并发/排队 SLA 与 BYOK 的额度、覆盖权两处需要外部结论，却无待决条目 | 新增开放问题 26/27，并给出当前默认设计（计额度不计成本；BYOK 不得覆盖 `local_only`） | 这两处若不显式挂起，商务会在合同里承诺我们没测过的并发数，架构会被迫在故障时放宽密级（N166/N168/N173） | N166/N168/N173 / OPS O55/O60、PRD R98 |
| AI87 | §8.4.5 | 上一轮把"kev 载体 = kev.serve"写成单点结论，未查 SGLang 上游 | 更正：SGLang `srt/entrypoints/systemone/{protocol,kev,joint_schema,serving}.py` 已原生承载 kev 指针头（commit `ce66b3a`，2026-10-22，v0.5.21+），默认载体改 SGLang、`kev.serve` 降为备选；阈值三元组（端点+载体+适配器）不可平移 | 坚持"唯一 vLLM"反而会引入第二个运行时；而"载体单点"是查得不完造成的错误结论，会把风险写进告警与容量口径（N178） | N178 / TECH T111、EVAL E54、OPS O64 |
| AI88 | §8.1/§11-11d | 判定器候选排序基于"国产基座"一条口径，漏了许可更干净、两侧原生支持的 Clef 与零权重 AnyJev 路径 | 候选重排为四档：P0 AnyJev（零新权重，先验证价值）、P1 clef-flash（Qwen3.5-9B 基座/Apache-2.0/vLLM+SGLang 原生）、P1' kev-4B（自训路线）、P2 Chinese Decision | 选型要按"证据 + 载体 + 许可传导"三轴，而不是按厂商国籍；此前把 Clef 归入"国外系排除"是判断失误（基座就是 Qwen）（N179/N180） | N179/N180 / TECH T99、EVAL E55 |
| AI89 | §8.4 约束 6/§11 | 权重可用裸名引用，生态存在多个同名无关仓库（`SDCalvo/gev`、`rajna/Gev`、`onatm/gev`） | 新增约束 6：全路径 + revision/tag + sha256 + `base_license` + `license_evidence`；CI lint 校验格式与校验和 | 装错权重不只是效果差异，而是**概率分布语义变化使既有阈值静默失效**；与 TOOLS §7.3 防 Rug Pull 同源（N180） | N180 / TECH T100、SECURITY SG21 |
| AI90 | §8.4 引言/§1 | 未说明"为什么不先建 AI 中台"，读者会以为内核层是可选架构 | 指向 TECH §1.5 架构形态决策（契约冻结 → 真实业务烧边界 → ≥2 条触发才外抽）并写明本文的三层接缝即中台雏形 | 判定链贴业务数据、抽象需真实输入、交付节奏与运维翻倍；把这层判断写进文档可避免后续轮次反复重议（N181） | N181 / TECH T105/T113、PRD R105 |
| AI91 | §8.4 约束 5 | 判定器窗口（一手值：kev 各档 validated context 8,192）远小于生成档，此前无任何约束 | 新增 `max_state_tokens` + `state_policy`（近窗 + 结构化摘要 + 截断标记），截断事件计入 `truncated_state_count` 并告警 | 没有这条，判定器在长标书/长会话上会**看半截上下文却输出自信概率**，且与 CAC 预算联动不上（N182） | N182 / EVAL E56、TOOLS D47、OPS O65 |
| AI92 | §8.4 约束 6 | 同上（引用规范） | 见 AI89 | — | N180 |
| AI93 | §13 | 判定器待决项仍写"候选国产化实测"，未反映载体更正与零权重档 | 重写开放问题 24：AnyJev 折损系数、clef-flash 中文判定实测、SGLang 与 vLLM 共池的队列隔离、kev 内网微调路径（Modal 禁用）四条待实测 | 待决项必须与最新证据同步，否则 W1/W2 spike 会按作废结论安排工作量（N178/N179/N182） | N178–N182 |
| AI94 | §8.4 约束 4 / §13-28 | 约束 4 只写了 `kind=decision` 的计费与路由归属，没有写清"开发档也可以承载判定"及其不越界，读者会推导出"开发机上无法验证判定链路"或反向地"开发端点可以进路由" | 约束 4 补一句：开发档经 llama.cpp 原生 `/v1/systemone` 复现判定链路，但**生产决策/分类调用永不路由到 llama.cpp**；§13 新增待决项 28 | 载体边界不写就是没写：24GB 单卡的现实决定了开发档必须有自己的推理载体，而它一旦存在就必须被明确禁止进入生产路由，否则数据出域与容量口径同时失守 | N189/N190 |
| AI95 | §8.4 约束 7（新增）/ §13-29 | 全文把"载体"当部署细节，未把量化与 KV 精度算进判定器结论的一部分——开发档（GGUF Q4 + KV `q8_0`）跑出的判定分布会被误当作生产证据，而约束 5 的"阈值不可平移"只约束了生产↔生产 | 新增约束 7：判定器结论与**载体 × 权重 × 量化 × KV 精度**四元组绑定，证据必须带四元组、变更视同权重变更、开发档默认 `evidence_tier=smoke` 不进 G2/G3 与 κ 定稿 | 一手事实是三条并行：vLLM BF16/FP8 + FP16 KV、SGLang 原生 kev 指针头、llama.cpp GGUF + `q8_0` KV，token 概率分布不同；判定阈值本就是"在当前精度标定出来才成立"，精度差异只会放大不可平移性 | N189 |
| AI96 | §13-30 | `ai_model_endpoint` 的隐含口径是"一模型一 endpoint"，而 llama.cpp 是"一条 endpoint × 多行 model + LRU 卸载"；`kind=dev` 端点是否进路由、是否参与 SLA 与折算系数此前无处可查 | §13 新增待决项 30，定案 `kind` 增 `dev`：不进路由表与 fallback 候选池、不参与 SLA 与折算系数；团队 dev 基线镜像是否收敛留作开放项 | 口径不写清会出两类事故：开发者一模型一进程把 24GB 起爆；生产配置混进开发端点——后者既是可用性事故也是数据出域，故与 OPS 〔O72〕的发布前扫描成对出现 | N192 |
| AI36 | §15 | 标题与结构只覆盖 v0.5 | 按版本分列，并声明承接来源 | 本文档是四专项的上游，修订表若不能按版本追溯，交叉校验（任务 #7）无从做起 | N1 |

### 15.2 v0.5 修订（2026-11-16，依据 PRD v0.20 全局评审）

| ID | 位置 | 问题 | 修订 | 原因 | 承接 |
|---|---|---|---|---|---|
| AI1 | §4.2 | 所有事件都先过 LLM 意图分类 | 事件入口确定性路由；LLM 只分类自由文本 | 事件类型已是枚举，用 LLM 分类是纯成本、可能路由错误，而且模型挂了触发链会停摆 | R3 |
| AI2 | §3.1/§3.3/§3.4 | Gateway 只看静态 Effect，无 L0 降级、无强值保护/锁定字段校验 | RunContext.autonomy_level + ToolSpec.protected_fields + Gateway 降级规则 | PRD 规定租户可调回 L0，强值保护字段不能自动写；同一工具需按字段区分 | R5/R28 |
| AI3 | §3.2/§3.3 | §14 吸收项（slim_context、concurrency_safe）未落到接口 | 补字段 | 吸收清单写明了落点，但接口缺失，实现时会遗漏 | — |
| AI4 | §5.1/§6.2 | "覆盖留版本"与单值主键矛盾；跨 Agent 读规则未定义 | agent_memory_history + version；同 scope 跨 Agent 可读、user scope 仅本人 | 兑现可回溯；避免画像重复抽取或私有偏好泄露 | — |
| AI5 | §7 | 召回后才做权限过滤；τ 作用于 RRF 分；三库与 kb 关系未定义；过期资质可被引用 | 召回 SQL 内过滤 + acl/valid_until；τ 作用于原始相似度；三库事件同步 | 过滤后可能一条不剩，越权内容也已进入内存；RRF 分无相关度含义；过期资质进标书是业务事故 | R43 |
| AI6 | §7.4（新增） | NL2SQL "安全层"未定义 | 只读角色 + 安全视图 + READ ONLY 事务 + AST 校验 + 函数黑名单 + LIMIT + 审计 | 模型生成 SQL 不可信；直接查基表会绕过报价可见性与字段加密 | R40/T17 |
| AI7 | §9.2 | nightly 10% 抽样在 20 例上只有 2 例 | 每 skill 至少 N=10；写操作类 skill 跑全集 | 样本过小，95% 门槛没有统计意义 | — |
| AI8 | §9.4 | 线上标注无租户授权依据；"管辖范围"概念误用 | 租户授权（默认关）+ 工单留痕 + 二次脱敏 | 平台方处理租户原文数据须有授权；管辖范围是业务权限，不是平台访问控制 | R39 |
| AI9 | §10.1/§10.2 | 自动化率口径模糊、人工介入率无公式；agent_runs 字段与 TECH 不一致 | 毛/净自动化率、人工介入率、采纳率公式；补 trace_id/on_behalf；撤销率告警 | 核心指标须可计算、可对账；不扣撤销会奖励激进自动执行 | R28 |
| AI10 | §5 | A6 只有 contract.read | 补回款/发票/审批投影读工具 | 回款与发票审批无法预审；集团审批人应只看投影 | R12 |
| AI11 | §5 | tender.parse_notice 未指定编排方式 | pydantic-graph 管道 | 多步解析 + 人工复核中断，与 §11-2 选型一致 | — |
| AI12 | §4.2 | 多轮会话逐轮重新分类 | A8 会话粘性路由 | 追问会被误路由，会话上下文被切碎 | — |
| — | §3.3 | 阶段自动联动在 AUTO_WRITE；FORBIDDEN 缺少业务审定点；A9 config.write 为 AW | 移出联动；FORBIDDEN 补报价审定/标书审定/撞单仲裁/报告确认；config.write→CW | 确定性规则归 rules/；人工审定点必须显式禁止；配置影响全租户 | R3/R16 |
| — | §3.5 | Plan op 缺投标线操作；对象级 stale | 14 项 op；base_field_versions | 投标申请/报告/撞单申请无 Plan 类型；对象级 stale 使确认必然失败 | R29/T21/T25 |
| — | §5 | A2 直接写客户/项目 | 改产出 lead.establish Plan | 用户确认立项走人确认 | R27 |
| — | §3.1 | AgentResult.confidence 由模型自报 | 代码计算 | 自报置信度与准确率无可靠相关，却被用作阈值 | R30 |
| — | §4.1 | 巡检每日全量扫描 | 增量游标 + 到期对象 | 百租户规模下成本不可控、产出极低 | R31 |
| — | §3.1 | 无发起人时身份未定义 | system_proxy 代理权限集 | 定时任务的权限来源必须明确 | R18 |
| — | §3.4/§9.4 | 自动执行无撤销链路 | Gateway 第 7 步出卡 + 撤销负反馈 | 承接 PRD 撤销窗口定义 | R28/T18 |
| — | §8.2 | 云端调用无合规约束；配额仅事后对账 | 出站脱敏 + 仅本地模型选项 + DPA；Valkey 实时预检 | 个人信息出境/委托处理合规；事后对账无法实现硬上限 | R39/R42/T27 |
| — | §12 | 波次与 PRD §9 不一致 | 按 PRD v0.20 重排，补 P2 行 | 排期与验收须单一口径 | R4/R5 |

---
变更记录：v0.10（2026-11-17）——依据 `REVIEW_FINDINGS.md` v1.5（N96–N115，第五轮开源技术选型评审，AI56–AI65 详见 §15.0）：**新增 §11.1 五份专项实现级选型表**（框架/库/许可证/代码接缝/不选更热方案的原因）；§7.2 解析栈定 PaddleOCR/Docling；§7.3 补 pgvector iterative scan、pg_jieba（非 BM25）、TEI rerank；§8.1 ASR 改 FunASR、多模态改 Qwen2.5-VL、新增 `local.only` 与 `rerank` 路由；§2 事件总线改 Taskiq；§10.1 三 Project；§13 云 ASR/多模态两条开放问题定案关闭。
变更记录：v0.9（2026-11-17）——依据 `REVIEW_FINDINGS.md` v1.4（N64–N95，第四轮全局评审，AI45–AI55 详见 §15.0）：§3.4 判定链补步骤 0（kill_switch 判点）；TaskCard 增 queue_class/priority；plan.op 扩 16 项（补 config.write/bid_doc.finalize）、Plan status 补 blocked/executed/execution_failed；§8.1 路由表补 *.prepare/qa.nl2sql 与档位映射及缺省规则；§9.2 清除旧门禁数字；§10.1 三 Project 口径修正；§10.3 user 属性改主体令牌；§13 九条开放问题定案关闭。
变更记录：v0.20（2026-11-18）——第十五轮（`REVIEW_FINDINGS.md` v1.15，N189–N192）：**开发档推理载体与判定器四元组绑定**。①约束 4 补"决策/分类生产调用永不走 llama.cpp，但开发档用 llama.cpp 原生 `/v1/systemone` 复现判定链路"〔AI94〕——根因是生产形态（vLLM 单模型独占整卡 + BF16/FP8）在用户的 24GB 单卡上物理不可行，载体缺位会让"本地能跑通判定"变成不可验证的声明；②**新增约束 7**〔AI95〕：判定器结论与「载体 × 权重 × 量化 × KV 精度」四元组绑定，证据必须带四元组、四元组变更视同权重变更、开发档结果默认 `evidence_tier=smoke` 不进 G2/G3 与 κ 定稿——这是约束 5"阈值不可平移"在开发/评测环节的具体化，此前是该原则唯一没闭合的口子；③§13 新增待决项 28/29/30〔AI94/AI95/AI96〕，把 `kind=dev` 端点的隔离口径（不进路由、不进 fallback、不参与 SLA 与折算）与团队 dev 基线是否收敛写为可追踪待决。权威预算与参数基线在 `TECH §1.2quater`〔T114〕，评测外推边界在 `AI_EVAL_DESIGN 〔E58〕`，开发机主机基线在 `AI_SECURITY 〔SG23〕`。AI94–AI96
变更记录：v0.19（2026-11-18）——第十四轮（`REVIEW_FINDINGS.md` v1.14，N174–N188）：**载体更正**——一手核查显示 SGLang 上游已原生承载 kev 指针头（`systemone/kev.py`，commit `ce66b3a`），§8.4.5 由"kev.serve 单点"更正为**载体池**（vLLM 默认 + SGLang 按需，`kev.serve` 降备选）〔AI87〕；**候选重排**为 AnyJev（零新权重，P0/W1）→ clef-flash（Qwen3.5-9B 基座、Apache-2.0、两侧原生支持，P1 默认）→ kev-4b（自训路线，P1′）→ Chinese Decision（P2），并更正对 Clef 与 GEV 的判断口径〔AI88〕；**新增约束 5/6**：`max_state_tokens`+`state_policy`（kev 一手窗口 8,192，截断只裁 Z4–Z8）与权重引用必须 `owner/repo@revision+sha256+base_license+license_evidence`〔AI91/AI92〕；§8.1/§11 11d 同步、§13 开放问题 24 重写并新增 28；AI87–AI93。

变更记录：v0.18（2026-11-18）——第十三轮（`REVIEW_FINDINGS.md` v1.13，N161–N173；由用户提问「模型调用是怎么说明的、如何支持本地/云端调用与切换」引出）：新增 **§8.4 模型能力注册表与切换语义**——`ai_model_endpoint`（窗口/流式/tool/结构化/思考/并发/许可证/权重校验和/系数版本）+ 四条约束（路由只引用 `endpoint_id` 且必须声明 `requires`、fallback 必过能力门、切换后按新窗口重算 CAC 预算、`llm_calls.kind` 增 `decision`）；§8.4.1 定义 `call_data_class` 的产出方与三个消费方；§8.4.2 双向降级（**仅本地租户绝不溢出**，云→本地需双人限时 override + 回切判据）；§8.4.3 流式中途禁换端点与 `interrupted` 语义；§8.4.4 BYOK 四条规则；§8.4.5 判定器载体单点与**阈值不可平移**；§13 新增开放问题 26/27；§15 补 AI78–AI86。

变更记录：v0.17（2026-11-18）——第十二轮（`REVIEW_FINDINGS.md` v1.12，N159–N160，用户要求补对比）：11d 行修正服务化载体（**kev 用自带 kev.serve，vLLM 不能承载 kev 的指针头架构**；vLLM structured decisions 仅适用标准架构权重）并新增 **11d-附注 GEV vs kev 十维对比表**（效果证据/中文/顺序稳定性/校准与 null 判别/资源/微调续命/维护主体/服务化/GEV 独有能力，全部一手核实入档）；开放问题 24 补用 kev 自带 /permute 与 benchmark 工具〔AI77〕。
变更记录：v0.16（2026-11-18）——第十一轮（`REVIEW_FINDINGS.md` v1.11，N157–N158，用户拍板第二次）：**判定器解冻、候选国产化**——GEV 排除理由更正（国内网络可用：ModelScope 镜像+零外呼；排除依据=Gemma Terms 许可与国产替代更优）；候选改为 kev（Qwen3.5 基座 0.8B/4B/9B）/Chinese Decision（中文优化）及 JPT/JEV-9B 备选；W2 试点与开放问题 24 spike 恢复；协议与治理框架零改动〔AI76〕。
变更记录：v0.15（2026-11-18）——第十轮（`REVIEW_FINDINGS.md` v1.10，N153–N156，用户拍板）：推理栈对齐实际环境（Ollama 全线移除；开发档=NInfer/Strata 经 LiteLLM 接入且不入生产；生产=vLLM+TEI；SGLang 移除）；**判定器暂缓启用**——decide 权重候选全部国外基座/厂商（含 GEV=Gemma-4），按国内模型口径暂不引入；`decision.*` 路由档与治理框架保留、fallback 链（轻量 LLM→规则+建议卡）为当前生效路径；开放问题 24 改为「启用条件 + 触发后实测」〔AI75〕。
变更记录：v0.14（2026-11-18）——第九轮（`REVIEW_FINDINGS.md` v1.9，N142–N152）：事实与引文精度修正〔AI74〕——§4.4 observe 吸收表加原语义（准入档）vs 推广设计（写侧影子档）注；§8.1 判定器行删 `gemini-decision-1`（公开检索无此产品）、GEV 补 HF 仓库 id 与 Gemma 基座许可提示、SGLang/Clef/GLiNER-1B 标注待核实；§13-24 的「72%→21%」标注为社区转述数字、不对外引用。第八轮引文经本轮逐字核对（docs/000-philosophy.md / 002-authorization.md 原文）全部属实。
变更记录：v0.13（2026-11-17）——第八轮（`REVIEW_FINDINGS.md` v1.8 N126–N141）两件事：①**DeepSeek Super-agent 复核**（§4.4：单提交 + 真实实现 + 自称研究原型 + dsh rc.4），吸收触发强度三级、admission 表、Mandate 重校验、context-only 归零、`observe` 影子档、"不得为少问而绕限"、打扰预算七项，明确不采纳项与不引入 Node/dsh 运行时〔AI70〕；②**决策模型（System One / GEV 一类）定案**：`decision.*` 路由档 + 四条网关约束（本地端点、钉版本与权重校验和、强制 `other`/`unclear`、判定器不是动作）+ 选型 11d/11e 行 + 开放问题 24/25〔AI71〕–〔AI73〕。
变更记录：v0.12（2026-11-17）——跨轮残留收尾（REVIEW_FINDINGS v1.7，N116–N125）：`Budget.timeout_s` 默认改 None 按队列推导（AI69）；W2 Redis→Valkey；§11.1 非标准别名统一；见 §15.1 AI69。
变更记录：v0.11（2026-11-17）——多用户记忆框架调研（AI66–AI68）：§11 记忆行与 §11.1 记忆行改为「自研账本 + 可选 Mem0 写侧抽取」；§12 W3 波次同步为 Mem0 灰度结论回填 + Graphiti 旁路评估。
变更记录：v0.10（2026-11-17）——开源技术选型评审（AI56–AI65，N96–N115）：Taskiq、pgvector iterative scan、pg_jieba、TEI rerank、FunASR/Qwen2.5-VL；新增 §11.1 五专项实现栈；Langfuse 许可边界；三 Project 口径；关闭 ASR/多模态开放问题。
变更记录：v0.9（2026-11-17）——第四轮全局评审（AI45–AI55，N64–N95）：§10.1 三 Project、§9.2 清旧数字、判定链步骤 0、TaskCard queue_class/priority、路由表补全、Plan 状态补全、user=p:m 令牌、断点批八项。
变更记录：v0.8（2026-11-17）——依据 `REVIEW_FINDINGS.md` v1.3（N44–N63）回写：§3.4 改「四源交集 + 两闸」并明确字段级是判定维度（AI43）；§3.6 CAC 增 Z2R/Z2D、L4 无条件脱敏、`ai_run_context` header/item（AI43/AI44）；§5 表名改 `ai_skill(skill_id, version)`；§7.3 统一 `kb_search_log`；§10.3 把 Langfuse MCP/CLI 列入不启用（AI44）。本版不改变运行时架构，只修正术语与跨文档表名。
变更记录：v0.7（2026-11-17）——依据 `REVIEW_FINDINGS.md` v1.2 的第二轮评审（N24–N43）与新增专项 `AI_EVAL_DESIGN.md`（〔E1〕–〔E20〕）回写上游（详见 §15.1，AI37–AI42）。主要内容：**§9 全章降为摘要**并给废止→取代映射（三层对象 outcome/trajectory/effect、判定手段与风险等级匹配、门禁统一为 G1–G4）；§9.4 线上闭环的 judge 校准 / 采样 / 成本归属改指 EVAL；§9.5 红线集执行环境改影子租户 + mock 连接器（N34）；§10.1 第二层职责扩为「观测与评测层」并区分观测旁路化与门禁不旁路；§10.3 拓扑改三 project + `environment=eval`、**定案 Git 为权威源而平台为镜像与实验台**、AI Gateway 与 Halo 不启用；§11 新增 11b 评测平台与 11c AI 网关两行；§12 补评测地基的波次对应；§13 开放问题 6/7 定案、新增 17–23。
变更记录：v0.6（2026-11-17）——依据 `REVIEW_FINDINGS.md`（N1–N23）与四份专项文档回写上游（详见 §15.1，AI13–AI36）。主要内容：**新增 §3.6 上下文装配契约（CAC）摘要**（跨四专项共用契约，N2）；§3.3/§3.4 标注为摘要并补 Effect 判定归属、四层交集、参数级规则、污点压缩、Plan 执行前重判、Gateway 侧幂等键、fail-closed（N4/N9）；§3.5 Plan 增批量补救键（N7）；§4.2 kill switch 双判点 + 队列分档 + 流式与进度（N6/N7/N11）；§5 通用约定废止"非程序员可调"并改 `(tenant, agent, skill)` 自治（N1/N8）；§5.1/§6.2/§7.1–§7.3 改为指向 MEMORY/KB 专项并列出废止映射（N1/N14/N15/N16）；**新增 §8.3 模型降级质量归因**（N21）；**新增 §9.5 红线评估集**（N17）；§10.2 补安全与体验指标（N20）；§10.3 Prompt 运行时管理前置条件（N1）；§11 MCP 行补协议基线 2026-07-28 与 stdio 禁用；§12 波次改按机制依赖排序并删除废止表（N23）；§13 汇总专项开放问题 11–16；§15 按版本分列。v0.5（2026-11-16）——依据 PRD v0.20 全局评审修订（详见 §15.2）。主要内容：事件确定性路由、Gateway L0/强值保护降级与撤销出卡、Effect 映射修正（规则移出 AI、补业务审定点 FORBIDDEN、立项与配置改人确认）、Plan 14 项 op 与字段级 stale、系统代理身份、代码计算置信度、记忆历史表与跨 Agent 读规则、kb 召回内权限过滤与三库同步、新增 §7.4 NL2SQL 安全层、Eval 样本下限与标注授权、自动化率净值口径、波次对齐 PRD。v0.4（2026-11-16）——**引入 Langfuse（自托管）为 LLM 工程观测层**：§10 重构为三层观测体系（记账/工程观测/基础设施职责矩阵、trace_id 三用规范、单 Project+tenant_id 标签租户映射、入站脱敏红线、降级语义）；§9.4 新增线上评估闭环（反馈 score 回流/抽样标注/线上 LLM judge/dataset 沉淀/反例库）；§8.2 增工程观测上报与记账事实源边界；§11 增「LLM 工程观测」选型行；§12 波次与 §13 开放问题（+2）同步。v0.3（2026-11-15）——§4.4 重写为 DeepSeek Harness 实测评估（三路径判定：不进主链/思想吸收/A4 旁路候选；参数改写裁决；spike 五验证点）；§14 增补 13–15 条；§11 选型表更新。v0.2（2026-11-14）——§6.1 压缩改 token 预算制、新增 §6.3 与 §14（开源 AI Agent 吸收清单）；v0.1 初稿。

