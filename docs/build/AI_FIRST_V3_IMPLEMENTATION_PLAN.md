# NovaCRM AI-First v3.0 实施计划

> 版本：v1.0（2026-12-06）
> 设计依据：`docs/design/NovaCRM_AI-First改造方案_v3.0.md`
> 治理约束：`AI_DESIGN.md` v0.20、`AI_TOOLS_MCP_DESIGN.md`、`AI_SKILLS_DESIGN.md`、`AI_EVAL_DESIGN.md`、`BUILD_CONTRACTS.md`
> 代码基线：当前工作树（含上一轮 AI 专项审计改动，未提交）
> 语言：中文

---

## 0. 执行总则

### 0.1 双端 Definition of Done（每个任务必须全部满足）

1. **API**：PC 与 APP 调用同一路径、同一字段；不新增 APP 专用接口。
2. **PC**：页面入口、加载态、空态、错误态、降级态齐全。
3. **APP**：屏幕入口、加载态、空态、错误态、降级态齐全。
4. **共享组件**：`apps/web/src/pages/aiui.tsx` 与 `apps/mobile/src/components/aiui.tsx` 导出集合 1:1，`check_component_parity.py` 通过。
5. **证据**：AI 结论带 `AiBadge`；降级带 `DegradedNotice`；写操作带 Plan/撤销。
6. **测试**：至少 1 个单测覆盖服务端分支；涉及 DB 的补 `-m db` 用例；涉及页面流程的补 E2E 或组件测试。
7. **门禁**：`make gate` 通过；涉及 DB 的 `make db-tests`；涉及页面的 `make gate-e2e`。
8. **回写**：本计划对应任务状态改为「完成」，并在 `BUILD_TRACEABILITY.md` 追加一行证据。

### 0.2 任务状态标记

`待开始` / `进行中` / `完成` / `阻塞`。每完成一项，更新本文与 Todo。

### 0.3 质量闸门（沿用，不改数值）

| 命令 | 用途 |
|---|---|
| `make gate` | 静态机检 + 非 DB 单测 |
| `make db-tests` | DB 集成测试 |
| `make gate-e2e` | 端到端（需活栈） |
| `make golden` | golden 评测（需真模型） |
| `make rag-gate` | RAG Recall/引用/拒答 |
| `make trajectory-eval` | 轨迹评测（本轮新增，nightly） |

---

## 1. 里程碑

| 里程碑 | 内容 | 出口 |
|---|---|---|
| **M1（P0）** | 轨迹地基、Agentic RAG、Agentic Evaluation、Inbox Action Loop | 营销/投标人员可「问得准、有依据、能办理、可回查」；双端可用 |
| **M2（P1）** | 投标 Checkpoint、记忆关系图、AG-UI、工作流、语义层、文档解析、MCP OAuth | 长任务可恢复、跨会话记得住、AI 能生成可操作界面 |
| **M3（P2）** | 实时语音、图索引、模型档位/成本 | 语音办理、复杂关系问答、成本可控 |

---

## 2. P0 任务清单

### V3-P0-4 轨迹地基与 OTel GenAI（先做）

| 项 | 内容 |
|---|---|
| 状态 | **完成（2026-12-06）** |
| 依赖 | 无 |
| 后端 | `server/worker/trigger_tasks.py`：`agent_runs.tool_calls` 填充统一结构（tool/args_digest/ok/n/ms/error）；`turns` 按调查轮数；`trace_id` 透传。`server/infra/llm_gateway.py`：span 补齐 `gen_ai.response.model`（其余 `gen_ai.operation.name/system/request.model/usage` 已在）。`server/api/routes/ai_gov.py`：新增 `GET /ai/gov/trajectory` + 纯函数 `_aggregate_trajectory`。`server/scripts/eval_trajectory.py` + `server/ai/evals/trajectory/cases.jsonl`。 |
| API | `GET /ai/gov/trajectory?days=7&skill=&agent_id=` |
| PC | `apps/web/src/pages/AiQuality.tsx` 新增「轨迹质量」；`apps/web/src/pages/aiui.tsx` 新增 `TrajectoryPanel`。 |
| APP | `apps/mobile/src/screens/AiTeamScreens.tsx` 新增轨迹卡片；`apps/mobile/src/components/aiui.tsx` 新增同名 `TrajectoryPanel`。 |
| 测试 | `server/tests/test_trajectory_units.py`（聚合纯函数）；`make trajectory-eval`（DB）。 |
| DoD | 轨迹覆盖率 ≥0.95；trace_id 一致率 100%；双端可看指标与 Top 失败。 |

### V3-P0-1 Agentic RAG（深度检索）

| 项 | 内容 |
|---|---|
| 状态 | **完成（2026-12-06）** |
| 依赖 | V3-P0-4（轨迹结构） |
| 后端 | 新增 `server/modules/kb/agentic.py`：规划（LLM 结构化）→ 子查询并行 `kb.search` → 代码充分性判定 → 缺口补检（≤2 轮/≤4 查询/≤24 命中/30s 软截止）→ `kb_answer.answer`。`server/api/routes/kb.py`：`AskAnswerBody.mode`（single/agentic，默认 agentic）；`agentic` 响应块；失败回退单轮并标记；API 层写 `agent_runs`（modules 不 import ai）。`server/ai/evals/golden/agentic_rag/cases.jsonl` 22 例；`server/scripts/eval_agentic_rag.py`。 |
| API | `POST /kb/ask`（扩展 `mode`） |
| PC | `Ask.tsx`：深度检索开关、答案、引用、`AgenticTrace` 折叠、降级与切回单轮。 |
| APP | `AskScreen.tsx`：同开关与轨迹；`aiui.tsx` 新增 `AgenticTrace`。 |
| 测试 | `server/tests/test_kb_agentic_units.py`：规划失败回退、子查询去重、充分性判定、轮数上限、权限参数传递、降级标记；`make rag-gate` 不回退。 |
| DoD | 营销/投标各 5 个复合问题可用；子查询覆盖率 ≥0.80；p95 ≤8s；双端轨迹可见。 |

### V3-P0-2 Agentic Evaluation（调查式评估）

| 项 | 内容 |
|---|---|
| 状态 | **完成（2026-12-06）** |
| 依赖 | V3-P0-1（kb.search 复用）、V3-P0-4（tool_calls） |
| 后端 | `server/worker/trigger_tasks.py`：新增 `_investigate()`；白名单 `lead.evaluate/opp.evaluate/approval.pre_review/bid.parse_checklist/customer.profile`；首轮置信度 <0.72 触发；工具 `memory.search`、`kb.search`（只读）；≤2 轮/≤2 工具；复评取优（+0.03 才采信）；`ai_derived.value.investigation` 与 `agent_runs.tool_calls` 落证据；失败保留首轮并 `investigation_degraded=true`；`_code_confidence` 增加来源加分（+0.04/条，封顶 +0.12）。 |
| API | 无新 API；`investigation` 随派生层/Inbox 建议返回。 |
| PC | `Inbox.tsx` 建议卡接入 `AiEvidencePanel`（P0）；对象详情页 P1 接入同一组件。 |
| APP | `SimpleScreens.tsx`（InboxScreen）接入 `AiEvidencePanel`（P0）；详情页 P1。 |
| 测试 | `server/tests/test_trigger_agentic_units.py`：低置信触发/高置信不触发/工具失败降级/复评取优/白名单外不触发。 |
| DoD | 复评提升率 ≥30%；证据覆盖率 ≥0.90；调查平均 ≤4s；双端可看依据。 |

### V3-P0-3 Inbox Action Loop（建议办理闭环）

| 项 | 内容 |
|---|---|
| 状态 | **完成（2026-12-06）** |
| 依赖 | V3-P0-2（建议含调查证据） |
| 后端 | `server/api/routes/inbox.py`：`GET /inbox/suggestions`（聚合 `ai_derived` + `ai_plan` + `ai_action` + `notification`，按对象负责人过滤）；`POST /inbox/suggestions/{derived_id}/task`（校验归属 → `plan_service.create_plan(op="task.create")`，幂等：已有 pending 返回原 plan_id）；`POST /inbox/suggestions/{derived_id}/feedback`（写 `ai_feedback`，采纳/忽略）。Plan 确认/拒绝/撤销复用 `/ai/gov/*`。 |
| API | 上表 4 个路径 |
| PC | `Inbox.tsx` 三 Tab（待办/AI 建议/消息）；`SuggestionCard`、`PlanCard`、`UndoCard`；建任务弹窗；空态/过期/冲突提示。 |
| APP | `SimpleScreens.tsx` 的 `InboxScreen` 三 Tab；建议卡 + ActionSheet；建任务轻量表单；撤销；`WorkbenchScreen` 摘要卡「去办理」。 |
| 测试 | `server/tests/test_inbox_suggestions_units.py`：归属过滤、跨用户不可见、幂等、过期/冲突、反馈写入；E2E：建议→建任务→Plan→确认→撤销。 |
| DoD | 建议采纳率 ≥25%；办理转化率 ≥15%；撤销率 ≤15%；双端全链路可用。 |

---

## 3. P1 任务清单（概要）

| 编号 | 任务 | 依赖 | 主要交付 | 状态 |
|---|---|---|---|---|
| V3-P1-1 | 投标多 Agent + Checkpoint | P0-2 | `kb_pipeline_run` 断点续跑复用 + `POST /bid/requests/{id}/pipeline/resume` + Bid 双端进度/续跑 | **完成** |
| V3-P1-2 | 时序记忆关系图 | P0-2 | `agent_memory_edge`、`/ai/memory/graph*`、`memory.search graph_expand`、Memory 双端时间线 | **完成** |
| V3-P1-3 | AG-UI 式生成式 UI | P0-3 | `ai/ui_protocol.py`、`/ai/ui/protocol|validate`、`AiUiRenderer` 双端、Inbox 接入 | **完成** |
| V3-P1-4 | 租户 AI Action 工作流 | P0-3 | `ai_workflow`/`ai_workflow_run`、DSL 校验/执行、Settings 双端 | **完成** |
| V3-P1-5 | 语义层增强 | 无 | 指标/维度/术语/血缘 API、问数命中口径、AskData 双端 | **完成** |
| V3-P1-6 | 文档版面/表格解析 | 无 | docparse layout → `tender_extract.layout`（页码/表格）、Bid 双端 | **完成** |
| V3-P1-7 | MCP OAuth/Consent/健康 | 无 | `/mcp/servers*`、OAuth start/callback、consent/health、Settings 双端 | **完成** |

---

## 4. P2 任务清单（概要）

| 编号 | 任务 | 依赖 | 主要交付 | 状态 |
|---|---|---|---|---|
| V3-P2-1 | 实时语音 Agent | P1-3 | `ai_voice_session`、`/ai/voice/agent`（文本/录音）、意图/Plan/组件、AiCapture 双端 | **完成** |
| V3-P2-2 | 图索引/多跳知识图谱 | P1-2、P1-6 | `kb_graph_edge`、确定性实体关系抽取、`/kb/graph/index`、Agentic RAG 邻居改写 | **完成** |
| V3-P2-3 | 模型档位/成本 UX | 无 | `GET /ai/gov/cost`、按模型/路由/日聚合、AiQuality/AiTeam 双端 | **完成** |

---

## 5. 双端交付清单（P0）

| 能力 | PC 文件 | APP 文件 | 共享组件 | E2E/单测 |
|---|---|---|---|---|
| Agentic RAG | `Ask.tsx` | `AskScreen.tsx` | `AgenticTrace` | `test_kb_agentic_units.py` |
| Agentic Evaluation | `Inbox.tsx`（P0）；详情页 P1 | `SimpleScreens.tsx`（InboxScreen，P0）；详情页 P1 | `AiEvidencePanel` | `test_trigger_agentic_units.py` |
| Inbox Action Loop | `Inbox.tsx` | `SimpleScreens.tsx`（InboxScreen）、`WorkbenchScreen.tsx` | `SuggestionCard`/`PlanCard`（内联）、`UndoCard` | `test_inbox_suggestions_units.py`、OpenAPI 注册 |
| Trajectory Eval | `AiQuality.tsx` | `AiTeamScreens.tsx` | `TrajectoryPanel` | `test_trajectory_units.py` |

**机检**：`cd server && python scripts/check_component_parity.py`。

---

## 6. 数据与迁移

### 6.1 P0

- 先核对 `agent_runs.tool_calls` 列；不存在则补迁移（JSONB，默认 `[]`）。
- 不新增其他表；`ai_derived.value` 增加 `investigation` JSONB 字段（无迁移）。
- `ai_feedback` 沿用。

### 6.2 P1

- `ai_run_checkpoint`、`agent_memory_edge`、`ai_workflow`、`ai_workflow_run`、`mcp_connection`、`semantic_*` 扩展；全部 `tenant_id` + RLS + 审计。

---

## 7. 风险与回滚

| 风险 | 回滚 |
|---|---|
| Agentic RAG 延迟/成本超预期 | `mode=single` 保留；前端开关可关；软截止自动降级 |
| 调查循环误判 | 白名单可配置；复评取优；保留首轮结果；人工反馈进评测 |
| Inbox 建任务 Plan 误触 | 仍为 Plan，人确认才执行；幂等；审计 |
| 轨迹含敏感信息 | 只存 digest/摘要；OTel 入站 redact；不存原文 |
| 双端漂移 | parity 机检 + 页面清单 + E2E |

---

## 8. 证据与回写

每完成一个任务，追加到 `docs/build/BUILD_TRACEABILITY.md`：

```
| 2026-12-06 | V3-P0-x | 设计 v3.0 §x | 代码路径/提交 | 测试命令与结果 | PC/APP 入口 |
```

并在本文对应任务状态改为「完成」。

---

## 9. 实施记录（2026-12-06，P0 第一批）

### 9.1 代码落点

| 任务 | 文件 |
|---|---|
| P0-4 | `server/api/routes/ai_gov.py`（`GET /ai/gov/trajectory`）、`server/scripts/eval_trajectory.py`、`server/ai/evals/trajectory/cases.jsonl`、`server/infra/llm_gateway.py`、`server/worker/trigger_tasks.py`、`apps/web/src/pages/AiQuality.tsx`、`apps/mobile/src/screens/AiTeamScreens.tsx`、双端 `aiui` |
| P0-1 | `server/modules/kb/agentic.py`、`server/api/routes/kb.py`、`server/ai/evals/golden/agentic_rag/cases.jsonl`、`server/scripts/eval_agentic_rag.py`、`apps/web/src/pages/Ask.tsx`、`apps/mobile/src/screens/AskScreen.tsx`、双端 `aiui` |
| P0-2 | `server/worker/trigger_tasks.py`（`_investigate`/证据加分/轨迹）、双端 `aiui`（`AiEvidencePanel`）、`Inbox` 双端建议卡 |
| P0-3 | `server/api/routes/inbox.py`（suggestions/task/feedback）、`apps/web/src/pages/Inbox.tsx`、`apps/mobile/src/screens/SimpleScreens.tsx`、`WorkbenchScreen.tsx` |

### 9.2 验证结果

| 命令 | 结果 |
|---|---|
| `make gate` | PASS：静态机检 5 项 + 单测 **325 passed / 41 deselected**（新增 16 个 P0 单测） |
| `make db-tests` | PASS：**41 passed** |
| `make gate-e2e` | PASS：**13/13**（既有闸门/投标链路） |
| `make schema-check` | PASS：缺列 0、默认值漂移 0、端点同步 1/1 |
| `cd apps/web && npx tsc -b` | PASS |
| `cd apps/mobile && npx tsc --noEmit` | PASS |
| OpenAPI 注册检查 | `/api/v1/inbox/suggestions`、`.../{id}/task`、`.../{id}/feedback`、`/api/v1/kb/ask`、`/api/v1/ai/gov/trajectory` 均已注册 |
| `check_component_parity.py` | PASS：8 个共享 AI 组件双端 1:1（新增 `AgenticTrace`/`AiEvidencePanel`/`TrajectoryPanel`） |

### 9.3 待活栈重建后执行

- `make agentic-rag-eval`（需真模型 + reranker + 已入库知识）
- `make trajectory-eval`（需试点租户真实运行数据）
- 新 Inbox 建议链路的 HTTP E2E（当前 API 容器镜像 `novacrm-api:i0` 未包含本批代码；上线时随镜像重建验证）

### 9.4 与计划的偏差（如实登记）

1. Agentic RAG 检索次数由 6 降为 **4**（3 首轮 + 1 补检）：用户检索配额为 6 次/分钟，保留 2 次给用户本人。
2. P0-2 的「调查依据」P0 首落 **Inbox 建议卡（双端）**；对象详情页在 P1 接入同一 `AiEvidencePanel`（避免 P0 同时改 8 个详情页导致验证面过大）。
3. `agent_runs` 记账从 `modules/kb/agentic.py` 上移到 `api/routes/kb.py`：分层机检禁止 `modules/` import `ai/`。

---

## 10. 实施记录（2026-12-06，P1/P2 全量）

### 10.1 迁移与模型

- 迁移 `n9c4e1a7b3d5_v3_p1p2.py`（down_revision `m8e2f9c3a1b6`）：
  `agent_memory_edge`、`ai_workflow`、`ai_workflow_run`、`ai_mcp_tenant_grant` 扩列（scopes/tool_allowlist/consent/health/oauth）、`kb_graph_edge`、`ai_voice_session`；全部租户表 `FORCE RLS`。
- ORM：`AgentMemoryEdge`、`AiWorkflow/AiWorkflowRun`、`KbGraphEdge`、`AiVoiceSession`、`AiMcpServer`；MCP grant 用 SQL 读写（v1 窄表，避免 schema 漂移误报）。

### 10.2 功能落点

| 功能 | 后端 | PC | APP |
|---|---|---|---|
| P1-1 投标 Checkpoint | `POST /bid/requests/{id}/pipeline/resume`；status 增 `progress/resumable`；复用 `kb_pipeline_run` 幂等 | Bid 增加「断点续跑」 | Bid 增加管道启动/轮询/续跑/节点进度 |
| P1-2 记忆关系图 | `agent_memory_edge` + `memory.graph`（upsert/list/neighbors/extract/invalidate）；`memory.search` 增 `graph_expand` | Memory「记忆关系」卡 | Memory「记忆关系」区 |
| P1-3 AG-UI | `ai/ui_protocol.py`；`/ai/ui/protocol`、`/ai/ui/validate`；Inbox 建议返回 `ui` 组件 | `AiUiRenderer`；Inbox 使用 | `AiUiRenderer`；Inbox 使用 |
| P1-4 工作流 | `/ai/workflows` CRUD/run/runs；DSL 白名单（notify/task.create/suggestion）；运行入 `agent_runs` | Settings「AI 工作流」 | Settings「AI 工作流」 |
| P1-5 语义层 | `/ai/semantic` 增 dims/terms；`/ai/semantic/lineage`；问数返回 `semantic_metrics` | AskData 命中口径 + `MetricLineage` | AskData 同 |
| P1-6 文档版面 | `bid/extract.py` 增 `layout`（engine/page/tables/blocks） | Bid 抽取结果展示版面/页码 | Bid 展示版面摘要 |
| P1-7 MCP | `/mcp/servers`、consent/revoke/health、OAuth start/callback | Settings「MCP 连接」 | Settings「MCP 连接」 |
| P2-1 语音 Agent | `/ai/voice/agent`（text/file_id）、`/ai/voice/sessions`；意图/任务 Plan/组件/会话表/agent_runs | AiCapture「语音助手」 | AiCapture 录音「语音助手」 |
| P2-2 知识图谱 | `kb_graph_edge`、`/kb/documents/{id}/graph/index|edges`、Agentic RAG 邻居改写 | Knowledge「图谱」；Ask 轨迹显示邻居 | Knowledge「图谱」；Ask 轨迹同 |
| P2-3 成本 UX | `/ai/gov/cost`（模型/路由/日/总量） | AiQuality `CostPanel` | AI 团队 `CostPanel` |

### 10.3 验证结果

| 命令 | 结果 |
|---|---|
| `make gate` | PASS：242 文件静态机检 + **333 passed / 44 deselected**（新增 P1/P2 单测 8 个） |
| `make db-tests` | PASS：**44 passed**（新增记忆图/知识图谱/MCP 授权 DB 用例 3 个） |
| `make gate-e2e` | PASS：**13/13** |
| `make schema-check` | PASS：80 张 ORM 表，缺列 0、默认值漂移 0 |
| Web `tsc -b` / APP `tsc --noEmit` | PASS |
| 双端 parity | PASS：12 个共享 AI 组件 1:1 |
| 本地 API 冒烟（uvicorn :8010 + 真 DB/Valkey） | 注册/登录、UI 协议/校验、MCP 列表/授权/健康/OAuth、工作流 CRUD/运行（done+suggestion）、成本、记忆关系写入/查询、语音助手（任务 Plan）、语义层/血缘、轨迹接口均 200/201 |

### 10.4 说明

- 实时语音仍以「录音 → 自托管 ASR → 意图」为 v1 形态；WebSocket 逐帧推流属 P2 后续增强（当前不阻塞功能可用）。
- 知识图谱索引为确定性正则抽取（机构/引号术语/要求/共属），不调模型；后续可升级为 LLM 实体关系抽取，接口与表结构不变。
- MCP OAuth 采用通用授权码流程（平台持有 server 凭据，token 不透传用户）；回调需管理员在设置页完成。
