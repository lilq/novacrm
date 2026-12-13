# AGENTS.md

本文件是 NovaCRM 的 Agent 入职文档（仓库级）。面向在仓库内工作的 AI Agent/编码助手，说明边界、命令与禁区。

## 1. 架构地图

- `server/modules/`：业务域（确定性逻辑；**禁止 import `ai/`**）。
- `server/ai/`：Agent 运行时、Skill 注册、Tool Gateway、记忆、评测；**禁止直接 import `modules/` 业务实现**。
- `server/api/`：HTTP 路由与组装层（允许 import `modules/` 与 `ai/`）。
- `server/worker/`、`server/scheduler/`：Taskiq/APScheduler 组装层（允许 import `modules/` 与 `ai/`）。
- `server/infra/`：DB/缓存/网关/审计/outbox 等基础设施。
- `apps/web/`、`apps/mobile/`：双端 UI；功能 1:1，交互可简化。
- `docs/design/`：设计与专项方案；`docs/build/`：施工图、契约、迭代与追溯。

## 2. 不变式（不可破坏）

- 模型提议、代码决定、证据留痕：LLM 只产建议/草稿；状态、权限、幂等、审批由确定性代码执行。
- 权限四源交集 + 密级/污点两闸：执行人权限 ∩ Agent 能力 ∩ Skill 白名单 ∩ 全局禁列，再按 data_class/taint 下压。
- 所有写操作经 Tool Gateway；`AUTO_WRITE` 必须同时满足白名单、工具-操作映射、ToolSpec 声明。
- 多租户：所有带 `tenant_id` 的表启用 FORCE RLS；应用角色不得 BYPASSRLS；禁止会话级 `set_config`。
- L4 内容永不进入 prompt/报告/评测集；L3 只聚合/脱敏，不出现原文。
- 审计哈希链管合规取证；`ai_run_events` 管执行重建；outbox 管通知；Langfuse 管模型观测。不要建第二套账本。
- 报告/洞察：事实由代码算，叙事由模型写，每条结论带 `evidence_key`；缺数据显式降级，禁止把缺失写成 0。
- 所有新 AI 能力必须有 Feature Flag、Eval 门禁、PC/APP 双端可达；flag 必须注册到公开设置界面。
- 审计、计费、权限、审批不得为了“体验”绕过；不确定即拒绝（fail-closed）。

## 3. 常用命令

```bash
# 本地快速门禁（静态机检 + 单测，不依赖活库）
make gate

# 前端门禁
make web-check

# 完整门禁（需 compose 栈：PG/Redis/API/模型）
make gate-full

# 单测（无库）
cd server && .venv/bin/python -m pytest -m "not db" -q

# 单文件单测
cd server && .venv/bin/python -m pytest tests/test_xxx_units.py -q

# 迁移
cd server && .venv/bin/alembic upgrade head
```

## 4. 修改前检查

- 新增表/列：同时改 ORM、Alembic 迁移、`migrations/env.py` 导入、RLS、索引；跑 `make schema-check`。
- 新增路由：更新 `server/api/router.py`；需要时重新生成目录 `python server/scripts/gen_catalog.py`。
- 新增 Skill：走 `server/ai/skills/` + frontmatter lint + 版本注册；不要在代码硬编码版本。
- 新增 Flag：加 `server/api/routes/flags.py` 的 `I0_FLAG_KEYS`；三态键加 `TRISTATE_FLAG_KEYS`。
- 新增模块：遵守 `modules/` 不 import `ai/`；单文件 ≤500 行（棘轮）。
- 修改 prompt/评分/排序：必须有 golden/eval 用例，先 `shadow` 再 `on`。

## 5. 禁区

- 不得在 `modules/` 或 `rules/` 中 import `ai/`。
- 不得在业务代码中直连 `litellm` / `langfuse` SDK；模型调用只走 `infra/model_call.call_model`。
- 不得直接写业务表绕过 `Tool Gateway`/`Plan`/审计。
- 不得把租户 overlay 用来放宽全局约束；overlay 只能收窄。
- 不得把 L3/L4 正文写入报告、外发渠道、评测集或日志。
- 不得用关键词分类/预筛替代权限判定。
- 不得在 `scripts/` 之外写一次性生产脚本；临时脚本不入库。

## 6. 排查路径

- 运行失败：`agent_runs` → `ai_run_events`（同一 `run_id`）→ `tool_call_log` → `sys_audit_log`。
- 模型问题：`llm_calls`（tokens/cost/degraded）→ Langfuse trace（`trace_id` 同值）。
- 权限问题：`sys_membership`/`sys_role` → `caller_tokens` → Gateway 判定日志。
- 报告问题：`ai_report` → `ai_report_revision` → `ai_fact_bundle`（`payload_sha`）→ `ai_report_publish_attempt`。
- 队列问题：Valkey 队列 + `worker/main.py` 注册表 + scheduler `register()`。

## 7. 相关文档

- `docs/design/AI_DESIGN.md`：AI 总纲。
- `docs/design/AI_SKILLS_DESIGN.md`：Skill/上下文装配。
- `docs/design/AI_TOOLS_MCP_DESIGN.md`：Tool Gateway/MCP。
- `docs/design/AI_KB_DESIGN.md`：知识库。
- `docs/design/AI_MEMORY_DESIGN.md`：记忆。
- `docs/design/AI_EVAL_DESIGN.md`：评测/门禁。
- `docs/design/AI_INSIGHT_GOVERNANCE_DESIGN.md`：洞察与报告治理。
