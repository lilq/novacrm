# NovaCRM 技术架构设计（TECH_DESIGN）

| | |
|---|---|
| 文档版本 | v0.1 |
| 日期 | 2026-11-14 |
| 上游文档 | `PRD.md` v0.18、`AI_DESIGN.md` v0.2 |
| 表结构参照 | hxss-crm（`wk-crm-document/wk_crm_single库sql脚本/wk.sql` 197 表 + 各自研服务 mapper XML/DDL；调研报告见开发资料） |
| Agent 实现思想参照 | `~/dev/Github/claude-code-source-code`（吸收清单见 `AI_DESIGN.md` §14） |

---

## 1. 技术栈与总体架构

```
客户端：apps/web（React 19 + Vite + TS + shadcn/ui + TanStack Query）
        apps/mobile（跨端 APP，选型见 §9；与 web 共享 TS 逻辑层）
        同一服务端：REST /api/v1 + WebSocket（站内信/卡片实时）
服务端：Python 3.12 单体（模块化）
  api/（FastAPI 路由）  modules/（lead/customer/project/contract/approval/...）
  ai/（AI_DESIGN 的 L2–L4：registry/gateway/agents/memory/kb/eval）
  infra/（db/redis/oss/llm_gateway/event_bus/scheduler）
  worker/（ARQ 任务）  scheduler/（APScheduler 定时）
数据：PostgreSQL 16（+pgvector）· Redis · MinIO（附件/标书/工具结果落盘）· Ollama（本地模型）
部署：Docker Compose（nginx / api / worker / scheduler / postgres / redis / minio / ollama），详见 OPS_DESIGN
```

**模块化单体边界**（预留拆分线）：modules 之间只经服务接口互调；ai/ 只经 Tool Registry 调 modules；任何跨模块写走 L1 服务方法。

---

## 2. 数据模型通用约定（参照 hxss 自研风格 + 租户化）

- 主键 `id bigint`（雪花 ID，分库预留）；**每张业务表首列 `tenant_id bigint NOT NULL`**（hxss 无此字段，是 NovaCRM 最大差异）。
- 审计五件套：`creator_id/creator_name/modifier_id/modifier_name` + `gmt_create_time/gmt_modify_time`（沿 hxss 自研风格）。
- **删除一律逻辑删**：`deleted smallint DEFAULT 0`（0 正常/非 0=封存时间戳），不物理删（PRD 原则 8）；废弃基线开源 CRM"status 混合删除"语义。
- 乐观锁 `version int`；幂等键 `idempotency_key varchar(64)`（写表按需）。
- 枚举即 smallint + 代码内枚举类（沿用 hxss 风格），字典不进 DB。
- 时间线/流水：推广 crm_project 的 `*_node_record` 模式为通用 `crm_status_history`。
- **RLS**：所有业务表启用行级安全（示例）：
  ```sql
  ALTER TABLE crm_customer ENABLE ROW LEVEL SECURITY;
  CREATE POLICY tenant_isolation ON crm_customer
    USING (tenant_id = current_setting('app.tenant_id')::bigint);
  -- 跨租户白名单（集团视图/审批投影）走专用只读 DB 角色 + set_config 白名单 + 双侧审计
  ```

---

## 3. 身份与租户域

| 表 | 关键字段 | 说明 |
|---|---|---|
| sys_user | id, mobile(唯一), email, password_hash, realname, avatar, status(0待激活/1正式/2禁用/3离职), last_login_* | **统一身份**（一人一号，跨租户） |
| sys_tenant | id, name, type(1业务租户/2集团账户), status(0试用/1正式/2欠费暂停/3注销封存), plan_id, closed_at | 集团账户也是租户（type=2），不占席位 |
| sys_tenant_relation | id, group_tenant_id, biz_tenant_id | 集团↔子公司多对多关联 |
| sys_membership | id, user_id, tenant_id, status | 成员关系（一人多租户）；角色经下表 |
| sys_membership_role | id, membership_id, role_id | 租户内角色（多角色） |
| sys_role | id, tenant_id(NULL=平台侧), code, name, builtin(1内置不可删), data_scope(1本人/2本部门及以下/3全租户), permissions jsonb | 内置：租户管理员/销售经理/销售代表/投标部负责人/投标人员；集团侧：集团管理人员/集团审批人 |
| sys_dept | id, tenant_id, parent_id, name, leader_user_id, path(物化路径 /1/5/12) | 租户内组织树：子公司(根)→事业部→部门 |
| sys_group_member_scope | id, group_tenant_id, user_id, biz_tenant_id | **管辖范围**：集团成员↔子公司 M2M；未配置=全部关联租户 |
| sys_group_role | id, group_tenant_id, user_id, role_code(group_manager/group_approver) | 集团侧角色授予 |
| sys_login_log / sys_audit_log | 操作审计（who/when/what/before/after），append-only | 跨租户动作双侧落两条 |

---

## 4. 业务主线域（以项目为中枢）

> 参照映射：hxss 三套线索归一、双客户模型合并、wk_crm_business + crm_project_basic + tendering_info 融合为 crm_opportunity。以下只列**关键字段**，通用约定不再重复。

### 4.1 项目线索（合并 wk_crm_leads / wj_crm_lead / crm_hx_domestic+foreign_leads）

`crm_lead`：tenant_id, **lead_unique_code**(唯一编号,唯一索引), project_name*, source_type(1公告采集/2招标平台/3官网/4广告/5转介绍/6导入/7手工), channel_code, intent_amount numeric(18,2), owner_user_id, region(省市区 code+name), intl_continent/intl_country(国际线索), customer_id(业主，立项后回填), contact_name/mobile/telephone/email/wechat, industry, project_type, **tender_code**(招标编号,索引), **estimate_bid_date**(预计投标时间,有效性窗口依据), status(0待处理/1跟进中/2已立项/3无效), invalid_reason, last_time/last_content(冗余最后跟进), pool_time/pre_owner_user_id/receive_time(公海语义), project_id(立项后回填), deleted
`crm_lead_rule`（租户单条）：cold_days(冷却), max_hold(最大持有), recycle_days(未跟进回收)
`crm_lead_log`：lead_id, oper_type(分配/领取/退回/立项/作废), origin→target(部门/人员), hold_seconds（沿 hxss 持有时长统计）

### 4.2 客户（合并 wk_crm_customer + wj_customer 双模型）

`crm_customer`：tenant_id, **customer_code**(租户内唯一), customer_name*, social_credit_code(唯一索引,可空), enterprise_category(需方1房产/2制造/3政采…供方11部品/…), enterprise_nature(1国有/2民营/3外资/4合资), owner_user_id, deal_status/deal_time, primary_contact_id, mobile/telephone/email/website, region+address+lng/lat, pool_id/pool_time/protect_until(保护期), last_time/last_content, deleted
`crm_customer_collaborator`（**替代基线开源 CRM ro/rw longtext**）：customer_id, user_id, perm(1只读/2读写)
`crm_contact`：customer_id, name, mobile/telephone/email/post, decision_role(1决策者/2影响者/3使用者/4把关者), is_primary
`crm_customer_business_info`（1:1，沿 wj_customer_business）：经营类目/区域/年采购额/资质等级…
公海沿用基线开源方案多公海模型：`crm_pool` + `crm_pool_rule`(type/limit_day/deal_handle) + `crm_pool_relation` + 员工持有上限 `crm_pool_setting`。

### 4.3 项目/商机（主线中枢，融合三表）

`crm_opportunity`：tenant_id, **project_name***, customer_id*(业主), **tender_code**(招标编号,索引), information_code(信息备案号), stage_code(阶段模板引用), win_rate, estimate_amount numeric(18,2), estimate_bid_date, bidding_type(1公开/2邀请/3定向议标), project_sort(A~F), structure_type(1高层~7特殊), contracting_type(1~6), steel_quantity_t, contracting_mode(1自主/2联营), owner_user_id, related_contact(角色表 crm_opp_contact: opp_id, contact_id, role), tender_opening_time, is_end(1中标/2失标/3无效，NULL 进行中), end_reason, report_archived(bool——**报告归档才允许置终态**), last_time, deleted
`crm_opportunity_stage`（租户模板）：code, name(有效项目/投标中/已开标/中标/失标), rate, order_num, is_terminal, auto_from(联动：bid_request.accepted→投标中 等)
`crm_tendering_info`（1:1，平移 crm_project_tendering_info）：opp_id, tender_time, tech/commercial_finish_time, earnest_money, floor_area, steel_quantity, evaluate(A/B/C), competitor, first/second_policymaker, site_survey…
`crm_bid_ledger`（1:1 台账，平移 bid_ledger）：opp_id, bid_amount, bid_date, first/last_bid_time, quote_situation…
`crm_status_history`（通用流水，推广 money_node/status_node 模式）：obj_type, obj_id, field, old_value, new_value, effective, operator, created_at
`crm_opp_follow` + `crm_opp_follow_member`（跟进/跟进团队含提成比例，沿 wj_follow_member）

### 4.4 投标协同（行业包）

`crm_bid_request`（投标申请单，状态机对齐 PRD 5.10）：opp_id*, requester_id, tender_dept_head_id, assignees(jsonb: [{user_id, lead}], ), required_time(要求递交时间), status(0待受理/1制作中/2已提交审定/3已同步CRM/4已递交/5已开标/6中标/7失标/8报告归档/20已拒绝), collision_status(0无/1待仲裁/2已裁决)
`crm_bid_doc_section`：request_id, section_type(1商务/2资信/3技术), content(richtext/url), version, status(草稿/已审), citations jsonb（AI 起草引用）
`crm_quote`：opp_id, request_id, amount, version, status(0草稿/1待审定/2已审定/3已同步), reviewer_id, reviewed_at —— **审定通过才对销售可见**（列表接口过滤）
`crm_bid_member`：request_id, user_id, role(1牵头/2成员)
`crm_win_loss_report`：opp_id, type(1中标/2失标), sections jsonb（报价水平/资质匹配/技术方案/竞对对比/原因…）, status(0草稿(AI起草)/1已确认/2已归档), ai_citations jsonb；归档 → 回写 opp.is_end
`crm_tender_doc`（招标文件/标书附件）：request_id, file_id, type(招标文件/标书版本/证明材料)
`crm_qualify`（资质库，沿 hxss company_qualify/person_qualify）：tenant_id, qtype(1公司/2人员), name, position, cert_type/level, issuer, expired_at(**到期预警 60/30 天**), file_id, status
`crm_performance`（业绩库，沿 history_perform）：tenant_id, project_name, customer_name, contract_amount, area/height/span, sign_date, complete_date, role(总包/分包), proof_file_ids jsonb, awards jsonb
`crm_tech_doc`（技术库）：tenant_id, category_path(分类树), title, file_id, content_tsvector（全文检索）
`crm_bid_template`（模板库）：tenant_id, name, section_type, file_id, latest_version

### 4.5 合同与回款（沿基线开源 CRM，project 必填）

`crm_contract`：opp_id*(必填), customer_id*, name, contract_num(编号规则 wk_crm_number_setting 平移), money, sign_date, start/end_time, check_status(0待审/1通过/2拒绝/3审核中/4撤回/5未提交/6草稿/8作废), approval_instance_id, received/unreceived_money(冗余), payment_type, deleted
`crm_receivables_plan`：contract_id, period_no, money, return_date, remind_days, status
`crm_receivables`：contract_id, plan_id, money, return_time/type, check_status, approval_instance_id
`crm_invoice`：contract_id, invoice_apply_number, money, title/tax_number, status

### 4.6 拜访/任务/目标绩效

`crm_visit`（计划/签到/记录，沿 wk_crm_clock_in+wj_visit_plan）：customer_id, plan_time, visit_type, sign_lat/lng/sign_time, sign_photo_file, record_content, score
`crm_location_track`（轨迹，PRD 5.5）：tenant_id, user_id, track_date, lat/lng, speed, source(app_gps), collected_at —— **分区表（按月）+ 90 天到期清理作业（scheduler）**；轨迹查看按数据权限；实时位置看板默认关（租户配置）
`crm_task`：title, owner_user_id, deadline, related(obj_type+obj_id), status(0待办/1完成/2逾期), complete_note
`perf_target`：tenant_id(NULL=集团账户), owner_type(集团/公司/事业部/部门/个人), owner_id, period, dimension(1合同额/2回款额/3立项数), amount, parent_target_id(分解链), status
`perf_assessment` / `perf_assessment_item`：周期考核表（自评+经理评）

### 4.7 自定义字段（照抄基线开源方案 EAV 四件套）

`crm_field`（label=模块, type 21 种, options, field_type）+ `crm_{label}_data`(field_id, name, value, **batch_id**) + `crm_field_sort` + `crm_role_field`(auth_level 1/2/3)。batch_id 软关联机制整体保留（附件表同理：`sys_file.batch_id`）。

### 4.8 时间线

`crm_activity`（基线开源方案单表多态照抄）：activity_type(1线索~12邮件), activity_type_id, type/category, content, related_ids jsonb, next_time, lng/lat；`crm_action_record`（字段变更）/`crm_action_owner_record`（负责人变更）。

### 4.9 外部采集（PRD 5.9）

`collection_source`：tenant_id, name, stype(rss/page/api), url, fetch_cron, parse_config jsonb(选择器/API参数), clean_rule jsonb(金额阈值/关键词过滤), extract_template_id, target(公海|指定负责人), enabled
`collection_fetch_log`：source_id, fetch_at, items_new, items_dup, items_failed, status, error
`collection_item`：source_id, raw_uri, title_fingerprint(去重指纹), raw_payload jsonb, extract_result jsonb(名称/类型/金额/地区/阶段+置信度), status(0待处理/1已入池/2待人工复核/3丢弃), lead_id(入池后回填)
`collection_review`：item_id, reviewer_id, action(通过/丢弃/修正), note
—— 幂等：uri+标题指纹唯一索引；低置信度(<0.8)进复核队列，复核通过才建线索（lead.source_type=公告采集）。

---

## 5. 审批流引擎（替代基线开源 CRM三表，语义兼容 + 跨租户）

```sql
approval_flow(id, tenant_id, biz_type, name, status, version)
approval_flow_node(id, flow_id, seq, node_type,     -- dept_manager|users_or|users_and|level_up|group_approval
  resolver jsonb,       -- {org_up_level} 或 {group_role, match_scope: managed|all|fixed, fixed_users:[]}
  condition jsonb,      -- {field:'amount', op:'>=', value:100000}
  approver_scope jsonb) -- 本节点可见字段白名单（投影）
approval_instance(id, tenant_id,          -- ★归属发起租户
  flow_id, biz_type, biz_id, submitter_id,
  status(0进行中/1通过/2拒绝/3撤回), current_seq, base_version, created_at)
approval_task(id, instance_id, node_id, seq,
  approver_user_id, approver_tenant_id, -- 集团节点时=集团账户租户
  status(0待办/1同意/2拒绝/3转交), comment, decided_at)
approval_log(instance_id, action, actor, detail, created_at)
```

- **解析器接口**（PRD 5.4 架构无关协议）：`resolve(node, instance) -> [approver]`；两个实现：`OrgTreeResolver`（本租户组织树向上）与 `GroupApprovalResolver`（集团审批组：按管辖范围匹配/角色全员/指定人员三策略，PRD §5.4）。换解析器 = 新增 1 个类。
- **跨租户参与**：集团审批人以 `approval_instance` 只读投影视图（按 approver_scope 白名单出列）+ 写 `approval_task`；单据数据与审批记录归属发起租户；集团账户侧同步写 `sys_audit_log`（双侧留痕）。
- **在途规则**：已解析节点的 approver 集合在实例创建时快照固化；后续未解析节点按最新配置解析。
- **兜底**：解析结果为空 → 升级节点（租户管理员/集团管理员人工指派）+ 超时提醒。
- 业务表只挂 `approval_instance_id + check_status` 两字段（沿基线开源 CRM模式）；holdsBack：商机存在未决 `approval_instance` 时禁止阶段推进（代码校验）。

---

## 6. AI 与协作域（与 AI_DESIGN 对齐）

| 表 | 关键字段 |
|---|---|
| agent_runs | id, tenant_id, agent_id, skill, task_id, trigger, status(0运行/1成功/2失败/3打回/4挂起), turns, tool_calls jsonb, tokens_in/out, cost, model, latency_ms, error, trace_id, created_at |
| llm_calls | run_id, route, model, tokens_in/out, cost, latency, status |
| tool_call_log | run_id, tool, effect, on_behalf(用户), input_digest, result_digest, before/after jsonb, decided_by(人审时), created_at |
| domain_events | id, tenant_id, event_type, actor, payload_ref jsonb, occurred_at, dispatched |
| trigger_rule | tenant_id, event_type, agent_id, skill, enabled, filter jsonb, schedule |
| plan | id, tenant_id, agent_id, on_behalf, op, target_type, target_id, diff jsonb, reason, status(pending/accepted/modified/rejected/expired/stale/superseded), base_version, expires_at |
| card | id, tenant_id, agent_id, card_type(评估/建议/草稿/预警/情报), target_type/target_id, content jsonb, citations jsonb, status(running/pending/accepted/dismissed/failed/superseded), expires_at |
| collision_request | tenant_id, project_name, tender_code, requester_tenant_id, target_tenant_id, status(0待仲裁/1允许并存/2不予新建), arbiter_id, decision_note |
| agent_memory | tenant_id, agent_id, scope_type, scope_id, key, value_text, embedding vector(1024), confidence, source_run_id, updated_at |
| kb_source / kb_doc / kb_chunk(embedding+tsv) / kb_qa_log | 知识中心（AI_DESIGN §7） |
| notification | id, tenant_id, user_id, type, title, payload jsonb, source_tenant_id, read_at, created_at（channel 预留列） |
| agent_quota | tenant_id, period, token_limit, token_used, status（联动 OPS 计费） |

---

## 7. API 规范

- 前缀 `/api/v1`；**租户上下文**：`Authorization: Bearer <JWT>`（sub=user_id, memberships=[{tenant_id, roles}]）+ `X-Tenant-Id` 头（必须是 membership 之一；缺失用默认租户）。服务端每请求 `set_config('app.tenant_id', …)` 供 RLS。
- 资源命名：`/leads /customers /opportunities /contracts /approvals /tasks /cards /kb …`；筛选 `?scene=`（沿基线开源 CRM场景语义）；分页 `page/page_size`，响应 `{code, data, total}`；错误码 `code` 字符串（如 `APPROVAL.STALE`、`QUOTA.EXHAUSTED`、`PERM.DENIED`+reason——**拒绝必须带 reason 回给调用方/模型**）。
- 写接口幂等：`X-Idempotency-Key` 头。
- WebSocket 事件（`/ws`，按 membership 推送）：`card.pending`、`approval.todo`、`notification.new`、`lead.assigned`、`quota.warning`；事件带 `source_tenant_id`（跨租户标注）。
- MCP Server（P2）：CRM 只读工具优先暴露（search_customers/get_project/stats_query），经同一权限层。

---

## 8. 跨租户两通道实现要点

1. **集团视图（只读聚合）**：集团侧查询走专用只读 DB 角色；应用层把 `app.tenant_id` 设为租户集合白名单（`set_config('app.tenant_ids', '1,2,3')` + RLS 策略 `tenant_id = ANY (...)`）；**每次请求强制写跨租户审计**（who/tenants/scope）；导出必审计。
2. **跨租户审批投影**：`approval_instance` 只读投影 API（按 `approver_scope` 白名单出列 + 附件禁下载默认值）；集团审批人写 `approval_task` 的权限校验 = `sys_group_role` + `sys_group_member_scope` 包含发起租户。

---

## 9. 双端方案（APP 为主场，双端 1:1）

- **Monorepo**：pnpm + Turborepo；`apps/web`（React 19 + Vite + shadcn/ui + TanStack Query + Zustand）、`apps/mobile`、`packages/api-client`（OpenAPI 生成）、`packages/shared`（类型/常量/业务规则）。
- **APP 选型建议**：**React Native（首选）**——与 web 同为 React/TS，API client/hooks/业务规则可直接共享（1:1 双端工作量的关键杠杆），生态成熟；备选 Flutter（性能好但逻辑层重写）；不推荐 uni-app（Vue 系，与 React 栈割裂）。技术 spike 在波次 1 首两周完成并回填本文档。
- 设备能力：定位（高德 SDK）、签到、拍照/语音、推送（APNs + 安卓厂商通道 via 统一推送服务）。
- 移动 H5 不做交付端（PRD §6）。

---

## 10. hxss 数据迁移映射（种子/存量）

| hxss 来源 | → NovaCRM |
|---|---|
| wk_crm_customer + wj_customer（双模型） | crm_customer（wj 骨架 + 基线开源方案运营字段；ro/rw → collaborator 表） |
| wk_crm_leads + wj_crm_lead + crm_hx_domestic/foreign_leads | crm_lead（channel 区分来源；国内外用 region/intl 字段） |
| wk_crm_business + crm_project_basic + crm_project_tendering_info | crm_opportunity + crm_tendering_info（一等字段按 §4.3） |
| crm_project_bid_ledger / collection_record / follow_record | crm_bid_ledger / crm_receivables* / crm_opp_follow |
| wk_crm_examine/step/record + crm_project_examine_log | approval_flow/node/instance/task（历史记录只迁 instance+log 归档） |
| wk_crm_field + *_data + sort + role_field | 同名四件套（batch_id 保留） |
| project_new*/tech_library_*/history_perform/qualify（groupId 隔离） | 行业包表 + 统一补 tenant_id/deleted/gmt 列 |
| wk_admin_user/dept/role | sys_user/sys_dept/sys_role（加 membership 拆分） |

迁移脚本独立仓 `tools/migration/`，双写校验（行数/金额汇总对账）。

---

## 11. 开放问题

| # | 问题 |
|---|---|
| 1 | React Native spike（波次 1 前两周）：导航/定位/推送/表单性能验证 |
| 2 | 集团视图聚合查询性能（百租户级）：物化视图触发阈值 |
| 3 | 雪花 ID vs 序列：多写迁移场景最终确认 |
| 4 | Elasticsearch 引入时点（全文检索 PG FTS 不够时） |
| 5 | crm_field EAV 与 ES 同步策略（沿基线开源 CRM bi 机制简化版） |
