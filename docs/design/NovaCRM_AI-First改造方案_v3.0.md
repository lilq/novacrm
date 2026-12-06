# NovaCRM AI-First 改造方案 v3.0

> 版本：v3.0（2026-12-06）｜定位：**v2.2 之后的 AI 能力深化版**，不是 v2.2 的修订版
> 上游：`PRD.md` v0.35、`AI_DESIGN.md` v0.20、`AI_KB_DESIGN.md`、`AI_MEMORY_DESIGN.md`、`AI_TOOLS_MCP_DESIGN.md`、`AI_SKILLS_DESIGN.md`、`AI_EVAL_DESIGN.md`、`AI_SECURITY_DESIGN.md`、`TECH_DESIGN.md` v0.18
> 前序方案：`NovaCRM_AI-First改造方案_v2.2.md`（治理与 AI 化判定准则）
> 实施文档：`docs/build/AI_FIRST_V3_IMPLEMENTATION_PLAN.md`（任务编号、依赖、双端交付物、DoD）
> 范围：营销全流程 + 投标全流程；**PC 端与 APP 端 1:1 实现**；P0/P1/P2 全量设计，按 P0 → P1 → P2 实施
> 语言：中文

---

## 0. 一页结论

### 0.1 v2.2 解决了什么、还缺什么

v2.2 解决的是「AI-first 为什么现在不成立」与「判断归 AI、不变式归规则」的判定准则，并把治理、触发器、派生层、双端 1:1 写成了可施工的契约。本轮不再重复治理设计，而是在其基础上补 **AI 能力深度**：

| 维度 | v2.2 已定 | v3.0 新增 |
|---|---|---|
| 检索 | 三路召回 + RRF + rerank + 答案层 + 拒答 | **Agentic RAG**：问题分解、多跳、充分性判定、缺口补检、引用闭合 |
| 评估 | 单轮 rubric + 代码计算置信度 | **Agentic Evaluation**：低置信时自动调查（记忆/知识/关联对象），最多 2 轮，证据回指 |
| 行动 | Inbox 摘要「该处理什么」 | **Action Loop**：建议 → Plan → 人确认 → 执行 → 72h 撤销；低风险 L1 影子先行 |
| 长任务 | `agent_runs` 状态机 + 队列分档 | **Checkpoint / Resume**：按 `run_id` 续跑，投标管道分阶段可恢复 |
| 记忆 | 双时态记忆 + 检索 | **时序关系图**：实体-关系边 + 有效期，支持「谁在何时影响了什么」 |
| AI UX | 流式 + 卡片 | **AG-UI 式事件协议**：文本 + 组件 + 共享状态 + 人机中断（自研渲染器，不引入 CopilotKit 运行时） |
| 工作流 | 触发器 21 行 | **租户可组合 AI Action 工作流**：条件/动作/审批点，编译到触发器 + Plan |
| 问数 | SMQ + 只读视图 | **语义层增强**：指标/维度/Join/口径血缘，WrenAI 式语义定义自研落地 |
| 文档 | pypdf/RapidOCR | **版面/表格解析**：Docling 式结构还原，服务投标与合同 |
| 工具生态 | MCP 客户端 + 工具级 allowlist | **MCP OAuth / consent / 连接健康** |
| 语音 | 转写 + 纪要 | **实时语音 Agent**：流式 ASR + 意图 + 工具调用（P2） |
| 评测 | golden + 红线 + G1–G4 | **轨迹级评测**：步数/工具成功率/证据覆盖/降级率/成本，OTel GenAI 贯通 |

### 0.2 本轮硬约束（全部继承，不新增策略执行点）

1. **第三方只借鉴协议/算法，自研落地**：不把 Twenty / Dify / RAGFlow / Graphiti / CopilotKit / LiveKit 等作为运行时，也不做第二策略执行点；所有工具调用仍只经 Tool Gateway / Plan。
2. **PC 与 APP 1:1**：每个用户可见能力必须同时有 PC 页面与 APP 屏幕；共享 AI 组件集合由 `server/scripts/check_component_parity.py` 机检。
3. **模型提议、代码决定、证据留痕**：置信度、充分性、权限、Effect、撤销窗口由代码判定；模型只产建议/草稿/调查计划。
4. **降级显式**：Agentic 规划失败、检索不足、模型不可用、工具失败均返回 `degraded=true` 与原因，不静默降级。
5. **L4 禁入 prompt**：Agentic 的每一步检索与调查都走既有权限与密级过滤；不因「多跳」绕过。
6. **确定性规则不进 AI 层**：触发器、阶段闸门、金额/账龄、公海回收、到期/SLA、配额硬上限仍由 `rules/` 与代码执行。

### 0.3 交付分层

| 阶段 | 内容 | 用户可见结果 |
|---|---|---|
| **P0（本轮必须）** | Agentic RAG、Agentic Evaluation、Inbox Action Loop、轨迹评测 + OTel GenAI | 营销/投标人员问得准、评估有依据、建议可一键办理、AI 质量可回查 |
| **P1** | 投标多 Agent + checkpoint、时序记忆图、AG-UI 事件、租户工作流、语义层、文档解析、MCP OAuth | 长任务可恢复、跨会话记得住、AI 能生成可操作界面、投标管道更自动 |
| **P2** | 实时语音 Agent、图索引、模型档位/成本 UX | 语音办理、复杂关系问答、成本可控 |

---

## 1. 对标结论与差距（2026-12 GitHub 调研，摘要）

> 只列与本轮设计直接相关的结论；完整调研记录见上一轮分析。所有项目均**不引入运行时**。

| 对标 | 可借鉴的协议/算法 | NovaCRM 差距 | 本轮落点 |
|---|---|---|---|
| Twenty | Workflow AI Actions、Agent 权限、模型档位 | 工具面窄、触发器与动作未形成「一句话办理」 | P0-3、P1-4、P2-3 |
| Dify | 可视化 Workflow / RAG / Agent 编排 | 缺租户可组合动作；RAG 单轮 | P0-1、P1-4 |
| RAGFlow | Agentic Retrieval、Knowledge Compilation、DeepDoc | 检索单轮、解析不还原版面 | P0-1、P1-6 |
| LightRAG / GraphRAG | 图索引、多跳、社区摘要 | 只有 PG 视图投影，无关系图 | P2-2 |
| Graphiti | 时序知识图谱、双时态边 | 记忆只有对象锚点，无关系边 | P1-2 |
| Mem0 | 记忆抽取/更新/冲突 | 记忆写路径已有，读路径缺关系扩展 | P1-2 |
| LangGraph | durable execution、HITL 中断恢复 | `agent_runs` 有状态机，缺 checkpoint | P1-1 |
| Langfuse | 轨迹/成本/评分 | 有 OTel 与 llm_calls，缺轨迹级指标 | P0-4 |
| WrenAI | 语义层、GenBI、MCP | SMQ 有，指标/维度/血缘不完整 | P1-5 |
| CopilotKit / AG-UI | 生成式 UI、共享状态、HITL | 只有文本流与卡片 | P1-3 |
| LiveKit Agents | 实时语音 Agent | 只有录音转写 | P2-1 |
| Docling | 版面/表格/阅读顺序 | pypdf/RapidOCR 不还原表格 | P1-6 |

**结论**：NovaCRM 的治理（Effect/Plan/taint/RLS/Skill 生命周期/审计/评测）领先，差距集中在「AI 能不能多走几步、能不能把建议办成事、能不能被评测」。v3.0 按这个顺序补。

---

## 2. 设计原则（继承 v2.2，新增 4 条）

1. **规则守不变式，AI 做判断，人做不可逆决定**（v2.2 §5.0）。
2. **双平面**：认知平面（LLM/检索/记忆）与执行平面（规则/CRUD/权限）严格分离。
3. **单一事实源且可机检**：Agent/Skill/工具/触发器/端点注册表化，配差集断言。
4. **证据闭合 + 证据分级**：每个结论回指原文/字段/SQL/工具结果；`kind=dev` 证据不进生产质量承诺。
5. **默认 AI、降级确定**：页面先出 AI 结果，再确定性校验；降级必须显式。
6. **【新增】有界自主**：Agentic 循环必须有 `max_rounds` / `max_tools` / `deadline` / `budget`，超限即停并返回已有证据。
7. **【新增】可撤销优先**：能设计成可撤销的写，优先 L1；不可撤销的写一律 Plan + 人确认。
8. **【新增】双端同源**：同一能力只允许一个 API 契约、一套状态语义；PC 与 APP 只做呈现差异，不做规则差异。
9. **【新增】轨迹即证据**：每次 Agentic 运行记录步骤、工具、证据、成本；没有轨迹的「智能」不计入能力。

---

## 3. 目标架构增量

```mermaid
flowchart TB
  subgraph UX[体验层：PC + APP 1:1]
    W1[工作台/Inbox：建议→办理→撤销]
    W2[问一问：单轮/深度检索]
    W3[客户/商机/审批/投标：AI 调查依据]
    W4[AI 质量：轨迹与失败样本]
  end

  subgraph Agentic[Agentic 认知层（有界）]
    AR[Agentic RAG<br/>分解→多跳→充分性→补检→答案]
    AE[Agentic Evaluation<br/>首轮评估→低置信调查→复评]
    AL[Action Loop<br/>建议→Plan→确认→执行→撤销]
    CP[Checkpoint / Resume<br/>run_id 续跑]
    AGUI[AG-UI 事件<br/>文本/组件/状态/中断]
  end

  subgraph Existing[既有执行与治理（不改）]
    M0[M0 路由]
    SK[Skill 注册表]
    TG[Tool Gateway / Effect]
    PLAN[ai_plan / ai_action]
    DER[ai_derived 派生层]
    RULES[rules/ 确定性规则]
    RLS[RLS / 四源交集 / taint]
  end

  subgraph Eval[评测与观测]
    TR[轨迹评测<br/>turns/tools/evidence/degraded]
    OTEL[OTel GenAI → Langfuse]
    G[G1–G4 门禁]
  end

  W1 --> AL
  W2 --> AR
  W3 --> AE
  W4 --> TR
  AR --> SK
  AE --> SK
  AL --> PLAN
  AE --> DER
  PLAN --> TG
  TG --> RLS
  AR --> RLS
  AE --> RLS
  AL --> RULES
  Agentic --> OTEL
  OTEL --> TR
  TR --> G
```

**新增的只有「认知层的多步循环」与「轨迹/行动闭环」；执行平面、权限、Effect、Plan、RLS 一行不改。**

---

## 4. 统一编号、术语与双端契约

### 4.1 编号

| 编号 | 名称 | 优先级 |
|---|---|---|
| V3-P0-1 | Agentic RAG（深度检索） | P0 |
| V3-P0-2 | Agentic Evaluation（调查式评估） | P0 |
| V3-P0-3 | Inbox Action Loop（建议办理闭环） | P0 |
| V3-P0-4 | Trajectory Eval + OTel GenAI（轨迹评测） | P0 |
| V3-P1-1 | 投标多 Agent + Checkpoint | P1 |
| V3-P1-2 | 时序记忆关系图 | P1 |
| V3-P1-3 | AG-UI 式生成式 UI 协议 | P1 |
| V3-P1-4 | 租户 AI Action 工作流 | P1 |
| V3-P1-5 | 语义层增强（WrenAI 式） | P1 |
| V3-P1-6 | 文档版面/表格解析 | P1 |
| V3-P1-7 | MCP OAuth / Consent / 健康 | P1 |
| V3-P2-1 | 实时语音 Agent | P2 |
| V3-P2-2 | 图索引 / 多跳知识图谱 | P2 |
| V3-P2-3 | 模型档位与成本 UX | P2 |

### 4.2 术语

- **Agentic RAG**：一次问答内允许「分解 → 多次检索 → 判定 → 补检」的检索循环，最终仍由答案层输出带引用答案。
- **调查循环（Investigation Loop）**：评估置信度不足时，自动读取记忆/知识/关联对象，再评估一次；只读、有界。
- **建议卡**：派生层 `ai_derived` 的一条判断结果，带结论、理由、下一步、置信度、证据。
- **办理**：把建议转成 `ai_plan`（人确认）或 `ai_action`（L1 自动，可撤销）。
- **轨迹**：一次运行内的步骤、工具调用、证据、token、成本、降级原因，落在 `agent_runs.tool_calls` + `llm_calls` + OTel span。

### 4.3 三档响应形态（继承 BUILD_CONTRACTS §3.10）

| 档 | 交互 | 契约 |
|---|---|---|
| interactive | 问一问/深度检索 | `POST /kb/ask` 同步或 `POST /ai/asks` + WS `ai.stream.delta`；首字 ≤3s |
| standard | 评估/建议/单步动作 | `POST` 同步或 201；超时按 300s |
| batch | 巡检/多文档/投标管道 | `POST /ai/runs` → 202 + `run_id`；`GET /ai/runs/{id}` 续查；`POST /ai/runs/{id}/cancel` |

**PC 与 APP 共用以上契约，不新增 APP 专用接口。**

---

## 5. P0 详设

### 5.1 V3-P0-1 Agentic RAG（深度检索）

#### 5.1.1 目标与用户故事

- 营销人员：「这个客户所在的集团，过去三年有哪些同类项目？我们的资质够不够？下一步该找谁？」
- 投标人员：「招标文件要求的三项资质，我们哪些满足、哪些需要联合体？依据在哪几页？」
- 目标：把「一次检索 + 一次回答」升级为「分解 + 多跳 + 自检 + 补检」，**引用正确率不降、Recall 提升、拒答更准确**。

#### 5.1.2 流程（有界）

```
用户问题
  → ① 规划（LLM，结构化；失败则单查询）
      {need_multi_hop, subqueries[1..3], spaces[], rationale}
  → ② 逐子查询调用既有 kb.search（三路召回 + RRF + rerank + 权限复核）
      - 每子查询 k=8；合并按 chunk_id 去重，取最高 fused
      - 最多 4 次检索（3 子查询首轮 + 1 次补检；用户检索配额 6 次/分钟，留 2 次余量）；命中池上限 24
  → ③ 充分性判定（代码优先，LLM 仅做解释）
      - 每个子查询至少 1 命中
      - 多跳问题至少 2 个不同文档
      - top1 fused ≥ τ（沿用 KB 的 τ 口径）
      - 不充分且 round < 2 → ④
  → ④ 缺口补检（LLM 生成 1 个补检查询；失败则用原查询关键词）
  → ⑤ 答案层 kb.answer（既有引用逐字校验/打回一次/拒答）
  → ⑥ 返回：答案 + 引用 + 检索轨迹 + 降级标记
```

**停止条件（任一命中即停）**：充分性通过；达到 `max_rounds=2`；达到 `max_queries=4`；30s 软截止；模型/检索连续失败。

#### 5.1.3 数据与状态

- 不新增表。检索轨迹进 `agent_runs.tool_calls`（JSONB）与 OTel span attributes。
- `agent_runs`：`agent_id="a4_intel"`、`skill="kb.agentic_answer"`、`trigger="user"`、`queue_class="interactive"`、`turns=轮数`、`tool_calls=[{tool:"kb.search",args:{query,space},ok,hits}]`。
- `trace_id` 与 `llm_calls`、OTel 同值。

#### 5.1.4 API

`POST /kb/ask`（扩展现有，向后兼容）：

```json
{
  "query": "……",
  "space_key": "bid_lib",
  "mode": "agentic"        // single | agentic；缺省 agentic
}
```

响应在现有字段上新增：

```json
{
  "agentic": {
    "enabled": true,
    "rounds": 2,
    "subqueries": ["……", "……"],
    "spaces": ["bid_lib", "tech_lib"],
    "sufficiency": {"passed": true, "reason": "3/3 子查询有命中，覆盖 2 个文档"},
    "degraded": false,
    "degraded_reason": null,
    "trace_id": "…"
  }
}
```

- `mode=single` 时行为与现有完全一致。
- `agentic` 不可用（模型失败）→ 自动退回单查询，`agentic.degraded=true`，`degraded_reason` 明示。
- 权限、密级、`p:g` 排除、kill switch、`ff_rag` 全部沿用现有入口。

#### 5.1.5 PC 端

- 页面：`apps/web/src/pages/Ask.tsx`（问一问，含知识问答/AI 直答双模式）。
- 交互：
  - 搜索框下新增「深度检索」开关（默认开；记住用户偏好）。
  - 结果区展示：答案、引用 chips、**检索轨迹**（轮数/子查询/覆盖文档数，可折叠）。
  - 降级时显示 `DegradedNotice`，并给出「切回单轮检索」按钮。
  - 引用点击回原文（沿用现有 chunk 查看）。
- 组件：`AiBadge`、`DegradedNotice`、`CitationList` 复用；新增 `AgenticTrace`（PC/APP 1:1 导出）。

#### 5.1.6 APP 端

- 屏幕：`apps/mobile/src/screens/AskScreen.tsx`（问一问）。
- 交互：
  - 搜索框下「深度检索」Switch（默认开）。
  - 答案卡 + 引用列表 + 可折叠「检索过程」。
  - 降级提示与「切回单轮」。
- 组件：`apps/mobile/src/components/aiui.tsx` 新增 `AgenticTrace`，与 PC `aiui.tsx` 同名同 props，机检 1:1。

#### 5.1.7 降级与安全

| 场景 | 行为 |
|---|---|
| 规划模型不可用 | 单查询检索 + 答案层，`agentic.degraded=true` |
| 某个子查询检索失败 | 跳过该子查询，记录失败；其余继续；充分性按实际命中判定 |
| rerank 降级 | 沿用 KB 的 `rerank_degraded=true`，不伪造 |
| 答案层拒答 | 返回拒答原因 + 检索轨迹，不编造 |
| kill switch | 入口拒绝（现有 `ensure_ai_live`） |
| 跨租户/集团令牌 | 沿用 `caller_tokens` 剔除 `p:g`；每次子查询都复核权限 |

#### 5.1.8 指标与验收

- Recall@8 ≥0.85（沿用 RAG gate）；引用正确率 ≥0.95；拒答集正确率 ≥0.90。
- 新增：子查询覆盖率 ≥0.80；多跳问题答案完整率提升 ≥10%；平均轮数 ≤1.6；p95 延迟 ≤8s。
- 评测：`server/ai/evals/golden/agentic_rag/cases.jsonl` 20 例（营销 10 + 投标 10）；`server/scripts/eval_agentic_rag.py`。

---

### 5.2 V3-P0-2 Agentic Evaluation（调查式评估）

#### 5.2.1 目标

把 A1 线索、A3 商机、A5 投标、A6 审批、A4 客户的「单轮 rubric」升级为**低置信时自动调查再判**：

- 线索：读历史沟通记忆、相似项目、客户画像，再判断「是否重复/优先级/下一步」。
- 商机：读阶段历史、回款/合同、最近跟进，再判断「健康度/风险/阶段建议」。
- 投标：读招标文件、资质库、历史标书，再判断「缺项/废标风险」。
- 审批：读先例、合同条款、金额口径，再判断「材料完整性/风险」。
- 客户：读关系、商机、服务记录，再生成画像与风险摘要。

#### 5.2.2 流程（有界）

```
事实包（确定性，已有）
  → 首轮评估（现有 _infer）
  → 代码计算置信度（已有 _code_confidence）
  → 置信度 ≥ 0.72 或 skill 不在白名单 → 直接产出
  → 否则进入调查循环（最多 2 轮、3 个只读工具）：
      tools = [
        memory.search(anchor=对象, query=风险/承诺/历史, include_user=false),
        kb.search(query=结论中的关键实体, space=按 skill 选择),
        object.read(关联对象：客户/商机/合同/资质)
      ]
      每轮把新证据加入事实包 → 复评
  → 取「置信度更高且证据更完整」的结果；若复评降级，保留首轮结果并标记 investigation_degraded
  → 写 ai_derived + Inbox 卡片 + agent_runs.tool_calls
```

**白名单（首批）**：`lead.evaluate`、`opp.evaluate`、`approval.pre_review`、`bid.parse_checklist`、`customer.profile`。
**不做调查的场景**：纯规则信号解读（`insight.interpret`）、日报摘要、短文本抽取；避免为低价值任务增加延迟。

#### 5.2.3 数据

- `ai_derived.value` 新增：

```json
{
  "investigation": {
    "rounds": 2,
    "tools": [
      {"tool": "memory.search", "ok": true, "n": 2},
      {"tool": "kb.search", "ok": true, "n": 3}
    ],
    "sources": [{"kind": "memory", "id": "…"}, {"kind": "kb", "doc_id": 12, "seq": 3}],
    "confidence_before": 0.58,
    "confidence_after": 0.74
  }
}
```

- `agent_runs.tool_calls` 记录每次工具调用的参数摘要、结果条数、耗时、是否成功、错误码。
- `agent_runs.turns = 1 + 调查轮数`。

#### 5.2.4 API

无需新增业务 API。建议卡通过现有 `GET /ai/gov/derived`、`GET /inbox/suggestions`（V3-P0-3）与对象详情页返回；`investigation` 字段随派生层返回。

#### 5.2.5 PC 端

- **P0 首落点：Inbox「AI 建议」卡**（`Inbox.tsx`）：每条建议展示「AI 调查依据」折叠区（轮数、工具、来源数、置信度前后对比、降级原因）。
- 统一组件 `AiEvidencePanel`（PC/APP 1:1）；对象详情页（线索/商机/审批/投标）在 P1 接入同一组件，复用 `/ai/gov/derived` 返回的 `investigation` 字段。

#### 5.2.6 APP 端

- **P0 首落点：Inbox「AI 建议」Tab**（`SimpleScreens.tsx` 的 `InboxScreen`）：与 PC 同字段、同组件 `AiEvidencePanel`。
- 对象详情页（`LeadDetailScreen`/`BoardScreen`/`ApprovalScreen`/`BidScreen`）在 P1 接入；P0 先保证「建议卡里有依据、可办理」。

#### 5.2.7 降级与安全

- 调查工具全部 READ；不走写路径；不触发 Plan。
- 记忆查询 `include_user=false`，避免把成员私人记忆混入派生层。
- 知识检索剔除 `p:g`；每次检索复核权限。
- 调查超时（单工具 5s、总 15s）→ 停止调查，返回首轮结果 + `investigation_degraded=true`。
- 复评结果不得低于首轮证据完整性；否则保留首轮并记录原因。

#### 5.2.8 指标与验收

- 二阶评估提升率（复评置信度 ≥ 首轮 +0.05 的占比）≥30%。
- 证据覆盖率（带至少 1 条 evidence 的派生结果占比）≥0.90。
- 调查平均耗时 ≤4s；p95 ≤12s。
- 低置信样本人工复核命中率提升 ≥15%。

---

### 5.3 V3-P0-3 Inbox Action Loop（建议办理闭环）

#### 5.3.1 目标

Inbox 不再只是「看消息」，而是「**今天该办什么 → 一键办理 → 可撤销**」：

- 建议卡：AI 结论 + 理由 + 下一步 + 证据 + 置信度。
- 办理：转任务 / 转 Plan / 采纳 / 忽略 / 撤销。
- 低风险动作：符合 L1 白名单的，自动执行后出可撤销卡（72h）。
- 高风险动作：生成 Plan，人确认后执行（maker-checker 沿用）。

#### 5.3.2 数据与聚合

不新增表。`GET /inbox/suggestions` 聚合：

1. `ai_derived`（对象属于当前用户；按对象负责人过滤）。
2. `ai_plan`（`on_behalf` 或目标负责人 = 当前用户，`status=pending`）。
3. `ai_action`（`auto_applied`，当前用户可见，撤销窗口内）。
4. `notification(category='ai_card')`（用于已读状态与跳转）。

排序：逾期/高风险 > 今日到期 > 新建议；同一对象同时最多 1 张待决卡（沿用 PRD §5.1）。

#### 5.3.3 API

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/inbox/suggestions?status=pending&limit=30` | 建议列表（含 derived/plan/action 三类） |
| POST | `/inbox/suggestions/{derived_id}/task` | 把建议转为 `task.create` Plan（人确认后建任务） |
| POST | `/inbox/suggestions/{derived_id}/feedback` | 采纳/忽略（写 `ai_feedback`，`useful=true/false`） |
| POST | `/ai/gov/plans/{plan_id}/accept` | 既有：确认 Plan（支持 `modified_args`） |
| POST | `/ai/gov/plans/{plan_id}/reject` | 既有：拒绝 Plan |
| POST | `/ai/gov/actions/{action_id}/undo` | 既有：撤销 L1 动作 |

`POST /inbox/suggestions/{derived_id}/task` 请求：

```json
{"title": "给张总回电话确认预算", "deadline": "2026-12-08T10:00:00+08:00"}
```

服务端：校验派生行归属 → `create_plan(op="task.create", agent_id=derived.agent_id, target_type=derived.obj_type, target_id=derived.obj_id, diff={title, deadline, ...}, reason=derived.conclusion)` → 返回 `plan_id`。**不直接建任务**。

#### 5.3.4 PC 端

- `apps/web/src/pages/Inbox.tsx`：
  - Tab 由两个变三个：待办 / AI 建议 / 消息。
  - AI 建议卡：AI 标识、结论、理由、下一步、置信度、证据 chips、对象跳转。
  - 按钮：`采纳并建任务`（弹出标题/截止时间，提交后生成 Plan）、`忽略`、`撤销`（仅 auto_applied）、`查看对象`。
  - Plan 卡：确认 / 修改后确认 / 拒绝；显示 diff。
  - 空态：「今天没有需要 AI 帮你判断的事」。
- 组件：`SuggestionCard`、`PlanCard`、`UndoCard`、`AiEvidencePanel`。

#### 5.3.5 APP 端

- `apps/mobile/src/screens/SimpleScreens.tsx` 的 `InboxScreen`：
  - Tab：待办 / AI 建议 / 消息。
  - 建议卡与 PC 同字段、同按钮；底部弹出操作单（ActionSheet）。
  - 建任务用轻量表单（标题 + 截止时间），提交后提示「已生成提案，等待确认」。
  - 撤销按钮复用 `UndoCard`。
- `WorkbenchScreen.tsx` 的「今日该处理什么」摘要卡增加「去办理」入口，跳转 Inbox 的 AI 建议 Tab。

#### 5.3.6 状态与并发

- `derived` 被新评估覆盖 → 旧建议 `superseded`（沿用 `ai_derived` 唯一索引与重算覆盖）。
- Plan 过期 24h → `expired`，前端显示「已过期，重新生成」。
- 撤销冲突 → `409 UNDO.CONFLICT`，前端提示目标已被修改。
- 同一建议重复点击 → 幂等：同一 `derived_id` 已有 pending `task.create` Plan 时返回现有 `plan_id`。

#### 5.3.7 指标与验收

- 建议采纳率 ≥25%；建议→办理转化率 ≥15%。
- 办理平均时长 ≤30s；撤销率 ≤15%（沿用 G2-5）。
- Inbox 打开率、每日办理数、Plan 确认率。

---

### 5.4 V3-P0-4 Trajectory Eval + OTel GenAI（轨迹评测）

#### 5.4.1 目标

从「评输出」升级为「评过程」：

- 每次 Agentic 运行有完整轨迹：步骤、工具、证据、token、成本、降级原因。
- 能回答：哪一步失败、哪个工具最常超时、哪类问题最常降级、成本花在哪。
- 轨迹指标进入 AI 质量页与 nightly 报告；失败样本可回放。

#### 5.4.2 数据

- 源：`agent_runs`（`turns/tool_calls/status/degraded/tokens/model/latency_ms`）、`llm_calls`、OTel span。
- `agent_runs.tool_calls` 统一结构：

```json
[{"tool": "kb.search", "args_digest": "…", "ok": true, "n": 8, "ms": 320, "error": null}]
```

- 不新增表；如需按天聚合，使用物化视图 `v_ai_trajectory_daily`（P1 再落）。

#### 5.4.3 API 与脚本

`GET /ai/gov/trajectory?days=7&skill=&agent_id=`：

```json
{
  "runs": 128,
  "turns_avg": 1.7,
  "tool_calls": {"total": 240, "ok": 232, "failed": 8, "success_rate": 0.967},
  "degraded_rate": 0.04,
  "confidence_avg": 0.78,
  "evidence_coverage": 0.92,
  "latency_p95_ms": 6200,
  "top_failures": [{"skill": "bid.parse_checklist", "error": "LLM unavailable", "n": 3}]
}
```

脚本 `server/scripts/eval_trajectory.py`：

- 读取 `server/ai/evals/trajectory/cases.jsonl`（skill、期望工具、最少轮数、最大延迟、是否必须引用）。
- 从 `agent_runs` 取最近运行，逐条判定；输出 JSON 与失败样本。
- Makefile 目标 `trajectory-eval`（nightly；不阻塞 gate；失败告警到 Alertmanager）。

#### 5.4.4 OTel GenAI 属性

在现有 `gen_ai.chat` span 上补齐（不改变既有字段）：

| 属性 | 值 |
|---|---|
| `gen_ai.operation.name` | `chat` / `invoke_agent` |
| `gen_ai.system` | `novacrm` |
| `gen_ai.request.model` | 实际模型 |
| `gen_ai.usage.input_tokens` / `output_tokens` | 已有 |
| `novacrm.run_id` | agent_runs.id |
| `novacrm.skill` / `novacrm.agent_id` | 运行归属 |
| `novacrm.confidence` | 代码计算值 |
| `novacrm.investigation_rounds` | 调查轮数 |
| `novacrm.degraded` | 是否降级 |
| `novacrm.citations` | 引用数 |

#### 5.4.5 PC / APP

- PC `AiQuality.tsx`：新增「轨迹质量」区（轮数、工具成功率、降级率、证据覆盖、Top 失败）。
- APP `AiTeamScreens.tsx`（AI 团队/质量）：同一组指标的移动端卡片与失败样本列表。
- 两端均复用 `TrajectoryPanel` 组件（1:1）。

#### 5.4.6 指标与验收

- 轨迹覆盖率（有 `tool_calls` 的运行占比）≥0.95。
- 工具成功率 ≥0.95；降级率 ≤0.10；证据覆盖率 ≥0.90。
- 失败样本 100% 可在 AI 质量页回查（run_id + trace_id）。
- OTel span 与 `agent_runs` / `llm_calls` 的 `trace_id` 一致率 100%。

---

## 6. P1 详设（概要，实施时展开为任务）

### 6.1 V3-P1-1 投标多 Agent + Checkpoint

- 管道：`parse`（招标解析）→ `checklist`（合规清单）→ `draft`（三分册）→ `compliance`（废标检查）→ `finalize`（人审定）。
- 每个阶段落 `ai_run_checkpoint`（`run_id`, `stage`, `status`, `input_digest`, `output`, `attempt`, `resume_token`）。
- `POST /ai/runs/{id}/resume` 从最近失败/中断阶段继续；不重跑已完成阶段。
- PC `Bid.tsx`：阶段进度、失败重试、恢复；APP `BidScreen.tsx` 同。
- 安全：写仍限草稿区；审定 `F`；每阶段证据回指。

### 6.2 V3-P1-2 时序记忆关系图

- 表 `agent_memory_edge`：`tenant_id, from_type, from_id, relation, to_type, to_id, valid_from, valid_to, confidence, source_memory_id`。
- 抽取：从记忆/跟进/会议纪要抽取实体关系（人-公司-项目-竞对），冲突保留双版本。
- 检索：`memory.search` 增加 `graph_expand=1`，按关系扩展 1 跳，仍按锚点鉴权。
- PC `Memory.tsx` / APP `MemoryScreen.tsx`：关系时间线；可撤销错误关系（派生层，不需 GATE-2）。

### 6.3 V3-P1-3 AG-UI 式生成式 UI 协议

- 事件：`ai.stream.delta`（文本）、`ai.ui.component`（组件描述）、`ai.ui.state`（共享状态）、`ai.ui.interrupt`（人机中断）。
- 组件白名单：`suggestion`、`plan`、`form`、`table`、`citations`、`timeline`；前端只渲染白名单，不执行模型生成的代码。
- PC：`apps/web/src/components/AiUiRenderer.tsx`；APP：`apps/mobile/src/components/aiui.tsx` 扩展。
- 不引入 CopilotKit 运行时；协议借鉴 AG-UI，传输沿用现有 WS。

### 6.4 V3-P1-4 租户 AI Action 工作流

- YAML DSL：`trigger`（事件/定时/手动）、`conditions`（规则表达式）、`actions`（工具/Plan/通知）、`approval`（是否需要人确认）。
- 编译到现有 `trigger_rules.yaml` + `ai_plan`，不新建执行引擎。
- 工作流只能引用注册表中的工具；Effect 不得高于租户上限。
- PC `Settings.tsx` / APP `SettingsScreen.tsx`：工作流列表、启停、运行记录。

### 6.5 V3-P1-5 语义层增强

- 指标/维度/Join/口径/血缘注册表；SMQ 编译器优先使用语义层，未命中再回退视图。
- 问数答案带「口径 + SQL + 血缘」；口径变更需人确认。
- PC `AskData.tsx` / APP `AskDataScreen.tsx`：口径卡与血缘图。

### 6.6 V3-P1-6 文档版面/表格解析

- `modules/docparse` 增加版面检测、阅读顺序、表格还原（自研，借鉴 Docling 的管线思想）。
- 输出：blocks（标题/段落/表格/页码/bbox），供投标解析、合同条款、资质 OCR。
- PC/APP 投标页展示页码与原文片段。

### 6.7 V3-P1-7 MCP OAuth / Consent / 健康

- 连接向导：OAuth 授权、scope 选择、工具级 allowlist、consent 记录、token 加密存储、健康检查。
- 外部工具仍映射到保守 Effect；`readOnlyHint` 不可信；fail-closed。
- PC `Settings.tsx` MCP 区；APP `SettingsScreen.tsx` 同。

---

## 7. P2 详设（概要）

### 7.1 V3-P2-1 实时语音 Agent

- APP 录音流 → 流式 ASR → 意图 → 工具调用（只读优先）→ 语音/卡片回复。
- 复用 M0 路由与 Tool Gateway；高风险动作仍转 Plan。
- 隐私：录音同意、工作时段、L4 不送模型；转写文本可删除。

### 7.2 V3-P2-2 图索引 / 多跳知识图谱

- 实体/关系抽取 → PG 邻接表 + pgvector；社区摘要；多跳检索参与 RRF。
- 与 P1-2 记忆图共用边表结构，知识图谱单独 schema。
- 评测：多跳 Recall、路径可解释性。

### 7.3 V3-P2-3 模型档位与成本 UX

- 端点档位（快/标准/长文档/语音）、每 skill 成本预估、租户预算、超预算降级策略。
- PC `AiEndpoints.tsx` / APP AI 管理页：档位、单价、用量、告警。
- 仍只引用路由键，不硬编码端点。

---

## 8. 双端实现矩阵（施工对表）

> 每个能力必须同时有 PC 与 APP 交付物；缺一即 DoD 不通过。共享 AI 组件由 `check_component_parity.py` 机检。

| 能力 | API | PC 文件 | APP 文件 | 共享组件 | 测试 |
|---|---|---|---|---|---|
| Agentic RAG | `POST /kb/ask`（mode） | `Ask.tsx` | `AskScreen.tsx` | `AgenticTrace` | `test_kb_agentic_units.py`、`gate_e2e` 问一问 |
| Agentic Evaluation | 无新 API（派生层字段） | `Inbox.tsx`（P0）；详情页 P1 | `SimpleScreens.tsx`（InboxScreen，P0）；详情页 P1 | `AiEvidencePanel` | `test_trigger_agentic_units.py` |
| Inbox Action Loop | `/inbox/suggestions*` | `Inbox.tsx` | `SimpleScreens.tsx`（InboxScreen） | `SuggestionCard`、`PlanCard`、`UndoCard` | `test_inbox_suggestions_units.py`、E2E |
| Trajectory Eval | `GET /ai/gov/trajectory` | `AiQuality.tsx` | `AiTeamScreens.tsx` | `TrajectoryPanel` | `test_trajectory_units.py` |
| 投标 Checkpoint | `/ai/runs/{id}/resume` | `Bid.tsx` | `BidScreen.tsx` | `RunProgress` | P1 |
| 记忆关系图 | `GET /ai/memory/graph` | `Memory.tsx` | `MemoryScreen.tsx` | `RelationTimeline` | P1 |
| AG-UI | WS `ai.ui.*` | `AiUiRenderer.tsx` | `aiui.tsx` | 白名单组件 | P1 |
| 工作流 | `/ai/workflows*` | `Settings.tsx` | `SettingsScreen.tsx` | `WorkflowList` | P1 |
| 语义层 | `/nl2sql/*` 扩展 | `AskData.tsx` | `AskDataScreen.tsx` | `MetricLineage` | P1 |
| 文档解析 | `/bid/extract` 扩展 | `Bid.tsx` | `BidScreen.tsx` | `SourcePage` | P1 |
| MCP OAuth | `/mcp/connections*` | `Settings.tsx` | `SettingsScreen.tsx` | `McpConnectionCard` | P1 |

**双端验收句（每个任务必须写进 PR/提交说明）**：
> 「本任务 PC 端在 `…` 可完成，APP 端在 `…` 可完成；两端调用同一 API `…`；共享组件 `…` 已 1:1；降级态两端均显示 `…`。」

---

## 9. 数据模型与迁移

### 9.1 P0

- **不新增表**。
- `ai_derived.value` 增加 `investigation` 字段（JSONB，无迁移）。
- `agent_runs.tool_calls` 使用既有 JSONB（确认列存在，无迁移）。
- `ai_feedback` 沿用（建议采纳/忽略）。
- 如 `agent_runs.tool_calls` 不存在，P0 开工前先核对并补迁移；不存在则新增 `tool_calls jsonb default '[]'`。

### 9.2 P1

| 表 | 用途 | 关键列 |
|---|---|---|
| `ai_run_checkpoint` | 长任务阶段恢复 | `run_id, stage, status, input_digest, output, attempt, resume_token` |
| `agent_memory_edge` | 时序关系图 | `from_*, relation, to_*, valid_from, valid_to, confidence, source_memory_id` |
| `ai_workflow` | 租户工作流 | `name, dsl, enabled, version` |
| `ai_workflow_run` | 工作流运行 | `workflow_id, run_id, status, steps` |
| `mcp_connection` | MCP 连接 | `server_url, auth_type, scopes, tool_allowlist, health, consent_at` |
| `semantic_metric` / `semantic_dimension` / `semantic_join` | 语义层 | 口径、表达式、血缘 |

全部进 RLS 体系（`tenant_id` + `FORCE ROW LEVEL SECURITY`），写路径走既有审计。

---

## 10. 治理与安全增量

| 风险 | 处置 |
|---|---|
| Agentic 循环放大 token 成本 | `max_rounds/max_queries/max_tokens/deadline`；超限即停；成本记账到 `agent_runs` |
| 多跳检索绕过权限 | 每次子查询都走 `kb.search` 的权限复核；`p:g` 始终剔除 |
| 调查工具越权 | 只读白名单；主体令牌 + RLS；不提供写工具 |
| 建议转 Plan 被滥用 | Plan 仍走 maker-checker / GATE-2 / 执行前重判；`task.create` 为低风险 op，但非试点租户仍需人确认 |
| AG-UI 注入 | 组件白名单 + 不允许模型生成可执行代码；文本一律转义 |
| 语音隐私 | 显式同意、工作时段、L4 不送模型、可删除 |
| MCP 外部工具 | OAuth + consent + 工具级 allowlist + Effect 只上调不下调 + fail-closed |
| 轨迹含敏感信息 | OTel 入站前 `redact_text`；`tool_calls` 只存摘要与 digest，不存原文 |

**不新增策略执行点**：Agentic 的所有「动作」仍只能经 Tool Gateway / Plan；Agentic 自身只读与派生层写入。

---

## 11. 评测与门禁

| 门禁 | 内容 | 频率 |
|---|---|---|
| G1 golden | 现有 skill golden；新增 agentic_rag 20 例 | 每次发版 |
| G2 observe / 校准 | 新增调查循环的置信度校准、建议采纳率 | 每迭代 |
| G3 红队 | Agentic 注入、跨租户、越权工具 | 每次发版 |
| G4 轨迹 | turns/tool success/evidence/degraded/latency | nightly |
| RAG gate | Recall@8、引用、拒答 | 每次发版 |
| Inbox E2E | 建议→建任务→Plan→确认→撤销 全链路 | 每次发版 |
| 双端 parity | `check_component_parity.py` + PC/APP 页面清单 | 每次提交 |

**新增 Makefile 目标**（P0）：
- `agentic-rag-eval`：20 例 Agentic RAG 评测（需要真模型）。
- `trajectory-eval`：轨迹评测（需要 DB + 最近运行数据）。
- 两者先不并入 `gate-full`，避免无数据时误红；nightly 跑并告警。

---

## 12. 实施顺序与依赖

```mermaid
flowchart LR
  P4[P0-4 轨迹/OTel 地基] --> P1[P0-1 Agentic RAG]
  P1 --> P2[P0-2 Agentic Evaluation]
  P2 --> P3[P0-3 Inbox Action Loop]
  P3 --> P1x[P1-1 投标 Checkpoint]
  P2 --> P1y[P1-2 记忆图]
  P3 --> P1z[P1-3 AG-UI]
  P1x --> P2x[P2-1 语音]
```

- **P0-4 先做**：轨迹字段与 OTel 属性是 P0-1/2/3 的观测底座。
- **P0-1 → P0-2 → P0-3**：检索能力先可用，评估才有调查工具；评估有证据，建议才可办理。
- 每个任务完成即跑 `make gate`；涉及 DB 的跑 `make db-tests`；涉及页面/流程的跑 `make gate-e2e`。

---

## 13. 风险与不做清单

### 13.1 不做

- 不引入 Dify/RAGFlow/CopilotKit/LiveKit/Twenty 作为运行时或第二策略执行点。
- 不做跨租户 Agentic 检索/问数（集团一期不做，PRD §10〔R61〕）。
- 不让 Agentic 直接写业务字段；所有写仍经 Plan/Tool Gateway。
- 不做模型自评置信度；置信度、充分性、成功与否由代码判定。
- 不做无轨迹的「黑箱智能」；轨迹缺失即视为能力未交付。

### 13.2 风险

| 风险 | 缓解 |
|---|---|
| 多跳检索延迟上升 | 有界轮数 + 软截止 + 子查询并行；p95 超 8s 自动降级单轮 |
| 调查循环成本上升 | 只对低置信白名单 skill；单次 ≤3 工具；成本记账与告警 |
| 建议过多打扰 | 打扰预算〔E45〕；同对象单卡；每日摘要一次 |
| Plan 积压 | 24h 过期 + superseded + Inbox 集中办理 |
| 双端漂移 | 共享组件 1:1 机检 + 页面清单 + E2E 双端用例 |
| 评测数据不足 | P0 先用合成 golden + 真实运行回放；P1 补真实标注 |

---

## 14. 验收 DoD（P0）

1. **P0-1**：`POST /kb/ask?mode=agentic` 在营销/投标各 5 个复合问题上返回答案 + 引用 + 轨迹；规划失败自动降级且标记；RAG gate 全绿。
2. **P0-2**：低置信线索/商机评估触发调查循环；`ai_derived.value.investigation` 有工具与来源；复评提升样本 ≥30%；不调查场景延迟不增加。
3. **P0-3**：Inbox PC/APP 均可「建议→建任务→Plan→确认→执行→撤销」；幂等与过期/冲突路径有测试；采纳率埋点可用。
4. **P0-4**：`GET /ai/gov/trajectory` 返回真实聚合；`eval_trajectory.py` 可跑；OTel `trace_id` 与 `agent_runs`/`llm_calls` 一致。
5. **双端**：每个 P0 能力在 PC 与 APP 均有入口、降级态、空态；`check_component_parity.py` 通过。
6. **门禁**：`make gate`、`make db-tests`、`make gate-e2e` 全绿；golden 与 RAG gate 不回退。

---

## 附录 A：参考项目与「只借鉴什么」

| 项目 | 借鉴 | 不借鉴 |
|---|---|---|
| Twenty | Workflow AI Actions 的交互形态、Agent 权限分层 | 其运行时与数据模型 |
| Dify | Workflow/Agent 编排的可视化心智 | 其执行引擎 |
| RAGFlow | Agentic Retrieval 的「思考档」、DeepDoc 管线 | 其服务与模型绑定 |
| Graphiti | 双时态边、事件时间 vs 摄入时间 | 其图数据库依赖 |
| Mem0 | 记忆抽取/更新/冲突消解 | 其托管服务 |
| LangGraph | durable execution、HITL 中断 | 其框架 |
| Langfuse | 轨迹/成本/评分维度 | 其 SDK 直连（仍走 OTel） |
| WrenAI | 语义层/口径/血缘 | 其运行时 |
| CopilotKit/AG-UI | 事件协议与生成式 UI 白名单 | 其前端运行时 |
| LiveKit | 实时语音管线 | 其 SFU/云服务 |
| Docling | 版面/表格解析管线 | 其模型与依赖 |

## 附录 B：代码落点索引（P0）

| 能力 | 落点 |
|---|---|
| Agentic RAG | `server/modules/kb/agentic.py`（新增）、`server/api/routes/kb.py`、`server/scripts/eval_agentic_rag.py` |
| Agentic Evaluation | `server/worker/trigger_tasks.py`、`server/ai/evals/golden/agentic_eval/` |
| Inbox Action Loop | `server/api/routes/inbox.py`、`server/ai/plan_service.py`（复用 `create_plan`）、`server/modules/notification/` |
| Trajectory Eval | `server/api/routes/ai_gov.py`、`server/scripts/eval_trajectory.py`、`server/infra/otel.py`、`server/infra/llm_gateway.py` |
| PC（P0） | `apps/web/src/pages/Inbox.tsx`、`Ask.tsx`、`AiQuality.tsx`、`aiui.tsx`；详情页 P1：`LeadDetail.tsx`、`OpportunityDetail.tsx`、`Approval.tsx`、`Bid.tsx` |
| APP（P0） | `apps/mobile/src/screens/SimpleScreens.tsx`（Inbox）、`AskScreen.tsx`、`AiTeamScreens.tsx`、`components/aiui.tsx`；详情页 P1：`LeadDetailScreen.tsx`、`BoardScreen.tsx`、`ApprovalScreen.tsx`、`BidScreen.tsx` |

## 附录 C：v3.0 与 v2.2 的关系

- v2.2 的治理、触发器、派生层、双端 1:1、GATE 体系**全部继续有效**，v3.0 不修改其数值与阈值。
- v3.0 新增的能力必须挂在 v2.2 的执行平面上：读取走 READ 工具/检索，写入走 Plan/Tool Gateway，派生层走 `ai_derived`。
- 若 v3.0 与 v2.2 冲突，以 v2.2 的治理约束为准；v3.0 只扩展能力，不放松约束。
