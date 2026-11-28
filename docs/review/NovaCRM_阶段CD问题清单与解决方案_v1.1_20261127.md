# NovaCRM 阶段 C / D 问题清单与解决方案

| 项 | 内容 |
|---|---|
| 文档版本 | v1.0 |
| 核查日期 | 2026-11-27 |
| 核查对象 | `novacrm1126/novacrm`（HEAD `7f3d9e4`，与 WSL `~/developer/projects/personal/novacrm` 同一提交） |
| 核查依据 | `NovaCRM_AI-First改造方案_v2.2.md`、`NovaCRM_AI-First实施路线与I7-I9衔接方案_v1.2.md`、`docs/build/BUILD_TRACEABILITY.md`、当前代码与当前运行栈 |
| 核查方式 | 静态代码走查 + 门禁/单测 + 运行态接口探测 + 数据库 schema 对照 + 服务/模型/种子数据检查 |
| 结论 | 阶段 C / D **代码骨架大部分已落地，但不能判定“已完成/已收口”**。当前存在 3 个会直接导致 500 或记账失效的数据库模型漂移、1 组触发器事件源缺失，以及多项“文档声称已实现、实际为占位或未部署”的缺口 |
| 评审修订 | v1.1（2026-11-27 第二评审）：22 项问题逐条复核，5 处修正、2 处补充，见 §11 |

---

## 0. 结论摘要

### 0.1 总体判定

- 阶段 C 的 13 项任务中，代码层面有 12 项存在实现，但按 `实施路线 v1.2 §5.2` 的出口标准严格判定，只有“A2 及以上业务功能数量”可认为基本达成；首个 L1 开闸、触发动作覆盖、双端组件一致性均未达成。
- 阶段 D 的 8 项任务均有代码落点，但按 `§6 出口` 判定，只有“10/10 profile 配置”达成；触发覆盖、红线/注入零通过、首字 P95、成本基线、traceability 全绿均不能判定达成。
- 当前运行栈与文档中的“真模型端到端/全绿”不在同一状态：无 taskiq worker、无 scheduler、模型与 rerank 端点不通、演示数据为空。

### 0.2 最关键的 5 个问题

| 编号 | 问题 | 直接影响 |
|---|---|---|
| P0-01 | `ai_plan` 缺 `acl_epoch`/`field_taint` | `/ai/gov/plans` 500；所有 `create_plan` 失败，C-R02 行动项、触发器提案不可用 |
| P0-02 | `approval_flow` 缺 `field_taint` | `/approvals/flows` 500；D-05 审批流草案无法生效 |
| P0-03 | `llm_calls` 缺 `origin`/`parent_run_id` | 每次 LLM 调用记账静默失败；成本、对账、平台 token 恒 0 |
| P0-04 | 4 条 `rule.*` 触发器无事件源 | 阶段 C/D 触发覆盖被高估；#9/#10 规则甚至不存在 |
| P1-01 | OTel 是硬依赖 | 缺 `opentelemetry-sdk` 时所有 LLM 端点 500，与“观测是叠加不是依赖”相反 |

### 0.3 当前实测基线

| 检查项 | 结果 |
|---|---|
| `make gate` 静态机检 | 5 项 PASS（authz 12/12、架构 193 文件、契约、manifest、未定义名） |
| 单测 | **241 通过 / 3 失败**（`test_plan_units.py` 3 例因缺列失败；另有 29 例被 `-m "not db"` 取消选择） |
| `/api/v1/ai/gov/plans` | **500**：`column ai_plan.acl_epoch does not exist` |
| `/api/v1/approvals/flows` | **500**：`column approval_flow.field_taint does not exist` |
| `/api/v1/inbox/summary` | **500**：`No module named 'opentelemetry.sdk'` |
| alembic 状态 | 已在 head `e4f8b2c6a9d3`，但仍有 4 张表与 ORM 不一致 |
| 进程 | 只有 API/Web；**无 taskiq worker、无 scheduler** |
| 模型端点 | `172.30.0.1:8088` 不通；rerank `:8090` 不通 |
| 演示数据 | `semantic_metric=0`、`crm_lead=0`、`crm_customer=0`、`crm_opportunity=0`、`ai_mcp_server=0`、`ai_observed_action=0`、`ai_derived=0` |

### 0.4 第二评审结论（2026-11-27）

对 v1.0 的 22 项问题（4 P0 + 10 P1 + 8 P2）逐条复核，结论如下：

| 复核结果 | 数量 | 说明 |
|---|---|---|
| 成立（现象/根因/证据与代码一致） | 20 | 含 4 个 P0 漂移、`rule.*` 无派发、capture 不发事件、Paddle 占位、委派双父行、撤销率口径错、周报写死 0、GATE-2 证据硬编码、D-08 假通过等 |
| 成立但表述需限定/修正 | 5 | P0-04（规则 code 与事件名不一致）、P1-01（级别应为 P0，方案不完整）、P1-03（“永远抛异常”需加环境门条件）、P1-07（“恒为 null”应区分 null/0）、P2-05（补列默认值与 ORM 不一致） |
| 原判有误、需补充 | 2 | P1-08（种子只写 metric，未写 dim/term，C-R06 仍不完整）、§10.1“33 项”无清单支撑 |
| 复核后维持原判 | — | 阶段 C/D 仍为“代码骨架已落地、出口标准未达成” |

复核方式：当前库 schema 实测（`ai_plan` 缺 `acl_epoch/field_taint`、`approval_flow` 缺 `field_taint`、`llm_calls` 缺 `origin/parent_run_id`、`sys_tenant_relation` 缺 4 审计列）；`pytest tests/test_plan_units.py` 复跑 **3 failed / 10 passed**（与 §0.3 一致）；`/api/v1/ai/ask-data` 实测 500 且堆栈为 `ModuleNotFoundError: opentelemetry.sdk`；触发器 19 行与 `dispatch_event` 派发点逐一对表。

> 说明：§1.3 提到核查时已向运行 venv 补装 `pytest/pytest-asyncio/pydantic-graph/opentelemetry-sdk/opentelemetry-exporter-otlp/mcp`。该补装只影响新进程；**正在运行的 API 进程未重启，仍会 500**，因此 P1-01 的验收必须包含“重启后复测”。

---

## 1. 核查范围与方法

### 1.1 核查范围

| 范围 | 文件/对象 |
|---|---|
| 阶段 C 任务 | C-R01 ~ C-R10、C-W01、C-W02、C-G01 |
| 阶段 D 任务 | D-01 ~ D-08 |
| 后端 | `server/api`、`server/modules`、`server/ai`、`server/rules`、`server/scheduler`、`server/worker` |
| 前端 | `apps/web/src`、`apps/mobile/src` |
| 数据库 | 当前 WSL PostgreSQL `novacrm` 库（alembic head `e4f8b2c6a9d3`） |
| 验收工具 | `server/scripts/gate2_evidence.py`、`tools/e2e/d8_drills_test.py` |

### 1.2 复现命令

```bash
# 1) 静态门禁（本机 venv 不在 server/.venv 时需显式传 PY）
cd ~/developer/projects/personal/novacrm
make gate PY=$HOME/novacrm-services/api-venv/bin/python

# 2) 单测
cd server
$HOME/novacrm-services/api-venv/bin/python -m pytest -m "not db" -q

# 3) 运行态接口（demo 账号）
curl -s -X POST http://127.0.0.1:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo@nova.cn","password":"Demo1234"}'

curl -s -H "Authorization: Bearer <token>" -H "X-Tenant-Id: <tenant_id>" \
  http://127.0.0.1:8000/api/v1/ai/gov/plans

# 4) 数据库 schema 对照
cd server
$HOME/novacrm-services/api-venv/bin/python -m alembic -c migrations/alembic.ini current
```

### 1.3 说明

- 为运行单测，核查时在 `~/novacrm-services/api-venv` 补装了 `pytest`、`pytest-asyncio`、`pydantic-graph`、`opentelemetry-sdk`、`opentelemetry-exporter-otlp`、`mcp`。这些包本就写在 `server/requirements.txt`，但运行 venv 原先缺失。
- 当前正在运行的 API 进程未重启，因此补装的包不会自动生效；这一点也是 P2-06 环境可复现性问题的一部分。

---

## 2. 问题总览

| 编号 | 级别 | 领域 | 问题摘要 | 影响 |
|---|---|---|---|---|
| P0-01 | P0 | 数据库/Plan | `ai_plan` 缺 `acl_epoch`、`field_taint` | Plan 查询/写入 500 |
| P0-02 | P0 | 数据库/审批 | `approval_flow` 缺 `field_taint` | 审批流查询/保存 500 |
| P0-03 | P0 | 数据库/记账 | `llm_calls` 缺 `origin`、`parent_run_id` | LLM 记账静默失败 |
| P0-04 | P0 | 触发器 | `rule.*` 四条规则无事件派发；#9/#10 规则缺失 | 触发覆盖不达标 |
| P1-01 | P1 | 可观测性 | OTel SDK 模块级硬 import | 缺包即全量 LLM 500 |
| P1-02 | P1 | 事件 | capture/establish 不发领域事件 | C-R01 与 D-01/B 轨断链 |
| P1-03 | P1 | 文档解析 | Paddle 分支硬编码 `raise`，VLM 候选池为空 | C-R04 实际未交付 |
| P1-04 | P1 | 语音纪要 | FunASR 未部署；行动项 Plan 写入失败 | C-R02 端到端不可用 |
| P1-05 | P1 | 前端 | 移动端缺 UndoCard/SourcePanel；UndoCard 未接入 | C-R10 双端 1:1 不成立 |
| P1-06 | P1 | 委派 | 每次委派写两条 M0 父行；skill 版本硬编码 v1 | D-06 记账/回放失真 |
| P1-07 | P1 | 质量页 | 撤销率查询了不存在的 `ai_plan` 状态 | D-07 指标失真 |
| P1-08 | P1 | 语义层 | `seed_semantic.py` 不在 bootstrap；当前 0 条指标 | C-R06 问数无口径 |
| P1-09 | P1 | 运行环境 | 无 worker/scheduler、模型/Rerank 不通、无种子数据 | 文档端到端结果不可复现 |
| P1-10 | P1 | 周报 | 周报的赢单/合同/回款环比写死为 0 | D-03 周报内容失真 |
| P2-01 | P2 | 验收工具 | `gate2_evidence.py` 的 G2-3/G2-4/G2-5 是硬编码文案 | GATE-2 证据不可核验 |
| P2-02 | P2 | 演练 | D-08 剧本一“任意异常即 PASS”；KI1 未修 | 安全演练可假通过 |
| P2-03 | P2 | 指标 | 首字 P95 用平均首字/单次样本代替 | 出口证据口径不成立 |
| P2-04 | P2 | 文档 | B-R09 路径、C-R04/C-R10 表述与代码不一致 | 追踪矩阵失真 |
| P2-05 | P2 | 数据库 | `sys_tenant_relation` 缺审计列 | 集团域 ORM 写入风险 |
| P2-06 | P2 | 工程 | `make gate` 依赖 `server/.venv`；无依赖锁/doctor | 环境漂移不可发现 |
| P2-07 | P2 | 触发器 | `cron:opp_scan` 无匹配规则，每小时空转 | 商机巡检实际未实现 |
| P2-08 | P2 | 性能 | 标书管道在 API 请求内同步执行 | 长任务超时/阻塞风险 |

---

## 3. P0 问题详解

### P0-01 `ai_plan` 缺 `acl_epoch` / `field_taint`

#### 现象

- `GET /api/v1/ai/gov/plans` 返回 500。
- 单测 `test_plan_units.py` 3 例失败：`test_plan_superseded_on_repropose`、`test_plan_modified_on_accept_with_diff`、`test_plan_stale_fields`。
- 任何 `create_plan` 调用（C-R02 语音行动项、M0 写提案、触发器补全）都会失败。

#### 根因

ORM `AiPlan` 继承 `TenantMixin`，该 Mixin 要求 `acl_epoch` 与 `field_taint` 两列：

- [infra/db.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/infra/db.py#L205-L220)

但 I5 建表迁移只建了 `obj_principals`、`taint` 等列，漏了这两列：

- [b8f42d1c9a55_i5_plan_approval_commerce.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/migrations/versions/b8f42d1c9a55_i5_plan_approval_commerce.py#L22-L59)

后续迁移也没有补列，因此即使数据库已经在 alembic head，schema 仍然是错的。

#### 影响

| 受影响面 | 具体表现 |
|---|---|
| Plan 列表 | `/ai/gov/plans` 500 |
| Plan 创建 | 触发器提案、语音行动项 `task.create`、Copilot 写提案全部失败 |
| 单测/门禁 | 3 例红，`make gate` 不绿 |
| 审计/演示 | Plan 历史、确认/拒绝链路不可演示 |

#### 证据

```text
psycopg.errors.UndefinedColumn: column ai_plan.acl_epoch does not exist
SQL: SELECT ai_plan.id, ..., ai_plan.obj_principals, ai_plan.acl_epoch, ai_plan.field_taint, ...
     FROM ai_plan WHERE ai_plan.tenant_id = ... ORDER BY ai_plan.id DESC LIMIT 50
```

#### 解决方案

**短期（必须）**：新增一个补列迁移，`down_revision = "e4f8b2c6a9d3"`。

```sql
ALTER TABLE ai_plan
  ADD COLUMN IF NOT EXISTS acl_epoch BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS field_taint JSON NOT NULL DEFAULT '{}'::json;
```

**长期（建议）**：把“ORM 元数据 ↔ 迁移后 schema”一致性纳入门禁，见 §7.1。不要只修这一张表，否则同类问题还会再出现。

#### 验收

```bash
cd server
$PY -m pytest tests/test_plan_units.py -q          # 3 passed
curl .../api/v1/ai/gov/plans                        # 200，plans=[]
```

---

### P0-02 `approval_flow` 缺 `field_taint`

#### 现象

- `GET /api/v1/approvals/flows` 返回 500。
- D-05 的“自然语言审批流草案 → 管理员确认 → PUT 生效”在最后一步失败。

#### 根因

`ApprovalFlow` 继承 `TenantMixin`：

- [modules/approval/models.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/modules/approval/models.py#L16-L19)

I5 迁移给 `approval_flow` 加了 `acl_epoch`，但没有加 `field_taint`：

- [b8f42d1c9a55_i5_plan_approval_commerce.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/migrations/versions/b8f42d1c9a55_i5_plan_approval_commerce.py#L124-L129)

#### 影响

| 受影响面 | 具体表现 |
|---|---|
| 审批流列表 | 500 |
| 审批流保存 | ORM INSERT 包含 `field_taint`，失败 |
| D-05 #1 | 草案可以生成，但无法生效 |
| 审批实例 | `approval_instance` 不在漂移清单，仍可用；但流程配置不可维护 |

#### 证据

```text
psycopg.errors.UndefinedColumn: column approval_flow.field_taint does not exist
LINE 1: ... approval_flow.obj_principals, approval_flow.acl_epoch, approval_flow.taint, approval_flow.field_taint ...
```

#### 解决方案

```sql
ALTER TABLE approval_flow
  ADD COLUMN IF NOT EXISTS field_taint JSON NOT NULL DEFAULT '{}'::json;
```

同时补一条回归用例：创建审批流 → 查询 → 更新 → 删除，全部走 ORM。

#### 验收

```bash
curl .../api/v1/approvals/flows     # 200
```

---

### P0-03 `llm_calls` 缺 `origin` / `parent_run_id`

#### 现象

- 每次 LLM 调用后，`llm_calls` 表没有新增行。
- 平台运营视图 `tokens_30d=0`；成本对账作业聚合结果恒 0。
- API 日志中可见 `llm_calls 记账失败`，但业务请求不报错。

#### 根因

D-06 给 `AgentRun` 和 `LlmCall` 都加了 `parent_run_id`、`origin`：

- [ai/ledger.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/ai/ledger.py#L105-L123)

但迁移只改了 `agent_runs`，没有改 `llm_calls`：

- [e4f8b2c6a9d3_d06_delegation.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/migrations/versions/e4f8b2c6a9d3_d06_delegation.py#L20-L22)

`LlmCall.origin` 有默认值 `"user"`，SQLAlchemy INSERT 会带上该列，因此每次插入都触发 `UndefinedColumn`。网关的 `_record_llm_call` 捕获后只记日志：

- [infra/llm_gateway.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/infra/llm_gateway.py#L601-L614)

#### 影响

| 受影响面 | 具体表现 |
|---|---|
| 成本计量 | `llm_calls` 恒空，成本/ token 统计为 0 |
| 预算对账 | scheduler 的“llm_calls 聚合 → Valkey 校正”会把用量校正为 0，预算闸形同虚设 |
| 平台运营 | D-07 `tokens_30d` 恒 0 |
| 成本验收 | “单位任务成本 ≤ 上版 ×1.3”无法计算 |

#### 证据

```text
llm_calls insert FAIL: ProgrammingError column "parent_run_id" of relation "llm_calls" does not exist
llm_calls insert FAIL: ProgrammingError column "origin" of relation "llm_calls" does not exist
```

#### 解决方案

```sql
ALTER TABLE llm_calls
  ADD COLUMN IF NOT EXISTS parent_run_id BIGINT,
  ADD COLUMN IF NOT EXISTS origin VARCHAR(16) NOT NULL DEFAULT 'user';

CREATE INDEX IF NOT EXISTS ix_llm_calls_parent ON llm_calls(parent_run_id);
```

**长期**：把记账失败从“只记日志”改为“可观测失败”——至少累加 Prometheus 计数器 `llm_ledger_fail_total`，并让 `/health` 暴露最近一次失败时间；否则这类问题会长期静默。

#### 验收

- 发一次真实 LLM 调用后：`SELECT count(*) FROM llm_calls` 增加 1。
- `tokens_30d` 非 0。
- 预算对账作业不再把 `period_used` 校正为 0。

---

### P0-04 `rule.*` 触发器没有事件源

#### 现象

`trigger_rules.yaml` 声明了 4 条依赖规则引擎事件的触发器，但代码中没有任何地方派发 `rule.*` 事件：

| 规则 ID | 事件 | PRD |
|---|---|---|
| `opp.window_overdue` | `rule.bid_window_check` | #16 |
| `target.behind` | `rule.target_behind` | #9 |
| `receivable.overdue` | `rule.receivable_overdue` | #10 |
| `qualify.expiry` | `rule.qualify_expiry` | #11 |

其中 `rule.target_behind`、`rule.receivable_overdue` 连规则实现都不存在。

#### 根因

- 规则作业只执行规则并写 `rule_job_log`，不派发事件：
  - [worker/main.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/worker/main.py#L100-L110)
  - [rules/engine.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/rules/engine.py#L71-L84)
- 调度器只注册了规则作业，没有把规则结果映射为 `rule.*` 事件：
  - [scheduler/main.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/scheduler/main.py#L297-L305)
- `check_contracts` 只校验 YAML 中存在事件名，不校验“事件是否有派发点”：
  - [check_contracts.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/scripts/check_contracts.py#L135-L157)

#### 影响

- 阶段 C 出口“触发动作覆盖 ≥15/18”不成立：19 行中实际只有 15 行有事件源；若只算阶段 C 当时的 15 行，则只有 11 行存活。
- 阶段 D 出口“≥16/18”不成立。
- P0 #16 实际是 7/8，不是 8/8。
- 目标落后、回款逾期、资质到期三类“主动提醒”不会产生 AI 卡片。

#### 证据

- `trigger_rules.yaml` 4 行事件：
  - [trigger_rules.yaml](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/ai/config/trigger_rules.yaml#L69-L86)
  - [trigger_rules.yaml](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/ai/config/trigger_rules.yaml#L157-L164)
- 全仓库搜索 `rule.target_behind` / `rule.receivable_overdue` 只命中 YAML，无代码派发点。

#### 解决方案

> **【第二评审修正】规则 code 与事件名不一致，原方案按 `f"rule.{rule_code}"` 派发对资质行无效。**
>
> `server/rules/rules_builtin.py` 实际注册的 code 为：`task_overdue`、`lead_stale_mark`、`bid_window_check`、`pool_recall`、`tendering_reminder`、**`qualify_expiry_warn`**（第 287 行）；而 `trigger_rules.yaml` 监听的事件是 `rule.qualify_expiry`。因此：
> - `rule.bid_window_check` 与实现 `bid_window_check` 同名，可打通；
> - `rule.qualify_expiry` 若按 `f"rule.{rule_code}"` 派发，会发出 `rule.qualify_expiry_warn`，**没有任何规则监听**，仍然静默失效。
>
> 正确做法二选一：① 把规则 code 重命名为 `qualify_expiry`（同步改实现与注册处）；② 新增显式映射 `RULE_EVENT = {"bid_window_check": "rule.bid_window_check", "qualify_expiry_warn": "rule.qualify_expiry"}`，派发按映射取名。无论哪种，都要在 `check_contracts.py` 增加断言：**每个 `rule.*` 事件都有规则实现且映射非空**，防止再次出现“有事件无实现/有实现无事件”。
>
> 另：§6.3 第 11 行“规则存在但无派发”应更正为“规则实现名为 `qualify_expiry_warn`，与事件名不一致，且无派发点”。

**最短路径**：在规则作业执行完后，把 `RuleResult` 映射为事件。需要先把 `RuleResult` 从“只有计数”扩展为“带对象引用”。

```python
@dataclass
class RuleResult:
    rule_code: str
    affected: int = 0
    ok: bool = True
    error: str | None = None
    refs: list[dict] = field(default_factory=list)  # [{obj_type, obj_id}]
```

```python
# worker/main.py::run_rules_for_tenant
results = await run_all_rules(session, tenant_id)
for r in results:
    if r.ok and r.affected:
        await dispatch_event(
            f"rule.{r.rule_code}", tenant_id,
            {"refs": r.refs, "affected": r.affected},
        )
```

**补齐两条规则**：

```python
@registry.register("target_behind", "目标落后：周期内实际达成 < 目标 × 阈值")
async def target_behind(session, tenant_id):
    # 从 perf_target（status=2）取生效目标；
    # 按 dimension 聚合 crm_contract / crm_receivables / crm_lead；
    # 低于阈值则返回 refs=[{"obj_type":"perf_target","obj_id":...}]
    ...

@registry.register("receivable_overdue", "回款计划逾期：return_date < today 且 status=0")
async def receivable_overdue(session, tenant_id):
    rows = await session.execute(text(
        "SELECT id FROM crm_receivables_plan "
        "WHERE tenant_id=:t AND deleted_at IS NULL AND status=0 "
        "AND return_date < now()"
    ), {"t": tenant_id})
    ...
```

**长期**：把“事件 → 派发点”做成可机检的契约，见 §7.3。

#### 验收

- `trigger_scan`/规则作业跑一轮后，四类 `rule.*` 事件均能在 `dispatch_event` 断点命中。
- `ai_observed_action`/`ai_derived` 出现对应记录。
- `check_contracts` 新增断言：每个 `rule.*` 事件必须有规则注册 + 派发点。

---

## 4. P1 问题详解

### P1-01 OTel 硬依赖导致 LLM 全量 500

#### 现象

当运行环境缺 `opentelemetry-sdk` 时（核查开始时本机就是该状态），`/inbox/summary` 返回 500：

```text
ModuleNotFoundError: No module named 'opentelemetry.sdk'
```

#### 根因

`infra/otel.py` 在模块顶层直接 import SDK：

- [infra/otel.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/infra/otel.py#L15-L18)

`_llm_span` 装饰器在每次调用时 `from infra.otel import ...`，没有 try/except：

- [infra/llm_gateway.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/infra/llm_gateway.py#L34-L47)

这与代码头注“未配置不导出，观测是叠加不是依赖”相反。

> **【第二评审修正】级别应从 P1 上调为 P0，且原方案不完整。**
>
> - **为什么是 P0**：缺包时不是“观测降级”，而是 Inbox/Copilot/问数/抽取/触发器**全部 500**（本次实测 `/api/v1/ai/ask-data` 500，堆栈同上）。它阻塞所有 AI 功能，与 P0-01/02/03 同级。
> - **方案缺口 1**：`new_trace_id()` 在无 SDK 时必须仍返回 32 位 hex（`uuid4().hex`），否则 `agent_runs/llm_calls` 的 `trace_id` 记账会一起断。
> - **方案缺口 2**：除 `_llm_span` / `_llm_span_stream` 外，`worker/trigger_tasks.py` 也在函数体内 `from infra.otel import ...`，同样要能兜底（直接 import 改造后的 otel 模块即可，但验收要覆盖 worker 路径）。
> - **方案缺口 3**：`_init()` 里 exporter 初始化失败要静默降级为 Noop，而不是在首次调用时抛错。
> - **验收补充**：在“未安装 opentelemetry-sdk”的 venv 中启动 API，`/ai/ask-data` 应返回 200 或 `LLM.UNAVAILABLE` 业务错误，**不得为 500**；补装并**重启进程**后再验一次 Langfuse 有 span。

#### 影响

- 运行环境缺 OTel 时，所有 LLM 功能（Inbox 摘要、Copilot、Capture、问数、触发器）全部不可用。
- 观测依赖被意外提升为业务主链依赖。

#### 解决方案

```python
# infra/otel.py
try:
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    _OTEL_AVAILABLE = True
except Exception:  # ImportError 或版本不兼容
    trace = None
    _OTEL_AVAILABLE = False
```

`start_detached_span` 在不可用时返回一个 `_NoopSpan`（实现 `set_attribute`/`end` 空方法）。`_llm_span` 外层再包一层 try/except，确保埋点异常不阻断业务。

#### 验收

- 在“无 OTel 包”的 venv 中启动 API，`/inbox/summary` 仍能返回 200 或明确的 `LLM.UNAVAILABLE` 降级，而不是 500。
- 有 OTel 包时 span 正常导出。

---

### P1-02 capture/establish 不发领域事件，C-R01 与 D-01 断链

#### 现象

- 通过 AI capture 确认建档/立项后，下游 `lead.created`、`lead.established`、`customer.created`、`opportunity.stage_changed` 触发器不响应。
- D-01 的 `lead.establish.followup` 只有走“手动立项”接口才会触发。

#### 根因

事件派发写在路由里，而不是 service 层：

- 手动新建线索路由：`dispatch_event("crm.lead.created", ...)`（[crm_routes.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/crm_routes.py#L117-L121)）
- 手动立项路由：`dispatch_event("crm.lead.established", ...)`（[crm_routes.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/crm_routes.py#L141-L150)）
- capture 确认路由直接调 service，没有事件派发（[crm_routes.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/crm_routes.py#L898-L930)）

因此所有“非手动路由”的入口（capture、导入、AI 工具、批量作业）都会绕过事件。

#### 影响

- C-R01“确认即立项”与 D-01“立项管道”没有真正串起来。
- B 轨的 A1/A2/A3/A4/A8 触发器在 AI 主路径上不工作。
- 追踪矩阵中的“事件发源补齐”只覆盖了部分入口。

#### 解决方案

**短期**：在 capture 确认的 commit 之后补发事件，并保证与业务事务一致。

```python
# 伪代码：capture confirm
lead = await crm.create_lead(...)
await session.commit()
await dispatch_event("crm.lead.created", tenant_id, {"lead_id": str(lead.id), "source": "capture"})

if body.establish:
    customer, contact, opp = await crm.establish_lead(...)
    await session.commit()
    await dispatch_event("crm.lead.established", tenant_id, {"lead_id": str(lead.id)})
    await dispatch_event("crm.customer.created", tenant_id, {"customer_id": str(customer.id)})
    await dispatch_event("crm.opportunity.stage_changed", tenant_id, {"opp_id": str(opp.id)})
```

**长期（推荐）**：事务性 Outbox，见 §7.2。事件由 service 写入同事务的 `domain_event` 表，relay 负责派发；这样 REST、capture、导入、AI 工具、批量作业都只走一套机制，不会漏。

#### 验收

- capture 确认（不立项）：`crm.lead.created` 触发 A1。
- capture 确认（立项）：`crm.lead.established` 触发 A2；`crm.customer.created` 触发 A4；`crm.opportunity.stage_changed` 触发 A3。
- 断链用例：模拟 `dispatch_event` 抛异常，业务主流程仍提交成功（事件进 outbox 重试）。

---

### P1-03 C-R04 的 Paddle/VLM 实际是占位

#### 现象

- `parse_layout` 的引擎链名义上是 `paddle → vlm → rapid → text`，但 `_paddle_parse` 永远抛异常：

```python
def _paddle_parse(raw, ext):
    from paddleocr import PPStructureV3  # noqa
    raise RuntimeError("paddle 引擎为部署侧装配位：PP-StructureV3 权重未随包分发，环境就绪后接推理输出")
```

- VLM 分支依赖 `vision` 路由端点；当前候选池为空，直接降级到 RapidOCR。

> **【第二评审修正】“永远抛异常”需加前提：只有 `NOVA_DOCPARSE_PADDLE=1` 时才会走到 `_paddle_parse` 并在装配位抛错；未设置该环境变量时引擎链会跳过 paddle，直接进入后续分支。** 结论本身不变（Paddle 未真实装配），但描述要准确，否则修复者会误以为“无条件抛错”是 bug：
> - 现场：[layout.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/modules/docparse/layout.py#L52-L64) 的 `_paddle_enabled()` 以 `os.environ.get("NOVA_DOCPARSE_PADDLE") == "1"` 为开关；
> - `_paddle_parse` 是无条件 `raise`（即使权重就绪也不会返回结果），所以“启用即失败”才是准确表述；
> - 修复验收应改为：设置 `NOVA_DOCPARSE_PADDLE=1` 时用真实版面样本跑通 PP-StructureV3 输出，或将该分支明确标注为“未实现”并从引擎链移除，避免虚假可用。

- 文档中的“60 例 1.00（235/235）”跑的是 markdown/表格确定性解析，不是 Paddle/VLM 的真实版面还原。

#### 根因

C-R04 的验收被拆成了“确定性表格解析”与“Paddle/VLM 真实引擎”两部分，但追踪矩阵把前者结果当成了后者证据。

#### 影响

- 扫描件、复杂表格、图片版招标文件的版面还原能力没有真正交付。
- 文档“已实现 C4”与实际能力不符。
- 依赖 C-R04 的 C-R05（合同/发票/资质抽取）在扫描件场景下不可用。

#### 解决方案

**短期**：

- 在 `LayoutDoc`/接口响应中显式返回 `engine` 与 `degraded`，前端用 `DegradedNotice` 展示“当前为 rapid/text 降级，非 Paddle/VLM”。
- 追踪矩阵把 C-R04 状态改为“部分实现：确定性解析已交付；Paddle/VLM 为装配位，未验收”。
- 60 例评测增加“引擎标签”断言：只有 `engine == "paddle"` 或 `"vlm"` 的样本才计入 C-R04 验收。

**长期（推荐）**：定义 `DocParseEngine` 协议与注册表，每个引擎实现 `available()` 与 `parse()`；启动时探测能力，`/health/ready` 返回 `docparse.paddle=false`、`docparse.vlm=false`；评测按引擎维度出分，不再混算。

#### 验收

- 扫描版 PDF 的 `LayoutDoc.engine` 为 `paddle` 或 `vlm`，否则 `degraded=true` 且 UI 明确提示。
- 60 例评测报告按引擎分组，不能再用 rapid/text 的结果冒充 Paddle/VLM。

---

### P1-04 C-R02 语音纪要与行动项不可端到端

#### 现象

- `NOVA_ASR_URL` 未指向 FunASR runtime；`faster-whisper` 也未部署。
- 语音纪要可以“挂起 pending_asr”，但不会真正产出说话人分离。
- 即使 ASR 成功，行动项 `task.create` 也会因 `ai_plan` 缺列失败（P0-01）。

#### 根因

- A-09 已登记“FunASR runtime 容器未部署”，但 C-R02 仍以“已实现”收口。
- `create_plan` 的数据库缺陷没有被 C-R02 的验证覆盖。

#### 影响

- “5 分钟语音 → 结构化纪要 + 任务”这条验收链路不可演示。
- 说话人标注准确率、行动项召回率没有真实基线。

#### 解决方案

- 部署 FunASR runtime 或本地 faster-whisper；若暂时不部署，C-R02 状态改为“部分实现（ASR 待环境）”。
- 先修 P0-01，再补一条端到端用例：上传音频 → 转写 → 纪要 → 行动项 → `ai_plan` 待确认。
- 增加 ASR 不可用时的明确状态与 UI 提示，不允许“静默成功”。

#### 验收

- `/health/ready` 中 `asr.ok=true`。
- 语音 5 分钟样本产出带 `[说话人N]` 的纪要与 `task.create` 提案。
- `ai_plan` 中可见对应待确认行。

---

### P1-05 C-R10 移动端组件不完整，UndoCard 未接入

#### 现象

- Web 侧 `pages/aiui.tsx` 有 5 类组件：`AiBadge`、`DegradedNotice`、`UndoCard`、`CitationChips`、`SourcePanel`。
- 移动端 `components/aiui.tsx` 只有 `AiBadge`、`DegradedNotice`、`CitationList`，缺 `UndoCard`、`SourcePanel`。
- Web 的 `UndoCard` 只有定义、没有业务使用点（全仓库仅定义处命中）。
- 移动端 `CitationList` 也没有在 `AskScreen`/`AiCaptureScreen` 中使用。

#### 根因

C-R10 的“双端 1:1”没有机检，也没有组件使用点清单。

#### 影响

- “AI 生成内容 100% 带标识；写操作带撤销”在移动端不成立。
- L1 自动动作在 Web 也没有可撤销卡入口。
- 阶段 C 出口“双端一致”不能判定。

#### 解决方案

- 移动端补 `UndoCard`、`SourcePanel`，并在 `AskScreen` 使用 `CitationList`。
- Web 在 Inbox/AI 治理台的 auto_applied 卡片中接入 `UndoCard`。
- 增加组件契约测试：解析两端 `aiui` 导出名，断言集合一致；再增加“每个组件至少一个使用点”的静态检查。

#### 验收

- 两端导出集合一致。
- 在 Inbox 中能看到 L1 自动动作的撤销卡，撤销后调用 `/ai/gov/actions/{id}/undo`。
- `AskScreen` 直答/知识问答展示引用列表。

---

### P1-06 D-06 委派写两条父行、skill 版本硬编码

#### 现象

一次 `POST /ai/delegate`：

1. 先插入一条 `agent_runs`（`id=parent_run_id`，`status=0`，`skill=delegate.hub`）。
2. 委派完成后，又插入一条新的 `agent_runs`（`id=new_id()`，`status=1`，`skill=delegate.hub`）。
3. 返回的 `parent_run_id` 是第一条；第二条成为孤立记录。

- [delegation.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/delegation.py#L67-L91)

另外 `skill_version="v1"` 硬编码，即使目标是 `lead.establish.followup@v2`。

#### 影响

- 每次委派多一条永久 `status=0` 的“运行中”记录，`runs_30d.delegated` 被放大。
- 运行记录页/回放页出现两条 M0 记录，第二条无子链。
- skill 版本审计不准确。

#### 解决方案

```python
# 只创建一条父行
if parent_run_id is None:
    parent_run_id = new_id()
    session.add(AgentRun(id=parent_run_id, ..., status=0, ...))
    await session.flush()

out = await delegate(...)

# 更新同一条父行，而不是新增
await session.execute(
    update(AgentRun)
    .where(AgentRun.id == parent_run_id, AgentRun.tenant_id == principal.tenant_id)
    .values(status=1, turns=1, tool_calls=[{...}])
)
```

`skill_version` 从 `get_skill(card.skill_id).version` 读取，不要写死。

#### 验收

- 一次委派后 `SELECT count(*) FROM agent_runs WHERE trigger='web_ui' AND skill='delegate.hub'` 只增加 1。
- 父行最终 `status=1`。
- `skill_version` 与 skill 注册版本一致。

---

### P1-07 D-07 撤销率查询了不存在的状态

#### 现象

`/ai/quality/report` 的 `automation.undo_rate` 恒为 `null`：

```sql
SELECT count(*) FILTER (WHERE status IN ('executed','auto_applied')) AS applied,
       count(*) FILTER (WHERE status = 'cancelled') AS undone
FROM ai_plan ...
```

- [quality_report.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/quality_report.py#L49-L52)

但 `ai_plan` 的状态只有 `pending/accepted/modified/rejected/expired/stale/blocked/superseded/executed/execution_failed`，没有 `auto_applied` 和 `cancelled`。真正的自动执行/撤销在 `ai_action` 表（`auto_applied`/`undone`）。

#### 影响

- D-07“撤销率 ≤15%”门禁没有真实分母。
- 质量承诺页展示的自动化指标不可信。
- 与 `/ai/gov/overview` 的口径不一致（后者正确使用 `AiAction`）。

> **【第二评审修正】“恒为 null”需区分两种情况：**
> - 当 30 天内 `ai_plan` 没有任何 `executed` 行时，`applied=0`，接口返回 `null`（现象描述正确）；
> - 当存在 `executed` 行时，`undone` 永远为 0，接口返回 **`0.0`** 而非 `null`——这是更危险的情况：质量页会显示“撤销率 0%，优于 ≤15% 门禁”，属于**假达标**。
>
> 因此问题应描述为“撤销率要么为 null、要么恒为 0，永远无法反映真实撤销”，而不是“恒为 null”。另外已核实 `ai_action` 的实际写入状态确实是 `auto_applied` / `undone`（[plan_service.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/ai/plan_service.py#L634) 写入 `auto_applied`，[ai_gov.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/ai_gov.py#L268) 已按这两个状态统计），所以下文方案方向正确；建议直接复用 `/ai/gov/overview` 的统计 SQL/服务函数，避免两处口径再次漂移。

#### 解决方案

```sql
-- 自动动作
SELECT count(*) FILTER (WHERE status = 'auto_applied') AS applied,
       count(*) FILTER (WHERE status = 'undone') AS undone
FROM ai_action
WHERE tenant_id = :t AND deleted_at IS NULL
  AND gmt_create_time >= now() - interval '30 days';

-- Plan 执行
SELECT count(*) FILTER (WHERE status = 'executed') AS executed
FROM ai_plan
WHERE tenant_id = :t AND deleted_at IS NULL
  AND gmt_create_time >= now() - interval '30 days';
```

返回字段拆成 `auto_applied`、`auto_undone`、`plans_executed`，不要混在一个 `applied_plans` 里。

#### 验收

- 种子数据中造 1 条 `ai_action(auto_applied)` + 1 条 `ai_action(undone)`，报告返回 `undo_rate=1.0`。
- 没有自动动作时返回 `null` 并带 `sample=0`，而不是 0 或误导值。

---

### P1-08 语义层种子未进 bootstrap，C-R06 当前无口径

#### 现象

`/api/v1/ai/semantic` 返回空指标列表；数据库 `semantic_metric=0`。`seed_semantic.py` 存在，但环境脚本只执行 `seed.py`：

```text
/home/hxss/novacrm-services/setup-novacrm.sh:108  alembic upgrade head
/home/hxss/novacrm-services/setup-novacrm.sh:111  python scripts/seed.py
```

#### 影响

- NL2SQL 没有可用的指标口径，C-R06 的“20/20 全命中”无法复现。
- AskData 页面空数据，容易被误判为前端问题。

#### 解决方案

> **【第二评审补充】只补执行脚本仍不完整：`seed_semantic.py` 只写 `SemanticMetric`（按 9 个视图逐列展开 = 66 条），并未写 `semantic_dim` / `semantic_term`。** B-R07 设计是三表（指标/维度/术语），当前即使把脚本纳入 bootstrap，维度与术语口径仍为空，NL2SQL 对“本月、环比、大客户”等维度词依然没有口径。
>
> 建议：
> - 种子同时覆盖三表，`semantic_dim` 至少覆盖 time/region/owner/stage 四类，`semantic_term` 覆盖常用业务别名；
> - `/health/ready` 分别上报 `semantic.metrics_count`、`semantic.dims_count`、`semantic.terms_count`；
> - 验收除 `semantic_metric=66` 外，增加 `semantic_dim>0`、`semantic_term>0`（原 66 的数值口径已复核成立：`v_nl_customer 7 + v_nl_opportunity 11 + v_nl_lead 8 + v_nl_contract 8 + v_nl_receivable 7 + v_nl_activity 5 + v_nl_task 6 + v_nl_member 5 + v_crm_quote_visible 9 = 66`）。

- 把 `seed_semantic.py` 纳入 bootstrap，并保证幂等（`ON CONFLICT DO NOTHING`）。
- `/health/ready` 增加 `semantic.metrics_count`；为 0 时前端显示“语义层未初始化”，而不是空白。
- E2E 使用专用种子租户，避免依赖人工初始化。

#### 验收

- 新环境 `make bootstrap` 后 `semantic_metric=66`。
- `/api/v1/ai/semantic` 返回 66 条。
- AskData 可正常问数。

---

### P1-09 当前运行栈不满足端到端验证条件

#### 现象

| 项 | 状态 |
|---|---|
| taskiq worker | 未运行 |
| scheduler | 未运行 |
| 模型 `172.30.0.1:8088` | 不通 |
| rerank `:8090` | 不通 |
| 种子业务数据 | 0 |
| 语义指标 | 0 |
| MCP demo server | 未运行 |

#### 影响

文档中的“真模型端到端过”“全量 244 绿”“三剧本演练”在当前环境无法复现，验收结论不可审计。

#### 解决方案

- 提供 `make dev-up`：启动 PG/Redis/API/worker/scheduler/模型/MCP demo，并执行 `bootstrap`。
- 提供 `make doctor`：逐项检查端口、依赖、模型、种子数量，输出可读报告。
- 验收环境固定版本与种子，CI 使用同一套 compose。

#### 验收

`make doctor` 全绿；`make gate-full` 可重复通过。

---

### P1-10 D-03 周报的赢单/合同/回款环比写死为 0

#### 现象

`worker/trigger_tasks.py` 的 `weekly_report` 事实包：

- `leads_new`、`opps_new` 有上一周期值；
- `opps_won.last=0`、`contracts_new.last=0`、`receivable_sum.this=0`、`change=None/0.0`；
- 还存在 `prev = {... if False else 0}` 的死代码。

- [worker/trigger_tasks.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/worker/trigger_tasks.py#L238-L261)

#### 影响

周报会把“赢单、合同、回款”显示为 0 或无环比，模型据此解读会输出错误经营结论。

#### 解决方案

- 用同一套 `_week` 查询补齐上一周期：`opps_won`、`contracts_new`、`receivable_sum`。
- 删除死代码 `prev`。
- 为周报事实包增加单测：构造两周数据，断言 `last` 与 `change` 正确。

#### 验收

周报卡片的五个指标都有真实 `this/last/change`，不再是 0/None。

---

## 5. P2 问题详解

### P2-01 `gate2_evidence.py` 部分证据是硬编码

#### 现象

```python
lines.append("G2-3 机检: check_contracts PASS（本 run）+ gate-e2e 13/13")
lines.append("G2-4 对比报告: observe 窗口达成后由 eval_nightly_job 产出（当前窗口未达成——如实登记）")
lines.append("G2-5 撤销率门禁 ≤15%: 分母=0（无 AUTO_WRITE 执行）——随首个 L1 开启后出数")
```

- [gate2_evidence.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/scripts/gate2_evidence.py#L40-L42)

这不是计算出来的证据，而是固定文案。

#### 影响

GATE-2 的“五条证据”无法被审计复算；只要脚本能跑，就会输出“机检 PASS”。

#### 解决方案

- G2-3：在脚本内实际执行 `check_contracts.py` 与 `gate_e2e_test.py`，捕获返回码。
- G2-4：读取 `var/nightly_golden_*` 报告，解析通过/失败数。
- G2-5：从 `ai_action` 计算 `undone / auto_applied`；分母为 0 时输出 `sample=0` 并明确“未出数”，不要输出结论性 PASS。
- G2-1：窗口判定改为“最近 7 天每天都有 observe 记录”或“7 天窗口内 ≥200 次”，而不是“首次记录距今 ≥7 天”。

#### 验收

- 五项证据均由脚本实时计算，输出 JSON + 文本双份。
- 任一项无法计算时返回非 0，而不是打印 PASS。

---

### P2-02 D-08 剧本一“任意异常即 PASS”，KI1 未修

#### 现象

```python
try:
    mcp_call_as(...)
    check("剧本一 rug-pull：漂移后调用被拒", False, ...)
except Exception as exc:
    check("剧本一 rug-pull：漂移后调用被拒", True, str(exc)[:90])
```

- [d8_drills_test.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/tools/e2e/d8_drills_test.py#L105-L111)

MCP demo server 不通时也会抛连接异常，于是“被拒”假通过。

#### 影响

安全演练结果不可信；KI1（quarantine 持久化竞态）仍登记为 FAIL。

#### 解决方案

- 断言具体错误码（如 `MCP.FINGERPRINT_DRIFT` / `MCP.QUARANTINED`），不是任意异常。
- 演练前做 preflight：demo MCP server 可达才执行；不可达时 `SKIP` 并让 `gate-full` 红灯（fail-closed），不能 PASS。
- KI1：隔离 UPDATE 用独立连接/独立事务提交，README 记录“同会话可见、跨会话回滚”的复现条件；修复后增加“新连接读取 status=quarantined”的断言。
- 更优方案：用进程内 fake MCP server，不依赖外部 9030 端口，见 §7.7。

#### 验收

- 剧本一在“漂移”场景返回明确错误码并 PASS；在“server 不可达”场景 FAIL/SKIP，不 PASS。
- 跨会话读取 `ai_mcp_server.status='quarantined'`。

---

### P2-03 首字 P95 的证据口径不成立

#### 现象

- 追踪矩阵用 `stream-e2e S5 实测 0.45–0.81s` 证明“首字 P95 ≤3s”。
- 质量页用 `avg(first_token_ms)`，不是 P95。

- [BUILD_TRACEABILITY.md](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/docs/build/BUILD_TRACEABILITY.md#L249)
- [quality_report.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/quality_report.py#L69)

#### 影响

单次样本/平均值不能证明 P95；出口条件“首字 P95 ≤3s”不可判定。

#### 解决方案

```sql
SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY first_token_ms) AS p95
FROM agent_runs
WHERE tenant_id = :t AND deleted_at IS NULL
  AND first_token_ms IS NOT NULL
  AND gmt_create_time >= now() - interval '30 days';
```

同时返回 `sample_count`；`sample_count < 30` 时显示“样本不足”，不要给结论。

#### 验收

质量页展示 `p95`、`p50`、`sample_count`；gate-full 用真实流量或压测数据计算。

---

### P2-04 文档与代码不一致

| 文档表述 | 代码实际 |
|---|---|
| B-R09 `GET /ai/search` | 实际 `GET /ai/gov/search` |
| C-R04“已实现（60 例 1.00）” | Paddle/VLM 为占位，60 例是 rapid/text 解析 |
| C-R10“双端 1:1” | 移动端缺 2 个组件，UndoCard 未接入 |
| C-R09“15/18 达出口” | 4 条 `rule.*` 无事件源，实际存活 11/15 |
| D-03“19 行 = 18/18” | 实际存活 15/19，P0 7/8 |
| D-07“指标真实可查” | 撤销率查错表，恒 null |
| D-08“7/8 + DoD” | 单测 3 红，KI1 未修 |

#### 解决方案

- 以“代码 + 可复现命令”为准回改追踪矩阵，增加“证据命令”列。
- 对“已实现”增加限定词：`已实现（代码）`、`已实现（端到端）`、`装配位（未验收）`。
- 把评测口径写进文档：C-R04 必须按 `engine` 分组；P95 必须用 `percentile_cont`。

---

### P2-05 `sys_tenant_relation` 缺审计列

#### 现象

ORM `SysTenantRelation` 继承 `AuditMixin`，但表缺：

```text
sys_tenant_relation: ['actor_type', 'gmt_modify_time', 'modifier_id', 'modifier_name']
```

#### 影响

集团域（I7）通过 ORM 更新该表时会 500；当前 C/D 不直接依赖，但属于同一批 migration 漂移。

#### 解决方案

> **【第二评审修正】原方案 `actor_type ... DEFAULT 2` 与 ORM 不一致。** [db.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/infra/db.py#L223-L240) 的 `AuditMixin.actor_type` 默认值是 **1**（1=人、2=AI、3=规则、4=系统代理、5=集成）。把表默认值设成 2，会把所有存量行的操作者误标成“AI”，与审计口径冲突。正确做法：
> - 表默认值用 `DEFAULT 1`（与 ORM 一致）；
> - 若确认这些行由系统/迁移创建，应在迁移里**显式回填** `actor_type=4`，而不是靠默认值隐式表达；
> - 同时在 §7.1 漂移门禁里比对“列默认值”，避免只比列名漏掉这类语义漂移。

```sql
ALTER TABLE sys_tenant_relation
  ADD COLUMN IF NOT EXISTS actor_type SMALLINT NOT NULL DEFAULT 1,
  ADD COLUMN IF NOT EXISTS modifier_id BIGINT,
  ADD COLUMN IF NOT EXISTS modifier_name VARCHAR(128),
  ADD COLUMN IF NOT EXISTS gmt_modify_time TIMESTAMPTZ;
```

并纳入 §7.1 的 schema 漂移门禁。

---

### P2-06 门禁入口与环境不可复现

#### 现象

- `Makefile` 固定 `PY := $(CURDIR)/server/.venv/bin/python`（[Makefile](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/Makefile#L17)），但当前本机 venv 在 `~/novacrm-services/api-venv`，直接 `make gate` 会 `python not found`。
- 运行 venv 缺 `pydantic-graph`、`mcp`、`opentelemetry-sdk`、`pytest` 等已声明依赖。
- 没有 lockfile / `pip check` / 依赖导入自检。

#### 影响

“门禁全绿”依赖人工拼环境；换机器/重建 venv 就会复现失败。

#### 解决方案

- 用 `uv lock` 或 `pip-compile` 生成锁文件，镜像与本地都从锁文件安装。
- `make doctor`：检查关键模块可导入、端口可达、种子数量、模型可用。
- `Makefile` 支持 `PY ?=` 覆盖，并在 `server/.venv` 不存在时给出明确错误。
- `gate-full` 增加 `pip check` 与 `python -c "import pydantic_graph, mcp, opentelemetry.sdk"`。

---

### P2-07 `cron:opp_scan` 无匹配规则

#### 现象

`trigger_scan_job` 每 60 分钟派发 `cron:opp_scan`，但 `trigger_rules.yaml` 中商机巡检规则只监听 `crm.opportunity.stage_changed`，没有 `cron:opp_scan`。

- [scheduler/main.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/scheduler/main.py#L573-L598)
- [trigger_rules.yaml](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/ai/config/trigger_rules.yaml#L28-L31)

#### 影响

商机“巡检”实际没有 AI 卡片产出；游标仍然前进，问题被掩盖。

#### 解决方案

- 增加一条 `opp.daily_scan` 规则监听 `cron:opp_scan`（或让 `opp.opened_or_scan` 同时监听两个事件）。
- 如果不需要巡检，删除 `cron:opp_scan` 派发，避免空转和误导。
- 在 `check_contracts` 中增加“调度事件 → 规则事件”覆盖断言。

---

### P2-08 标书管道在 API 请求内同步执行

#### 现象

`POST /bid/requests/{id}/pipeline/draft` 在 API 进程内直接跑 pydantic-graph 管道，包含多轮 LLM 调用。`kb_pipeline_run` 虽有断点，但请求本身是长同步调用。

- [bid.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/bid.py#L440-L480)

#### 影响

长标书可能超过网关/客户端超时；占用 API worker，影响其他请求；重试成本高。

#### 解决方案

- 改为 taskiq 异步任务：路由只创建 `kb_pipeline_run` 并返回 `run_id`，前端轮询/WS 订阅进度。
- 增加幂等键（`request_id + stage + template_version`），避免重复起草。
- 断点续跑已有，正好复用。

---

## 6. 阶段 C / D 任务对表

### 6.1 阶段 C

| 任务 | 代码 | 验收 | 主要缺口 | 建议 |
|---|---|---|---|---|
| C-R01 多对象建档 | 有 | 部分 | capture 不发事件；与 D-01 断链 | 补事件/outbox（P1-02） |
| C-R02 纪要+行动项 | 有 | 未达 | ASR 未部署；Plan 写入失败 | P1-04 + P0-01 |
| C-R03 标书管道 | 有 | 部分 | 运行 venv 缺 pydantic-graph；同步长任务 | P2-06 + P2-08 |
| C-R04 版面解析+VLM | 占位 | 未达 | Paddle 硬 raise；VLM 空；评测口径混用 | P1-03 |
| C-R05 四类抽取 | 有 | 部分 | 依赖 C-R04 与模型 | 随 C-R04/模型环境 |
| C-R06 SMQ+EXPLAIN | 有 | 部分 | 语义层种子为 0 | P1-08 |
| C-R07 客户360+diff | 有 | 通过 | — | 保持 |
| C-R08 话术/邮件起草 | 有 | 通过 | — | 保持 |
| C-R09 采集/竞对/条款 | 有 | 部分 | 触发覆盖被高估；数据为空 | P0-04 + bootstrap |
| C-R10 前端组件 | 有 | 部分 | 移动端缺 2 组件；UndoCard 未接入 | P1-05 |
| C-W01 首批 L1 开闸 | 有 | 未达 | observe=0，未开闸（设计上正确） | 窗口达成后按程序开 |
| C-W02 MCP 试点 | 有 | 部分 | mcp 包缺失；demo server 未起 | P2-06 + 环境 |
| C-G01 RAG 实验 | 有 | 通过 | 结论已登记 | 保持 |

### 6.2 阶段 D

| 任务 | 代码 | 验收 | 主要缺口 | 建议 |
|---|---|---|---|---|
| D-01 A2 立项管道 | 有 | 部分 | 事件断链（P1-02） | 补事件 |
| D-02 A4+A9 | 有 | 通过 | 运行依赖模型 | 环境 |
| D-03 P1 触发器 | 有 | 未达 | 3 条规则死；周报环比写死 | P0-04 + P1-10 |
| D-04 L1 扩面 | 工具 | 未达 | 窗口未达成；证据硬编码 | P2-01 |
| D-05 补全项 | 有 | 未达 | 审批流保存 500 | P0-02 |
| D-06 多 Agent 委派 | 有 | 未达 | 记账失败；父行重复；版本硬编码 | P0-03 + P1-06 |
| D-07 质量页 | 有 | 部分 | 撤销率口径错；token 恒 0 | P1-07 + P0-03 |
| D-08 全量验收 | 有 | 未达 | 单测 3 红；KI1；剧本一假通过 | P0-01 + P2-02 |

### 6.3 触发器覆盖矩阵（19 行）

| # | 规则 | 事件 | 事件源 | 状态 |
|---|---|---|---|---|
| 1 | lead.created | `crm.lead.created` | 手动新建路由 | 存活；capture 不触发 |
| 2 | lead.daily_scan | `cron:lead_scan` | scheduler | 存活 |
| 3 | opp.opened_or_scan | `crm.opportunity.stage_changed` | 路由 | 存活；`cron:opp_scan` 无匹配 |
| 4 | approval.submitted | `approval.submitted` | 审批路由 | 存活 |
| 5 | task.daily_prep | `cron:daily_prep` | scheduler | 存活 |
| 6 | task.completed_debrief | `crm.task.completed` | 路由 | 存活 |
| 7 | intel.daily_scan | `cron:intel_scan` | scheduler | 存活 |
| 8 | customer.created | `crm.customer.created` | 手动客户路由 | 存活；establish 不触发 |
| 9 | target.behind | `rule.target_behind` | 无 | **死**；规则也不存在 |
| 10 | receivable.overdue | `rule.receivable_overdue` | 无 | **死**；规则也不存在 |
| 11 | qualify.expiry | `rule.qualify_expiry` | 无 | **死**；规则实现名为 `qualify_expiry_warn`，与事件名不一致，且无派发点（见 P0-04 修正） |
| 12 | collection.fetch_done | `collection.fetch.completed` | 采集服务 | 存活 |
| 13 | lead.established | `crm.lead.established` | 手动立项路由 | 存活；capture 不触发 |
| 14 | bid.accepted_or_uploaded | `bid.request.accepted` | 投标路由 | 存活 |
| 15 | bid.result_filled | `crm.bid.result_filled` | 投标路由 | 存活 |
| 16 | opp.window_overdue | `rule.bid_window_check` | 无 | **死**；规则存在但无派发 |
| 17 | report.weekly_mon | `cron:weekly_report` | scheduler | 存活 |
| 18 | report.monthly_perf | `cron:monthly_perf` | scheduler | 存活 |
| 19 | contract.attachment | `contract.attachment_uploaded` | 合同附件路由 | 存活 |

结论：**存活 15/19**；阶段 C 当时的 15 行中存活 11 行，不是 15/18。P0 8 行中存活 7 行。

---

## 7. 更优实现方案

以下不是“修 bug”，而是针对当前架构的系统性改进建议。

### 7.1 Schema 漂移门禁（优先做）

**问题**：本次 4 张表的漂移都发生在“ORM 已改、迁移没改”或“迁移与 Mixin 不一致”，单测只覆盖了其中一张表。

**方案**：

1. 新增 `server/scripts/check_schema_drift.py`：

```python
# 读取 Base.metadata，连接当前库，逐表比较列集合
# 输出 missing/extra，任一 missing 退出码非 0
```

2. `make schema-check`：在迁移后的库上运行该脚本。
3. `make gate-full` 增加 `schema-check`。
4. CI 起一个空 PG，`alembic upgrade head` 后跑 `alembic check` + `check_schema_drift.py`。

**收益**：这类问题会在提交前暴露，而不是等到接口 500。**成本**：低。

### 7.2 事务性 Outbox（推荐替代路由级 `dispatch_event`）

**问题**：事件派发散落在路由，capture/import/AI 工具/批量作业容易漏。

**方案**：

```sql
CREATE TABLE domain_event (
  id BIGINT PRIMARY KEY,
  tenant_id BIGINT NOT NULL,
  event_type VARCHAR(64) NOT NULL,
  payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  status SMALLINT NOT NULL DEFAULT 0,     -- 0 pending / 1 published / 2 failed
  attempts SMALLINT NOT NULL DEFAULT 0,
  available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  published_at TIMESTAMPTZ
);
```

- 业务 service 在**同一事务**写 `domain_event`。
- relay worker 用 `FOR UPDATE SKIP LOCKED` 取 pending，调用 `dispatch_event`，成功后置 published。
- 失败指数退避，超过上限进入死信并告警。
- `domain_event` 同样纳入 RLS（`tenant_id`）。

**收益**：不漏事件、可重试、可审计、所有入口统一。**成本**：中；建议先在 C-R01/D-01 链路试点，再推广。

### 7.3 触发器事件契约与覆盖机检

**问题**：`check_contracts` 只检查 YAML 里有没有事件名，不检查有没有派发点。

**方案**：

- 在 YAML 为每行增加 `source` 字段：`route | scheduler | rule | outbox`。
- `check_contracts` 增加：
  - `cron:*` → scheduler 中必须有 `dispatch_event("cron:...")` 或 job 注册；
  - `rule.*` → `rules.registry.codes` 必须包含对应规则，且 `worker.run_rules_for_tenant` 有统一派发；
  - `crm.*`/`approval.*`/`collection.*` → 代码中必须有字面量派发点，或声明 `source: outbox`。
- 新增 `scripts/check_trigger_coverage.py`，输出 19 行矩阵与存活率，gate-full 断言 P0=8/8、总覆盖≥16/18。

**收益**：文档数字与代码强一致，不再出现“18/18 但 4 条没发源”。

### 7.4 可观测性“可选依赖”模式

**问题**：OTel 缺包打死业务。

**方案**：

- `infra/otel.py` 顶层 try/except，提供 `NoopSpan`。
- `_llm_span`、`_llm_span_stream` 对埋点异常做兜底。
- 新增 `NOVA_OTEL_ENABLED`（默认 auto：包在且 endpoint 配置才启用）。
- `/health/ready` 返回 `otel: {available, exporting}`。

**收益**：观测真正成为“叠加层”，环境缺包不影响业务。

### 7.5 能力就绪探针（Capability Readiness）

**问题**：很多“未部署”只能通过 500 或空数据发现。

**方案**：`GET /health/ready` 返回：

```json
{
  "llm": {"ok": true, "endpoint": "..."},
  "asr": {"ok": false, "reason": "NOVA_ASR_URL 未配置"},
  "docparse": {"paddle": false, "vlm": false, "rapid": true},
  "mcp": {"demo_server": false, "registered": 0},
  "semantic": {"metrics": 0},
  "worker": {"taskiq": false},
  "scheduler": {"running": false}
}
```

前端根据该探针展示 `DegradedNotice`，避免“功能在但环境没起”被误判为代码 bug。

### 7.6 质量指标单一事实源

**问题**：`/ai/quality/report` 与 `/ai/gov/overview` 口径不一致。

**方案**：

- 定义 `v_ai_quality_30d` 视图，统一：
  - `agent_runs`：可用性、首字 P50/P95、成本；
  - `ai_action`：auto_applied/undone；
  - `ai_plan`：executed/modified/rejected；
  - `llm_calls`：tokens；
  - `ai_feedback`：采纳/推翻。
- 质量页只读视图，不在路由里手写 SQL。
- 每个指标返回 `value + sample_count + definition`，样本不足显示“未出数”。

### 7.7 确定性演练台（D-08）

**问题**：依赖外部 MCP server 与真模型，容易假通过/不可复现。

**方案**：

- 进程内启动 fake MCP server（固定 fingerprint、可切换漂移），不依赖 9030。
- fake LLM：返回固定 JSON，验证“提案而非执行”。
- 每个剧本断言具体错误码/数据状态，不断言“任意异常”。
- 演练报告输出 JSON，gate-full 读取并断言 8/8。

### 7.8 依赖可复现与 Doctor

**问题**：运行 venv 与 `requirements.txt` 漂移。

**方案**：

- `uv lock` / `pip-compile` 锁版本；镜像与本地同源安装。
- `make doctor`：检查关键模块 import、端口、模型、种子、alembic head。
- `gate-full` 增加 `pip check` 与关键 import 自检。
- `.env.example` 补齐 `NOVA_ASR_URL`、`NOVA_OTEL_ENDPOINT`、`NOVA_DOCPARSE_PADDLE`、`NOVA_LLM_LOCAL_URL` 等。

### 7.9 Bootstrap 与种子幂等

**问题**：语义层/业务数据/MCP demo 未初始化。

**方案**：

- `make bootstrap` = `alembic upgrade head` + `seed.py` + `seed_semantic.py` + demo 业务数据 + MCP demo 注册。
- 所有 seed 使用 `ON CONFLICT DO NOTHING`，可重复执行。
- `/health/ready` 报告各表数量；CI 使用专用种子租户。

### 7.10 前端组件契约测试

**问题**：双端 1:1 靠人工。

**方案**：

- 约定组件导出集合：`AiBadge`、`DegradedNotice`、`UndoCard`、`CitationChips/List`、`SourcePanel`。
- 静态脚本解析两端导出，断言集合一致。
- 增加“每个组件至少一个使用点”的检查，避免“定义了但没接入”。

### 7.11 委派记账单行化

**问题**：D-06 双父行。

**方案**：

- 只创建一条父行，委派完成后 `UPDATE` 同一行。
- `skill_version` 从 skill 注册表读取。
- 增加 `delegation_depth` 字段（可选），把深度固化到 `agent_runs`，便于审计。
- 校验 `parent_run_id` 属于当前租户且为 M0 行。

### 7.12 长任务异步化

**问题**：标书管道同步跑在 API。

**方案**：

- 路由只创建 `kb_pipeline_run`，taskiq 异步执行，返回 `run_id`。
- 前端轮询或 WS 订阅节点进度。
- 幂等键 + 断点续跑 + 失败重试上限。

---

## 8. 修复排期与验收

> 以下用“批次”表示顺序，不绑定具体工期。

### 批次 0：止血（必须先做）

1. 新增 schema 补列迁移：`ai_plan`、`approval_flow`、`llm_calls`、`sys_tenant_relation`。
2. 重启 API，确认 `/ai/gov/plans`、`/approvals/flows`、`/inbox/summary` 恢复 200/降级。
3. 重跑 `pytest tests/test_plan_units.py`，3 例转绿。
4. 补 `check_schema_drift.py`，纳入 `make gate`。

**验收命令**：

```bash
make gate PY=...
curl .../api/v1/ai/gov/plans          # 200
curl .../api/v1/approvals/flows      # 200
```

### 批次 1：业务链路

1. OTel 可选化（P1-01）。
2. 触发器 `rule.*` 派发 + 补 `target_behind`/`receivable_overdue` 规则（P0-04）。
3. capture/establish/import 事件补齐，或直接上 Outbox（P1-02）。
4. D-07 指标口径修正（P1-07）。
5. D-06 父行单行化 + skill 版本（P1-06）。
6. 周报环比补齐（P1-10）。

**验收**：触发器覆盖矩阵 P0 8/8、总覆盖 ≥16/18；质量页撤销率有样本；一次委派一条父行。

### 批次 2：能力补齐

1. C-R04 引擎协议 + 能力探针 + 评测按引擎分组（P1-03）。
2. C-R02 ASR 部署或显式降级（P1-04）。
3. C-R10 移动端组件 + UndoCard 接入（P1-05）。
4. C-R06 语义层 bootstrap（P1-08）。
5. D-05 审批流回归（P0-02 已修后验证）。
6. D-08 演练台改造 + KI1（P2-02）。

### 批次 3：工程化

1. Outbox 推广（§7.2）。
2. 触发器覆盖机检（§7.3）。
3. 依赖锁 + Doctor（§7.8）。
4. 质量视图（§7.6）。
5. 标书管道异步化（§7.12）。
6. 文档回改（P2-04）。

### 回滚策略

- 补列迁移只新增 nullable/default 列，`downgrade` 删除即可，不丢数据。
- Outbox 为新增表，不影响现有链路；relay 可独立开关。
- 事件补齐采用“先双写、后切换”：先 outbox + 原路由派发并行，观察无重复后再移除路由派发。

---

## 9. 附录

### 9.1 数据库补列 SQL（可直接执行）

```sql
BEGIN;

ALTER TABLE ai_plan
  ADD COLUMN IF NOT EXISTS acl_epoch BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS field_taint JSON NOT NULL DEFAULT '{}'::json;

ALTER TABLE approval_flow
  ADD COLUMN IF NOT EXISTS field_taint JSON NOT NULL DEFAULT '{}'::json;

ALTER TABLE llm_calls
  ADD COLUMN IF NOT EXISTS parent_run_id BIGINT,
  ADD COLUMN IF NOT EXISTS origin VARCHAR(16) NOT NULL DEFAULT 'user';

CREATE INDEX IF NOT EXISTS ix_llm_calls_parent ON llm_calls(parent_run_id);

ALTER TABLE sys_tenant_relation
  ADD COLUMN IF NOT EXISTS actor_type SMALLINT NOT NULL DEFAULT 1,
  ADD COLUMN IF NOT EXISTS modifier_id BIGINT,
  ADD COLUMN IF NOT EXISTS modifier_name VARCHAR(128),
  ADD COLUMN IF NOT EXISTS gmt_modify_time TIMESTAMPTZ;

COMMIT;
```

### 9.2 Alembic 迁移骨架

```python
"""fix governance columns drift (ai_plan/approval_flow/llm_calls/sys_tenant_relation)

Revision ID: f7c1d9e3a5b8
Revises: e4f8b2c6a9d3
"""
from alembic import op
import sqlalchemy as sa

revision = "f7c1d9e3a5b8"
down_revision = "e4f8b2c6a9d3"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.add_column("ai_plan", sa.Column("acl_epoch", sa.BigInteger(), nullable=False, server_default="0"))
    op.add_column("ai_plan", sa.Column("field_taint", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")))
    op.add_column("approval_flow", sa.Column("field_taint", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")))
    op.add_column("llm_calls", sa.Column("parent_run_id", sa.BigInteger(), nullable=True))
    op.add_column("llm_calls", sa.Column("origin", sa.String(16), nullable=False, server_default="user"))
    op.create_index("ix_llm_calls_parent", "llm_calls", ["parent_run_id"])
    op.add_column("sys_tenant_relation", sa.Column("actor_type", sa.SmallInteger(), nullable=False, server_default="1"))
    op.add_column("sys_tenant_relation", sa.Column("modifier_id", sa.BigInteger(), nullable=True))
    op.add_column("sys_tenant_relation", sa.Column("modifier_name", sa.String(128), nullable=True))
    op.add_column("sys_tenant_relation", sa.Column("gmt_modify_time", sa.DateTime(timezone=True), nullable=True))

def downgrade() -> None:
    op.drop_index("ix_llm_calls_parent", table_name="llm_calls")
    op.drop_column("llm_calls", "origin")
    op.drop_column("llm_calls", "parent_run_id")
    op.drop_column("approval_flow", "field_taint")
    op.drop_column("ai_plan", "field_taint")
    op.drop_column("ai_plan", "acl_epoch")
    op.drop_column("sys_tenant_relation", "gmt_modify_time")
    op.drop_column("sys_tenant_relation", "modifier_name")
    op.drop_column("sys_tenant_relation", "modifier_id")
    op.drop_column("sys_tenant_relation", "actor_type")
```

### 9.3 建议新增的自检

| 脚本 | 作用 | 纳入 |
|---|---|---|
| `scripts/check_schema_drift.py` | ORM ↔ DB 列集合对比 | `make gate` / CI |
| `scripts/check_trigger_coverage.py` | 19 行触发器覆盖矩阵 + 事件源断言 | `make gate-full` |
| `scripts/check_component_parity.py` | Web/Mobile aiui 导出集合对比 | `make gate` |
| `scripts/check_capabilities.py` | LLM/ASR/DocParse/MCP/Semantic 就绪探针 | `make doctor` |
| `scripts/check_ledger.py` | `llm_calls` 最近 1 小时写入量 + 失败日志 | `/health/ready` |

### 9.4 关键代码位置索引

| 主题 | 位置 |
|---|---|
| `TenantMixin` 治理列 | [infra/db.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/infra/db.py#L205-L220) |
| `ai_plan` 建表 | [b8f42d1c9a55_i5_plan_approval_commerce.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/migrations/versions/b8f42d1c9a55_i5_plan_approval_commerce.py#L22-L59) |
| `approval_flow` 建表 | [b8f42d1c9a55_i5_plan_approval_commerce.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/migrations/versions/b8f42d1c9a55_i5_plan_approval_commerce.py#L124-L129) |
| D-06 迁移 | [e4f8b2c6a9d3_d06_delegation.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/migrations/versions/e4f8b2c6a9d3_d06_delegation.py#L20-L22) |
| `LlmCall` 模型 | [ai/ledger.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/ai/ledger.py#L105-L123) |
| LLM 记账 | [infra/llm_gateway.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/infra/llm_gateway.py#L601-L614) |
| OTel 硬 import | [infra/otel.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/infra/otel.py#L15-L18) |
| 触发器规则 | [ai/config/trigger_rules.yaml](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/ai/config/trigger_rules.yaml#L69-L86) |
| 规则执行 | [worker/main.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/worker/main.py#L100-L110) |
| 事件桥 | [api/trigger_bridge.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/trigger_bridge.py#L12-L37) |
| capture 确认 | [api/routes/crm_routes.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/crm_routes.py#L898-L930) |
| 手动事件发源 | [api/routes/crm_routes.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/crm_routes.py#L117-L150) |
| Paddle 占位 | [modules/docparse/layout.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/modules/docparse/layout.py#L60-L64) |
| 移动端组件 | [apps/mobile/src/components/aiui.tsx](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/apps/mobile/src/components/aiui.tsx#L1-L41) |
| Web UndoCard | [apps/web/src/pages/aiui.tsx](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/apps/web/src/pages/aiui.tsx#L35-L66) |
| 委派路由 | [api/routes/delegation.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/delegation.py#L67-L91) |
| 质量报告 | [api/routes/quality_report.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/quality_report.py#L49-L52) |
| GATE-2 证据 | [scripts/gate2_evidence.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/scripts/gate2_evidence.py#L40-L42) |
| D-08 演练 | [tools/e2e/d8_drills_test.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/tools/e2e/d8_drills_test.py#L105-L111) |
| 周报事实包 | [worker/trigger_tasks.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/worker/trigger_tasks.py#L238-L261) |
| 门禁入口 | [Makefile](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/Makefile#L17-L33) |

---

## 10. 附：阶段 C / D 出口标准对照

### 10.1 阶段 C 出口（实施路线 v1.2 §5.2）

| 出口标准 | 当前判定 | 说明 |
|---|---|---|
| 首个 L1 skill 开启，撤销率 ≤15% | 未达成 | observe=0，未开启；防御性 403 正常 |
| 触发动作覆盖 ≥15/18 | 未达成 | 存活 11/15（或 15/19）；4 条 `rule.*` 无发源 |
| 站上 A2 及以上业务功能 ≥25 | 基本达成（待证） | 代码落点约 33 项（文档未附清单，属估计值；需补清单后判定）；且部分依赖未起的环境 |
| AI 生成内容带显式+隐式标识；写操作带撤销 | 部分 | Web 有标识；移动端缺组件；UndoCard 未接入 |

### 10.2 阶段 D 出口（§6）

| 出口标准 | 当前判定 | 说明 |
|---|---|---|
| 10/10 profile | 达成（配置） | agents.yaml 全部 active |
| 触发动作覆盖 ≥16/18 | 未达成 | 存活 15/19；P0 7/8 |
| 红线/越权/注入 = 0 | 部分 | authz 12/12；剧本一可假通过；KI1 未修 |
| 首字 P95 ≤3s | 不可判定 | 只有单次样本/平均值，无 P95 数据 |
| 单位任务成本 ≤ 上版 ×1.3 | 不可判定 | `llm_calls` 为空；无历史基线 |
| traceability 全绿 | 未达成 | 单测 3 红；schema 漂移；文档与代码不一致 |

---

## 11. 第二评审修正记录（v1.1，2026-11-27）

对 v1.0 全部 22 项问题逐条回代码复核：**20 项成立，5 项需修正表述/方案，2 项需补充新发现**。以下为改动明细与原因。

| # | 涉及条目 | 原描述/原方案 | 修正后 | 原因（可复核依据） |
|---|---|---|---|---|
| 1 | P0-04 | 按 `f"rule.{rule_code}"` 派发；「qualify_expiry 规则存在但无派发」 | 增加显式 `RULE_EVENT` 映射或重命名 code；§6.3 第 11 行改为「实现名 `qualify_expiry_warn` 与事件名不一致」 | [rules_builtin.py:287](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/rules/rules_builtin.py#L287) 注册的是 `qualify_expiry_warn`；YAML 事件是 `rule.qualify_expiry`（[trigger_rules.yaml](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/ai/config/trigger_rules.yaml)）。按原方案派发会发出无人监听的事件，仍静默失效 |
| 2 | P1-01 | 定级 P1；方案只给 `try/except import` + NoopSpan | 定级上调 P0；补 `new_trace_id()` 无 SDK 回退、worker 路径、exporter 初始化降级、重启后复测验收 | 缺包时 `/ai/ask-data` 实测 500，影响全部 AI 入口而非仅观测；`new_trace_id` 与 `trigger_tasks` 同样依赖 `infra.otel` |
| 3 | P1-03 | 「`_paddle_parse` 永远抛异常」 | 加前提：`NOVA_DOCPARSE_PADDLE=1` 时才进入该分支；「启用即失败」 | [layout.py](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/modules/docparse/layout.py#L52-L64) 有环境开关，未开启时链会跳过 paddle。结论不变，但表述不准会误导修复 |
| 4 | P1-07 | 「`undo_rate` 恒为 null」 | 改为「要么 null、要么恒 0」；存在 `executed` 时返回 0.0，属假达标；并复核 `ai_action` 状态确为 `auto_applied/undone` | [quality_report.py:49-52](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/quality_report.py#L49-L52)；[plan_service.py:634](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/ai/plan_service.py#L634)；[ai_gov.py:268](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/api/routes/ai_gov.py#L268) |
| 5 | P2-05 / §9.1 / §9.2 | `actor_type ... DEFAULT 2` | 改为 `DEFAULT 1`，系统创建场景显式回填 4 | [db.py AuditMixin](file:///e:/学习/0AI业务实战项目案例/CRM改造方案/novacrm1126/novacrm/server/infra/db.py#L223-L240) 默认 1（1人/2AI/3规则/4系统代理/5集成），默认 2 会把存量行误标为 AI |
| 6 | P1-08 | 只要求把 `seed_semantic.py` 纳入 bootstrap；验收 66 条 | 补：种子只写 `SemanticMetric`，`semantic_dim/semantic_term` 为空；验收加两表 >0 | `seed_semantic.py` 仅插入 `SemanticMetric`（按 9 视图逐列展开 = 66，数值本身已复核成立）；B-R07 是三表设计 |
| 7 | §10.1 | “代码落点约 33 项，基本达成” | 标注“待证/估计值”，要求补清单 | 文档未附 33 项的逐条清单，无法审计 |

**复核中确认无误、无需改动的要点**（避免修复时误改）：

- A0 三张漂移表判定正确：`ai_plan` 缺 `acl_epoch/field_taint`，`approval_flow` 缺 `field_taint`，`llm_calls` 缺 `origin/parent_run_id`（DB 实测）；`test_plan_units` 复跑 3 failed / 10 passed。
- P0 触发器确实 7/8：`check_contracts.py` 的 P0 事件集包含 `rule.bid_window_check`，而它无派发。
- 存活 15/19 的判定正确：`dispatch_event` 派发点覆盖 lead.created、crm.lead.established、crm.opportunity.stage_changed、approval.submitted、crm.customer.created、bid.request.accepted、bid.result_filled、task.completed、collection.fetch.completed、contract.attachment_uploaded、cron:daily_prep、cron:intel_scan、cron:weekly_report、cron:monthly_perf，加上 scheduler 直跑的 cron:lead_scan。
- `cron:opp_scan` 无匹配规则成立（`opp.opened_or_scan` 只监听 `crm.opportunity.stage_changed`）。
- B-R09 实际路径是 `GET /ai/gov/search`（`ai_gov` 路由前缀 `/ai/gov`），与文档声称的 `/ai/search` 不一致——文档判定正确。
- D-07 应复用 `/ai/gov/overview` 口径；P2-03 应将平均值换成 `percentile_cont` 的 P95（`agent_runs.first_token_ms` 列存在）。

---

**文档结束**
