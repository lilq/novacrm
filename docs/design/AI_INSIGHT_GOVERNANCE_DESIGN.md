# NovaCRM 洞察与报告治理专项实现方案（AI_INSIGHT_GOVERNANCE_DESIGN）

| | |
|---|---|
| 文档版本 | v0.1 |
| 日期 | 2026-12-13 |
| 上游文档 | `PRD.md`、`TECH_DESIGN.md`、`AI_DESIGN.md`、`AI_EVAL_DESIGN.md`、`AI_SKILLS_DESIGN.md`、`AI_TOOLS_MCP_DESIGN.md`、`AI_KB_DESIGN.md`、`AI_MEMORY_DESIGN.md` |
| 参考项目 | [agentic-ai-landscape](https://github.com/antgroup/agentic-ai-landscape)、[inclusion-ai insight](https://www.inclusion-ai.org/insight/) |
| 参考文章 | 《Agentic AI 2026：当黑客松式的狂欢冷却下来》[中文版](file:///home/lileiqiang/dev/Github/agentic-ai-landscape/insights/260527-agentic_landscape/260527_agentic_ai_cn.md) |
| 范围 | 报告制品生命周期、事实包质量契约、可解释排序、分层预筛与 taxonomy、批量复核、发布治理、只读洞察服务、联系人影响力、人机协作度量、人工改判台账、Agent 入职文档 |
| 非范围 | 不引入 landscape 的 CSV 事实源、GitHub PR 审批面、OpenRank 指标本身、landscape2 静态站作为产品；不改变现有四层 AI 架构与 Effect 判定链 |

---

## 0. 结论摘要

agentic-ai-landscape（下称 landscape）是“公开生态数据 → 定时报告 → 人工策展 → 多渠道发布”的研究流水线；NovaCRM 是“多租户事务系统 + 受治理 Agent 运行时”。两者不在同一层，**不能直接搬代码，但可以迁移 6 类实现模式**：

1. **报告制品化**：canonical report + dated archive + latest pointer + 渠道视图，替代“生成后覆盖”的一次性产物。
2. **事实包质量契约**：事实由代码算、叙事由模型写、每条结论带证据键、缺数据显式降级，禁止把“无数据”写成“零业务”。
3. **可解释加权排序**：多信号 + 趋势 + 新颖度 + 理由拆解，替代按类型固定拼接的队列顺序。
4. **分层规则预筛 + taxonomy 覆盖度演进**：规则先筛、模型后判、分类体系可版本化、可从“未分类”中发现新类别。
5. **机器可读的批量人工确认**：稳定 item_key + 部分批准 + 幂等入库，把 GitHub PR checklist 的思路迁移为产品内的 Inbox/API 协议。
6. **多阶段发布治理**：审批后外发、按渠道重试、幂等键防重复、发布尝试台账可审计。

落地后，NovaCRM 的周报/日报/采集/知识入库/外发会从“一次性生成 + 直接推送”升级为“**可归档、可复核、可重放、可解释、可重试**”的闭环。

---

## 1. 背景、目标与非范围

### 1.1 现状

NovaCRM 已经具备较强的 AI 治理内核：

- 周报触发器 `report.weekly_mon` 与 `report.weekly` skill：指标由代码聚合，LLM 只做归因，落 `ai_derived` + 管理层 Inbox 卡。
- 每日简报 `brief.py`：确定性规则聚合，按类型顺序拼接，取前 10 条。
- 客户 360 `customer360_ai.py`：事实包确定性聚合，风险必须带 `evidence_key`。
- 采集 `collection/service.py`：来源可信度 × 字段齐全度 × 去重惩罚，置信度由代码计算。
- 分发 `distribution/publisher.py`：webhook/飞书/Telegram 并发推送，单渠道失败不传染。
- AI 质量报告 `quality_report.py`：采纳率、撤销率、首字延迟、样本充分性。
- MCP Server：scope 闭集、token 哈希、限速、密级上限。
- Skill 哈希治理：批准的 = 发布的 = 运行的。

但对照 landscape，仍有几个结构性缺口：

| 缺口 | 现状证据 | 影响 |
|---|---|---|
| 周报被覆盖，无历史版本 | `ai_derived` 唯一 active 索引 + 写入方 `DELETE + INSERT` | 无法复盘上周结论、无法对比模型改版、无法审计“当时发布了什么” |
| 事实包没有质量块 | 周报 facts 只有指标 this/last/change | 查询失败/源缺失与“真为零”不可区分，可能输出错误经营结论 |
| 简报按类型拼接 | `brief.py` 固定顺序 append | 高价值/高紧急项可能被低价值项挤出前 10 |
| 采集无分层预筛 | 只有 confidence 公式 | LLM 抽取与复核队列混入低价值条目，成本与噪声偏高 |
| 复核逐条进行 | collection review 单条接口 | 批量导入/采集/知识入库的人工复核效率低 |
| 外发无尝试台账 | `distribution.push` 并发 fire-and-forget | 失败后无法只重试失败渠道，重复推送风险不可观测 |
| 客户 360 只有联系人数量 | `customer360_ai.build_factpack` 只统计 contacts 计数 | 看不到关键人、决策链缺口、影响力排序 |
| 人机协作缺“改写率/复核负担” | 质量报告有采纳/撤销，无 AI 草稿→终稿 diff | 无法证明 AI 员工的真实 ROI，也无法定位技能改进点 |
| 人工改判未沉淀 | Plan modified/rejected 只在审计里 | 同类错误反复出现，纠正经验没有进入评测/演化闭环 |

### 1.2 目标

- **业务目标**：让管理层每周拿到的不是“一段 AI 文案”，而是可复核、可追溯、可外发的经营报告；让销售每天看到的不是“按类型排列的清单”，而是按价值/紧急度排序的行动建议。
- **技术目标**：把报告、事实包、复核、发布、协作度量做成可复用基础设施，后续月报、季报、集团材料、投标复盘都能复用。
- **治理目标**：新增能力全部走既有 Skill/Tool/Eval/Flag 治理，不引入旁路；L3/L4 数据不进报告与外发；所有对外发布可审计、可撤销、可重试。

### 1.3 非范围

- 不把 landscape 的 CSV 作为事实源；NovaCRM 的事实源仍是 PG 业务表。
- 不引入 GitHub PR 作为产品内审批面；用 Inbox/API 承载同样的“清单式复核”。
- 不引入 OpenRank 指标本身；只借鉴其“多信号加权 + 趋势 + 新颖度 + 理由”的排序思想。
- 不把 landscape2 静态站做成 CRM 功能；仅作为可选的内部 AI 资产全景图。
- 不改变现有四层架构（L1 业务数据 / L2 Tool Registry / L3 策略护栏 / L4 Agent）与 Effect 判定链。
- 不让 LLM 计算任何数字、评分、环比、排名。

---

## 2. 与 agentic-ai-landscape 的差异映射

| landscape 资产/模式 | landscape 实现 | NovaCRM 现状 | 迁移决策 | 优先级 |
|---|---|---|---|---|
| canonical report + archive + latest | `weekly_update.py` 生成一份报告，归档到 `insights/weekly_reports_by_agents/`，同时保留 latest copy | 周报落 `ai_derived`，旧行被删除 | **迁移**：新增 `ai_report` + revision，归档/最新指针/历史查询 | P0 |
| 事实包先构建、LLM 只写叙事 | `build_report_context` → `build_llm_prompt` → 报告 | 已有 factpack 思路，但未落库、无质量块 | **迁移并加强**：`ai_fact_bundle` + `data_quality` + `evidence_index` | P0 |
| LLM fallback + 显式标注 | `ALLOW_LLM_FALLBACK`，模板 fallback 并标注 | 周报/洞察有 degraded 语义，但报告未统一标注 | **迁移**：`generated_by` + `degraded_reason` 进报告制品 | P0 |
| OpenRank 式加权推荐 | 50% 增长 + 20% 斜率 + 15% 参与者 + 15% stars/新颖度 + reason | 简报按类型顺序；分群有规则但无趋势/理由拆解 | **迁移**：统一 `RankScore`，用于简报/复核队列/联系人排序 | P0 |
| 分层关键词预筛 | 强/弱/合集/排除关键词 + 词边界 + 阈值 | 只有 confidence 公式 | **迁移**：`collection/prefilter.py`，规则先筛、模型后判 | P1 |
| taxonomy 权重分类 + 覆盖度 | `TAXONOMY` 多标签打分；未分类高频词建议新类 | 无语义 taxonomy 覆盖度 | **迁移**：`semantic/taxonomy.py` + 周期重分类 | P1 |
| PR checklist + post-merge | HTML 标记 + checkbox；只入勾选项 | 逐条复核；无批量清单协议 | **迁移思路**：`ai_review_batch/item` + 部分批准 + 幂等 commit | P1 |
| 分阶段发布 + 单渠道重试 | 生成 → Yuque → PR → DingTalk；单渠道命令；无链接不通知 | `distribution.push` 并发、无台账 | **迁移**：发布尝试台账 + 幂等键 + dry-run + 依赖顺序 | P1 |
| 只读 Insights API | 固定 SQL + 类型化参数 + readonly + token 轮换 + 限速 + 缓存 | MCP 已有 scope/hash/限速 | **增量迁移**：只读 DB 角色、固定查询目录、token 轮换宽限 | P2 |
| developer profile / contributor share | 按 OpenRank 排贡献者、补公司/地点、输出份额/趋势 | 客户 360 只有联系人计数 | **迁移**：联系人影响力/决策链（确定性事件计算） | P2 |
| agent 协作度量 | bot/agent 标记、AI 署名变更、review 负担、patch lineage | 有采纳/撤销，无改写率/复核时长 | **迁移**：provenance 侧表 + 人机协作指标 | P2 |
| editorial decision ledger | `EDITORIAL_ADD` 记录人工策展决策 + reason + caveat | 改判只在审计日志 | **迁移**：`ai_decision_ledger`，接入 EV6/EV7 | P2 |
| skills-lock.json | source/sourceType/skillPath/computedHash | `skill_hash.py` 已做正文哈希 | **条件迁移**：仅引入外部 Skill 时补来源锁 | P2 |
| AGENTS.md / 项目级 Agent 说明文件 | 给 Agent 的“入职文档” | 仓库无 `AGENTS.md` | **迁移**：仓库级 `AGENTS.md` + 租户级 agent manifest | P2 |
| CSV 作为事实源 | CSV 覆盖写 | PG 事务/RLS/审计 | **不迁移** | — |
| GitHub PR 作为审批面 | PR checklist | Plan/Inbox/审计 | **不迁移** | — |
| OpenRank 指标本身 | 开源贡献图指标 | CRM 无对应图 | **不迁移**：只借排序思想 | — |

---

## 3. 设计原则与总体架构

### 3.1 设计原则

1. **事实归代码，叙事归模型，决策归人**：指标、环比、排序、渲染由确定性代码完成；LLM 只写归因、解释、建议；审批与发布由人/策略决定。
2. **报告是一等制品**：报告不是一次性的 `ai_derived` 行，而是带版本、哈希、状态、复核项、发布记录的业务制品。
3. **同一事实包可重放**：报告叙事可基于已存事实包重生成，切换模型/技能版本可对比，不再重复查库。
4. **缺数据必须显式**：查询失败、源缺失、样本不足 → `degraded=true` + 原因；禁止把缺失写成“零/无业务”。
5. **证据键强制**：每条结论必须回指事实包字段；无效证据键的结论降级为 `unverified` 并计数。
6. **排序可解释**：分数必须带 components + reasons；LLM 不打分；人工可覆盖，覆盖进台账。
7. **规则只做排序/路由，不做授权**：预筛、taxonomy、评分都不能替代四源交集、密级、污点判定。
8. **对外最小面**：只读洞察服务使用只读角色、固定查询、token 轮换、限速、错误脱敏。
9. **所有新增能力走既有治理**：Skill 注册表、Feature Flag、Eval 门禁、kill switch、审计链、PC/APP 双端 1:1。
10. **不引入第二套事实源**：报告/事实包/发布台账都引用现有 `agent_runs`、`ai_run_events`、`sys_audit_log`、`llm_calls`，不复制证据正文。

### 3.2 总体架构

```text
事件 / 定时 / 用户触发
        │
        ▼
┌─────────────────────────────┐
│ Trigger（确定性路由）         │  cron:weekly_report / cron:daily_scan / collection.fetch_done
└──────────────┬──────────────┘
               ▼
┌─────────────────────────────┐
│ FactPack Builder（代码）      │  指标、环比、Top N、数据质量、口径、evidence_index
│  - SQL 聚合                   │  失败/缺失 → data_quality，不伪装为 0
└──────────────┬──────────────┘
               ▼
┌─────────────────────────────┐
│ Insight Skill（LLM）          │  只写归因/解释/建议；输出 claims[{text, evidence_key}]
│  - Skill Registry 解析版本    │  失败 → 规则占位卡 degraded=true
└──────────────┬──────────────┘
               ▼
┌─────────────────────────────┐
│ Report Composer（代码）       │  TL;DR / 指标表 / 归因 / 亮点 / 缺口 / 复核项
│  - 渲染与 LLM 解耦            │  content_md + content_json + content_sha
└──────────────┬──────────────┘
               ▼
┌─────────────────────────────┐
│ ai_report + revision          │  draft → in_review → approved → published
│  - fact_bundle_id / hash      │  历史版本可查、可 diff、可重生成
└──────────────┬──────────────┘
               ▼
┌─────────────────────────────┐
│ Review（Inbox / API）         │  review_items：批准/拒绝/编辑；部分批准
│  - maker-checker              │  未复核 → 禁止外部发布
└──────────────┬──────────────┘
               ▼
┌─────────────────────────────┐
│ Publish（代码 + 策略）        │  站内信 / 飞书 / webhook / Telegram
│  - attempt ledger + 幂等键    │  按渠道重试；dry-run；依赖顺序
└──────────────┬──────────────┘
               ▼
┌─────────────────────────────┐
│ Feedback / Decision Ledger    │  采纳/撤销/改判 → 评测与演化
│  - EV6 / EV7 证据             │  不复制证据正文，只存引用
└─────────────────────────────┘
```

### 3.3 与现有架构的接缝

| 现有设施 | 本方案的用法 | 约束 |
|---|---|---|
| `Trigger` / `TaskCard` | 周报/日报/采集完成事件继续走确定性路由 | 不在 Trigger 里做 LLM 判断 |
| `AgentRun` / `ai_run_events` | 每次生成/重生成写 run；报告 revision 引用 run_id | 不建第二套执行账本 |
| `ai_derived` | 保留为“当前有效判断”；报告制品另建表 | 不破坏 `ai_feedback.derived_id` |
| `Plan` / `Inbox` | 报告复核项复用卡片/计划的人审语义 | 不引入 GitHub PR |
| `Skill Registry` | 报告/归因技能继续走版本解析与灰度 | 不硬编码技能版本 |
| `Tool Gateway` | 报告生成只读；发布是确定性外发，不新增写工具权限 | 不绕过 Effect/污点 |
| `distribution` | 复用渠道发布器；新增渲染器与尝试台账 | 单渠道失败不传染 |
| `sys_audit_log` | 生成/复核/发布/重试全部审计 | 不复制正文，只存摘要/哈希 |
| `llm_calls` | 报告生成的模型调用照常记账 | 报告不另建成本账本 |
| Feature Flag | 所有新能力默认关，灰度开启 | 必须注册到公开设置界面 |
| Eval G1–G4 | 报告技能/排序/预筛纳入门禁 | 不引入未校准 judge 阻断 |

---

## 4. 详细设计

### 4.1 报告制品与版本（P0）

#### 4.1.1 为什么需要改

当前周报落 `ai_derived`，同一 `(tenant, obj_type, obj_id, kind)` 只有一条 active 行，写入方先 `DELETE` 再 `INSERT`。这带来三个问题：

- 上周报告被覆盖，无法回答“上周的结论是什么、是否被采纳”；
- 报告正文与当时的事实包没有绑定，模型/技能升级后无法解释“为什么这次结论变了”；
- 外发的是哪一版、发了哪些渠道、失败后是否重发过，没有一条完整台账。

landscape 用“dated archive + latest copy”解决了第一点；NovaCRM 需要更进一步，把报告做成带状态、版本、哈希、复核、发布记录的**一等制品**。

#### 4.1.2 数据模型

新增四张表（DDL 见 §7）：

- `ai_fact_bundle`：事实包快照（payload + `payload_sha` + `data_quality` + `as_of`）。
- `ai_report`：报告主表（kind、period、status、current_revision_id、latest_published_revision_id、data_class、taint）。
- `ai_report_revision`：报告版本（version、content_md、content_json、content_sha、fact_bundle_id、generated_by、skill/model、degraded）。
- `ai_report_publish_attempt`：发布尝试（channel、status、idempotency_key、external_id、error）。

#### 4.1.3 状态机

```text
draft ──submit──▶ in_review ──approve──▶ approved ──publish──▶ published ──archive──▶ archived
  │                   │                     │
  │                   └──reject──▶ draft     └──supersede──▶ superseded
  └──discard──▶ discarded
```

规则：

- 只有 `approved` 的报告允许外部发布；`in_review` 只允许站内预览。
- 新版本产生时，旧版本保留；`current_revision_id` 指向最新，`latest_published_revision_id` 指向最后成功外发的版本。
- 报告状态与发布尝试状态分离：发布失败不回滚报告状态，只更新 attempt。
- 任何状态迁移写审计（`REPORT/state_change`）。

#### 4.1.4 报告结构

报告正文由代码渲染，固定分区：

1. **TL;DR**：3 条以内，数字由代码填，LLM 只写一句总结。
2. **经营概览**：指标表（this / last / change / 口径 / as_of）。
3. **深度归因**：LLM 输出 `claims[]`，每条带 `evidence_key`；代码校验。
4. **亮点与风险对象**：Top N 对象 + `score` + `components` + `reasons`。
5. **数据口径与缺口**：`data_quality` 的可读呈现；缺失项逐条列出。
6. **复核项**：`review_items` 摘要；未复核项标黄。

渠道视图从 canonical report 派生：

| 渠道 | 内容 | 限制 |
|---|---|---|
| Inbox 卡 | TL;DR + Top 3 + 查看全文 + 复核按钮 | 卡片长度 |
| 飞书/webhook | TL;DR + Top 3 + 报告链接 | 9000/渠道上限 |
| Telegram | TL;DR + Top 3 + 链接 | 4096 字符 |
| PDF/Excel | 全文 + 事实附表 + 缺口 | 导出审计 |
| API | `content_json` | 权限过滤 |

#### 4.1.5 与 `ai_derived` 的兼容迁移

- 第一阶段双写：报告仍写 `ai_derived`（保持 Inbox/反馈兼容），同时写 `ai_report` + revision。
- 第二阶段读切换：报告页/历史/外发读 `ai_report`；`ai_derived` 只作为“当前判断”轻量索引。
- 回填：最近 N 期周报从 `ai_derived.evidence/value` 回填为 `legacy` revision，`generated_by=legacy`。
- 不删除 `ai_derived` 旧行；`ai_feedback.derived_id` 继续有效。
- Feature flag `ff_report_artifact` 三态：`off`（旧路径）/`shadow`（双写不读新）/`on`（读新）。

#### 4.1.6 原因（重点）

- **审计原因**：对外发布的经营报告必须能回答“谁在什么时候批准了哪一版、发给了谁”。
- **业务原因**：周环比、月环比、集团材料需要历史版本；覆盖写会让“上周说过的风险”消失。
- **工程原因**：报告正文与事实包解耦后，模型升级/技能升级可以重生成并对比，不需要重查业务库。
- **治理原因**：报告是 L1/L2 聚合，必须带 data_class/taint，外发前可判定。

#### 4.1.7 `report.weekly` v2 变更

- `version` 升 `v2`，走 Skill Registry 灰度（candidate → gray → active），不硬编码版本。
- 输出 schema 增加 `claims[]` / `risks[].evidence_key`；`conclusion` 仍 ≤150 字。
- `acceptance` 增加：证据键命中率 ≥0.9、空周/缺源/查询失败用例、降级占位。
- `execution_mode` 保持 `normal`（只读、无业务写）；`max_effect=READ` 不变。
- 旧版 `v1` 保留一个灰度窗口，便于回退；回退只切注册表指针，不改代码。
- 变更走 G1 lint + G2 golden + G3 发布门禁；灰度为 `ff_report_artifact` 的子开关。

---

### 4.2 事实包质量契约（P0）

#### 4.2.1 为什么需要改

landscape 的 `landscape-repository-health.ts` 明确区分“查询失败”与“零活跃”；NovaCRM 的周报 facts 里 `_week()` 在空结果时返回 0，报告无法区分：

- 真的没有新线索；
- 查询源不可用/表为空；
- 某个指标口径未配置。

一旦模型把“0”解释为“本周无业务”，就是**沉默的错误**，比报错更危险。

#### 4.2.2 FactPack 结构

```json
{
  "factpack_version": "1.0",
  "kind": "weekly_report",
  "period": {"start": "2026-12-07", "end": "2026-12-13", "timezone": "Asia/Shanghai"},
  "tenant": {"id": 1001, "name": "示例租户"},
  "metrics": {
    "leads_new": {"this": 42, "last": 38, "change": 0.11},
    "opps_new": {"this": 12, "last": 15, "change": -0.2},
    "opps_won": {"this": 3, "last": 2, "change": 0.5},
    "contracts_new": {"this": 2, "last": 1, "change": 1.0},
    "receivable_sum": {"this": 1200000, "last": 800000, "change": 0.5}
  },
  "entities": {
    "top_opportunities": [
      {"id": 9001, "name": "某市政务云", "score": 86.4, "components": {"urgency": 0.9, "value": 0.8}, "reasons": ["7 天内投标截止", "金额前 5%"]}
    ]
  },
  "data_quality": {
    "queries_ok": true,
    "sources": ["crm_lead", "crm_opportunity", "crm_contract", "crm_receivables"],
    "row_counts": {"crm_lead": 1200, "crm_opportunity": 340},
    "missing_sources": [],
    "stale_sources": [],
    "sample_sufficient": true,
    "as_of": "2026-12-13T08:00:00+08:00",
    "definitions": {
      "leads_new": "gmt_create_time 在周期内且 deleted_at IS NULL",
      "opps_won": "stage_code=won 且 gmt_modify_time 在周期内",
      "receivable_sum": "check_status=2 且 gmt_create_time 在周期内"
    }
  },
  "evidence_index": {
    "leads_new.this": 42,
    "opps_won.this": 3,
    "top_opportunities[0].score": 86.4
  }
}
```

#### 4.2.3 证据键校验

报告 skill 输出 schema 升级为：

```json
{
  "conclusion": "≤150 字总结",
  "claims": [
    {"text": "本周新线索 42 条，环比 +11%", "evidence_key": "leads_new.this"},
    {"text": "某市政务云进入投标倒计时", "evidence_key": "top_opportunities[0].score"}
  ],
  "risks": [{"text": "回款环比下降", "evidence_key": "receivable_sum.change"}],
  "next_step": "下周关注点"
}
```

代码校验：

- `evidence_key` 必须存在于 `evidence_index`，否则该 claim 标 `unverified` 并计数；
- `unverified` 比例超过阈值（默认 20%）→ 整份报告 `degraded=true`，需人工复核；
- 禁止 LLM 输出表格/新数字；表格一律由 renderer 生成。

#### 4.2.4 降级契约

| 条件 | 报告标记 | 文案要求 |
|---|---|---|
| 核心查询失败 | `degraded=true`，`degrade_reason=QUERY_FAILED` | 明确写“数据查询失败，以下为不完整结果” |
| 源缺失/未配置 | `degraded=true`，`degrade_reason=MISSING_SOURCE` | 列出缺失源，不输出“0 业务” |
| 样本不足（如 0 条） | `degraded=true`，`degrade_reason=NO_SAMPLE` | 写“本期无样本，无法判断趋势” |
| LLM 不可用 | `generated_by=rule_fallback` | 只输出确定性指标表 + 规则占位，明确标注“AI 解读不可用” |
| 证据键命中率低 | `degraded=true`，`degrade_reason=LOW_EVIDENCE` | 标注“部分结论未通过证据校验” |

#### 4.2.5 事实包落库与重生成

- `ai_fact_bundle` 存完整 payload + `payload_sha`；报告 revision 引用 `fact_bundle_id`。
- `POST /api/v1/insight-reports/{id}/regenerate` 支持两种模式：
  - `fact_bundle_id`：用历史事实包重生成（模型对比）；
  - `refresh=true`：重查事实（业务数据已变）。
- 重生成产生新 revision，不覆盖旧 revision；报告主表 `current_revision_id` 更新。
- 事实包保留期默认 180 天；报告 revision 保留 1 年；审计摘要永久（不存正文）。

#### 4.2.6 原因（重点）

- **正确性**：把“缺数据”与“零业务”分开，是经营报告可信度的底线。
- **可复现**：事实包是报告的“输入快照”，没有它就无法解释模型升级前后的差异。
- **合规**：报告外发后若被质疑，必须能还原当时的事实与口径。
- **成本**：重生成叙事不需要重查业务库，降低数据库压力与模型对比成本。

---

### 4.3 可解释排序（P0）

#### 4.3.1 为什么需要改

`brief.py` 目前按“逾期任务 → 线索到期 → 承诺到期 → 客户 stale → 公海提示”固定顺序拼接，取前 10 条。这会导致：

- 一个金额 500 万、3 天内投标截止的商机，可能排在一个普通逾期任务后面；
- 新分配的线索没有“新颖度”加权，容易被历史积压淹没；
- 排序理由不可解释，销售不知道为什么这条排第一。

landscape 的推荐分数用 50% 增长率 + 20% 趋势斜率 + 15% 参与者 + 15% stars/新颖度，并输出理由。NovaCRM 可以迁移这个“多信号 + 趋势 + 新颖度 + 理由”的结构，但特征要换成 CRM 业务信号。

#### 4.3.2 统一 RankScore

```python
@dataclass
class RankScore:
    score: float                 # 0-1
    components: dict[str, float] # 归一化后的分项
    reasons: list[str]           # 人类可读理由
    version: str                 # 排序模型版本
```

分数 = Σ(weight_i × component_i)，所有权重配置化（`server/ai/config/ranking.yaml`），版本号写入结果。

#### 4.3.3 场景与权重

**A. 每日简报/行动建议**

| 分项 | 权重 | 特征 |
|---|---|---|
| urgency | 0.30 | 逾期天数、SLA 违约、投标截止窗口 |
| value | 0.25 | 商机金额 log 归一、合同额分位 |
| stage_fit | 0.20 | 阶段 + 赢率 + 预计成交时间 |
| relationship | 0.15 | 最近触达衰减、联系人多寡、关键人覆盖 |
| novelty | 0.10 | 30 天内新线索/新客户加成 |

**B. 采集复核队列**

| 分项 | 权重 | 特征 |
|---|---|---|
| source_trust | 0.30 | 来源类型可信度（沿用 `SOURCE_KIND_TRUST`） |
| completeness | 0.25 | 必填字段齐全度 |
| business_relevance | 0.20 | 与当前商机/客户/投标的相关性 |
| timeliness | 0.15 | 发布时间衰减 |
| novelty | 0.10 | 同源同题未出现过 |

**C. 知识文档复核队列**

| 分项 | 权重 | 特征 |
|---|---|---|
| source_trust | 0.25 | 空间类型/来源可信度 |
| freshness | 0.20 | 文档时效 |
| coverage_gap | 0.20 | 现有知识缺口 |
| conflict_risk | 0.20 | 与现有条目冲突/重复风险 |
| usage_demand | 0.15 | 近期检索/引用需求 |

**D. 联系人影响力（P2）**

| 分项 | 权重 | 特征 |
|---|---|---|
| interaction | 0.35 | 互动频次 + 最近度 |
| decision_role | 0.25 | 决策人/审批人/使用人角色 |
| opportunity_involvement | 0.20 | 参与的商机数量/阶段 |
| recency | 0.10 | 最近一次有效互动 |
| seniority | 0.10 | 职位/层级（若有） |

#### 4.3.4 归一化与解释

- 金额/计数用 `log1p` 后 min-max 或分位数归一；
- 最近度用指数衰减：`exp(-days / half_life)`；
- 新颖度：新建 30 天内 1.0，30-90 天线性衰减；
- 每个分项保留原始值、归一值、权重，写入 `components`；
- `reasons` 由规则模板生成，例如“金额前 5%”“3 天未跟进”“投标截止 2 天”。

#### 4.3.5 使用位置

- `GET /api/v1/brief`：跨类型排序，返回 `score/components/reasons`。
- `GET /api/v1/collection/review?sort=score`：复核队列排序。
- `GET /api/v1/kb/review?sort=score`：知识复核排序。
- `GET /api/v1/crm/customers/{id}/contacts/influence`：联系人排序。
- 周报“亮点与风险对象”：Top N 由评分选出，理由随报告展示。

#### 4.3.6 原因（重点）

- **业务适配**：销售的时间应该花在高价值/高紧急的事情上，而不是按类型平均分配注意力。
- **可解释**：分数拆到分项和理由，销售可以质疑/覆盖；避免“AI 黑箱排序”。
- **可评测**：离线用历史赢单/跟进结果算 NDCG/Precision@K，权重可调，不靠感觉。
- **与现有原则一致**：LLM 不打分，评分由代码完成；LLM 只解释。

---

### 4.4 分层预筛与 taxonomy（P1）

#### 4.4.1 分层预筛

新增 `server/modules/collection/prefilter.py`，在“入池”与“LLM 抽取”之前做确定性预筛：

```yaml
# server/ai/config/prefilter.yaml
version: "1.0"
rules:
  - id: tender_strong
    strong: ["招标", "采购", "投标", "询价", "竞争性磋商", "中标", "预算"]
    weak: ["项目", "公告", "截止"]
    negative: ["招聘", "培训", "广告", "招商加盟"]
    min_strong: 1
    min_total: 2
    action: pass
  - id: competitor_signal
    strong: ["竞品", "竞争对手", "市场份额", "产品发布"]
    weak: ["融资", "合作", "渠道"]
    negative: ["促销", "抽奖"]
    action: review
```

判定：

- `pass`：强信号 ≥ `min_strong` 且总信号 ≥ `min_total`；
- `review`：弱信号命中但强信号不足；
- `drop`：负向信号命中且无强信号（仅高置信负向才丢弃，其余进 review）。

**边界**：预筛只决定“排队/优先级/是否进入 LLM”，不决定权限、不决定业务写入、不作为安全判定。

#### 4.4.2 taxonomy 与覆盖度

新增 `server/modules/semantic/taxonomy.py`：

```yaml
# server/ai/config/taxonomy.yaml
version: "2026-12"
nodes:
  - id: industry.government
    name: 政务
    keywords: ["政务", "政府", "公共资源", "行政审批", "城市大脑"]
    weight: 1.0
  - id: industry.finance
    name: 金融
    keywords: ["银行", "保险", "证券", "金融", "风控"]
    weight: 1.0
  - id: source.tender
    name: 招标公告
    keywords: ["招标", "采购", "询价", "竞争性磋商"]
    weight: 1.0
```

- 多标签打分：`score = Σ(matches × weight)`，超过阈值输出标签；
- `taxonomy_version` 写入 `ai_derived.evidence` / 报告 factpack；
- 周期任务（每周）：
  - 重分类 Top N + 新增条目；
  - 统计未分类占比；
  - 从未分类条目高频词中提取候选新标签；
  - 生成管理员建议卡（不自动改 taxonomy）；
  - 管理员确认后新版本生效。

#### 4.4.3 原因（重点）

- **成本**：预筛把明显无关的招聘/广告/培训挡在 LLM 之前，直接降低 token 成本。
- **质量**：复核队列先看高相关条目，减少人工噪声。
- **演进**：taxonomy 覆盖度让“新行业/新来源”可被发现，而不是永远落在 Other。
- **治理**：分类只影响排序/标签，不影响权限；管理员确认才改 taxonomy，避免模型自说自话。

---

### 4.5 批量复核与部分入库（P1）

#### 4.5.1 为什么需要改

采集、抽取、知识入库、周报外发都是“一批候选 + 人工决策”的场景。当前多为逐条接口：

- 批量导入 100 条线索，人工要逐条点开；
- 周报外发只能“整份发/整份不发”，不能只发已确认的章节；
- 采集复核没有稳定的 item_key，重试可能重复入库。

landscape 的 PR checklist 用稳定文本标记 + checkbox 实现了“离线评审 + 机器解析 + 只入勾选项”。NovaCRM 可以把同样的语义做成产品内的 `review_batch` / `review_item` 协议。

#### 4.5.2 数据模型

- `ai_review_batch`：`kind`（collection/extract/kb/report_publish）、`source`、`status`、`total`。
- `ai_review_item`：`item_key`（稳定哈希）、`item_type`、`summary`、`evidence`、`recommended_action`、`risk`、`score`、`decision`、`decided_by`、`reason`。

`item_key` 生成规则：

```text
sha256(kind + ":" + source_id + ":" + normalized_external_id_or_title)
```

同一来源同一标题重跑生成同一 key，保证幂等。

#### 4.5.3 决策语义

| 决策 | 含义 | commit 行为 |
|---|---|---|
| `approve` | 同意入库/发布 | 入池/发布 |
| `reject` | 拒绝 | 标记拒绝，不再提示 |
| `edit` | 修改后同意 | 应用 patch + 版本校验后入库 |
| `pending` | 未决定 | 保持待决，不默认通过 |

- **部分批准**：只 commit 已决定的项；未决定项保留。
- **maker-checker**：复核人 ≠ 创建人（沿用 collection review 规则）。
- **幂等**：commit 按 `item_key` 去重；重复 commit 返回已处理结果。
- **版本校验**：`edit` 携带 `base_version`，冲突返回 `REVIEW.STALE`。

#### 4.5.4 API

- `POST /api/v1/reviews/batches` 创建批次；
- `GET /api/v1/reviews/batches/{id}` 查看 items；
- `POST /api/v1/reviews/batches/{id}/decide` 批量决策；
- `POST /api/v1/reviews/batches/{id}/commit` 提交已批准项；
- 周报外发复用同一协议：`kind=report_publish`，items 为报告章节/指标。

#### 4.5.5 原因（重点）

- **效率**：批量复核从“逐条点开”变成“清单勾选/批量决策”。
- **可审计**：每个 item 的决策、理由、决策人、时间都留痕。
- **可重试**：item_key 幂等，网络失败/重复提交不会重复入库。
- **业务适配**：部分批准符合真实业务——一批线索里总有一部分要拒。

---

### 4.6 发布治理（P1）

#### 4.6.1 为什么需要改

`distribution.push` 并发推送所有已配置渠道，单渠道失败只返回错误，没有：

- 发布尝试台账（发了哪一版、哪个渠道、成功/失败）；
- 按渠道重试（飞书成功、webhook 失败后无法只重试 webhook）；
- 幂等键（重试可能重复推送）；
- 审批依赖（报告未复核也可能被外发）。

#### 4.6.2 发布尝试台账

`ai_report_publish_attempt`：

- `idempotency_key = sha256(report_id + revision_id + channel + content_sha)`；
- `status`：`pending/sent/failed/skipped`；
- 同一 `idempotency_key` 允许 `failed` 多条（按 `attempt_no` 递增），`sent` 至多一条（部分唯一索引）；
- 重试只针对 `failed`；`sent` 不重复发送；
- 最大重试次数 + 退避；
- 每次尝试写审计 `REPORT/publish_attempt`。

#### 4.6.3 依赖与顺序

```text
报告 approved
  → 站内 Inbox 卡（可先发）
  → 外部渠道（需 approved + 至少一个 review_item 已确认）
  → 通知（需报告链接/卡片 ID 存在）
```

- `dry_run=1`：只渲染 payload，不发送，返回各渠道预览；
- 未复核/存在阻断项 → 外部渠道返回 `REPORT.NOT_APPROVED`；
- kill switch 生效时：AI 生成的报告默认禁止外发；人工确认后可走“人工发布”旁路（需 step-up + 审计）。

#### 4.6.4 渠道渲染器

在 `distribution/publisher.py` 增加：

- `render_report_channel(report, channel)`：按渠道长度/格式裁剪；
- 统一附 `report_url`（站内链接）与 `revision`；
- 飞书/webhook 用 markdown 文本；Telegram 纯文本；PDF/Excel 走导出。

#### 4.6.5 原因（重点）

- **避免重复打扰**：客户/管理层收到两条同样的周报，会直接降低信任。
- **可修复**：单渠道失败可独立重试，不用整批重发。
- **可审计**：外发是高风险动作，必须能回答“发了什么、发给谁、哪一版”。

---

### 4.7 只读洞察服务硬化（P2）

landscape 的 Insights API 做了固定 SQL、类型化参数、只读连接、token 轮换、限速、缓存、错误脱敏。NovaCRM 的 MCP Server 已有 scope/token 哈希/限速/密级上限，可增量补：

1. **只读 DB 角色**：`novacrm_insight_reader`，只授视图/只读函数；连接后 `SET TRANSACTION READ ONLY`。
2. **固定查询目录**：对外 MCP/洞察 API 只允许注册过的查询；禁止任意 SQL。
3. **Token 轮换宽限**：扩展 `sys_oauth_client` 增加 `previous_secret_hash` / `previous_expires_at`，短期宽限，避免轮换窗口中断。
4. **缓存与限速**：按 `(tenant, client, query)` 缓存；限速沿用 `rate_limit_per_min`。
5. **错误脱敏**：对外只返回 `INSIGHT.UNAVAILABLE` 等稳定错误码，不含 SQL/表名。
6. **日志脱敏**：Authorization、token、客户字段不进日志。

**原因**：对外只读面是攻击面；最小权限 + 固定查询 + 轮换 + 脱敏是社区通行的“least privilege / zero trust”做法，也能避免 MCP 客户端拿到超出 scope 的数据。

---

### 4.8 联系人影响力与决策链（P2）

#### 4.8.1 现状

`customer360_ai.build_factpack` 只统计 `contacts` 数量、近期活动数、最近活动时间；没有“谁是关键人、谁没被触达、谁在决策链上”。

#### 4.8.2 设计

新增派生表 `crm_contact_influence`（或物化视图）：

- 输入：`crm_contact`、`crm_activity`、`crm_opportunity`、`crm_opp_contact`（若有）、合同/回款参与记录；
- 特征：
  - 互动频次（电话/拜访/邮件/会议，按类型加权）；
  - 最近度（指数衰减）；
  - 决策角色（决策人/审批人/使用人/影响人，来自联系人角色字段或人工标注）；
  - 商机参与度（参与商机数/阶段/金额）；
  - 职位/层级（若有）；
- 输出：`score`、`components`、`reasons`、`rank`、`share`、`trend`；
- 决策链缺口：经济买家、技术审批人、使用部门未覆盖时输出缺口提示。

#### 4.8.3 使用

- 客户 360 增加“关键人”面板：排名、份额、最近互动、缺口；
- 周报“亮点/风险对象”可引用关键人覆盖；
- 销售下一步建议：优先触达未覆盖的关键角色。

#### 4.8.4 原因

B2B 销售的核心是**多线程关系**，不是单联系人。联系人影响力能把“客户级摘要”升级为“关键人级策略”，也能让 AI 的下一步建议更具体。

---

### 4.9 人机协作度量（P2）

#### 4.9.1 现状

`quality_report.py` 有采纳率、撤销率、首字延迟、样本充分性；但没有：

- AI 草稿 → 最终采纳内容的 diff（改写率）；
- 人工复核时长、返工率、升级人工率；
- 每个数字员工的“定义质量/执行质量/验收质量”。

#### 4.9.2 设计

新增 `ai_content_provenance` 侧表（不改业务表）：

- `obj_type/obj_id/field_name`：被 AI 辅助的字段；
- `run_id`：来源 run；
- `ai_generated/human_edited`：是否 AI 生成、是否人工编辑；
- `edit_distance`：AI 草稿与终稿的编辑距离（字符级/字段级）；
- `accepted_at`：采纳时间；
- `skill_id/skill_version/model`：来源技能与模型。

指标：

| 指标 | 口径 | 用途 |
|---|---|---|
| AI 参与率 | 有 provenance 的业务对象 / 全部对象 | 说明 AI 覆盖 |
| 一次采纳率 | 未编辑直接采纳 / 有 AI 草稿 | 技能质量 |
| 改写率 | 人工编辑过的 AI 草稿 / 有 AI 草稿 | 技能与场景匹配度 |
| 复核时长 | 从生成到决策的时长 | 人工负担 |
| 返工率 | 被撤销/打回/重做 / AI 执行 | 执行质量 |
| 升级人工率 | 转人工 / AI 尝试 | 能力边界 |
| AI 执行占比 | AI 执行动作 / 全部动作 | 自动化率 |

#### 4.9.3 原因

- **ROI**：只有“AI 参与 + 人工改写 + 返工”一起看，才能证明数字员工是否真的省人。
- **改进**：改写率高的技能是演化候选；复核时长高的环节需要优化上下文/结构。
- **合规**：AI 生成内容标识、可追溯来源。
- **避免重复计数**：AI 生成的内容不能当作人工活动计入绩效。

---

### 4.10 人工改判台账（P2）

#### 4.10.1 设计

新增 `ai_decision_ledger`：

- 对象（obj_type/obj_id/kind）；
- AI 值 vs 人工值；
- 改判理由、caveat、证据；
- 决策人、时间、过期时间；
- taxonomy_version / skill_version。

使用：

- EV6/EV7 证据聚类：反复出现的改判 → 技能改进候选；
- 评测集：人工改判样本进入 golden/回归（脱敏、授权后）；
- 过期：临时改判到期自动失效，避免“一次改判永久生效”；
- 运营：按技能/对象类型统计改判率。

#### 4.10.2 原因

人工纠正不应是一次性操作，而是**可复用资产**。landscape 把编辑决策写进代码（reason + caveat），NovaCRM 应把它写进台账，让自进化闭环有真实证据。

---

### 4.11 Agent 入职文档（P2）

#### 4.11.1 仓库级 `AGENTS.md`

新增仓库根 `AGENTS.md`，内容：

- 架构地图：`server/modules`、`server/ai`、`apps/web`、`apps/mobile` 的边界；
- 不变式：模型提议/代码决定、RLS、Effect、密级、审计、Run 事件流；
- 常用命令：`make gate`、`make perf-run`、单测/集成测；
- 禁区：不得绕过 Gateway、不得改治理字段、不得把 L3/L4 进 prompt；
- 排查路径：日志、Langfuse、OTel、审计链。

#### 4.11.2 租户级 `tenant_agent_manifest`

新增 `tenant_agent_manifest`：

- 业务术语表、字段语义、数据地图；
- 禁止动作、审批规则、数据分级；
- 样例任务/反例；
- 版本 + 哈希 + 审批人；
- 进入上下文装配的 Z0/Z1 区（平台基线/租户规则），不进入 Z5 数据区。

**原因**：文章观察到头部项目开始给 Agent 写“入职文档”；NovaCRM 的 Agent 要跨租户/跨业务域工作，显式的业务词典与禁区能显著降低误用字段/越权/幻觉。

---

### 4.12 可选能力

- **Skills 来源锁**：仅当引入外部/社区 Skill 时，增加 `source/sourceType/skillPath/computedHash`，在 sync 时校验；内部 Skill 继续用 `skill_hash.py` 正文哈希。
- **AI 资产全景图**：用 landscape2 的布局思路，展示 Agent/Skill/Tool/MCP/KB 的状态、负责人、健康度；平台运营视图，非 CRM 核心。
- **案例/研究内容**：landscape 的 case studies 可作为客户成功/市场材料，不进产品。

---

## 5. 与业务流程的适配

| 业务流程 | 当前痛点 | 新增能力 | 业务收益 | 验收 |
|---|---|---|---|---|
| 线索进入 | 低价值/广告/招聘混入；销售按顺序看 | 预筛 + RankScore + 每日简报跨类型排序 | 先处理高价值线索；减少噪声 | 高价值线索进入 Top 10 的比例提升；误杀率可度量 |
| 线索跟进 | 逾期任务与高价值商机混排 | urgency/value/stage_fit 评分 | 时间花在更可能赢的单子上 | 逾期高价值项不再被挤出 |
| 商机推进 | 客户 360 只有联系人数量 | 联系人影响力/决策链 | 多线程触达关键人 | 关键角色覆盖率提升 |
| 投标 | 截止窗口靠人记 | urgency 特征 + 周报风险对象 | 投标倒计时更醒目 | 截止前 7 天进入 Top N |
| 合同/回款 | 周报只有数字，无历史版本 | 报告制品 + 版本 + 口径 | 管理层可复盘、可对比 | 历史周报可查；口径可追溯 |
| 采集/情报 | 复核队列噪声大、逐条处理 | 预筛 + 批量复核 + 部分入库 | 复核效率提升 | 单批处理时间下降；重复入库 = 0 |
| 知识入库 | 待审文档多、优先级不明 | KB 复核评分 + batch review | 先审高价值/高缺口文档 | 待审积压下降；引用质量不降 |
| 管理层周会 | 周报是 AI 文案，难追溯 | canonical report + 复核 + 外发台账 | 报告可信、可审计 | 每份报告有 revision/hash/审批/发布记录 |
| AI 数字员工考核 | 只有采纳/撤销 | 人机协作指标 + provenance | 证明 ROI、定位改进点 | 改写率/复核时长/返工率可查 |
| 平台运营 | 只看到租户聚合 | AI 资产全景图（可选） | 发现技能/工具健康问题 | 资产状态可查 |

---

## 6. 技术架构与代码落点

### 6.1 新增/调整模块

| 模块/文件 | 变更 | 说明 |
|---|---|---|
| `server/modules/report/`（新增） | `models.py` / `service.py` / `renderer.py` / `review.py` | 报告制品、版本、渲染、复核；不 import `ai/` |
| `server/modules/insights/scoring.py`（新增） | `RankScore`、归一化、场景权重 | 确定性评分；被 brief/collection/kb/crm 调用 |
| `server/modules/collection/prefilter.py`（新增） | 分层关键词预筛 | 只做排队/优先级 |
| `server/modules/semantic/taxonomy.py`（新增） | taxonomy 打分/覆盖度 | 版本化配置 |
| `server/modules/review/`（可选新增） | 通用 batch/item 协议 | 若不想新增模块，可先落在 `report` + `collection` |
| `server/modules/distribution/publisher.py` | 渠道渲染器 + attempt 台账接入 | 保留现有 publisher |
| `server/modules/crm/customer360_ai.py` | factpack 增加 contact influence | 确定性聚合 |
| `server/modules/mcp/service.py` + `server/infra/db.py` | 只读角色/固定查询/轮换 | 增量硬化 |
| `server/api/routes/reports.py`（新增） | 报告 API | 组装层 |
| `server/api/routes/reviews.py`（新增） | 批量复核 API | 组装层 |
| `server/api/routes/brief.py` | 跨类型排序 | 兼容旧响应，新增 score 字段 |
| `server/api/routes/quality_report.py` | 人机协作指标 | 聚合查询 |
| `server/worker/trigger_tasks.py` | 周报 facts → FactPack Builder | 不改 Trigger 路由 |
| `server/scheduler/main.py` | 周报/分类/复核周期任务 | 使用 lease 防重 |
| `server/ai/skills/report/report.weekly/SKILL.md` | v2：claims/evidence_key | 走技能注册与灰度 |
| `server/ai/config/ranking.yaml`（新增） | 排序权重 | 版本化 |
| `server/ai/config/prefilter.yaml`（新增） | 预筛规则 | 版本化 |
| `server/ai/config/taxonomy.yaml`（新增） | 分类体系 | 版本化 |
| `server/api/routes/flags.py` | 注册新 flag | 公开设置界面可见 |
| `mkdocs.yml` | 导航加入本文 | 文档站可查 |

### 6.2 依赖方向

```text
api/routes（组装层）
  ├─ modules/report（确定性）
  ├─ modules/insights/scoring（确定性）
  ├─ modules/review（确定性）
  └─ ai/（技能解析/模型调用）——仅组装层/worker 可 import

worker/trigger_tasks（组装层）
  ├─ modules/report（确定性）
  ├─ ai/skill_registry（解析技能）
  └─ infra/model_call（模型调用）

modules/* 不得 import ai/（沿用现有架构红线）
```

### 6.3 事件与审计

| 动作 | 事件/审计 | 内容 |
|---|---|---|
| 报告生成 | `REPORT/generate` + `agent_runs` | report_id、revision、fact_bundle_id、model、degraded |
| 报告重生成 | `REPORT/regenerate` | 旧/新 revision、fact_bundle_id、原因 |
| 提交复核 | `REPORT/submit_review` | 报告、提交人 |
| 复核决策 | `REPORT/review_decide` | item_key、decision、reason |
| 发布 | `REPORT/publish` | channel、revision、idempotency_key、external_id |
| 发布重试 | `REPORT/publish_retry` | attempt_id、channel、error |
| 改判 | `AI/decision_override` | ai_value、human_value、reason、caveat |
| 预筛 | 指标 + 结构化日志 | rule_id、action、reason（不落正文） |
| taxonomy 变更 | `SEMANTIC/taxonomy_update` | version、diff、审批人 |

### 6.4 双端适配（PC/APP 1:1）

| 能力 | Web（PC） | APP |
|---|---|---|
| 周报列表/详情/历史 | 完整 | 完整（生成/复核/批准/发布 + 历史） |
| 报告复核（逐项/批量） | 完整 | 完整（逐项通过/拒绝 + 提交） |
| 报告发布/重试/dry-run | 完整 | 完整（站内发布；dry-run 走 API） |
| 每日简报排序 | 完整 | 完整（同一 API） |
| 联系人影响力/决策链 | 完整 | 完整（客户 360 详情） |
| 采集/知识批量复核 | 完整（批量编辑） | 单条复核（批量编辑留在 PC） |
| 人机协作指标 | 完整 | 只读摘要 |
| Agent manifest 管理 | 完整 | 只读（洞察治理页） |

- 共享类型放 `packages/shared`，API 客户端由 OpenAPI 生成，避免双端字段漂移。
- 所有新页面/字段受同一 Feature Flag 控制；APP 未适配时默认隐藏，不出现“半成品入口”。
- 双端验收以“功能可达”为准，交互可简化（沿用 TECH §9 的 1:1 口径）。

---

## 7. 数据模型

> 以下为逻辑 DDL 草案，落地时按 TECH §2 约定补 `tenant_id`、审计五件套、`deleted_at`、`archive_state`、`version`、RLS 策略与部分唯一索引。

### 7.1 `ai_fact_bundle`

```sql
CREATE TABLE ai_fact_bundle (
  id              bigint PRIMARY KEY,
  tenant_id       bigint NOT NULL,
  kind            varchar(64) NOT NULL,          -- weekly_report / monthly_perf / ...
  period_start    date,
  period_end      date,
  payload         jsonb NOT NULL,
  payload_sha     varchar(64) NOT NULL,
  data_quality    jsonb NOT NULL DEFAULT '{}'::jsonb,
  as_of           timestamptz NOT NULL,
  run_id          bigint,
  deleted_at      timestamptz,
  archive_state   smallint NOT NULL DEFAULT 0,
  creator_id      bigint,
  creator_name    varchar(128),
  gmt_create_time timestamptz NOT NULL DEFAULT now(),
  gmt_modify_time timestamptz
);
CREATE INDEX ix_ai_fact_bundle_period ON ai_fact_bundle (tenant_id, kind, period_start, period_end);
```

### 7.2 `ai_report`

```sql
CREATE TABLE ai_report (
  id                            bigint PRIMARY KEY,
  tenant_id                     bigint NOT NULL,
  kind                          varchar(64) NOT NULL,     -- weekly_report / monthly_perf / ...
  period_start                  date NOT NULL,
  period_end                    date NOT NULL,
  title                         varchar(255) NOT NULL,
  status                        varchar(16) NOT NULL DEFAULT 'draft',
  current_revision_id           bigint,
  latest_published_revision_id  bigint,
  approved_by                   bigint,
  approved_at                   timestamptz,
  data_class                    smallint NOT NULL DEFAULT 2,
  taint                         smallint NOT NULL DEFAULT 0,
  version                       integer NOT NULL DEFAULT 1,
  deleted_at                    timestamptz,
  archive_state                 smallint NOT NULL DEFAULT 0,
  creator_id                    bigint,
  creator_name                  varchar(128),
  modifier_id                   bigint,
  modifier_name                 varchar(128),
  gmt_create_time               timestamptz NOT NULL DEFAULT now(),
  gmt_modify_time               timestamptz
);
CREATE UNIQUE INDEX uq_ai_report_active
  ON ai_report (tenant_id, kind, period_start, period_end)
  WHERE deleted_at IS NULL;
```

### 7.3 `ai_report_revision`

```sql
CREATE TABLE ai_report_revision (
  id                bigint PRIMARY KEY,
  tenant_id         bigint NOT NULL,
  report_id         bigint NOT NULL,
  version           integer NOT NULL,
  content_md        text NOT NULL,
  content_json      jsonb NOT NULL,
  content_sha       varchar(64) NOT NULL,
  fact_bundle_id    bigint,
  generated_by      varchar(16) NOT NULL,   -- llm / rule_fallback / mixed / legacy
  skill_id          varchar(128),
  skill_version     varchar(32),
  model             varchar(128),
  degraded          boolean NOT NULL DEFAULT false,
  degraded_reason   varchar(64),
  run_id            bigint,
  deleted_at        timestamptz,
  creator_id        bigint,
  creator_name      varchar(128),
  gmt_create_time   timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_ai_report_revision_version
  ON ai_report_revision (tenant_id, report_id, version);
CREATE INDEX ix_ai_report_revision_report
  ON ai_report_revision (tenant_id, report_id, gmt_create_time DESC);
```

### 7.4 `ai_review_batch` / `ai_review_item`

```sql
CREATE TABLE ai_review_batch (
  id              bigint PRIMARY KEY,
  tenant_id       bigint NOT NULL,
  kind            varchar(32) NOT NULL,   -- collection / extract / kb / report_publish
  source          varchar(64),
  status          varchar(16) NOT NULL DEFAULT 'open',
  total           integer NOT NULL DEFAULT 0,
  version         integer NOT NULL DEFAULT 1,
  deleted_at      timestamptz,
  creator_id      bigint,
  creator_name    varchar(128),
  gmt_create_time timestamptz NOT NULL DEFAULT now(),
  gmt_modify_time timestamptz
);

CREATE TABLE ai_review_item (
  id                 bigint PRIMARY KEY,
  tenant_id          bigint NOT NULL,
  batch_id           bigint NOT NULL,
  item_key           varchar(64) NOT NULL,
  item_type          varchar(32) NOT NULL,
  summary            varchar(500) NOT NULL,
  evidence           jsonb,
  recommended_action varchar(16),
  risk               varchar(16),
  score              numeric(6,4),
  decision           varchar(16) NOT NULL DEFAULT 'pending',
  decided_by         bigint,
  decided_at         timestamptz,
  reason             varchar(500),
  base_version       integer,
  version            integer NOT NULL DEFAULT 1,
  deleted_at         timestamptz,
  gmt_create_time    timestamptz NOT NULL DEFAULT now(),
  gmt_modify_time    timestamptz
);
CREATE UNIQUE INDEX uq_ai_review_item_key
  ON ai_review_item (tenant_id, batch_id, item_key)
  WHERE deleted_at IS NULL;
CREATE INDEX ix_ai_review_item_decision
  ON ai_review_item (tenant_id, batch_id, decision);
```

### 7.5 `ai_report_publish_attempt`

```sql
CREATE TABLE ai_report_publish_attempt (
  id              bigint PRIMARY KEY,
  tenant_id       bigint NOT NULL,
  report_id       bigint NOT NULL,
  revision_id     bigint NOT NULL,
  channel         varchar(32) NOT NULL,
  status          varchar(16) NOT NULL DEFAULT 'pending',
  idempotency_key varchar(64) NOT NULL,
  attempt_no      integer NOT NULL DEFAULT 1,
  external_id     varchar(128),
  error           varchar(500),
  attempted_at    timestamptz NOT NULL DEFAULT now(),
  gmt_create_time timestamptz NOT NULL DEFAULT now()
);
-- 幂等语义：同一 key 至多一条 sent；failed 可多条用于审计与重试
CREATE UNIQUE INDEX uq_ai_report_publish_attempt_sent
  ON ai_report_publish_attempt (tenant_id, idempotency_key)
  WHERE status = 'sent';
CREATE INDEX ix_ai_report_publish_attempt_key
  ON ai_report_publish_attempt (tenant_id, idempotency_key, attempted_at DESC);
CREATE INDEX ix_ai_report_publish_attempt_report
  ON ai_report_publish_attempt (tenant_id, report_id, revision_id, channel);
```

### 7.6 `ai_decision_ledger`

```sql
CREATE TABLE ai_decision_ledger (
  id               bigint PRIMARY KEY,
  tenant_id        bigint NOT NULL,
  obj_type         varchar(64) NOT NULL,
  obj_id           bigint NOT NULL,
  kind             varchar(64) NOT NULL,
  ai_value         jsonb,
  human_value      jsonb,
  reason           varchar(500),
  caveat           varchar(500),
  evidence         jsonb,
  decided_by       bigint,
  decided_at       timestamptz NOT NULL DEFAULT now(),
  expires_at       timestamptz,
  taxonomy_version varchar(32),
  skill_id         varchar(128),
  skill_version    varchar(32),
  deleted_at       timestamptz,
  gmt_create_time  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_ai_decision_ledger_obj
  ON ai_decision_ledger (tenant_id, obj_type, obj_id, kind);
```

### 7.7 `ai_content_provenance`

```sql
CREATE TABLE ai_content_provenance (
  id              bigint PRIMARY KEY,
  tenant_id       bigint NOT NULL,
  obj_type        varchar(64) NOT NULL,
  obj_id          bigint NOT NULL,
  field_name      varchar(64) NOT NULL,
  run_id          bigint,
  ai_generated    boolean NOT NULL DEFAULT false,
  human_edited    boolean NOT NULL DEFAULT false,
  edit_distance   integer,
  accepted_at     timestamptz,
  skill_id        varchar(128),
  skill_version   varchar(32),
  model           varchar(128),
  deleted_at      timestamptz,
  gmt_create_time timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_ai_content_provenance_obj
  ON ai_content_provenance (tenant_id, obj_type, obj_id, field_name);
```

### 7.8 `crm_contact_influence`（派生）

```sql
CREATE TABLE crm_contact_influence (
  id              bigint PRIMARY KEY,
  tenant_id       bigint NOT NULL,
  customer_id     bigint NOT NULL,
  contact_id      bigint NOT NULL,
  score           numeric(6,4) NOT NULL,
  components      jsonb NOT NULL,
  reasons         jsonb NOT NULL,
  rank            integer,
  share           numeric(6,4),
  computed_at     timestamptz NOT NULL,
  version         varchar(32) NOT NULL,
  deleted_at      timestamptz,
  gmt_create_time timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_crm_contact_influence_active
  ON crm_contact_influence (tenant_id, customer_id, contact_id)
  WHERE deleted_at IS NULL;
```

### 7.9 `tenant_agent_manifest`

```sql
CREATE TABLE tenant_agent_manifest (
  id              bigint PRIMARY KEY,
  tenant_id       bigint NOT NULL,
  version         integer NOT NULL,
  content         jsonb NOT NULL,
  content_sha     varchar(64) NOT NULL,
  status          varchar(16) NOT NULL DEFAULT 'draft', -- draft/approved/retired
  approved_by     bigint,
  approved_at     timestamptz,
  deleted_at      timestamptz,
  gmt_create_time timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_tenant_agent_manifest_version
  ON tenant_agent_manifest (tenant_id, version)
  WHERE deleted_at IS NULL;
```

### 7.10 RLS 与索引

- 所有表启用 `tenant_isolation` RLS（`USING (tenant_id = current_setting('app.tenant_id')::bigint)`）。
- `ai_report_publish_attempt`、`ai_review_item` 等子表带 `tenant_id`，便于逐表 RLS。
- 报告正文/事实包可能较大，`content_md`/`payload` 留在 PG；PDF/Excel 等大文件走对象存储，表只存指针。
- 保留策略：报告 revision 1 年、事实包 180 天、发布尝试 1 年、审计摘要永久；清理作业按 `archive_state` 分级。

---

## 8. API 契约

### 8.1 报告

```http
POST /api/v1/insight-reports/weekly/generate
X-Idempotency-Key: <uuid>
Content-Type: application/json

{"period": "2026-12-07~2026-12-13", "refresh": true}
```

```http
GET /api/v1/insight-reports/{report_id}
GET /api/v1/insight-reports/{report_id}/revisions
GET /api/v1/insight-reports/{report_id}/publish-attempts
POST /api/v1/insight-reports/{report_id}/regenerate
POST /api/v1/insight-reports/{report_id}/review
POST /api/v1/insight-reports/{report_id}/publish
```

复核：

```json
{
  "items": [
    {"item_key": "metric:leads_new", "decision": "approve"},
    {"item_key": "claim:opps_won_change", "decision": "reject", "reason": "口径需确认"},
    {"item_key": "highlight:opp-9001", "decision": "edit", "base_version": 2, "patch": {"rank": 1}}
  ]
}
```

发布：

```json
{
  "channels": ["inbox", "feishu", "webhook"],
  "dry_run": false,
  "idempotency_key": "sha256:..."
}
```

响应：

```json
{
  "code": "OK",
  "data": {
    "report_id": 123,
    "revision": 3,
    "status": "approved",
    "attempts": [
      {"channel": "inbox", "status": "sent"},
      {"channel": "feishu", "status": "sent"},
      {"channel": "webhook", "status": "failed", "error": "timeout"}
    ]
  }
}
```

### 8.2 批量复核

```http
POST /api/v1/reviews/batches
{"kind": "collection", "source": "rss:42", "items": [...]}

POST /api/v1/reviews/batches/{id}/decide
{"items": [{"item_key": "...", "decision": "approve"}]}

POST /api/v1/reviews/batches/{id}/commit
{"items": ["..."]}
```

### 8.3 简报排序

`GET /api/v1/brief` 响应新增：

```json
{
  "type": "opp_closing",
  "obj_type": "opportunity",
  "obj_id": 9001,
  "title": "某市政务云",
  "reason": "投标截止 2 天；金额前 5%",
  "suggestion": "今天确认标书终稿",
  "score": 0.91,
  "score_components": {"urgency": 0.95, "value": 0.88, "stage_fit": 0.86, "relationship": 0.7, "novelty": 0.4},
  "score_version": "2026-12"
}
```

### 8.4 联系人影响力

`GET /api/v1/crm/customers/{id}/contacts/influence`

```json
{
  "contacts": [
    {"contact_id": 1, "name": "王主任", "role": "decision_maker", "score": 0.92,
     "components": {"interaction": 0.9, "decision_role": 1.0, "opportunity_involvement": 0.8, "recency": 0.85, "seniority": 0.9},
     "reasons": ["近 30 天 4 次互动", "参与 3 个商机"], "rank": 1, "share": 0.42}
  ],
  "gaps": ["未触达技术审批人", "未触达使用部门"]
}
```

### 8.5 质量报告扩展

`GET /api/v1/ai/quality/report` 增加：

```json
{
  "collaboration": {
    "ai_participation_rate": 0.63,
    "first_pass_accept_rate": 0.71,
    "rewrite_rate": 0.29,
    "review_latency_p50_min": 12,
    "rework_rate": 0.08,
    "escalation_rate": 0.11
  },
  "provenance_coverage": {"objects": 1200, "with_provenance": 760},
  "sample_sufficient": true
}
```

---

## 9. 权限、密级、安全与合规

### 9.1 权限

| 动作 | 角色 | 约束 |
|---|---|---|
| 生成周报 | 系统/租户管理员 | 走 kill switch、配额、技能版本 |
| 查看报告 | 管理层/报告权限 | 按 data_scope/字段策略过滤 |
| 复核报告 | 管理层/报告复核人 | maker-checker；不能复核自己生成的内容 |
| 外发报告 | 租户管理员/报告管理员 | `approved` + step-up（高危）+ 审计 |
| 批量复核 | 采集复核人/知识复核人 | 按域权限；maker-checker |
| 查看联系人影响力 | 客户负责人/经理 | 按客户数据权限 |
| 查看人机协作指标 | 管理员/平台运营 | 聚合值，不下钻敏感明细 |
| 修改 taxonomy | 管理员 | 版本化 + 审计 + 影响评估 |

### 9.2 密级与污点

- FactPack 的 `data_class` = 参与聚合字段的最高密级；报告 `data_class` 不高于 FactPack。
- **L4 永不进入 prompt/报告**；L3 只做聚合/脱敏，不出现原文。
- `taint` 沿用现有模型：外部采集内容若达到 external 污点，报告中外发默认阻断，需人工复核 + 显式确认。
- 报告外发前做字段策略检查：hidden/masked/aggregate_only；未实现策略 → 拒绝发布。
- 外部渠道只发聚合/摘要，不发 L3 原文；PDF/Excel 导出走 egress 审计。

### 9.3 审计与合规

- 生成/重生成/复核/发布/重试/改判全部写 `sys_audit_log` 哈希链。
- 报告 revision 存 `content_sha`；发布 attempt 存 `idempotency_key`；可证明“发布的即批准的”。
- 删除权：租户删除/报告删除走逻辑删 + 归档；正文按保留期清理，审计摘要保留。
- AI 生成内容标识：报告/卡片/导出文件带 `ai_generated` 标识；前端组件渲染。
- 评测数据：报告 golden 用例脱敏；L3/L4 不入评测集。

---

## 10. 评测、门禁与测试

### 10.1 新增评测对象

| 对象 | 用例 | 判定 |
|---|---|---|
| 周报生成 | 20 例 golden（正常/空周/缺源/查询失败/模型降级） | 数字照录 ≥0.95；证据键命中 ≥0.9；编造 = 0 |
| 排序 | 20 例历史场景（高价值逾期、低价值逾期、新线索、投标截止） | Top 10 命中率/NDCG 不低于基线 |
| 预筛 | 20 例正/负/边界（招标、招聘、广告、竞品、培训） | 高价值误杀 = 0；低价值拦截率可度量 |
| 批量复核 | 10 例部分批准/重复 commit/并发决策 | 幂等、无重复入库、状态正确 |
| 发布 | 10 例渠道失败/重试/重复请求/未审批 | 重复发送 = 0；失败可重试；未审批拒绝 |
| 联系人影响力 | 10 例多联系人/关键角色缺失 | 排序合理、缺口识别、无 PII 泄露 |

### 10.2 门禁

- **G1 PR 门禁**：报告 skill frontmatter/输出 schema lint；renderer snapshot；评分/预筛单测；RLS 双租户集成测。
- **G2 Nightly**：周报 golden 全集（真模型）；排序离线评测；预筛回归；报告生成成功率。
- **G3 发布门禁**：报告制品迁移演练；发布幂等/重试；证据键校验；L3/L4 排除断言。
- **G4 灰度**：`ff_report_artifact=shadow` 双写对账；`ff_ranking_v2=shadow` 对比旧排序；`ff_prefilter=shadow` 对比旧队列；灰度指标异常自动回退。

### 10.3 测试类型

- 单元：`RankScore` 归一化、证据键校验、renderer、item_key、状态机、预筛规则。
- 集成：报告 generate→review→publish 全链路；RLS 双租户；发布重试幂等；部分批准。
- 契约：Skill 输出 schema、API OpenAPI、渠道 payload。
- 评测：golden + judge（仅质量，不阻断安全）；人工抽样。
- 性能：报告生成 P95、事实包查询数、发布延迟；不劣化现有 `make perf-gate`。
- 安全：L3/L4 排除、taint 外发阻断、MCP 只读、token 轮换、错误脱敏。

---

## 11. 可观测性与运营

### 11.1 指标

```text
nova_report_generate_total{kind,status,degraded}
nova_report_generation_seconds{kind}
nova_report_review_pending{kind}
nova_report_publish_attempts_total{channel,status}
nova_report_duplicate_publish_total
nova_factpack_quality{missing_sources}
nova_ranking_shadow_diff_rate{scene}
nova_prefilter_drop_total{rule}
```

### 11.2 日志与 Trace

- OTel span：`report.factpack` → `report.generate` → `report.compose` → `report.review` → `report.publish`。
- `trace_id` 与 `agent_runs.trace_id` 同值；Langfuse 只记录模型调用与脱敏摘要。
- 审计事件：`REPORT/*`、`AI/decision_override`、`SEMANTIC/taxonomy_update`。
- 告警：
  - 报告生成失败率 > 5%；
  - 发布失败率 > 10%；
  - 重复发布 > 0；
  - 证据键命中率 < 80%；
  - 复核积压 > 阈值。

---

## 12. 实施波次与验收

### 波次 0：契约与灰度骨架

**目标**：不改变行为，先建表、建配置、建 flag、建契约。

- 新增迁移：`ai_fact_bundle`、`ai_report`、`ai_report_revision`、`ai_review_batch/item`、`ai_report_publish_attempt`、`ai_decision_ledger`、`ai_content_provenance`、`crm_contact_influence`、`tenant_agent_manifest`。
- 新增配置：`ranking.yaml`、`prefilter.yaml`、`taxonomy.yaml`。
- 新增 flag：`ff_report_artifact`、`ff_ranking_v2`、`ff_prefilter`、`ff_taxonomy_v2`、`ff_batch_review`、`ff_report_publish`、`ff_contact_influence`、`ff_collab_metrics`、`ff_decision_ledger`、`ff_agent_manifest`。
- 新增 API 空壳/契约测试；文档入 nav。
- **验收**：迁移可回滚；flag 全部可见；现有测试全绿；无行为变化。

### 波次 1：报告制品 + 事实包质量 + 排序（P0）

- `modules/report`：models/service/renderer；`ai_fact_bundle` 写入；revision 生成；历史/重生成 API。
- 周报触发改为“构建 FactPack → 生成报告 → 双写 `ai_derived` + `ai_report`”。
- 证据键校验、degraded 契约、口径/缺口区块。
- `RankScore` 接入 `brief.py`；保留旧字段兼容；shadow 对比。
- **验收**：
  - 任意一期周报可查 revision、fact_bundle、content_sha；
  - 缺数据不显示为 0；degraded 原因可读；
  - 简报 Top 10 带 score/components/reasons；
  - 旧响应字段不破坏现有前端。

### 波次 2：预筛 + 批量复核 + 发布治理（P1）

- `collection/prefilter.py` + `semantic/taxonomy.py`；shadow 模式对比旧队列。
- `ai_review_batch/item` + API；采集/知识入库接入；部分批准/幂等 commit。
- `ai_report_publish_attempt` + 渠道渲染器 + dry-run + 重试；周报外发接入。
- **验收**：
  - 预筛 shadow 差异可解释；高价值误杀 = 0；
  - 批量复核可部分批准；重复 commit 不重复入库；
  - 发布失败只重试失败渠道；重复发送 = 0。

### 波次 3：联系人影响力 + 人机协作 + 改判台账 + Agent 文档（P2）

- `crm_contact_influence` 计算与客户 360 展示；决策链缺口。
- `ai_content_provenance` 写入点接入（草稿采纳/编辑）；质量报告扩展。
- `ai_decision_ledger` 接入 Plan 改判/评分覆盖；EV6/EV7 读取。
- `AGENTS.md` + `tenant_agent_manifest` 生成/审批/上下文接入。
- **验收**：
  - 客户 360 显示关键人排名与缺口；
  - 改写率/复核时长/返工率可查；
  - 改判台账可产出改进候选；
  - Agent manifest 进入 Z0/Z1，版本可追溯。

### 波次之间的依赖

```text
波次 0（契约） → 波次 1（报告/事实/排序） → 波次 2（预筛/复核/发布） → 波次 3（关系/协作/台账）
```

- 波次 1 的 `ai_report` 是波次 2 发布的载体；
- 波次 2 的 `review_item` 是波次 3 改判台账/协作度量的输入；
- 波次 3 的联系人影响力可复用波次 1 的 `RankScore`。

---

## 13. 风险、回滚与开放问题

### 13.1 风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| 报告表增长过快 | 存储/查询压力 | revision 保留 1 年；正文归档；分页/索引 |
| 排序权重偏差 | 高价值项被低估 | shadow 对比 + 离线 NDCG + 人工覆盖 + 台账 |
| 预筛误杀 | 漏掉重要线索 | 先 shadow；高置信才 drop；review 兜底；误杀监控 |
| 批量复核复杂 | 实现/使用成本 | 先在 collection 落地；报告外发复用同一协议 |
| 发布重复 | 客户投诉 | 幂等键 + attempt 唯一索引 + 发送前查 ledger |
| 只读角色权限不足 | MCP 查询失败 | 视图/只读函数白名单；迁移测试；fail-closed |
| provenance 侵入业务 | 改动面大 | 侧表 + 组装层写入；不改业务表 |
| Agent manifest 过期 | 误导 Agent | 版本 + 审批 + 过期提醒；与 schema/KB 同步 |

### 13.2 回滚

- 所有能力默认 `off`；`shadow` 只双写/只记录，不影响读路径。
- 报告制品：双写期间保留旧 `ai_derived` 路径；异常时 `ff_report_artifact=off` 回退。
- 排序：`ff_ranking_v2=off` 回退旧顺序；接口保留旧字段。
- 预筛：`ff_prefilter=off` 回退全量入池；已 drop 条目不物理删除，保留可追溯。
- 发布：attempt 台账只增不改；回滚不删除已发送记录。
- 迁移：每个迁移提供 `downgrade`；先 staging 演练。

### 13.3 开放问题

1. 报告按租户还是按集团？建议先租户，集团报告复用同一模型但单独 `kind`。
2. 排序权重是否允许租户自定义？建议先全局 + 平台灰度；租户级后续再加，且必须审计。
3. 联系人角色用人工标注还是 AI 抽取？建议先确定性字段/人工标注；AI 抽取只做建议。
4. 报告正文存 PG 还是对象存储？建议正文存 PG（可检索/diff），PDF/Excel 存对象存储。
5. 外发是否强制 step-up？建议按 data_class/taint：L3 或 external 污点必须 step-up。
6. 改判台账是否进入训练？建议只做评测/few-shot，不直接训练；L3/L4 排除。
7. `report.weekly` 升级 v2 还是新 skill？建议 v2 + 灰度，避免新旧并存太久。
8. 批量复核是否新增 `modules/review`？建议先落在 `modules/report` + `collection`，稳定后再抽通用模块。

---

## 14. 决策汇总

| 编号 | 决策 | 原因 |
|---|---|---|
| IG1 | 报告作为一等制品，不覆盖 `ai_derived` | 历史/审计/外发需要版本 |
| IG2 | 事实包与叙事分离，事实包落库 | 可复现、可重生成、可对比 |
| IG3 | 事实包带 `data_quality`，缺数据显式降级 | 防止“沉默的错误” |
| IG4 | 每条结论强制 `evidence_key` | 防编造、可核查 |
| IG5 | LLM 不打分，评分由代码完成 | 与现有原则一致，可解释 |
| IG6 | 排序权重配置化 + shadow 评估 | 可调、可评测、可回滚 |
| IG7 | 预筛只做排序/路由，不做授权 | 权限仍走四源交集/密级/污点 |
| IG8 | taxonomy 版本化 + 覆盖度周期分析 | 分类可演进、可审计 |
| IG9 | 批量复核用稳定 item_key + 部分批准 + 幂等 commit | 效率、可审计、可重试 |
| IG10 | 外发需 approved + 幂等 + attempt 台账 | 防重复、可修复、可审计 |
| IG11 | 对外洞察服务只读角色 + 固定查询 + token 轮换 | 最小权限/零信任 |
| IG12 | 联系人影响力由确定性事件计算，AI 只解释 | 避免黑箱评分 |
| IG13 | provenance 用侧表，不改业务表 | 降低侵入、易回滚 |
| IG14 | 人机协作指标分层：执行/定义/验收 | 证明 ROI、定位改进 |
| IG15 | 人工改判进台账，接入 EV6/EV7 | 把纠正变成资产 |
| IG16 | Agent 入职文档版本化 | 降低误用/越权/幻觉 |
| IG17 | 不引入 CSV/GitHub PR/OpenRank 指标 | 与现有治理冲突或不适配 |
| IG18 | 所有新能力走 Skill/Flag/Eval/审计 | 不建旁路 |
| IG19 | PC/APP 双端 1:1；APP 可完成全部外勤操作（PC 为等价入口） | 营销人员外勤主用手机，不能依赖 PC |
| IG20 | 数据分级/保留/删除按现有合规口径 | L4 不进报告，L3 脱敏 |

---

## 15. 参考

### 15.1 landscape 关键实现

- [weekly_update.py](file:///home/lileiqiang/dev/Github/agentic-ai-landscape/scripts/weekly_update.py)：canonical report、归档、LLM fallback、多渠道发布、PR checklist、post-merge。
- [weekly report design](file:///home/lileiqiang/dev/Github/agentic-ai-landscape/openspec/changes/archive/2026-05-04-unify-weekly-report-publishing/design.md)：一份报告 + 渠道视图 + 发布顺序 + 风险。
- [Insights API README](file:///home/lileiqiang/dev/Github/agentic-ai-landscape/apps/landscape-web/services/insights-api/README.md)：只读服务安全模型。
- [landscape-repository-health.ts](file:///home/lileiqiang/dev/Github/agentic-ai-landscape/apps/landscape-web/lib/server/landscape-repository-health.ts)：失败与零活跃可区分。
- [skills-lock.json](file:///home/lileiqiang/dev/Github/agentic-ai-landscape/skills-lock.json)：技能来源锁。
- [build_developer_profiles.py](file:///home/lileiqiang/dev/Github/agentic-ai-landscape/scripts/build_developer_profiles.py)：贡献者画像。
- [中文报告](file:///home/lileiqiang/dev/Github/agentic-ai-landscape/insights/260527-agentic_landscape/260527_agentic_ai_cn.md)：Agent Infra/Model Infra/Model、碳基定义/硅基执行、Agent 入职文档。

### 15.2 社区最佳实践（按需借鉴）

- **数据契约/数据质量维度**：完整性、及时性、有效性、一致性、唯一性；报告必须暴露口径与缺口。
- **幂等键**：`Idempotency-Key`/内容哈希；发布重试不重复。
- **内容寻址**：`content_sha`/`payload_sha`；批准的即发布的。
- **事务性 outbox**：业务写入与事件同事务；NovaCRM 已有 `domain_events`。
- **只读最小权限**：只读角色、固定查询、限速、token 轮换、错误脱敏。
- **Human-in-the-loop**：清单式复核、部分批准、maker-checker。
- **Feature Flag/Canary**：先 shadow 再 on；异常自动回退。
- **Golden/Eval 门禁**：安全红线确定性断言；质量指标不阻断安全。
- **OpenTelemetry**：trace 贯穿 factpack/generate/review/publish。
- **OWASP Agentic Top 10**：工具滥用、记忆/上下文投毒、越权等红线。
- **CNCF landscape2/OpenDigger**：可视化与生态度量思路；不作为产品依赖。

---

## 16. 实现状态与偏差（v0.2，2026-12-13）

### 16.1 已落地

| 能力 | 落点 | 状态 |
|---|---|---|
| 报告制品/版本/发布尝试/渲染指标 | `modules/report/{models,service,publish,renderer,facts}.py` + 迁移 `ia1b2c3d4e5f` | 已实现 |
| 事实包质量契约/证据键/降级 | `facts.py` + `renderer.py` + `report_assembly.py` | 已实现 |
| 可解释排序 | `modules/insights/scoring.py` + `routes/brief.py` | 已实现（默认 shadow/off） |
| 分层预筛/taxonomy | `modules/collection/prefilter.py`、`modules/semantic/taxonomy.py` + 配置 | 已实现 |
| 批量复核 | `modules/review/*` + `routes/reviews.py` | 已实现 |
| 发布治理 | `modules/report/publish.py` + `distribution` | 已实现（inbox/外部渠道） |
| 只读 MCP token 轮换 | `mcp_gateway.resolve_client` + `mcp_server_admin` rotate | 已实现 |
| 联系人影响力 | `modules/crm/influence.py` + `insight_gov` API | 已实现（v1 确定性） |
| 人机协作度量 | `modules/insights/provenance.py` + `quality_report` | 已实现 |
| 人工改判台账 | `modules/insights/decision_ledger.py` + API | 已实现 |
| Agent 入职文档 | `AGENTS.md` + `modules/agent_manifest/*` | 已实现（API/服务） |
| PC/移动 UI | `Reports.tsx` / `AiReportsSection.tsx` / `AiReportsPanel.tsx` / `CustomerDetailScreen.tsx` / `InsightGovernanceScreen.tsx` / `AiQualityExtra.tsx` | 已实现（移动完整） |
| Feature Flag | `routes/flags.py` + 迁移种子 | 已实现（默认关） |

### 16.2 与本文的偏差（及原因）

1. **API 前缀改为 `/api/v1/insight-reports`**：既有 P35 报表中心已占用 `GET /reports/{key}`；若沿用 `/reports` 会被路由遮蔽。原因：避免破坏既有报表接口。
2. **`ai_report_revision` 用 `revision_no` 而不是 `version`**：`TenantMixin.version` 是乐观锁；复用会让两个语义冲突。原因：遵循 TECH §2 通用列约定。
3. **新增 `ai_report_render_metric`**：记录渠道渲染字数/耗时/降级，不存正文。原因：渠道裁剪与 SLA 可观测。
4. **`report.weekly` v2 暂未替换**：DB 中 v1 已 active 且正文哈希钉扎（改正文会触发 `SKILL.BODY_DRIFT`）。当前由 `report_assembly.py` 的 `ARTIFACT_SCHEMA` 在 v1 rubric 后追加输出契约；v2 须走完整 Skill 生命周期（candidate → gray → active）与 golden 门禁后替换。原因：不破坏“批准的 = 发布的 = 运行的”。
5. **Agent manifest 未接入运行时上下文装配**：当前提供版本化 API/服务与 `context_text`；接入 Z0/Z1 需要与 CAC 装配器同一变更窗口。原因：避免在未跑 CAC 红线的情况下改上下文装配。
6. **外部渠道依赖配置**：`feishu/webhook/telegram` 未配置时返回 `skipped`；`inbox` 是逻辑渠道（报告已在站内可见）。原因：保持现有 distribution fail-open 语义。
7. **移动端完整、PC 为等价入口**：营销人员外勤主用手机，App 已支持报告生成/逐项复核/批准/发布、客户 360 关键人影响力、质量页只读；PC 保留同等能力。原因：业务现场没有电脑，App 不能是只读副入口。
8. **改判台账/provenance 先提供 API，Plan 自动接入留后续**：`ai_decision_ledger`/`ai_content_provenance` 的写入接口与查询已实现；`api/routes/ai_gov.py` 已到文件大小基线（868 行），自动挂钩需要先拆分该路由，避免以“加几行”的方式破坏棘轮。原因：保持文件大小治理与审批状态机稳定。
9. **taxonomy 覆盖度暂未加周期任务**：`/insights/governance/taxonomy/coverage` 已可查询并给出新标签建议；周期任务与管理员建议卡留到下一波（当前不自动改 taxonomy）。原因：分类体系变更必须人工确认，先以按需查询验证口径。

### 16.3 验证记录

- `make gate`：PASS（静态机检 + 738 项单测；fanout 限流窗口按环境预算 skip）。
- `make web-check`：PASS（tsc + 17 项 vitest + vite build）。
- `make mobile-bundle`：PASS（Metro 打包）。
- `make schema-check`：PASS（105 张 ORM 表，缺列 0）。
- 新增 `tests/test_insight_governance_units.py`（16 项）与 `tests/test_insight_governance_db.py`（2 项 DB：报告全链路、MCP 轮换）。
- 真实数据验证：`build_weekly_factpack`、`build_influence`、报告服务 generate→review→approve→publish→幂等。
- 附带修复：`packages/shared/src/stepupFlow.ts` 循环依赖（vitest 下 `ERROR_CODES` undefined）、移动端 5 处裸色值、`generated.ts` 文件大小基线。

---

## 附录 A：landscape → NovaCRM 落地映射矩阵

| # | landscape 模式 | NovaCRM 落点 | 新增/调整 | Flag | 验收 |
|---|---|---|---|---|---|
| 1 | canonical report + archive | `modules/report`、`ai_report/revision` | 新增表/服务/API | `ff_report_artifact` | 历史/版本/哈希可查 |
| 2 | 事实包先构建 | `ai_fact_bundle`、FactPack Builder | 新增表/函数 | `ff_report_artifact` | 事实包可重放 |
| 3 | LLM fallback 标注 | `generated_by/degraded_reason` | 报告字段 | 同上 | 降级可读 |
| 4 | OpenRank 式排序 | `insights/scoring.py` | 新增评分 | `ff_ranking_v2` | Top 10 有理由 |
| 5 | 分层预筛 | `collection/prefilter.py` | 新增规则 | `ff_prefilter` | 误杀 = 0 |
| 6 | taxonomy 覆盖度 | `semantic/taxonomy.py` | 新增配置/周期任务 | `ff_taxonomy_v2` | 覆盖率可查 |
| 7 | PR checklist | `ai_review_batch/item` | 新增表/API | `ff_batch_review` | 部分批准/幂等 |
| 8 | 分阶段发布 | `ai_report_publish_attempt` | 新增表/服务 | `ff_report_publish` | 重试/去重 |
| 9 | 只读 Insights API | `modules/mcp` + `infra/db` | 增量硬化 | 配置开关 | 只读/轮换/脱敏 |
| 10 | developer profile | `crm_contact_influence` | 新增派生表 | `ff_contact_influence` | 关键人/缺口 |
| 11 | agent 协作度量 | `ai_content_provenance` | 新增侧表/指标 | `ff_collab_metrics` | 改写率/负担 |
| 12 | editorial ledger | `ai_decision_ledger` | 新增表/EV 接入 | `ff_decision_ledger` | 改判可复用 |
| 13 | skills-lock | `skill_hash` + 来源字段 | 条件扩展 | 无 | 来源可追溯 |
| 14 | AGENTS.md | `AGENTS.md` + `tenant_agent_manifest` | 新增文档/表 | `ff_agent_manifest` | 上下文生效 |
| 15 | landscape2 | 可选 AI 资产全景图 | 可选 | 无 | 非核心 |

---

## 附录 B：Feature Flag 清单

| Flag | 类型 | 默认 | 说明 | 开启门槛 |
|---|---|---|---|---|
| `ff_report_artifact` | tri-state | off | 报告制品双写/读新 | shadow 对账 7 天；迁移演练 |
| `ff_ranking_v2` | tri-state | off | 新排序 | shadow 对比；NDCG 不低于基线 |
| `ff_prefilter` | tri-state | off | 采集预筛 | shadow 误杀 = 0；差异可解释 |
| `ff_taxonomy_v2` | on/off | off | 新 taxonomy | 管理员确认；覆盖率评估 |
| `ff_batch_review` | on/off | off | 批量复核 | 采集域先行；幂等测试 |
| `ff_report_publish` | on/off | off | 报告外发治理 | 审批/幂等/重试测试 |
| `ff_contact_influence` | on/off | off | 联系人影响力 | 数据质量评估；PII 检查 |
| `ff_collab_metrics` | on/off | off | 人机协作指标 | provenance 覆盖率达标 |
| `ff_decision_ledger` | on/off | off | 改判台账 | Plan/评分覆盖点接入 |
| `ff_agent_manifest` | on/off | off | 租户 Agent 入职文档 | 审批流 + 版本化 |

所有 flag 必须注册到 `server/api/routes/flags.py` 与公开设置界面；三态开关加入 `TRISTATE_FLAG_KEYS`。

---

## 附录 C：关键配置示例

### C.1 `ranking.yaml`

```yaml
version: "2026-12"
scenes:
  brief:
    weights: {urgency: 0.30, value: 0.25, stage_fit: 0.20, relationship: 0.15, novelty: 0.10}
    half_life_days: 14
    novelty_days: 30
  collection_review:
    weights: {source_trust: 0.30, completeness: 0.25, business_relevance: 0.20, timeliness: 0.15, novelty: 0.10}
  kb_review:
    weights: {source_trust: 0.25, freshness: 0.20, coverage_gap: 0.20, conflict_risk: 0.20, usage_demand: 0.15}
  contact_influence:
    weights: {interaction: 0.35, decision_role: 0.25, opportunity_involvement: 0.20, recency: 0.10, seniority: 0.10}
```

### C.2 `prefilter.yaml`

```yaml
version: "2026-12"
rules:
  - id: tender
    strong: ["招标", "采购", "投标", "询价", "竞争性磋商", "中标", "预算"]
    weak: ["项目", "公告", "截止"]
    negative: ["招聘", "培训", "广告", "招商加盟"]
    min_strong: 1
    min_total: 2
```

### C.3 `taxonomy.yaml`

```yaml
version: "2026-12"
nodes:
  - id: industry.government
    name: 政务
    keywords: ["政务", "政府", "公共资源", "行政审批", "城市大脑"]
    weight: 1.0
  - id: industry.finance
    name: 金融
    keywords: ["银行", "保险", "证券", "金融", "风控"]
    weight: 1.0
  - id: source.tender
    name: 招标公告
    keywords: ["招标", "采购", "询价", "竞争性磋商"]
    weight: 1.0
```

### C.4 报告 skill v2 输出 schema（摘要）

```json
{
  "conclusion": "string",
  "claims": [{"text": "string", "evidence_key": "string"}],
  "risks": [{"text": "string", "evidence_key": "string"}],
  "next_step": "string"
}
```

代码校验：`claims[].evidence_key` / `risks[].evidence_key` 必须命中 `evidence_index`；否则标 `unverified` 并计数。

---

## 附录 D：与现有文档的关系

| 文档 | 关系 |
|---|---|
| `PRD.md` | 周报/日报/报表的业务需求来源；本方案不新增业务概念，只增强可信度与治理 |
| `TECH_DESIGN.md` | 表结构/RLS/API/审计约定；本方案新增表遵循 §2/§7 |
| `AI_DESIGN.md` | 四层架构、M0/TaskCard、模型路由；本方案不改变运行时 |
| `AI_EVAL_DESIGN.md` | G1–G4、事实源分工、可复现钉扎；本方案新增报告 golden |
| `AI_SKILLS_DESIGN.md` | Skill 版本/灰度/Overlay；`report.weekly` v2 走同一生命周期 |
| `AI_TOOLS_MCP_DESIGN.md` | 对外 MCP 只读治理；本方案补充只读角色/轮换 |
| `AI_KB_DESIGN.md` | 知识复核/引用/可信度；本方案复用其复核语义 |
| `AI_MEMORY_DESIGN.md` | 记忆写入/读取/治理；本方案不改变记忆模型 |
| `OPS_DESIGN.md` | 部署/成本/告警；本方案新增报告/发布指标 |
| `PERF_DESIGN.md` | 性能门禁；本方案要求不劣化现有 GATE-P |
