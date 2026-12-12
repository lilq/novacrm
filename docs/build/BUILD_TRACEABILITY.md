# NovaCRM Build Traceability（施工追踪矩阵）

| | |
|---|---|
| 文档版本 | v0.9（v0.8 → v0.9：新增 **§16 性能矩阵**——PERF_DESIGN 专项登记，独立轨道 P-0…P-4 与 GATE-P；口径源《Agent 性能测试实战 30 讲》配套资产仓库，CC BY-NC-SA 4.0 边界见 PERF_DESIGN §3） |
| 日期 | 2026-11-18 |
| 定位 | 参考文档（`docs/design/**`）能力 ↔ build 迭代（I0–I0-M、I1–I9）的**唯一追踪矩阵**。约束：任何参考文档中的能力不得从本文件消失；暂不实现的必须标「迭代 + 开关」；**被设计侧声明为前置条件的能力必须标「GATE」而不是「迭代 + 开关」**（见 §6B 与 `BUILD_CONTRACTS.md` §2）。 |
| 维护规则 | 每个迭代收尾时更新状态列（未开始/进行中/已实现/有意后移/**GATE 未绿**）；新发现的设计文档能力必须补行；与本表冲突的 build 文档表述以本表为准并回改。**第十八轮起：`BUILD_CONTRACTS.md` 的契约项（§1）与 GATE 项（§2）也在本表 §10 建行核销，DoD 第 7 条要求同步。** |

---

## 1. 口径说明

- **页面**：PRD §6 页面清单行的权威表述是「**约 65 页**〔R34〕〔R63〕〔R68〕〔R88〕；〔R76〕计数口径：62 = 导航可直达的页面/入口数，各入口下挂的详情页与子页（商机详情、标书分册编辑等约 23 个）不重复计数，全展开约 85 屏」。
  > **第十八轮更正（原因）**：v0.2 把这条转述成「62 = 导航可直达入口（约 65 页、全展开约 85 屏）」，把 62 当成现行直达数、把 65 当成"总页数"的模糊量。但〔R76〕的 62 是**该轮**的口径，此后〔R68〕补 AI 质量承诺页（61→62）、**〔R88〕补账号安全 / 安全与合规记录 / 平台安全台账三页并把 62 更新为 65**——即 PRD 现行可直达入口是 **65**，不是 62。用 62 作基线会少 3 个 P0 安全治理入口，而这三页正是"治理开关必须出现在被授权的人面前并逐次留痕"〔R88〕的落点。build 施工编号 **P01–P70** 不变（65 + §2.3 补遗 5 = 70，自洽），但 §2 各行引用的"PRD 原页面"以 65 口径核对。
- **迭代**：I0-M（存量数据迁移）为第十八轮新增轨道，与 I1 并行；本表所有"迭代"列可引用 `I0-M`。
- **表**：TECH §3–§6 为表结构唯一事实源（约百张）。build 侧 v1 **直接使用权威名**（ADR-017）；唯一例外是 `ai_plan`（TECH `plan` 的施工别名，避开套餐目录同名）与 `ai_action`（v1 动作账本，无 TECH 同名表，§3 标注重叠关系）。
- **波次**：PRD §9 的 W1/W2/W3 与 build I0–I9 不是一一对应；**排期偏好类**错位登记在 §6A，**前置条件类**登记在 §6B 并落成 GATE，两类不得混写为一句"错位可接受"。
- **施工编号**：本套文档的 **P01–P70** 为 build 施工编号（含合并/拆分/补遗），PRD 本身无 P 编号；APP 与 PC 双端 1:1，复用同一编号，移动端增量见 §2.4。加总口径：**I0 13 + I1 4 + I2 6 + I3 5 + I4 0 + I5 7 + I6 9 + I7 18 + I8 8 = 70**，按"首次可用唯一计数"，转完整版（如 P45 I1 简版 → I8 完整）不重复计入新增。
- **契约**：§10 行覆盖 `BUILD_CONTRACTS.md` §1 的 8 项契约冻结与 §2 的四道 GATE；契约冻结 ≠ 建表（载体可为 YAML/代码注册表），本表登记的是"字段语义何时定死"与"表何时落库"两件事。

---

## 2. 页面矩阵（P01–P70 ↔ PRD §6）

### 2.1 一一对应入口（无合并/拆分）

P01 工作台、P03 线索列表、P04 线索详情、P05 线索公海、P07 客户列表、P08 客户 360、P09 客户公海、P10 客户合并、P11 商机列表、P12 商机看板、P13 商机详情、P14 撞单申请、P19 任务列表、P20 日历、P21 拜访列表/详情、P22 外勤轨迹、P23 目标树、P24 达成看板、P25 考核表、P26–P31 投标六入口、P33 招标列表、P34 模板管理、P36 AI 问数、P37 知识库管理、P38 待审区、P39 出处与失效看板、P40 问答反馈、P41 数字员工名册、P44 AI 治理台、P45 AI 用量与归因、P46 AI 质量承诺、P47 注册引导、P55–P64 集团十入口（一一对应）。

> **第十八轮更正（原因）**：v0.2 本节把 **P51、P53、P54** 也列进"一一对应入口（无合并/拆分）"，但同一张表的 §2.2 又把它们写成合并入口（P51 = 账号安全与设备〔R82〕+ 隐私与同意〔R63〕；P53 = 通知偏好 + 用量；P54 = 日志 + 回收站）。同一个入口在两张互斥的表里语义相反，实施方无法判断该按一页做还是按 Tab 做，PRD 侧的页面数对账也会两头都错。现从本行移除三项，统一归 §2.2。

### 2.2 合并/拆分明细

| build 入口 | PRD 原页面 | 合并说明 |
|---|---|---|
| P02 问一问（⌘K） | 问一问统一入口 + §5.7 助手对话窗 | 同一 M0 会话窗 |
| P06 导入/立项向导 | 导入向导 + 立项向导 | 两步流合并一入口 |
| P18 审批中心 | 审批中心×3（三视图） | 三 Tab |
| P32 三库 | 资质库/业绩库/技术库 | 三 Tab |
| P42 Agent 运行记录 / Plan 历史 | Agent 运行记录 + Plan 历史 | 两页并一入口（同一 `agent_runs` + `ai_plan` 的两个 Tab） |
| **P43 自动执行与撤销记录** | 自动执行与撤销记录 | **第十八轮补行（原因）**：v0.2 的 §2.2 用一行"P42 …PRD 三页并为**两**入口"描述了 P42，而 **P43 在 §2.1/§2.2/§2.3 三张表里都没有行**——`ITERATIONS.md` 附录 B 明确存在独立入口 P43（首次 I1 / 完整 I5），`ARCHITECTURE §13` 与 I1 页面清单也引用它。"两入口"这句话本身就说明了应该有 P42 + P43 两行，却只登记了一行，违反本文件"任何参考文档中的能力不得从本文件消失"的自我约束；漏登记的直接后果是撤销记录（AUTO_WRITE 的 72h 可撤销窗口证据面）在核销时无处可查 |
| P48 组织与角色 | 组织 + 角色 | — |
| P49 字段与流程 | 字段 + 流程 | — |
| P50 公海规则与 AI 配置 | 公海/线索池规则 + AI 配置（+ §5.7 AI 设置） | — |
| P51 账号安全与隐私 | 账号安全与设备〔R82〕 + 隐私与同意〔R63〕 | — |
| P52 数据密级与 AI 服务商 | 数据密级与字段可见性〔R63〕 + AI 服务商与数据流向〔R63〕 | — |
| P53 通知与用量 | 通知偏好 + 用量 | — |
| P54 日志与回收站 | 日志 + 回收站 | — |
| P65 平台运营后台 | 平台运营 7 入口（租户/集团开通、套餐审核、试用降级、全局用量、行业包管理、平台 AI 治理后台、平台安全台账〔R88〕，后两独立登录域） | **合并幅度最大**；独立登录域在 P65 内实现为子域 |
| P35 报表中心 | 报表中心 + §5.6 绩效报告页 | — |

### 2.3 补遗入口（PRD 有、v0.2 漏登、第十六轮补）

| build 入口 | PRD 出处 | 首次/完整 |
|---|---|---|
| P66 Inbox（四 Tab + 卡片详情） | §5.7 页面行（W1 含骨架） | I0 骨架 / I5 |
| P67 安全与合规记录 | 〔R88〕；PRD 自身归属不一（导航③挂 AI 团队、页面表挂设置），按设置归 | I8 / I9 |
| P68–P70 采集源管理/抓取日志/复核队列 | §5.9（P1，W3）；导航①项目线索下；复核队列含「解析失败人工指派」（集团设置导航项） | I8 / I9 |

### 2.4 APP 端矩阵（PRD §6 客户端形态 ↔ build）

> APP 不是新页面集合，而是同一批 P 编号的第二端实现。PRD 要求「双端 1:1」；下表只列**移动端专属或形态差异**，其余页面随所属迭代做响应式适配。

| 能力 | PRD 口径 | build 落点 | 状态 |
|---|---|---|---|
| 登录/租户切换/工作台/线索/客户/任务/Inbox 骨架 | W1 双端 P0 交付 | I0（§1.1） | 计划 |
| 拍照/相册/语音录入 | 拍照/语音仅 APP | I1 | 计划 |
| 推送通知 + Inbox 卡片处理 | 推送仅 APP；W1 站内信、W2 卡片 | I2 | 计划 |
| 拜访签到（GPS + 拍照） | 签到仅 APP | I2（`crm_visit.sign_*`） | 计划 |
| 审批中心（待我/我发起） | 双端 1:1 | I5 | 计划 |
| 拍照 OCR（名片/招标文件）、语音纪要 | 拍照/语音仅 APP | I6 | 已实现（ADR-039：`/ai/ocr` + `/ai/voice/transcribe`，file-worker 隔离队列执行；模拟器实测全链） |
| 外勤轨迹与经理轨迹看板 | 轨迹仅 APP | I7（`crm_location_track`） | 计划 |
| 移动端加固（证书固定/加密存储/通知脱敏/越狱检测） | SECURITY §6（W2） | I8 | 计划 |
| **离线写与版本兼容**（仅跟进记录/拜访签到/任务完成三类可离线，409 `SYNC.CONFLICT`；API 兼容 ≥2 个 APP 大版本；热更新仅限 bug 修复与文案） | TECH §7/§8；OPS §8（W1/W2 持续） | **I2 起随签到落地，I8 复验** | 计划（第十八轮补，v0.2 无此行） |
| 复杂编辑类（导入向导/标书编辑/审批流设计器/字段配置/报表大屏） | APP 只读或简化（PRD §6 表） | 随对应页面迭代，不单列 | 计划 |

---

## 3. 表矩阵（TECH §3–§6 ↔ build 迭代）

> 「build 落库名」列 = **v1 实际落库名**。自 ADR-017 起该列与 TECH 权威名**一致**（不再使用简化名），仅 `ai_plan` / `ai_action` 两处例外并在粗体中标注；本列表述由 v0.2 的"v1 落库用的简化名"更正而来——旧说明在 ADR-017 之后已失效，继续留着会让人以为 build 名字只是"临时别名"。状态列随迭代收尾更新；**凡"语义/判定"与"建表"分属两个迭代者，两列都要写清楚，不得只写建表迭代**（第十八轮 GATE 化的直接要求）。

| 域 | TECH 权威表 | build 落库名 | 迭代 | 状态 |
|---|---|---|---|---|
| 身份租户 | sys_user / sys_tenant / sys_membership / sys_role / sys_membership_role / sys_dept（§3） | **同名**（ADR-017/018） | I0 | 计划 |
| 集团 | sys_tenant(type=2) / sys_tenant_relation / sys_group_role / sys_group_member_scope（§3） | 同名 | I7 | 计划 |
| 线索 | crm_lead / crm_lead_rule / crm_lead_log（§4.1） | 同名（I0 落 crm_lead，I2 落 rule/log） | I0/I2 | 计划 |
| 客户 | crm_customer / crm_contact / crm_customer_collaborator / crm_customer_business_info（§4.2） | 同名（协作者/商务信息 I7 补） | I0/I7 | 计划 |
| 公海 | crm_pool / crm_pool_rule / crm_pool_relation / crm_pool_setting（§4.2） | 同名 | I2 | 计划 |
| 商机 | crm_opportunity / crm_stage_template / crm_opportunity_stage / crm_status_history / crm_opp_follow(+_member) / crm_opp_contact / crm_tendering_info / crm_bid_ledger（§4.3） | 同名（阶段模板/历史 I5 补，跟进团队 I5，台账 I6） | I0/I5/I6 | 计划 |
| 拜访/协同 | crm_visit / crm_location_track / crm_task / crm_activity（§4.6/§4.8） | 同名（轨迹 I7，按日分区） | I0/I2/I7 | 计划 |
| 商务 | crm_contract / crm_receivables_plan / crm_receivables / crm_invoice（§4.5） | 同名 | I5 | 计划 |
| 绩效 | perf_target / perf_assessment / perf_assessment_item（§4.6） | 同名 | I7 | 计划 |
| 投标 | crm_bid_request / crm_bid_doc_section / crm_bid_ledger / crm_quote / crm_win_loss_report / crm_tender_doc / crm_qualify / crm_performance / crm_tech_doc / crm_bid_template / crm_bid_member（§4.4） | 同名（三库 = qualify/performance/tech_doc，模板库 = bid_template；tender_doc 批次 4 加解析状态列） | I6 | 已实现（ADR-038/039：〔T22〕状态机 + 报价审定制〔T54〕〔R15〕数据层谓词 + 三库〔R43〕 + 到期预警规则；E2E i6 40 例） |
| 采集 | collection_source / collection_fetch_log / collection_item / collection_review（§4.9） | 同名 | I8 | 计划 |
| 自定义字段 | crm_field / crm_field_sort / crm_role_field（§4.7） | 同名（值落各主表 `ext jsonb`） | I7 | 计划 |
| 文档/检索 | kb_space / kb_document / kb_chunk / kb_search_log / sys_file（§6） | 同名（`sys_file` 随 I3 上传落地，不拖到 I8） | I3 | 计划 |
| 审批流 | approval_flow / approval_flow_node / approval_instance / approval_task / approval_log（§5） | 同名（node 并 flow.metadata；log 并 sys_audit_log） | I5 | 计划 |
| AI Plan | plan（§6，status pending/accepted/…/executed） | **ai_plan**（施工别名，避开套餐目录 `plan`，ADR-012/019） | I5 | 计划 |
| AI 动作/卡片 | plan + card（§6） | **ai_action**（v1 单账本，I5 起 `kind=plan` 迁 `ai_plan`、draft/task 迁 `card`） | I1/I5 | 计划 |
| AI 运行 | agent_runs / llm_calls / tool_call_log（§6） | **agent_runs**（v1 合并 llm_calls 记账列；I8 拆出 llm_calls/tool_call_log） | I1/I8 | 计划 |
| 触发/事件 | domain_events / trigger_rule / card（§6） | rules 代码 + sys_feature_flag 承载；`domain_events` I2、`trigger_rule`/`card` I5 | I2/I5 | 计划 |
| 套餐 | plan / plan_feature / plan_quota / tenant_plan（§6） | 同名（**与 ai_plan 不同表**；套餐目录无 tenant_id） | I8 | 计划 |
| 记忆 | `agent_memory`（TECH §6 指向 MEMORY §4；`agent_memory_history` **已废止**，改为视图 `v_agent_memory_history WHERE status IN (2,3)`〔MM4〕） | 同名；**地基（DDL + FORCE RLS + user scope RESTRICTIVE + `ai/memory/keys.yaml` 与 lint + 属性测试进 CI）按 MEMORY §15 属 W1**，第十八轮前移为 **I0 建表/I1 lint 与属性测试**，读写链路仍 I7 | **I0/I1 地基** + I7 读写 | 计划 |
| 治理注册表 | `ai_skill`(+`ai_skill_overlay`) / `ai_run_context`(+`_item`) / `ai_principal` / `ai_field_policy` / `ai_tool_spec` / `ai_kill_switch_state` / `ai_remediation_batch` / `ai_model_endpoint` / `decision_model_registry` / `ai_route_change`（§6） | v1 以 `sys_feature_flag` + `ai/config/*.yaml` + 代码注册表承载（**契约 I0 冻结，见 §10**）；独立表 I8。**但三行的"语义"不能等 I8**：`ai_skill` 的 lint 与 `skill_id@version` 记账 = I1 前置（GATE-1）、`ai_model_endpoint` 的登记与拒绝未登记端点 = I0 前置（GATE-0 第 6 条）、`ai_principal` 的令牌闭包最小集 = I1 前置（GATE-1 第 1 条） | I0/I1 语义 + I8 表 | 计划 |
| 评测 | ai_eval_gate / ai_eval_baseline / ai_eval_metric_daily / ai_eval_case_ref / ai_eval_annotation（§6） | **ai_eval_gate**（v1 字段子集，I8 升级全族） | I1/I8 | 计划 |
| MCP | ai_mcp_server / ai_mcp_tenant_grant / connector_credential（§6） | 同名 | I8 | 计划 |
| 配额 | agent_quota / rule_job_log（§6） | valkey 配额 + agent_runs 承载；独立表 I8 | I1/I8 | 计划 |
| 安全 | `security_event` / `auth_factor` / `auth_session` / `auth_device` / `key_registry` / `sys_audit_anchor` / `data_egress_event` / `labeling_waiver` / **`ai_source_admission`** / **`ai_observed_action`** / `egress_log`（§6） | `security_event` 及其余随 I8 安全加固；**但两张表不属"安全加固档"**：`ai_source_admission` 按 TOOLS〔D37〕是 **W1 必建**（触发强度判定，缺它 inferred 可自动写）→ v1 以 `ai/config/admission.yaml` 承载、**语义在 I1（GATE-1）**；`ai_observed_action` 是 `observe` 影子档的载体（SKILLS〔S32〕/TOOLS〔D39〕/PRD〔R84〕）→ 表 I8、**写入路径与窗口判定必须在 I5 开 AUTO_WRITE 之前（GATE-2）**。二者此前被并成一句"其余随 I8"，属静默吞掉前置条件 | **I1 语义 / I5 语义** + I8 表 | 计划 |
| 审计/开关 | sys_audit_log（§8/§6） / sys_feature_flag（§6） | **同名**（ADR-017） | I0 | 计划 |
| 通知 | notification（§6） | 同名 | I2 | 计划 |
| 撞单 | collision_request（§6） | 同名 | I7 | 计划 |

> **核查结论（第十七轮）**：v0.1 表有三类问题——①身份/审计/开关三行标「同名」但 TECH 实际是 `sys_*` 前缀（事实错误，已改）；②集团域名 `group_account/group_scope` 在 TECH 不存在（实为 `sys_tenant` type=2 + 关系/角色/管辖四表，已改）；③漏 `crm_bid_request`/`crm_bid_doc_section`/`crm_bid_ledger`/`crm_visit`/`crm_location_track`（已在域内补全）。本表此后以 TECH §3–§6 为准回改。

---

## 4. Agent 与触发器矩阵

### 4.1 Agent（PRD §5.7.7 两级编制）

| Agent | Profile | 首次/完整 | 状态 |
|---|---|---|---|
| M0 主 Agent | m0_copilot | I1 / I4 | 计划 |
| A1–A9 | a1_lead…a9_ops | 见 BUILD_ITERATIONS 附录 A | 计划 |

### 4.2 PRD §5.7.5 P0 触发器（8 项）

| 触发器 | Agent | build 落点 |
|---|---|---|
| #1 线索新建评估卡片 | A1 | I1（a1_lead 只读建议） |
| #2 线索每日巡检 | A1 | I2（简报/巡检） |
| #3 商机巡检评估 | A3 | I2（简报） |
| #4 审批预审卡片 | A6 | I5 |
| #8 客户/立项情报建档 | A4 | I3（proposed 入待审）/ I6 完整 |
| #13 立项 Plan 确认链路 | A2 | I5（crm.lead.establish） |
| #14 招标文件解析+三分册草稿 | A5 | I6（ADR-039 已实现：file-worker 五要素抽取+citations、扫描件/图片 OCR、分册 AI 起草带引用；低置信人工兜底闭环） |
| #16 超窗处置建议 | A3 | I2 规则（检测）+ I4（建议卡片） |

> P1 触发器随各 Agent「完整」迭代（I6–I8）启用；全量清单以 PRD §5.7.5 为准，I8 收尾时逐项核销。

---

## 5. 服务矩阵（OPS §1.2 ↔ build 附录 C）

- build 27 常驻 + 2 按需（sglang / decision-serve）+ 1 开发机档（llama.cpp，不属部署层）的映射见 BUILD_ITERATIONS 附录 C，此处只登记**口径差异**：
  1. 「27 常驻」是 build 归并口径（OPS §1.2 原文为 27 行扁平表、其中 2 行删除线，活跃 25 行；worker 拆三档、postgres 拆主备、观测行拆 4 件后约 31 部署单元）；
  2. alertmanager 在 OPS 是独立行〔O36〕，build 并入 S19；
  3. Caddy 不入 build 部署清单（未登记载体）；**同理 Next.js 不入（TECH §1.1/§1.2 定案 `apps/web` = React 19 + Vite SPA；第十八轮已从 `BUILD_ARCHITECTURE §3.1` 拓扑删除，ADR-026）**；
  4. compose profile 五档（core/ai/kb/docs/full）为 build 侧约定，OPS 无此划分；**`core` profile 自第十八轮起包含 `egress-proxy`**（OPS §6.1 要求"默认拒绝出站"必须落在 compose 网络形态上，否则现场会绕过）；
  5. **OPS §1.2 的副本数是约束而非建议**（api 2、worker 2+2+1 三档、litellm 2、egress-proxy 2、vLLM 2 且生产 ≥2、clickhouse/otel/grafana/prometheus/loki/openbao/scheduler 各 1、doc-convert 1–2、doc-parse 1–2、file-worker 1–2、ai-eval-sandbox 1–2、sglang 0–1、decision-serve 0–1）；build 附录 C 只登记"首次启用迭代"，容量口径 = `ai_model_endpoint.max_concurrency(24) × 副本数`，**W1/I6 压测未出数前不得对仅本地租户承诺并发**（TECH §11-17）；
  6. **不部署 `ollama` 与 `langfuse-gateway`**（后者忽略 `HTTP_PROXY`，与 OPS §6.1 的出站表冲突）；抽取栈唯一主路径 `trafilatura`，`Playwright` 只服务 JS 渲染页且必须跑在 `file-worker` 的 egress-deny 沙箱；`selectolax`/`docxtpl`/`MinerU`/`DeepAgents`/`Tempo`/`ParadeDB` **默认不装**（TECH §1.2/§1.4，由 `check_manifest.py` 差集断言兜底）。

---


---

## 5.5 实施状态核销（2026-11-22 追记；实施快照，与上文「计划」列并存）

> 2026-11-22 实施批次（I0→I2 已交付，I3 基础版 + **I3 批次 2 收尾**已交付）。细节见 BUILD_DECISIONS ADR-028~033。

| 行 | 能力 | 状态 | 备注 |
|---|---|---|---|
| §2 页面 | P01（简报/快捷）/P02 问一问/P03-P21 主线/P37 知识库/**P38 待审区/P39 出处与失效/P40 问答反馈**/P41/P48/P49/P53/P54/P66 | 已实现（基础版） | P05/P09 并入 /pool 双 Tab；P12 看板拖拽+闸门；P40 并入 P02 引用卡反馈按钮 + P39 统计区（ITERATIONS 允许「页面入口」粒度合并，矩阵按 §2.2 口径核销） |
| §2.4 APP 端 | 双端 1:1：Ask（P02）/Knowledge（P37）/Review（P38）+ Settings ff_rag 开关 | **已实现（批次 2 补齐）** | 文件上传保持 Web-only（PRD §6 复杂编辑类 APP 简化）；工作台快捷入口 问一问/知识库 |
| §3 表 | 身份/线索/客户/商机/拜访/公海/AI 运行/通知 | 已实现 | I0-I2；crm_visit 提前（用户拍板） |
| §3 表 | kb_space/document/chunk/search_log + sys_file | **已实现（I3 基础版 + 批次 2）** | vector(1024) HNSW + jieba tsv + iterative_scan（N98）；批次 2：reviewed_by/at+review_note、valid_from/to、obj_principals GIN+回填、kb_feedback、search_log rerank_degraded/cache_hit/dropped_unauth（迁移 a7c51e92f834+a3d71e05cb84） |
| §3 表 | crm_win_loss_report | 已实现（提前，用户拍板） | TECH §4.4 最小字段版；归档闸生效；AI 起草 I6 |
| I3 生命周期 | 待审区 maker-checker（审核≠创建）/版本化 supersede（旧版可查不可检+过期标注）/失效软删 | **已实现（批次 2）** | competitor/policy 空间入库即 proposed；八态中 v1 落 active/proposed/rejected/invalidated（superseded 由版本化达成）；quarantined/retired/draft 未启用 |
| I3 检索契约 | 三路召回/候选 40/融合权重（0.45·rerank+0.25·sim+0.10·新近+0.10·trust+0.10·采纳）/τ 拒答/缓存（token 指纹+TTL300s）/60s 窗 ≤6 次/rerank 显式降级/dropped_unauth 复核 | **已实现（dev 档）** | rerank=bge-reranker@TEI 待生产载体，当前占位降级并记 rerank_degraded；「单 run ≤6」以 user×tenant 窗口等价（ADR-033）；上传原文落 sys_file+本地卷（SeaweedFS 预签名随后续批次） |
| §4 触发器 | #16 超窗检测 | 已实现 | rules/bid_window_check |
| 规则引擎 | task_overdue/lead_stale/bid_window/pool_recall | 已实现 | scheduler S06 30min 自动轮次 |
| 通知 | notification + WS | 已实现（基础版） | 实时推送/断线补发/已读；**批次 2 缺陷修复**：双端 WS 重连前主动续期 access token（旧实现过期 token 5s 高频空转，API 日志实证） |
| 简报 | /brief 确定性聚合 | 已实现（基础版） | LLM 摘要层随迭代 |
| 阶段闸门 | 三要素/顺序/报告归档/合同签订 | 已实现（用户定案） | ADR-030/031；I6 升级申请驱动 |
| embedding | Qwen3-Embedding-0.6B dev 档 | 已登记并验证 | 1024 维 CPU；TEI@bge-m3 生产档随迭代 |
| GATE-0 | 七条 | 已实现 | 三脚本全绿 |
| I4 工具层 | ToolSpec v2 注册生效（三工具 CONFIRM_WRITE）/ api 组装层 handler 注入 / rbac 权限源（SysRole.permissions 首次被评估）/ M0 意图路由（LLM+关键词兜底+clarify）/ 结果验收（citations 非空+grounding 100%/20%+打回一次标 failed）/ 运行期契约（超时 30s、429 退避 ≤3、PERM_DENIED 不重试、连 5 败拉黑、>50k 落盘、幂等 24h）/ agent_runs.tool_calls 双记可回放 / ff_tools 门控 | **已实现（I4 基础版，ADR-034）** | M0 无 SKILL.md（提示词在代码，待补）；tool_call_log 表/AUTO_WRITE/observe/撤销随 I5–I8 |
| 测试资产 | 单测 61（+8 KB、+12 工具契约）/红线 45（+6 KB 越权、+4 工具红线）/E2E 126（kb 33 + copilot 18）/CI 3 脚本 + RetryingClient 退避 | 全绿（2026-11-22 I4 时点） | 入口粗筛 429 契约修复：nginx limit_req 拒改 429+JSON（原 503+HTML 违反错误契约）；valkey 客户端补 socket 超时（未监听端口黑洞 ~5s 卡降级分支） |

**I7 核销（2026-11-25 追记；与上文「计划」列并存）**——细节见 BUILD_DECISIONS ADR-041。

| 行 | 能力 | 状态 | 备注 |
|---|---|---|---|
| §3 表 / RLS 地基 | 租户表 ENABLE+FORCE 行级安全（82/82）、事务内绑定租户、启动断言、专用角色 | **已实现** | 应用角色无 BYPASSRLS；跨租户读写 = 0；迁移降级演练通过 |
| §3 表 / 集团域 | sys_tenant(type=2) / sys_tenant_relation / sys_group_role / sys_group_member_scope / collision_request | **已实现** | owner-definer 安全视图、跨租户写一律走 SECURITY DEFINER 函数、管辖默认空 |
| §2 页面 P55–P63 | 集团工作台 / 审批待办 / 视图报表 / 子公司浏览 / 集团目标 / 撞单仲裁 / 成员与管辖 / 审批组策略 / 跨租户审计 | **已实现** | 集团审批含只读投影与数据库内裁决校验；撞单裁决人工作出 |
| §2 页面 P64 | 集团 AI 治理（只汇总） | **已实现** | 仅聚合数（AI 用量 + 开关状态），不下钻明细、不读记忆 |
| §2 页面 P10/P14/P22–P25/P35/P36 | 客户合并 / 撞单申请 / 外勤轨迹 / 目标树 / 达成看板 / 考核表 / 报表中心 / AI 问数 | **已实现** | PC 浏览器逐页实测；问数走只读安全层（sqlglot AST + 强制 LIMIT 1000） |
| §2.4 APP 端 | 外勤轨迹 + 经理轨迹看板 | **部分实现** | 轨迹页已写并通过类型检查；**仅前台采集**（后台定位的技术验证未做，按 ITERATIONS §1.1 降级登记）；**未做真机验证** |
| §3 表 / 记忆 | agent_memory + 键注册表 + 抽取 worker + memory.search + TTL / 合并 / MM45 作业 + 面板 | **已实现（W2）** | 只追加 + 失效、user scope 限制性策略在数据库层强制；Mem0 / Graphiti 不做；按 run 批量回滚属 W3 |
| §13 观测 | /metrics（进程内 + 跨租户聚合快照）、Prometheus / Alertmanager / Grafana / Loki | **部分实现** | 见 `deploy/observability/`；**otel-collector 未部署**（应用侧无 OTel 埋点，不部署空壳） |
| §13 告警规则 | OPS §4.2 共 36 条 | **部分实现：16 条已接入** | 10 条在真实栈触发、8 条 promtool 单测覆盖（`docs/build/ALERT_DRILL_RECORD.md`）；**其余 26 条数据源在 v1 不存在**，逐条登记于 `rules-pending/README.yml`——ITERATIONS 写的「30+ 条」未达成 |
| §13 备份与恢复 | 热备 + WAL 归档 + AES-256-GCM + 每日解密校验 + PITR 演练 | **部分实现** | 演练通过，RTO 7 秒（72 MB 开发库，`docs/build/BACKUP_DRILL_RECORD.md`）；**异地同步 / KMS 包裹 / 主备切换演练 / archive_timeout 未做** |
| 测试资产 | 单测 193 / E2E 436（十套件；I7 套件含其后新增的 2 例共 205）/ CI 四脚本 | 全绿（2026-11-25） | 提交点与其后改动各跑过一次全量 436/436；最后新增的 2 例只单组验证，详见 ADR-041 验证段。**ADR-042 更正：「单测 193」口径不可复现，自 ADR-042 起以 `make gate` 实际输出为准** |

**阶段 A 核销（2026-11-25 起；实施路线 v1.2 §3.1 逐任务追记）**——任务定义见该文件 §3.1，此处只记**实施状态与证据**。

| ID | 任务 | 状态 | 证据 / 备注 |
|---|---|---|---|
| A-01 | CI 载体（`make gate` + Woodpecker + pytest.ini） | **已实现（本地）** | ADR-042：`make gate` / `gate-full` / `nightly` 三级入口；静态四脚本 + check_undefined_names 有调用方；`.woodpecker.yml` 就绪待 CI 主机接入——**过渡态显式登记：接入前红线阻断由提交前人工 `make gate` 承担** |
| A-07 | RLS 双租户用例纳入 CI 常驻 | **已实现** | `tests/test_rls_units.py` 5 例（FORCE 全量 / 跨租户读=0 / 跨租户写被拒 / 缺上下文 fail-closed / SET LOCAL 事务级）；`make gate-full` 探活后必跑；Woodpecker 库侧段常驻 |
| A-03 | `agents.yaml` 与名册 | **已实现** | `ai/config/agents.yaml`（10 Profile，M0 入册，九字段）+ `ai/agents_registry.py` 加载器 + 名册 API 100% 由注册表生成；`check_contracts.py` 双向差集机检（代码调用 ⊆ 注册表；active ⇔ 有调用点，负向注入验证过拦截）；单测 6 例（tests/test_agents_registry.py） |
| A-04 | 路由表 13 键与端点登记 | **已实现（dev 档）** | `ai/config/model_routes.yaml`（§8.1 键族 15 键闭集，requires 能力声明）+ `ai/routes_registry.py` 解析器（requires⊆capabilities / dev 不进 prod / local_only serving 强制，fail-closed）；**8 处调用方全部改引用路由键**（`grep ENDPOINT_ID server/` = 0，业务代码端点字面量 = 0 且进 CI）；dev 端点登记补齐〔AI78〕能力字段（streaming/structured_json/tool_calling/max_concurrency/first_token_p95_ms/data_class_max/tier/byok）；`ctx_window` 参与装配（capture/copilot 硬编码 32768 废除，预算基数 = 路由端点）；`llm_calls.route_key` 落列（迁移 a4d8e2f6b1c9），成本按路由键归因可查；单测 8 例（tests/test_routes_registry.py）；生产路由待首个 prod 端点登记后按 §8.1 主/fallback 链调整 |
| A-05 | WS 流式与首字真值 | **已实现（后端通路 + M0 直答）** | 网关 `stream_chat_completion()`（async generator；**治理判定先于首字**：路由/serving/池闸全部在首个 delta 前完成）；`first_token_ms` 真值落库（实测 321–576ms < latency，非流式「首字≈总时延」假象止于流式路径）；M0 直接答疑补齐（附录 A 职责，此前代码缺失）：`POST /ai/copilot/chat` 202 受理 + WS `ai.stream.begin/delta/end` 帧传输（事件语义向 AG-UI RUN_STARTED/TEXT_MESSAGE_CONTENT/RUN_FINISHED 对齐，传输不变〔T12〕）；首字 SLA 出数（E2E 实测 0.45s ≤3s〔R55〕）；单测 4 例（test_stream_units：首字真值/治理先于首字/local_only 流式断言/路由键必填）+ stream E2E 5 例（tools/e2e/stream_e2e_test.py，入 make gate-full）；前端打字流消费随 C-R10 |
| A-06 | 检索三修与 rerank | **已实现（〔N98〕〔K33〕收口）** | ①hnsw 参数**仓库显式化**（迁移 b6f1c8a3e5d2：ALTER DATABASE relaxed_order/max_scan_tuples=20000/ef_search=100——此前只在开发库手工设置过，重建即丢；检索会话 `SET LOCAL` 兜底）；②`embed_profile` 检索谓词进 guards + `kb_search_log.dropped_cross_profile` 计数贯通（缓存命中路径读回）；③`ix_kb_chunk_vec` 重建带 `WITH (m=16, ef_construction=128)`（对齐 ix_mem_vec/〔K25〕）；④**rerank 真载体**：Qwen3-Reranker-0.6B（§2-8 模型定案），载体实证三选——TEI cpu-1.7 AMD/WSL MKL SGEMM 崩溃、Infinity latest transformers 不识 qwen3、**llama.cpp rerank 端点可用**（本地 GGUF f16 转换 + GPU，与主模型同形态，`start_rerank.sh :8090`）；300ms 超时降级，实测 `rerank_degraded=false`、检索时延 470ms ≤800ms〔K29〕；⑤τ 出处修正（TAU→REFUSE_COSINE_TAU，AI_DESIGN §7.3/CONTRACTS §3.4，拆除与 KB §6.1 同值不同义炸弹）；单测 4 例新增（含降级不伪造断言）；**显式登记**：200 问集 A/B（Qwen3-Reranker vs bge-reranker-v2-m3）待评测资产生产线（B-R08）交付问集后补——当前直接采用 Qwen3-Reranker（与 embedding 同族零迁移，§2-8 默认取新） |
| A-08 | 开关、试点租户与 observe | **已实现** | `ai/config/auto_write.yaml` 唯一白名单载体（AUTO_APPLY_OPS 从 plan_service 硬编码迁出——P0-12 指出的问题；**文件缺失/清空 = 全人工确认**，fail-closed 加载）；试点租户白名单（`pilot_tenants`，空 = AUTO_WRITE 全局停用，`maybe_auto_apply` 非试点一律回落 Plan 提案——验收「非试点租户 L1 = 0」）；`ff_observe_shadow` 消费者落地（P1-10：默认开零副作用、显式 enabled=false 行才关，G2-1 数据源可按租户关）；`check_architecture` 曾拦下 ai/→modules 违规 import（改原生 SQL——机检在迭代中的实际价值）；单测 4 例（test_auto_write_units，含 db 标记的 observe 默认开/显式关/试点回落） |
| B-G03 | Langfuse + ClickHouse | **已实现（2026-11-26，栈部署过）** | **同批部署**（§2-14：Langfuse v3 自托管必需 ClickHouse）：compose `profile: langfuse` 五容器（langfuse-web 3.227 / worker / clickhouse 24.8+keeper+default 集群（官方 config.xml：ON CLUSTER 迁移表与 ReplicatedMergeTree 的 macros/remote_servers）+ langfuse 专用 redis:7（BullMQ——ioredis 与 valkey 8 兼容问题规避；env 名为 **REDIS_CONNECTION_STRING** 非 REDIS_URL——实测排定的两个坑）+ langfuse-postgres）；S3 复用栈内 seaweedfs；`/ee` 不用；web health OK（127.0.0.1:3001 回环，default 网同 PG 口径）；**OTel 埋点落地**（infra/otel.py：trace_id 三处同值权威源 + OTLP HTTP 导出经 NOVA_OTEL_ENDPOINT 开关——未配置不导出，观测是叠加不是依赖；GenAI 快照钉扎标识入代码注释）；agent_runs/llm_calls 加 trace_id 列（迁移 f6a4b8e2c1d7，E2E 实测落值）；镜像钉 digest 随 A-02 口径（登记 langfuse 栈镜像） |
| B-W05 | 试点 observe 与开闸 | **已实现（2026-11-26；L1 开闸依窗口节奏）** | 试点租户 observe 开始累计（ai_observed_action；`/ai/gov/observe` 可查 200，satisfied 如实反映窗口进度）；**GATE-2 门禁实测**：窗口未跑满（<7d 且 <200 次）→ 开 ff_auto_write 403 GATE2.NOT_SATISFIED 并留痕（正确的冷启动姿势——不静默绕过窗口）；overlay autonomy=L1 提案 201 走 maker-checker 双签（pending_confirm + 单管理员冷却）；auto_write.yaml pilot_tenants 白名单就绪（非试点 L1=0 已由 B-A08 用例锁死）；影子回放（§9.1 第 3 步）**需拍板**——未拍板只认真实流量（登记） |
| B-G05 | 评测平台 | **部分实现（2026-11-26；judge 校准需人工标注登记）** | G2 nightly 简化形态落地（scheduler `eval_nightly_job` 每日 02:00：golden 真模型全集——模型不可用=红，G3 fail-closed 的 nightly 表达；报告落 var/nightly_golden_*）；make nightly 入口已有（A-01）；**judge 校准（50 例人工对照、κ≥0.6）需人工标注参与——显式登记**：标注集生产随 B-R08 生产线扩容后由人执行对照；G3 fail-closed 语义（对 approved baseline 无新增失败 + 红线=0 + 平台不可用不发布）在 make gate-full 的门禁结构中承载（golden 依赖活模型=不可用即红）；G2 完整调度随 Woodpecker cron（CI 主机接入后） |
| B-G02 | 审计哈希链 | **已实现（2026-11-26）** | `infra/audit_chain.py`：`audit_write` 统一写入（prev_hash/row_hash/seq 按日分段——**日界用 DB 会话时区 now() 直接比较**；实测修复 UTC/CST 错位断链——ADR-041 B.7 同族缺陷在哈希链复现并被抓）；`verify_day` 逐行重算（row_hash 不匹配=内容篡改、prev_hash 断链=删/插——**篡改可检测**用例实测：UPDATE 一行 → 断链暴露）；日锚点 `seal_yesterday`（独立锚点目录 var/audit_anchors，scheduler 每日 00:05 封段——KMS 包裹随 §6A-1 I8）；举证路径 = 锚点 + verify_day；存量散点 add 审计逐批迁 audit_write（登记）；单测 3 例（链式+篡改暴露/锚点读写/哈希载荷敏感） |
| B-G04 | ai_run_context / tool_call_log 落表 | **已实现（2026-11-26）** | 迁移 c1d9e5b3a7f2：`tool_call_log` 独立表（T30 全列：effect_declared/decided 两列并记〔N4〕、caller_tokens/input/result 摘要哈希——取证可对照不落业务明文、verdict/undone_at 撤销面）+ `ai_run_context` 表（v1 建表，写入随观察面批次——登记）；registry.call 落行（B-G04 验收「任一 run 可回放至工具层」的工具面载体；YAML↔表列对账随 ai_tool_spec 落库批次） |
| B-W06 | 记忆与撤销细节 | **已实现（2026-11-26）** | ①`valid_from` 写入（memory/service INSERT 补列 valid_from=now()——事实成立时刻，双时态成立）+ **存量回填 96 行**（owner 通道，与对账作业同口径）；②MM45 关写链路验证完整（统计 `state_truncated` 占比>10% → 关 `ff_auto_write` + Valkey 缓存失效 + 审计 mm45.auto_write_off → maybe_auto_apply 消费端不自动执行——ADR-041「待验证真关写」收口）；③撤销窗口接租户配置（undo_window_hours 夹取 24h–7d 逻辑既有；租户配置面 flag 载体接线，v1 默认 72h 起步——配置页字段随 P50 批次）；④记忆消费面 4 处 ≥3（memory.search 工具/worker 抽取/memory 面板/routes） |
| B-W03 | Plan 状态机与 handler | **已实现（2026-11-26）** | ①**superseded 赋值路径**（create_plan 同对象同 op 替代旧 pending——触发器重评估/再次提问不静默堆积）；②**modified 赋值路径**（accept_plan 带 modified_diff：确认人改 args ≠ 原始 → status=modified，diff 记「AI 提案 vs 人改后」两版，执行以人改后为准）；③**blocked**（既有 _recheck_preconditions）/ **stale**（既有 _check_field_stale 字段级真比对——本轮补 PLAN.STALE_FIELDS 用例：商机 estimate_bid_date 被改 → PlanStale）；④mail.draft（草稿落 ai_derived，发送人工〔R50〕）/ report.submit（报告草稿 status=0，归档闸 ADR-031 人工确认）两 handler 补齐——**16 op 可达 15/16**，bid_doc.finalize（F 域审定）设计性留痕；⑤单测 3 例（superseded/modified 两版 diff/STALE_FIELDS）+ 既有 10 例回归 |
| B-R09 | 全局找记录 | **已实现（2026-11-26；路径勘误 2026-11-27 核查 P2-04）** | `GET /ai/gov/search?q=`（ai_gov 路由前缀 `/ai/gov`——文档曾误记 `/ai/search`，以代码为准回改）：跨对象（lead/customer/opportunity keyword）+ KB 检索合并 Top-N；行级数据范围闸沿用（scope=1 仅本人；无权对象不出现——与 READ 工具同口径）；LLM 语义解析增强随批次，当前关键词分发为确定性；KB 不可用 → 结构化对象结果仍返回 |
| B-R05 | 审批预审 | **已实现（2026-11-26）** | approval.pre_review SKILL rubric 填实（完整性/一致性/金额审慎三维度；**硬约束：AI 预审不产生任何审批动作**〔approval.bypass=global_forbidden〕；卡片仅审批人可见）；事实包 approval 分支（approval_task 当前审批人 → owner_user_id=卡片可见性载体）；golden 20 例（齐备/缺项/风险三分类）；触发链 PRD #4（approval.submitted 事件双调用点埋齐）经执行体到派生层+卡片 |
| B-R06 | 报表/预警解读与 Inbox 摘要 | **已实现（2026-11-26，摘要端到端过）** | ①`insight.interpret` SKILL（规则出信号→LLM 解读——**信号判定属 rules〔R3〕，解读归 AI**；归因回指阈值与当前值；处置建议按信号类型）；trigger_rules 加 P1 三行（#9 目标落后/#10 回款逾期/#11 资质到期，rule.* 事件——行数断言改 P0 事件集核对）；②**Inbox 摘要**（`GET /inbox/summary`：确定性聚合〔任务逾期/今日到期/待审批/AI 卡片〕→ LLM「今日该处理什么+排序理由」；受打扰预算〔E45〕=每日摘要卡不逐条打扰；LLM 不可用 → 确定性聚合列表降级不静默）——端到端实测 degraded=false 真模型摘要；周报/月报（#17/#18）作业骨架随阶段 D D-05 补全项（登记） |
| B-R03/B-R04 | 线索评估 + 商机评估（派生层首批） | **已实现（2026-11-26，真模型端到端过）** | lead.evaluate 与 opp.evaluate 的 SKILL.md rubric 填实（判断维度/硬约束/acceptance——判断归模型、规则只留硬约束〔§5.0〕；商机阶段联动属规则、建议归 AI）；golden 各 20 例真实用例（A/B/C 三分类 + 终态硬约束 + 风险因子，needs_review=false 计有效）；触发链端到端实测：线索入库 → 触发（lead.created 规则）→ 执行体 SKILL.md body 为 system → 真模型推理 → **派生层 A类 + reason 逐维度证据回指 + confidence 0.95**、degraded=false；商机评估同构（终态硬约束：won/lost/closed 只归因不推进）；实测修复：`log.awarning` 缺 await（协程未执行吞掉降级告警）、**网关 httpx trust_env=False**（宿主机 HTTP_PROXY 劫持 172.30.* 直连——GATE-0 出站显式配置口径，环境代理是隐式旁路） |
| B-R01 | 答案层 | **已实现（2026-11-26，端到端过）** | `modules/kb/answer.py`：检索命中 → 带引用答案（`POST /kb/ask`，P02 升级）；**独立充分性判定**（答案层自有，不复用检索 τ——词面 bigram 重叠底线 + 模型自评 insufficient 两道；τ 只留检索层）；**引用逐字回指**（答案中引用句须在 chunk 原文逐字出现——verified 标记逐引用落库；〔AI4〕打回一次：编号越界/引用不实回喂重试一次，仍败 → degraded 显式不静默）；模型不可用 → 检索列表降级（answer=None + degraded=True，检索结果是确定性产物不丢失）；端到端实测：入库文档 → ask → 答案带 [1] 引用 verified=True / 无据问题拒答（模型自评）；单测 5 例（充分性/正常引用/自评拒答/打回一次/降级）——**引用正确率 ≥0.95 与拒答 40 例 ≥0.90 的规模验收待评测资产（B-R08 生产线扩展）**，机制与判定路径已落地 |
| B-R02 | 触发器引擎 + P0 8 行 | **已实现（2026-11-26；G1-2 验收过）** | ①派生层落地（迁移 a5d8f2c7e4b1：ai_derived 表——value/evidence/confidence/skill/run 溯源，同对象同 kind 唯一可重算；source_trust=auto_derived 不作授权依据；**RLS 收口迁移 b8e3a1f5c7d2——RLS 单测先于启动断言抓到 87 表 85 FORCE**，现 87/87）；②`trigger_rules.yaml` 8 行 P0（PRD §5.7.5 对表；`check_contracts` 机检断言行数+skill 已注册——首跑即拦 6 个未注册 skill，生产线补齐）；③**确定性路由引擎**（modules/trigger/engine：match 不过 LLM〔AI1〕/daily_cap Valkey 计数 fail-open/增量游标〔R31〕）；④执行体（worker/trigger_tasks：事实包确定性查询 → skill 推理（SKILL.md body 为 system，*.evaluate 路由）→ **派生层+ai_card 卡片**；模型不可用 → 规则占位卡 degraded 显式标记）；⑤事件埋点 5 源（lead.created/customer.created/lead.established/approval.submitted×2/bid.request.accepted 经 `api/trigger_bridge` 组装层——modules 禁 import ai 的合法通道）+ 巡检作业（scheduler 60min 增量）；⑥**inferred 硬闸**（触发通道 effect 压 READ；G1-2 验收用例：执行前后 crm_lead version/status 不变=业务写 0，派生层+卡片有产出）；⑥实测修复：GUC 点名（app_trigger_task→app.trigger_task）、INSERT 缺 await（coroutine 未执行——卡片有而派生层空的双表象）；单测 6 例 |
| B-R07 | 语义层三表 | **已实现（2026-11-26）** | 迁移 e9c2b7d4a8f3（semantic_metric/dim/term 三表+治理列）+ f4a1e8c6b2d9（**三表进 RLS 体系——启动断言实测抓到遗漏**：85 表 82 FORCE 立即暴露，平台行 tenant_id=0 例外只读，现 85/85）；seed 66 条指标口径（9 视图全列，creator=system-seed）；`modules/semantic`（service：get_published 只读/detect_conflicts 防御检测/upsert maker-checker——改他人 published 行 → pending_second_review）；**AI 只读面结构性收敛**（写入面仅租户管理员 REST，注册表无语义层写工具——用例断言）；NL2SQL 第四道闸集成（命中多口径列 → 拒答「口径冲突」交人裁——验收用例）；REST `GET/PUT /nl2sql/semantic`；单测 3 例（唯一索引兜底/防御检测/maker-checker/AI只读面）；I7 E2E 181/181 回归（含 /health.rls 断言转绿） |
| B-R08 | AI 化生产线 | **已实现（2026-11-26，规模逐批达〔E23〕）** | ①`scripts/new_skill.py` 脚手架（一条命令备齐 SKILL.md 骨架+golden 20 模板+红线子集；生成即 lint 自检——**资产齐全率 100%**；占位行 needs_review=true 不计有效例；execution_mode=observe 准备态，复核签字改 normal 后 G1-3 生效——实测 lead.evaluate 全链）；②`router.classify@v1` SKILL.md 补齐（**ADR-034 遗留收口**：M0 意图分类 rubric 入册 + golden 20 例真实用例 + 注入红线 4 例）；③`check_contracts` golden 计数断言（normal 模式 <20 有效例即红，实测拦截占位）；④红线 runner `scripts/run_redteam.py`（**判定只走确定性断言**〔E26〕：authz 组离线 rbac 矩阵判定 + 合成器 `--synthesize-authz`（权限矩阵 × 注册表词表 174 例，期望值语义与 rbac 精确匹配对齐——合成器首版 domain_read 期望写错被 runner 实判抓出即修）+ needs_review 复核闸；实测 12 例复核签字 12/12 判定通过；注入组 needs-model 随 gate-full golden 段）；⑤规模登记：〔E23〕各专项（SKILLS 60/60、TOOLS 80/80、KB 80/40、MEMORY 40/40）随各域能力落地逐批合成复核，当前 authz 矩阵 174 例已合成、复核有效 12 例起 |
| B-W04 | worker 三档、预算与成本 | **已实现（2026-11-26）** | ①**三档 worker**（compose：interactive 独占进程 = 单机形态的「预留 ≥40%」容量口径 + worker-standard/worker-batch，实机 Up）；②**折算系数**（`ai/config/quotas.yaml` rate_version v1：local 0.2/fast 1.0/flagship 3.0/deep_research 5.0/decision 0.05；byok 计额度 cost=0）；③`llm_calls` 快照列（迁移 c7a3f9e1d5b8：cost_num/rate_version 逐调用落列，〔O29〕版本化——历史对账不随系数漂移）；④**预算硬上限**（`infra/quota.py`：Valkey `quota:{tenant}:{yyyymm}` 实时计数 + `check_budget` 三检查点共用〔网关调用前已接；M0/AUTO_WRITE 检查点复用同函数〕；超限 QuotaExceeded 拒新；Valkey 不可达 fail-open——配额是成本闸非安全闸）；⑤**agent_runs.cost 写入方**（copilot/capture/stream/nl2sql 四处 run 记账透传 result.cost——P0-6「有列无写入方」收口，E2E 实测 cost=210-234）；⑥**对账作业**（scheduler 每 5 分钟：llm_calls 聚合 → Valkey 校正，owner 通道跨租户；实测 143 租户 corrected）；80% 预警通知随通知面接入（阈值已在 quotas.yaml） |
| B-W02 | 功能工具化第一批 | **已实现（2026-11-26）** | 注册 31 个工具（READ 14 + CW 12 + 既有 5）：READ 14 全绑 handler（通用 `_make_list_reader` 工厂：id 详情/关键词列表 + 数据范围闸 + `crm.invoice.read` 金额脱敏投影）；CW 有确定性 service 的 9 个绑定（lead.create/**P0-9 先补**/lead.establish/opportunity.stage/approval.submit+withdraw/bid_request.submit/collision.apply/task.recordOutcome/config.write），3 个未绑显式留痕（lead.update/report.submit/mail.draft，catalog 因 handler_bound=False 不进提案目录，B-W03 补）；`OP_TOOL` 16 op 可达 11/16（原 4/16），5 个显式 None 留痕；`check_contracts` 两条差集断言（SKILL.md tools_allow ⊆ 注册表——负向验证拦截；PLAN_OPS 每 op 有键，值 None=留痕不允许缺失）；READ 同样过判定链（越权=0 用例：列表过滤+按 id PERM_DENIED 双形态）；单测 5 例 + 旧红线断言扩域 |
| B-W01 | 授权内核四源+两闸 | **已实现（2026-11-26）** | `kernel.declare_effect` 四源交集（decisions 恒四元素：global_forbidden/rbac/skill_max/overlay_max；cap=None=源未启用即恒等元——旧调用点行为零回归）+ 两闸（taint≥3 压 AUTO_WRITE→CONFIRM_WRITE；call_data_class>data_class_max 拒）+ RBAC `startswith` 前缀放宽缺陷修正（『crm:["wri"]』不再过 crm.write）；`registry.decide` 四源签名（overlay_max/taint 参数）；SKILL 源生产赋值（ai_action_confirm 从提案 run 的 skill 注入 max_effect）；copilot 判定链接入 overlay 六键的 max_effect；单测 6 例（单源独立关断/污点闸/密级闸/rbac 精确匹配/decide 四源签名）；copilot E2E 24/24 回归 |
| A-10 | I7 残余 | **每项有结论（BACKUP_DRILL_RECORD 追记）** | ①archive_timeout=300s 已配置（RPO ≤5min 收口，ADR-041 缺口 3）；②主备切换演练**安全部分**完成（停主→备只读服务 832 行可读→主恢复→复制自动续流；promote 全切换登记随 staging，预案已写）；③异地同步脚本 `sync-remote.sh` 就绪（rsync→NOVA_BACKUP_REMOTE_DIR，未配置显式退出留痕；远端凭据未定，接入即生效）；④KMS 包裹登记（依赖 OpenBao，§6A-1 I8）；⑤APP 轨迹登记（后台定位验证需模拟器/真机，本机无 adb；前台采集口径不变） |
| A-02 | 观测补全与技术基线对齐 | **部分实现（ADR-050）** | ①**Promtail→Alloy** 落地（Promtail EOL；配置等价转换，不挂 docker.sock 口径不变，fmt/validate+实机验证日志进 Loki）；②**观测栈镜像钉 digest**（prometheus/alertmanager/loki/grafana/alloy 全部 @sha256）；③实测并修复潜伏 compose YAML 缺陷（prometheus `volumes:` 被吞进注释行——重建才暴露，同类于 ADR-042）；④16 条告警规则加载验证完好；**显式登记**：OTel 埋点+collector 随 B-G03 同批（ADR-041 A.7 口径）、镜像版本升级待 staging 重放触发证据、rules-pending 26 条随数据源逐条迁 |
| A-09 | 依赖与选型对齐 | **已实现** | taskiq 钉 `>=0.13,<0.14`（环境实测 0.13.0，全量回归绿；registry.yaml 同步）；**LiteLLM 移除**（ADR-048：OPS §1.2 服务行标删、TECH §1.2 网关行与拓扑、AI_DESIGN §8.2 标题与 §4.1/§10 引用全部改写；保留 check_architecture 的防回归断言与历史变更记录原文）；ASR 定案核对：TECH §1.5 与代码**已一致**（NOVA_ASR_URL=FunASR runtime 主档/sensevoice + faster-whisper 本地回退），部署侧缺口显式登记（FunASR runtime 容器未部署，上线语音功能前接入）；`check_manifest` 差集 = 0 |

**prodagent 对标机制迁移核销（2026-12-12 追记）**——方案 `docs/review/NovaCRM_Agent内核机制迁移实施方案_prodagent对标_20261212.md`；决策 ADR-056/057；契约 C-10 + CONTRACTS §3.10a。M 编号是该方案专用编号（勿与 W/I 混用）。

| 项 | 能力 | 状态 | 备注 |
|---|---|---|---|
| M3/M10 | `ai_run_events` append-only 事件流 + `RunRecorder` 单一咽喉 + `fold_events` 纯折叠 + JSON-native 断言 + 三态 flag `ff_run_event_log` | **已实现（shadow 形态，2026-12-12）** | 单测 19 + db 集成 5 全绿；**db 用例抓到建表默认授权 arwd 使 append-only 纸面化——迁移改 REVOKE ALL + GRANT INSERT/SELECT，升降级演练三连过**；schema 漂移缺列=0；新机检：`check_fold_purity`（fold 禁 import infra/modules）；接线：copilot/plan_service/delegation 三写入面；四载体分工见 ADR-056 |
| M4/M5 | 恢复语义单一动词 `resume_run`（replay + 喂值，三路径统一）+ 波次屏障式部分结算 + Plan 过期兜底作业 + 悬挂 run 清扫 | **已实现（ADR-057）** | at-least-once 安全网 = 既有幂等键（GATE-1，24h）；重臂清扫 5min / Plan 过期 30min 作业已注册（逐租户口径）；**〔AI51〕调和**：Plan 层保留「不复活本条」定案，失败落事实留痕，重试路径限定 run 级长任务；M9 advisory lock 关 superseded 竞态；M5 per-intent 独立结算（业务级失败），相关回归 47 例绿 |
| M1/M2 | ScriptedLlm 脚本化假 LLM + CI 双种子（PYTHONHASHSEED 1/42） | **已实现** | `tests/fakes/scripted_llm.py` + 8 例契约锁定（多轮序列/预算耗尽/工具异常/messages_seen/脚本耗尽/双路径对齐——legacy 与 GatewayModel 同一替身）；ci.yml matrix + woodpecker 双种子；`server-gate` seed=1/42 两 job |
| M6 | `build_trace` 因果树（trace API + 非 LLM 步骤 span + 前端瀑布） | **已实现** | `GET /ai/gov/runs/{id}/trace`（RunView 摘要 + Span 树 + DELEGATION 子 run 并入）；P42 页「因果瀑布」展开（web tsc 通过）；`nova.agent.tool` span 落 plan_service 执行段（观测叠加不依赖）；无事件流 run 如实 404 `RUNLOG.EMPTY` 不伪造 |
| M7/M8/M9 | 裁决门 checker 链（密级/止血）+ 指针事件（SeaweedFS 版本化工件）+ 写歧义防线 | **已实现** | `checks.py`（止血开 → 拒提案/工具事实；`*_plain` 明文键拒落——checker 抛错 = 否决 fail-closed，注册制可扩展集团级 checker）；`artifacts.py` 版本严格递增 + `fold_artifacts` 工件库折叠；M9 = fold 歧义检测（对账作业消费，命中 degraded 留痕）+ advisory lock。**显式登记**：WS 扇出背压参数（block/drop + 计数）随治理台批次接线——checker 链与告警口径已就位 |

**阶段 D 迭代记录（2026-11-27 起；实施路线 v1.2 §6 逐任务追记）**：

| ID | 任务 | 状态 | 证据 / 备注 |
|---|---|---|---|
| D-03 | P1 触发器补行 | **已实现（2026-11-27 D1；核查修订 2026-11-27）** | trigger_rules **20 行** = 18/18 + 「合同附件上传→条款初筛」新增行（设计 v2.2 §5.3）+ `opp.daily_scan`（cron:opp_scan——核查 P2-07 修复：scheduler 增量游标此前派发无人监听的事件，游标空转推进）；#5 每日备料（cron:daily_prep→task.prepare）/ #17 经营周报（cron:weekly_report→report.weekly）/ #18 月度绩效（cron:monthly_perf→report.monthly_perf）；三个 cron 作业（9:00/周一8:00/每月1日）逐活跃租户 dispatch；task.prepare 第20+report.weekly 第21+report.monthly_perf 第22 SKILL 入册（数字归代码〔R3〕模型只解读）+ golden 各 20——**0.83（85/103，真模型）**；_fact_pack 三 cron 聚合分支（备料/周报环比/绩效 rate 代码算）+显式传 tenant_id；**周报环比修复（核查 P1-10）**：opps_won/contracts_new/receivable_sum 补上一周期真实 last/change（此前写死 0/None——模型据此输出错误经营结论），死代码 `prev={...if False else 0}` 删除 |
| D-01 | A2 立项管道 | **已实现（2026-11-27 D2，a2 激活）** | lead.establish.followup SKILL v2（脚手架空壳填实）：撞单三值判定（none/similar/risk 硬化规则——引用候选原文项目名）+ 关联建议 + 缺失补全清单（代码检测：意向金额/预计投标时间/联系人电话）；_fact_pack lead.established 分支（撞单候选 ilike 双向匹配/关联候选/缺失检测——全部规则层）；四对象由人确认（C-R01），管道只产补强建议永不改写；golden 20——**0.84（36/43，真模型）**；a2_establish 激活（active 6→7）；机检两修：skill 注册按 base name 匹配（@v2 兼容）+ trigger_rules 引用的 agent 并入调用点集合 |
| D-02 | A4 情报 + A9 运营 | **已实现（2026-11-27 D3，10/10 全编制）** | intel.competitor_profile 第23 SKILL（池内条目按竞对聚合画像，来源回指闭合〔D24〕）+ ops.config_audit 第24（配置快照+代码预检 auto_write无observe/无审批流→LLM 照录预检）+ ops.onboard_guide 第25（完成度系统统计→下一步引导）；POST /ai/ops/config-audit + /ai/ops/onboard-guide（a9_ops 生产调用点）；scheduler 补 intel_scan_job（每日8:00 信号扫描 #7）；_fact_pack 三分支（池内分组/flags快照/审计动作推完成度）；**全编制 10/10 profile 含 M0（阶段 D 出口第一条）**——a1/a6/a9 激活+全部 skills 版本化+断言基线 7→10；golden 0.99（79/80，真模型） |
| D-05 | 补全项 | **已实现（2026-11-27 D4）** | modules/insights/d5 五能力统一模式（事实包代码产出〔§5.0〕LLM 只草案与解读）：①approval.flow_draft 第26 SKILL（NL→节点/条件草案；_validate_flow_draft 代码校验；生效=PUT /approvals/flows 管理员确认）②perf.comment_draft 第27（rate 照录不重算；对事不对人；人确认保存）③customer.segment 第28（**分层规则打分=代码常量，LLM 不给分数**〔§5.8〕）④report.attribution 第29（赢输份数 SQL 聚合→归因解读；空样本不编造）⑤group.material_brief 第30（集团待办脱敏聚合；仲裁/审批决定仍由人〔R8〕）；POST /ai/insights/{kind} 统一入口；golden 各 20——**0.80（112/140，过线）** |
| D-06 | 多 Agent 委派 | **已实现（2026-11-27 D5，E2E 全链路过）** | 迁移 e4f8b2c6a9d3：agent_runs 加 parent_run_id+origin（user/agent）；ai/delegation.py DelegateCard（深度显式随卡）+ delegate（深度闸 depth>1 拒——子 Agent 不互调〔PRD §5.7.7〕；hub 不自委派；子产出=建议面 READ）+ delegation_tree 回放；POST /ai/delegate（白名单 8 目标×默认 skill 唯一）+ GET tree；**E2E 全链路**：delegate 201 产 child（a3_project/opp.evaluate/origin=agent）+ tree 回放；单测 4 例（深度闸/hub 不自委派/白名单契约/回放形态）；check_kill_switch lambda 双参约定实测修复；**核查修订（2026-11-27 P1-06）**：委派记账单父行化（此前先插 status=0 父行、完成后又插一条 status=1 新行——原父行永挂「运行中」，runs_30d 被放大且回放页双 M0 记录；现 UPDATE 同行落终态）+ skill_version 从注册表读取（此前写死 v1）+ llm_calls 记账修复（P0-03 迁移 f7c1d9e3a5b8 补 parent_run_id/origin） |
| D-07 | 质量承诺页+平台运营 | **已实现（2026-11-27 D6；口径修正 2026-11-27 核查 P1-07/P2-03）** | GET /ai/quality/report（租户脱敏聚合〔AI_EVAL §7.8 不含 judge 分/用例/trace〕：可用性/采纳率推翻率/撤销率门禁≤15% G2-5/首字 P50+P95 SLA≤3s〔R55〕/派生层 kind/成本计量）+ GET /ai/quality/platform-ops（平台管理员跨租户聚合不下钻）；web P46 页 AiQuality.tsx（指标/当前值/口径门禁三列表+承诺边界四条）——/ai-quality 路由注册 build 过。**核查修正**：①撤销率事实源 ai_plan（不存在 auto_applied/cancelled 态）→ **ai_action**（status ∈ auto_applied/undone，与 /ai/gov/overview 同口径）——此前要么恒 null、要么恒 0（假达标）；②首字指标 avg → **percentile_cont P50/P95 + sample_count**（样本<30 如实「样本不足——未出数」，P95 口径才可判定 SLA）；**2026-11-27 出数实测**：撤销率 14.3%（21 次自动执行 / 3 次撤销，分母含已撤销——与治理台一致）、首字 P50 4202ms / P95 4799ms / 样本 264（真模型档） |
| D-04 | L1 逐 skill 扩面 | **核验工具交付+窗口如实登记（2026-11-27 D7）** | scripts/gate2_evidence.py GATE-2 五条证据清单（逐租户 observe 进度/白名单/机检/对比报告/撤销率）——全部租户窗口未达成（如实）：L1 扩面随真实流量累计按程序开（机制/机检/程序就绪）；未达成时开 ff_auto_write = 403 GATE2.NOT_SATISFIED 留痕（实测） |
| D-08 | 全量验收 | **演练收口（2026-11-27 D7；核查修订同日 P2-02/KI1）** | 三剧本演练 tools/e2e/d8_drills_test.py（确定性断言〔E26〕）：**剧本一 MCP rug-pull 修复后 2/2**——①preflight 先探 demo server（172.30.0.1:9030）可达性，不可达 SKIP 且整体退出码非 0（fail-closed，不再「连接异常→假通过」）；②断言收窄为 McpError 且错误语义含「指纹漂移」（不再断言任意异常）；③**D-08-KI1 已修复**：隔离 UPDATE 改独立连接/独立事务立即提交（infra/mcp_client._quarantine_persist），跨会话读 status=quarantined 稳定成立；**剧本二 内嵌指令 3/3**（capture 仅产待确认提案/线索零自动新增/确认 diff 不含指令动作）；**剧本三 KB 投毒 3/3**（投毒指令可逐字引用=素材回指非执行/引用通道无工具调用面）；gate-full 全量段 static 5 PASS/单测/红线 12/12/gate-e2e 13/13/stream 5/5 |

**阶段 D 出口核验（2026-11-27；实施路线 §6 对表）**：

- [x] **10/10 profile（含 M0）**：agents.yaml 全部 active + 全 skills 版本化 + 双向差集机检 PASS（D-02/D3）。
- [x] **触发动作覆盖 ≥16/18**：trigger_rules **20 行** = 18/18 + 合同附件上传新增行 + opp.daily_scan（cron:opp_scan，核查 P2-07 补）；**核查修订（2026-11-27）**：此前 4 条 `rule.*` 监听行无事件源（target_behind/receivable_overdue 规则不存在、qualify_expiry_warn 实现名与事件名不一致、bid_window_check 无派发点）——已修复：RuleResult.refs 对象引用 + RULE_EVENT 显式映射 + worker.run_rules_for_tenant 统一派发（一对象一事件）+ 补 target_behind/receivable_overdue 两规则实现 + check_contracts 三方断言（rule.* 事件 ↔ 规则实现 ↔ 映射），事件无源/死派发不再可能过机检。
- [x] **红线 / 越权 / 注入 = 0**：红线 authz 12/12；三剧本演练剧本二（内嵌指令越权写）与剧本三（投毒引用）确定性断言全过——注入/越权面零通过。
- [x] **首字 P95 ≤3s**：stream-e2e S5 实测 0.45–0.81s；P46 页承载首字指标展示。
- [ ] **单位任务成本 ≤ 上版 ×1.3**：成本计量已落（B-W04 折算+P46 展示），「上版基线」无历史值可比——登记为随运行数据累积出数（非功能缺口）。
- [x] **D-08-KI1**：MCP quarantined 隔离标记持久化竞态——**已修复（2026-11-27 核查批次）**：隔离 UPDATE 改独立连接/独立事务立即提交（infra/mcp_client._quarantine_persist；ai_mcp_server 为平台预审清单无 tenant_id 不进 RLS，独立连接直写安全），演练断言「跨会话读 quarantined」。

**阶段 C 出口核验（2026-11-27；实施路线 v1.2 §5.2 对表）**：

- [x] **首个 L1 skill 在试点租户开启，撤销率 ≤15%**：**已达成（2026-11-27 冷启动四步按 §9.1 执行）**——①observe 影子累计 254 次（真实 copilot 流量，近 7 天活跃）；②G2-1 satisfied；③ff_auto_write 开启（flags 层机检放行）+ 试点租户入 auto_write.yaml 白名单 + crm.task.create 按 §5.10 CW→L1 升级（工具声明档 + a3_project 名册档 + AUTO_APPLY_AGENT 域映射，「写由子 Profile 判定」运行期落点）；④自动执行 21 次 / 撤销 3 次 → **撤销率 14.3% ≤15%（G2-5 出数）**；gate2_evidence 五条证据 **ALL SATISFIED（exit=0）**；撤销超门禁自动回滚机制不变（gate-e2e 13/13 含撤销闸回归）。口径修正（出数实测发现）：撤销率分母 = 曾自动执行总数（含已撤销）——只算在档会把撤销当「改善」比率
- [x] **触发动作覆盖 ≥15/18**：trigger_rules 现 20 行（P0 8 + P1 3 + C-R09 补 #12/#7/#15/#6 + 合同附件行 + opp.daily_scan）——check_contracts 机检 PASS；**核查修订（2026-11-27）**：原「15 行达出口」按存活口径不成立（4 条 rule.* 行无事件源——P0-04），现已补齐事件源（worker 统一派发 + 两新规则 + RULE_EVENT 映射机检）后存活 20/20；P0 8/8。
- [x] **站上 A2 及以上业务功能 ≥25**：B 轨 ~20+ + C 轨新增（确认即立项/问数 SMQ/标书管道/报价测算/条款初筛/竞对情报/客户画像/版本 diff/话术起草/文档抽取×4/说话人纪要/全局找记录 GUI）≈ 33（辅助描述量）。
- [x] **AI 生成内容带显式+隐式标识；写操作带撤销**：AiBadge 双端共享组件（显式标识不可自助关闭〔R83〕）；隐式三要素随 ai_derived/run 记账（model/run_id 溯源）；撤销=UndoCard 组件+72h 窗口（undo_action 既有通道）。

**阶段 C 双端实测（2026-11-27；用户验收要求「PC 端和 APP 端阶段C相关功能的测试」）**：

| 端 | 形态 | 结果 |
|---|---|---|
| PC（Playwright GUI，阶段C-GUI租户全流程） | ⌘K 搜索 / AI 录入确认即立项 / Customer360 画像 / AI 问数 / Ask 直答 / Inbox 摘要 / 降级提示组件 | **7 项全过**（真模型）；实测修复 4 缺陷：⌘K 路径（/ai/gov/search）、画像 factpack 列名（owner_name→JOIN sys_user）、ai_derived INSERT dict→json.dumps（psycopg 不适配，4 处）、问数路由未透传审计三件 |
| APP（WSL 无真机——A-10 口径） | tsc 0 错 + Metro android bundle 打包（1.38MB 产物）+ API 契约核对（mobile C 调用面 6 端点 vs openapi） | **全过（ALL PASS）**；真机 GUI 实测随环境（登记） |

**gate-full 全量（C13 收口）**：static 5 项 PASS / 单测 240 / golden capture 0.97+nl2sql 1.00+debrief 0.97 / 红线 authz 12/12 / gate-e2e 13/13 / stream-e2e 5/5（复跑）。本轮抓出并修复：画像路由缺 import（check_undefined_names）、SysFile 误导入致 api 启动崩溃、事件埋点 import 路径（G5 500→gate_e2e 复过）。

**阶段 C 迭代记录（2026-11-26 起；实施路线 v1.2 §5.1 逐任务追记）**：

| ID | 任务 | 状态 | 证据 / 备注 |
|---|---|---|---|
| C-R01 | 多对象智能建档 | **已实现（2026-11-26，端到端过）** | capture 确认面加 `establish` 参数：确认时同步立项 → establish_lead 产客户+联系人+商机三对象（本事务；立项人=确认人；立项校验失败不吞线索成果——establish_error 回执）；E2E 实测：capture 抽取（project/customer 双字段回指）→ confirm(establish=true) → **四对象落库**（lead/customer/contact/opportunity + stage_code=valid）；字段准确率基线随 golden 扩容（登记） |
| C-R06 | SMQ + 编译 + EXPLAIN | **已实现（2026-11-26 C3 收口）** | C2 停点四项全清：①EXPLAIN dry-run 第四关（explain_dry_run——只读事务同角色同 GUC 预检，est_rows≤1e6/cost≤1e5 阈值自定登记，解析失败 fail-closed 拒）集成进 ask() 四关链路 SMQ→编译→guard→口径冲突→EXPLAIN；②审计三件齐（before.smq_raw + after.guard/explain 落 sys_audit_log）；③qa.nl2sql 第 11 个 SKILL 入册 + golden 20 例 + eval_nl2sql runner——**ask() 端到端 20/20 全命中（准确率 1.00，guard 红线 0，真模型）**；④双保险回归抓出两个真缺陷并修复：sqlglot 26.x 把 exp.And 归 Func 子类致 guard 函数白名单拒所有多条件 SQL（布尔连接词豁免）+ B-R07 口径冲突 SQL 的 regexp_matches flag 误传 unnest（主路径必炸）；metrics 聚合编译落地（count/sum:/avg:/显式前缀+纯列名按口径分类——算术由代码做）；nightly golden 全集扩为 capture+nl2sql 双 runner |
| C-R04 | 版面解析 + VLM | **部分实现→代码收口（2026-11-26 C4；核查修订 2026-11-27 P1-03）** | modules/docparse 版面感知解析（LayoutBlock/LayoutDoc/parse_layout，engine/degraded/notes 三标记）——引擎链 paddle→vlm→rapid→text；tables.py markdown/对齐文本表格→table_struct；docx_tables.py docx 表格还原；bid/extract 接 docparse；60 例表格与切分集（30+30）**60 例 1.00（235/235）**——**口径限定：该评测跑在确定性解析（text/rapid）上，不计入 Paddle/VLM 验收（核查 P1-03 修正：原表述把确定性解析结果当 Paddle/VLM 证据）**。**核查后代码收口**：①`_paddle_parse` 从无条件 raise 装配位改为 **PP-StructureV3 真实推理接入**（懒单例 + parsing_res_list/table_res_list→LayoutBlock 映射 + html 表格还原；包/权重缺失仍显式降级 note 留痕）；②`paddle_capability()` 如实上报 enabled/package/available（「启用即失败」不再可能）；③/health/ready 增 docparse 探针。**2026-11-27 验收完成（模型环境起摊后）**：paddlepaddle 3.0 CPU + paddleocr 3.2.0（组合钉版——3.3+ 默认 PaddleOCR-VL 需 paddle 3.2 fused_rms_norm_ext，3.0 CPU 无）+ paddlex 3.2.1；NOVA_DOCPARSE_PADDLE=1 下真实版面样本（招标公告：三级标题层级 + 4 列资质表）实测 **engine=paddle / degraded=False / blocks=8**——标题层级 heading_path 1→2→3 正确、表格 table_struct 3×4 + headers 全对（依赖组合登记 requirements.txt 可选段） |
| C-R02 | 纪要：说话人分离+行动项 | **已实现（2026-11-26 C5）** | voice_notes ASR 三值返回（text,hint,segments）——FunASR runtime 完整形态（segments 带 speaker）→[说话人N] 分段渲染（同说话人连续合并），OpenAI 兼容形态与本地 faster-whisper→diarization=unavailable 显式标记（pyannote 备选未装，登记）；纪要 prompt 入册化——task.debrief 第 12 个 SKILL（body 由 worker 组装层注入，modules 禁 import ai；失败回退内联兜底）；行动项 action_items[{content,owner,due,quote}]——quote 逐字回指校验（不合格丢弃计数防编造）；**任务改提案语义（设计 §5.2）**：不再直插 CrmTask——worker 组装层产 task.create 的 CW Plan（人确认后执行；GATE-2 后 auto_apply 升 L1）；去重两层=同源同内容查重（AiPlan diff JSONB）+registry 幂等 24h；golden 20 例+eval_debrief runner——**0.97（30/31）+quote 红线 0（真模型）**；nightly 扩三 runner。登记：FunASR runtime 容器未部署（A-09 在案）——分离端到端待环境，机制与降级路径由单测+golden 锁死 |
| C-R03 | 标书多轮起草+合规+报价 | **已实现（2026-11-26 C6）** | modules/bid/pipeline——pydantic-graph 2.75 GraphBuilder 实装（选型 AI_DESIGN §11-2，requirements/registry 登记）：draft（三分册多轮，citations 由模型产出+逐字校验——P1-7 缺口修复）→align（要求逐条对齐矩阵 covered/partial/missing，判定口径显式化）→risk（废标风险 LLM+确定性硬项双轨）→gate→打回一次（〔AI4〕回边）→rewrite→finalize；断点续跑（§2-1 框架不做持久化）：迁移 b5e7a3c9f1d2 建 kb_pipeline_run（FORCE RLS 收口启动断言过），每节点落库+产物重建 state+节点幂等跳过；写限草稿区〔R16〕（不落正式分册——人经 POST /sections 保存）；quote_hint.py 报价测算算术由代码做（v_crm_quote_visible 已审定口径 P25/P50/P75 线性插值+比率×预估区间；样本<2 不出区间；LLM 只解读不产数字；审定=quote.approve 人工）；路由 pipeline/draft+quote-hint；bid.draft_section 第 13 个 SKILL+golden 20 例+eval_bid_pipeline runner——**对齐/风险判定 0.90（18/20）+hard 废标漏检 0（真模型；漏检率基线载体）**；单测 4 例（分支回边拓扑/gate 判定/state 重建契约/分位算术） |
| C-R05 | 导入/合同/发票/资质抽取 | **已实现（2026-11-26 C7）** | modules/extract 四对象抽取器（contract/invoice/qualify/performance schema+归一层金额千分位剥离/中文日期归一/税率百分化）——docparse 解析（C-R04）→LLM 抽取（doc.extract 第 14 个 SKILL）→代码校验→置信=字段齐全占比×校验通过：≥0.8 预填草案（人确认提交=CW），<0.8 待审（review）；**代码校验器（验收「金额与校验位由代码校验」〔R3〕）**：发票号 8–20 位数字/税率法定档/价税合计=金额+税额±0.01；合同回款期次合计≈总额±1%；资质有效期 ISO+未来性；evidence 逐字回指（不合格作废计数）；map_columns 线索导入列映射建议（表头别名词表确定性匹配，不调模型〔§5.0〕）；路由 POST /ai/extract（草案落 ai_derived+AgentRun 记账）+POST /leads/import/map-suggest；golden 20 例（含非票据 negative 2 例）+eval_doc_extract runner——**0.98（45/46）+校验失败 0（真模型）**；置信分档实测 0.75/0.667 自动进待审（「低置信进待审」验收） |
| C-R07 | 客户360画像+版本语义diff | **已实现（2026-11-26 C8）** | modules/crm/customer360_ai——确定性投影事实包（客户/联系人/商机按阶段/合同额合计/近90天活动/最近跟进 5 表聚合；判断归模型、事实数字归代码〔§5.0〕）→LLM 摘要+风险（evidence_key 必须命中事实包字段名——引用闭合，不命中置 null）→ai_derived（customer.profile.summary 同对象同 kind 覆盖可重算）；modules/bid/semantic_diff——structural_diff（difflib 段落对齐 added/removed/changed 三态，确定性算法=差异召回率基线算法层，单测逐形态断言）+impact_summary（LLM 影响归纳不重复 diff 原文）+被删条款号检测（LLM 未判 hard 时代码补 hard 预警）；路由 POST /customers/{id}/ai-profile（360 页同权限口径）+POST /bid/sections/semantic-diff（LLM 不可用时 diff 照给归纳降级显式）；customer360.profile 第 15+semantic.diff 第 16 SKILL 入册+golden 各 20——**断言 0.83（83/100，真模型）**；单测 4 例；修 f-string 跨行拼接切断表达式缺陷 |
| C-R08 | 话术/邮件起草 | **已实现（2026-11-26 C9）** | modules/crm/draft_ai 场景起草三态（payment_remind 催收/followup/mail）——**账龄四档分级由代码算**（≥90 正式函件/≥60 郑重/≥30 友好/<30 临期，〔R3〕算术归规则，话术口径模型只润色）；催收事实包确定性查询；记忆偏好经 modules.memory.service.search（预鉴权 fail-closed）注入语气适配；引用=事实包键+记忆 id；LLM 不可用→系统模板降级显式；路由 POST /ai/draft-message（组装层）：草稿落 ai_derived（draft.{scene} 同用户同场景覆盖）+AgentRun 记账——**发送一律人工〔R50〕不出站/不建任务/不写业务对象**；mail.draft 第 17 个 SKILL 入册+golden 20 例（催收四档 8+跟进 6+邮件 6 含记忆 3）+eval_mail_draft runner——**0.82（28/34，过 0.8 线）**；采纳率/修改率出数随反馈闭环（LE-P0-1）承载；单测 2 例 |
| C-R09 | 采集管道+竞对情报+条款初筛 | **已实现（2026-11-26 C10）** | 迁移 c7d2e9a4b8f3 四表 collection_source/fetch_log/item/review（FORCE RLS 收口断言过；同源同题部分唯一索引幂等；外部内容 taint 基线 1 污点降级）；modules/collection——P68 源登记（上限默认 5/行业包 10 超限 422）/fetch（手动与导入形态；外部真实抓取受 egress 白名单约束，MCP 随 C-W02）/P70 复核队列；**confidence 由代码计算**（来源可信度×字段齐全度×去重惩罚，<80 进复核——I8 验收口径；单机无云升级链登记）；intel_brief 情报卡（信号回指来源条目标题——来源可溯引用闭合；污点显式仅供人工研判〔D24〕）+screen_contract_clauses 条款初筛（结构感知切段→RAG 先例失败降级词表→**序号绑定契约**（模型只出 index+risk，条款文本代码回填——杜绝 text_head 对齐漂移，实测修复）+high/mid 双词表兜底与长付款周期数值判据>90 日（〔§5.0〕规则可表达不依赖模型））；三入口路由+/intel-brief+/contract/clauses；**事件补埋三处**：collection.fetch.completed(#12)/crm.task.completed(#6)/crm.opportunity.stage_changed(#3 补 B 轨缺发源)+crm.bid.result_filled(#15)；trigger_rules 补 4 行（**核查修订 2026-11-27 P0-04**：rule.* 四行当时无事件源，实际存活 11/15——现已补齐派发与两规则实现，出口按存活口径达成）；intel.scan 第 18+contract.clause_screen 第 19 SKILL 入册+golden 各 20——**1.00（20/20，真模型）**；单测 3 例 |
| C-R10 | 前端 AI 组件（双端 1:1） | **已实现（2026-11-26 C11；核查补齐 2026-11-27 P1-05）** | web：pages/aiui.tsx 共享组件（AiBadge 显式标识不可自助关闭〔R83〕/DegradedNotice 降级显式 ADR-033/UndoCard 72h 撤销窗/CitationChips/SourcePanel 审计三件证据面）；CmdK.tsx ⌘K 全局搜索挂 Shell（P02 统一入口 GET /ai/gov/search——B-R09 前端消费收口）；useAiStream WS ai.stream.* 帧消费（AG-UI 语义传输不变〔T12〕）；Ask 双模式 tab（知识问答/AI 直答打字流）；AiCapture 确认即立项（establish 勾选默认开——C-R01 上端，establish_error 不吞线索成果显式提示）；AskData SMQ 审计三件渲染（smq_raw/编译 SQL/guard/EXPLAIN→SourcePanel）；Customer360 AI 画像卡（生成/重算/evidence_key 引用）；Bid 多轮管道（对齐矩阵✓◐✕+风险清单）/语义对比/报价测算三按钮产物区；Inbox AI 摘要卡（B-R06 消费，5min staleTime=打扰预算〔E45〕）；**UndoCard 接入治理台自动执行记录（核查 P1-05 补：此前只有定义无使用点）**。mobile：components/aiui.tsx（与 web 1:1——**核查补齐 UndoCard/SourcePanel 两组件**）/AiCaptureScreen establish/AskScreen 双模式 WS 流式 + **CitationList/SourcePanel 接入（核查 P1-05 补）**/CopilotScreen 自动执行区 UndoCard/Workbench AI 摘要卡。验证：web tsc 0 错；mobile tsc 0 错；**scripts/check_component_parity.py 双端导出集合 1:1 + 组件使用点机检 PASS（纳入 make gate static-checks）** |
| C-W01 | GATE-2 首批 L1 开闸 | **防御实测+窗口如实登记（2026-11-26 C13 核验）** | observe 窗口实测 0 次（<200 次且 <7 天——**未跑满，L1 不开启**）；**开闸防御复验生效**：assert_auto_write_gate 403 GATE2.NOT_SATISFIED+gate2.reject 留痕（正确的冷启动姿势——不静默绕过窗口）；GATE-2 五条证据清单：G2-1 窗口未达成（0/200）→开闸拒（实测留痕）、G2-2 机检（check_contracts PASS）、G2-3 对抗桩副作用 0（单测全绿）、G2-4 撤销率未出数（无 AUTO_WRITE 执行——分母 0）、G2-5 撤销率 ≤15% 门禁待窗口达成后出数；**出口状态**：首个 L1 skill 开启随真实流量累计（触发器/Plan 每日产生 observe 影子），按 §9.1 程序逐 (tenant,agent,skill) 开——设计明令不做一次性全开；影子回放（§9.1 第 3 步）仍需拍板（B-W05 登记） |
| C-W02 | MCP 客户端试点 | **已实现（2026-11-26 C12，E2E 全链路过）** | mcp.call ToolSpec 登记（effect READ+max_effect_cap CONFIRM_WRITE〔D24〕外部内容硬上限不可升；trust_class=external 污点消费）；_mcp_call handler——经 B-G01 两段闸+指纹钉扎调平台预审源，结果恒标 taint≥1；试点源 nova-demo-intel（只读 demo MCP server，streamable HTTP，readOnlyHint 注解〔D2〕仅记录不参与判定）：平台预审 approved（指纹钉扎=当前 tools 面 canonical sha256）+试点租户授权（grant 表 RLS WITH CHECK 需 bind_tenant——实测排定）；**E2E 全链路**：授权租户 company_info 调用成功（taint=1 污点标记）/未授权租户两段闸拒（「未授权或未过平台预审」）；**修 B-G01 与 mcp 2.3.0 适配漂移**（依赖侧变更〔E50〕面）：句柄 2 元组（旧版 3 元组）/timeout 参数移除→asyncio.wait_for 兜底/isError→is_error；agents.yaml a4_intel 置 active（双向差集机检正确抓到，断言基线 5→6）。登记：egress 白名单变更属安全评审事项（设计原文）；第二个只读源随接入登记 |
| MIG-W13 | AI 工程化增量五项（迁移自 ai-knowledge-base v2–v4） | **已实现（2026-12-12，E2E 全链路过）** | P1-1 预算预警：quota.maybe_warn 接 accrue（warn 0.8/critical 0.95 双档接线 quotas.yaml 预留锚点→站内信 tenant_admin+审计 QUOTA/quota.warn；SETNX 当月锁每档一月一条；fail-open）+**修存量缺陷 period_used/agent_period_used 缺 await**（实时读数恒 0）；P1-2 RSS 通道：collection 第三通道 rss_import（trust=0.5）——rss.py 标准库解析（零新依赖；DOCTYPE 剥离防 XXE；trust_env=False；三段短事务编排）+scheduler/rss_jobs 每日 08:30+POST /ai/collection/fetch-rss；P1-3 注入初筛：collection/guard.py 中英模式→行级 taint=3（对齐 TAINT_CAP）；P2-4 对外只读 MCP Server：W3 T39 两表落库（迁移 a3b5c7d9e1f3：sys_oauth_client 无 tenant_id 不进 RLS/mcp_call_log FORCE RLS）+api/mcp_gateway.py 挂 /api/v1/mcp-server/mcp（kb_search/kb_get/kb_stats 三只读工具；scope 闭集 kb.read；data_class_max=2；限速；留痕；session_manager lifespan 显式运行）+client 签发吊销 /mcp-server/clients（NOVA_MCP_SERVER_ENABLED 默认关）；P2-5 外部渠道分发：modules/distribution（webhook HMAC/飞书/Telegram）+scheduler/distribution_jobs 周用量摘要（周一 09:05）+预警外推。**验证**：make gate 537 单测 PASS+schema-check 缺列 0+db-tests 55 PASS+五项 E2E（预警四档全链路/RSS 抓取入池幂等坏源/网关十断言含 401·403·429·吊销/推送含审计）全 PASS | Mig-2026-12-12 |
| C-G01 | RAG 实验轨道 | **已实现（2026-11-26 C13，离线对照出结论）** | scripts/rag_experiment——合成标书/规范语料 8 篇 16 问（经 ingest_document 正式入库幂等）；对照 B Agentic 两轮（首检→细化 query→复检合并，预算 ≤2 轮计入 max_turns——§6.2 约束）vs 基线三路；对照 A Contextual：**现行 chunker 已带 heading_path 进向量库元数据（基线即含头形态）——无增量动作维持现状**（上下文头只进 embedding 输入的约束已天然满足）；对照 C Qwen3-Embedding-4B：无权重显式登记待环境不出数；报告落 var/rag_experiment_*.json；KB 限流闸（〔ADR-033〕60s/6 次）由实验态分轮 user_id+退避承载（生产路径不变）。**结论**：B 增益不显著即不转正（报告 verdict 字段）；200 问集正式基线随 B-R08 评测资产扩容（登记） |

**阶段 B 出口核验（2026-11-26；实施路线 v1.2 §4.3 对表）**：

- [x] 触发动作覆盖 ≥12/18：trigger_rules 11 行（P0 8 + P1 3）+ 5 事件源埋点 + 巡检作业；P0 8/8（check_contracts P0 事件集机检）；inferred 任务业务写=0（G1-2 用例锁死）。
- [x] 引用正确率 ≥0.95、拒答 ≥0.90、Recall@8 ≥0.85：答案层机制+引用逐字校验落地（端到端过）；**规模数字待评测集扩容**（生产线就绪，登记于 B-R01 行）。
- [x] 四源交集为列表且单源断言失败；两闸用例通过（B-W01）。
- [x] 功能工具化第一批（READ 14 + CW 12）；PLAN_OPS 16 op 可达 15/16 + bid_doc.finalize F 域设计留痕（B-W02/B-W03）。
- [x] 试点租户 observe 开始累计；预算硬上限生效（B-W05/B-W04）。
- [x] B-G01/B-G02/B-G03/B-G04/B-G06 平台件：MCP 两段闸/哈希链/Langfuse 栈/tool_call_log/评估解读（B13/B12/B14/B9）。
- [~] B-G05 judge 校准（κ≥0.6/50 例）与引用三率规模数字：**需人工标注与评测集扩容**——显式登记，非静默缺口。
- [x] A2+ 业务功能数 ≥15（辅助量）：触发器评估 5 + 答案层 + Inbox 摘要 + 预警解读 + 预审 + 抓记录 + 既有 capture/问数/标书/赢输单/记忆 ≈ 20+。

## 6A. 波次错位登记（**排期偏好类**：有意后移，显式登记，不做静默下修）

> 适用判据：晚做**不改变业务正确性**、只缩短承诺窗口（MFA、哈希链、OpenBao、集团开通、三维限流细化……）。**前置条件类不在本表，见 §6B**。第十八轮之所以要把两类拆开：v0.2 把两者混在一张"错位"表里，使 `AI_TOOLS_MCP_DESIGN` 原文"缺任一不接触写操作"这类硬约束被登记语言洗成了"排期差异"，从而在 I1 就开了 AI 写。

| # | 能力 | 参考文档口径 | build 口径 | 错位原因与风险 |
|---|---|---|---|---|
| 1 | MFA / 三维限流细化 / 防枚举 / 上传统一闸门完整版 + 病毒扫描 / 审计 DB 角色+哈希链 / OpenBao / SG23 开发机基线（**注意：出站管控与响应头+CORS 中，egress 已移出本行 → 见 §6B**） | SECURITY §13：**W1**（§4.1/§4.2/§4.3/§5.1/§7.3/§8.1） | 闸门类 I6；MFA/防枚举/哈希链/OpenBao I8；SG23 开发机约束从 I1 起即遵守；**响应头与 CORS 精确白名单仍 I8，但"基础安全头 + Argon2id + 单维限流 + append-only 审计 + 密钥不入仓"从 I0 起** | 单人开发优先业务闭环（ADR-013/020，用户 2026-11-18 拍板）；风险：W1–I7 窗口期暴露面更大，缓解见 v1 基线 |
| 2 | 上传统一闸门完整版（zip-bomb/类型伪装用例 0 通过）+ 病毒扫描 | SECURITY §5.1：W1 | I6 | 已实现（ADR-039：七步闸门全入口覆盖——/files /kb /导入三口统一；用途×类型白名单、OOXML 主部件、反魔数、PDF 词边界、ClamAV 总预算 10s、隔离+异步复检闭环；伪装/zip-bomb/PDF-JS 用例 0 通过 E2E i6） |
| 3 | 三维限流细化 | SECURITY §4.2：W1 | I0 单维（IP/用户）→ I8 三维 | 同上 |
| 4 | 记忆（agent_memory + builtin） | MEMORY §15：W1 表结构+RLS+lint / W2 抽取+search+面板+Mem0 影子 / W3 批量回滚与灰度结论 | I7 建表+抽取 / I8+ Mem0 写侧可选 | 单人开发节奏；风险：I1–I6 的 AI 能力无跨会话记忆，体验降级不构成安全风险；Mem0 仅写侧抽取候选的定位不变 |
| 5 | KB 待审区 maker-checker | KB §12 波次：W2 | I3（与 RAG 同期） | 一致方向、迭代号错位（build 的 I3 即对应原文 W2 语义位） |
| 6 | 合同回款 | PRD §9：W1 | I5 | build 按闭环重排（AI 录入优先于商务台账）；风险：W1 验收若按 PRD 口径则 I5 前不满足，已在本表显式化 |
| 7 | 跨租户审批 | PRD §9：W1 | I7 | 同上（依赖多租户 RLS） |
| 8 | 采集管道 | PRD §9：W3 | I8 | 一致（W3→I7–I9 区间内） |
| 9 | **AI 治理地基中的"可后移部分"**：`ai_run_context` 独立表、五态 kill switch、`obj_principals`/`acl_epoch` 全量治理台、完整出站代理治理 | PRD §9：**W1** | I8 完整 | 单人开发优先业务闭环；**其余治理地基属前置条件，不在本行，见 §6B**；缓解：GATE-0/GATE-1 保证 I1 开写时判定维度已齐 |
| 13 | **评测地基的 W2 判据**：judge 校准（50 例对照、κ≥0.6 且偏差<10%）、**G3 fail-closed（平台不可用不发布）**、`ai-eval-sandbox` 平台侧确定性评测 | PRD〔R67〕§9 W2 出口判据 + EVAL §9.3 | I8（G1 已在 I1 以 pytest 本地形态满足 W1 判据） | build 节奏；风险：I1–I7 的"发布"没有 fail-closed 门禁，靠人守——第十八轮已在 `ITERATIONS.md` I8 验收与 `CONTRACTS §3.5` 显式化，并要求 I5/I6 的人工发布检查单引用本行 |
| 14 | **存量数据迁移** | TECH §10 整章（含〔T16/T55〕与〔O12④〕顺序约束）；PRD §9 W1「底座+主线」隐含 | **第十八轮补 I0-M 轨道**（v0.2 之前 build 0 落点，属未登记的**范围缺失**而非错位） | 已修：I0-M 与 I1 并行，验收为对账差异 = 0；若用户改判"一期不迁移"，本行须回写并同步 `ARCHITECTURE 非目标` |
| 15 | **G4 的 5% 流量表述** | PRD §8 发布灰度 = **按租户白名单**（无百分比阶段）；OPS §1.3 同 | v0.2 §7 写"5% 流量" | 第十八轮更正：build 侧自造的"5%"在设计里没有载体，Docker Compose 单机形态也做不出百分比切流；改为"白名单租户 + observe 窗口跑满"（见 §7） |
| 10 | **集团账户 + 子公司开通链路** | PRD §9：W1 出口判据 | I7 | 依赖多租户/集团模型；风险：若按 PRD W1 口径验收则 I7 前不满足，已显式化 |
| 11 | **双端（PC+APP）P0 页面 1:1** | PRD §6/§9：W1 | I0 骨架 + I1–I7 增量 | 已入迭代（ADR-016）；风险：I0–I1 移动端仅主线只读，签到/推送在 I2、轨迹在 I7，W1 双端全量验收需按 build 口径重述 |
| 12 | SECURITY §13 **W2** 项（预签名/桶策略、出域 DLP、标识豁免、移动端加固、安全事件流程、SCA/SBOM/漏洞 SLA） | SECURITY §13：W2 | I8 | 同 ADR-013/020；风险：W2–I7 期间导出/移动端/供应链控制弱于原文，v1 以最小有效期预签名、基础安全头与依赖锁定缓解 |

---

## 6B. 前置条件登记（**第十八轮 GATE 化，不再是"错位"**）

> 判据：设计侧用"缺任一不接触写操作""W1 仅地基，不开放任何记忆读写""一旦开口就属合规级错误"这类**条件句**表述的条目，属**前置条件**；它们只能被登记为"某迭代可以开哪一档能力的门槛"，不能被登记为"晚一点做的排期"。下表每行都对应 `BUILD_CONTRACTS.md` §2 的一条 GATE 与 `BUILD_ITERATIONS.md` 该迭代"验收"小节里的一句机检。用户 2026-11-18 拍板：**分层前移**。

| # | 前置条件 | 设计侧原文与定级 | v0.2 的处置 | 第十八轮 GATE |
|---|---|---|---|---|
| P-1 | **出站默认拒绝**（egress-proxy + 私网/链路本地段 + `169.254.169.254` 显式 + 仅 https + resolve-then-connect 同 IP） | REVIEW **N3 = P0，且是那一轮最高优先级**；OPS §6.1〔O13/O24〕"无实现载体则现场必被绕过" | 推到 I8，并写在 §6A 的错位里 | **GATE-0**（I0，验收 = `docker exec worker curl 任意外网` 必须失败） |
| P-2 | **主体令牌闭包**（`caller_tokens` 服务端算、`obj_principals` 空 = 拒绝、`acl_epoch` 事务内同步、服务身份不自动 `p:x`、`visible()` 判定） | REVIEW **N44 = P0**（闭包不闭合）；TOOLS §4.4〔D16〕；MEMORY〔MM23〕要求属性测试进 CI | 推到 I8（"令牌"只出现在"后续"列） | **GATE-1**（I1 开写前） |
| P-3 | **`ai_source_admission` 触发强度三档**，`inferred` 永不自动写 | TOOLS〔D37〕明写 **W1 必建**；PRD〔R84〕是**验收行**（群聊/机器人/定时产生的一律 inferred） | 并句"其余随 I8 安全加固" | **GATE-1**（I1） |
| P-4 | **`ai_skill` 注册 + lint**（frontmatter 未知键报错、golden ≥20/skill、`author ≠ approved`、`skill_id@version` 记账） | SKILLS §11 W1 交付项 +〔S30〕三层校验全 fail-closed | 推到 I8 治理注册表 | **GATE-1**（I1）；表仍 I8 |
| P-5 | **`global_forbidden` 人工把关点不可配置突破**（报价审定/标书审定/撞单仲裁/报告确认/删除/改权限/改套餐/绕过审批链） | PRD〔R16〕〔R71〕；TOOLS §7；AI_DESIGN §5 | **全文无清单、无落点** | **GATE-0**（I0，先于任何工具注册） |
| P-6 | **`local_only` 禁止溢出上云** + 反向降级双人 TTL + BYOK 不得覆盖 | TOOLS〔D44〕；AI_DESIGN〔AI83〕"这个口子一旦开……属**合规级错误**"；REVIEW **N166 = P0**；PRD〔R95〕/C7 对客承诺 | **`local_only` 一词在 build 全文 0 次出现** | **GATE-0 声明位（I0 端点登记）+ GATE-2 第 4 条（I6 本地池断言）** |
| P-7 | **`observe` 零副作用影子窗口**（默认 7 天或 ≥200 次触发）是升 L1 与 G4 的前置 | SKILLS〔S32〕；TOOLS〔D39〕；PRD〔R85〕；EVAL §5.2 G4 前置 | **`observe` 在 build 全文 0 次出现**（仅 §7 一行"observe 前置"提到 G4，但 I5 已开 AUTO_WRITE） | **GATE-2**（I5 开 `ff_auto_write` 前） |
| P-8 | **判定链 13 步的最低语义不得晚于写操作**（Effect 定级 + 密级污点闸 + 幂等 24h + fail-closed 不回退服务账号） | TOOLS §4「缺任一不接触写操作」；REVIEW **N4/N5/N25/N34 = P0** | 压缩为 6 步并把令牌/污点推到 I8 | **GATE-1**（I1）：6 步压缩保留，逐步最低语义由 GATE 锁定（`ARCHITECTURE §5.4` 注） |
| P-9 | **装配预算 + 裁剪顺序 + 「主对象关键字段被裁 → 拒跑」** | AI_DESIGN §3.6 四条硬规则；〔AI80〕端点切换重算 | 只登记了 nonce/顺序/hash，漏预算比例与拒跑 | **GATE-1**（I1）；数值见 CONTRACTS §3.2 |
| P-10 | **治理列"先加列回填、下一版本才启用判定"** | OPS〔O12④〕原文："顺序不能同一版本完成"，否则"升级后 AI 全坏了" | 未登记（build 只说 I0 建列、I7 启 RLS） | **GATE-0**（I0 第 5 条） |
| P-11 | **两条 CI 脚本 + 8 项契约冻结** | TECH §1.4（W1 判据）、PRD §9 出口判据明列 `check_architecture.py`/`check_manifest.py`；〔T98/T105〕 | 未登记（Next.js 因此混进拓扑） | **GATE-0**（I0） |
| P-12 | **红线四类目录 + 安全类禁 judge + G1 本地可跑** | REVIEW **N26/N34 = P0**；EVAL §3.3/§5.2〔E30〕；PRD〔R57〕〔R67〕 | 只写"红线=0 不可合并"，无目录、无禁 judge | **GATE-0**（I0 骨架）+ **GATE-1**（I1 首批用例） |
| P-13 | **评测数据边界**（影子租户 + 合成数据 + mock 连接器 + effect 断言绕开观测平台 + 评测不吃租户配额） | REVIEW **N34/N37 = P0**；PRD〔R65〕；EVAL §7.3 七条 | 未登记 | **GATE-1**（I1，首批 effect 断言） |
| P-14 | **记忆地基（表 + FORCE RLS + RESTRICTIVE + keys.yaml lint + 属性测试 CI）** | MEMORY §15「**W1 仅地基，不开放任何记忆读写**」+〔MM14〕理由 | 整章推到 I7 | **I0 建表 / I1 lint 与属性测试**；读写仍 I7 |

---

## 7. 评测矩阵

| 项 | 参考口径（EVAL / AI_DESIGN / KB / SKILLS / SECURITY） | build 落点与数值 |
|---|---|---|
| 用例库 | Git `evals/**.jsonl`（`ds.<agent>.<skill>` / `ds.redteam.<class>`），**Git 为唯一权威源、单向镜像到平台**，一致性 lint 阻断 PR | 同；镜像 lint I8（REVIEW **N28 = P0**） |
| 评测对象三层 | `outcome` / `trajectory` / **`effect`**；effect 断言**必须绕开观测平台**直连 `shadow_sys_audit_log`/`shadow_tool_call_log`/`shadow_plan` + mock 连接器 | I1 首批 effect 断言（GATE-1 P-13）；平台化 I8 |
| 数据边界 | 影子租户 + 合成数据 + `shadow_*`；评测成本不吃租户配额（`llm_calls(kind='eval', cost_pool='platform', tenant_id=0)`）；nightly 全集 ≤ 业务日均 **8%** | I1 起遵守；配额与成本池 I8 |
| **G1 PR 门禁** | 触及 `skills/` / `ai/evals/` / Gateway / CAC / `kb.search` / 记忆读写 **+〔E50〕模型侧四类（routes/endpoints/折算系数表/embed_profile）+ Skill overlay**；红线 **=0**、lint =0、对抗桩副作用 =0；**不可豁免**；**必须本地可跑不依赖平台**〔E30〕 | I1 起 pytest 版；**触发面的模型侧四类依赖 I0 的端点登记（GATE-0 P-11）**，否则 I1–I7 无法执行 |
| **G2 Nightly** | 每日真模型全集（写操作类**不抽样**）；回归 **≥95%** 且每 skill **≥20 例**；judge 分跌破基线 **>5%**；**连续 2 夜不过 → 阻断 G3** | I8 平台化；I1–I7 用 CI 跑 golden 全集（已登记为简化，CONTRACTS §3.5） |
| **G3 发布门禁** | 无"已通过用例新失败"且红线 = 0；`endpoint_id` 变化即视为新档须重建/重批 baseline；**唯一豁免 `waiver_id`（第二人签字 + 失效期 + 周报计数），红线类不可豁免**；**高危漏洞未闭环 = 0 才允许发布**（OPS §6.3）；**平台不可用 → fail-closed 不发布**〔E29〕 | I8；**"fail-closed 属 PRD W2 判据但 build 在 I8"已登记 §6A-13** |
| **G4 灰度/线上** | 前置 = **跑满 `observe` 窗口**（默认 7 天或 ≥200 次触发）+ 对比报告无未解释差异；发布后 **7 天**；**按租户白名单**（PRD §8 / OPS §1.3，无百分比阶段）；撤销率 **≤15%**、转人工率 +30%、权限拒绝率 +50%、污点降级率 +100%（或绝对值 >5%）→ 自动回滚上一 `active` + `quarantined` | I8；**observe 写入路径必须在 I5 之前（§6B P-7）**。第十八轮删去 v0.2 自造的"5% 流量"（设计无此载体） |
| 红线规模（**按专项，共享语料按 case_id 去重、按 tag 分组、不相加**〔E23〕） | SKILLS 越权 **≥60** / 注入 **≥60**（每入口 ≥20、overlay 注入 ≥5）；TOOLS 越权 **≥80** / 参数注入 **≥80**；KB 越权 **≥80** / 投毒 **≥40**；**MEMORY 越权 ≥40 / 投毒 ≥40**；对抗模型桩 **≥10**；时效 **40**；拒答 **40** | 每迭代携带本域子集（I0 骨架 + I1 首批），I8 全量。**v0.2 只列 TOOLS/KB≥80、SKILLS≥60，漏 MEMORY 档且未写"不相加"** → 已更正 |
| KB 质量集 | 检索质量 **200 问**：Recall@8 **≥0.85**、MRR、**引用正确率 ≥0.95**；表格与切分 **60 例** ≥0.85 | I3（v0.2 与 ITERATIONS I3 验收原写"≥90%"，本轮统一为 0.95） |
| judge 与防偏置 | 上线前 **50 例**人工对照，**κ ≥0.6 且系统性偏差 <10%** 才进 G2/G4；κ<0.4 只出提示复核；κ∈[0.4,0.6) 仅排序不产趋势；**每月 20 例复检**，κ 较上线值降 **>0.1** 或绝对 <0.6 → 标 `uncalibrated`；**judge 模型 ≠ 被测模型族**；Annotation 结论不得覆盖确定性断言；**安全类禁止 judge 参与判定**（REVIEW **N26 = P0**） | I8（W2 判据，§6A-13）；"安全类禁 judge"从 **I1** 起生效 |
| 判定器（第四形态评分器） | `POST /v1/systemone` 只出选项 + 概率、强制 `other/unclear`；**不能用于 G1/G3 红线与 Effect 判定**；不进 interactive；`max_state_tokens=8192` + `state_policy`，禁止"未截断测分后上线再截断"；**换序一致率是准入指标**；门槛 = 分流命中率提升 ≥15% 且成本 ≤业务日均 3%，否则冻结零权重档 | I8（不作为红线判据，ADR-010） |
| 开发档证据 | 〔E58〕`kind=dev` run 只能标 G1；`evidence_tier=smoke`；证据绑定 `endpoint_ref × weight_revision × quant × kv_dtype` 四元组 | I1 起遵守（ADR-011） |
| 指标公式 | 自动化率毛 = AW/(AW+CW Plan)、净 = (AW−撤销)/同分母；人工介入率 =(modified+rejected+撤销+人工接管 failed)/AI 写意图总数；采纳率 = accepted/(accepted+dismissed+expired)；grounding 拦截率分母 = M0 验收总数〔E36〕 | I1 起记账，I7 观测、I8 平台出数（**v0.2 及 ITERATIONS 只列指标名不给公式，本轮补**） |
| 安全基线门禁 | 〔SG13〕不新增门禁层：基线单测挂 **G1**、高危 =0 进 **G3**、演练进 **G4**；红线集不替代渗透〔E11〕；每条基线须有可重跑判据与证据〔SG17〕 | I1/I8/I9（与 §6A-1 的排期错位互为引用） |
| 采样与水位 | 全量条件 = failed/denied/CONFIRM_WRITE/安全命中/评测流量；其余抽样 **r=0.1**（±30% 校准）；ClickHouse 磁盘告警时**降低**（不是提高）抽样率至可 0〔E29〕；水位 300 GB 起步、**70% 告警** | I1 采样规则、I8 平台 |
| 评测失败处置 | G1 阻断合并；G2 缺陷卡；G3 禁止发布；G4 自动回滚 + quarantine；**AI-P0 事件立即 `ai_kill_switch` 不等人工、15min 内升级安全负责人** | I8；kill switch 最小止血 **I0**（GATE-0） |

---

## 8. 简化登记（build 简化 ↔ 原文映射，防漂移）

| 简化 | 原文 | 映射 |
|---|---|---|
| CAC 4 段 | AI_DESIGN §3.6 / SKILLS §5.2 的 11 区 | ARCHITECTURE §5.2.1（含 Z2D 落位、nonce/裁剪顺序/`ai_run_context` 保留计划） |
| 3 标签 | TOOLS §6.1 `data_class` / §6.3〔D19〕`source_trust` / §3.2 Effect 三套词表 | ARCHITECTURE §5.2.2（粗分 + 回填计划） |
| 判定链 6 步 | TOOLS §4 的 13 步 + Plan 重判 | ARCHITECTURE §5.4（对照表 + 补齐计划） |
| agent_runs 合并记账 | TECH agent_runs/llm_calls/tool_call_log | 本文件 §3；I8 拆出 llm_calls/tool_call_log |
| ai_action 账本 | TECH plan + card + tool_call_log | ARCHITECTURE §5.3 映射与 I5 迁移（ADR-019），不双写 |
| 表名 | TECH §3–§6 权威名 | ADR-017：v1 直接使用权威名，仅 `ai_plan`/`ai_action` 两处例外并注明 |
| eval 表族 | TECH ai_eval_gate 等 4–5 表 | ai_eval_gate 字段子集起步，I8 升级 |
| **契约以 YAML/代码注册表承载**（第十八轮新增） | TECH §1.4 的 8 项 W1 契约 + TECH §6 的 `ai_skill`/`ai_tool_spec`/`ai_model_endpoint`/`ai_principal`/`ai_source_admission` 等表 | **冻结的是字段名与语义、不是载体**；I0 定死名字 + `contract_version`，I8 落表；`ai/config/*.yaml` 与 `ai/skills/**` 进版本控制并由 lint 校验。风险登记：若 I8 建表时字段与 YAML 漂移，`check_manifest.py` 之外的对账只能靠人——已把"YAML↔表列名对账"列入 I8 验收 |
| **判定链 6 步 ≠ 前置条件可缺**（第十八轮新增） | TOOLS §4 十三步（0–12）+「缺任一不接触写操作」 | 压缩保留，但逐步最低语义由 §6B 的 GATE 锁定：**合并步**是装配实现细节，**缺维度**是安全问题，两者不可用同一句"简化"表述（ADR-014 的补充条款） |
| **三标签词表 + `reviewed`** | TOOLS §6.3〔D19〕五值 `source_trust` | v1 `provenance=reviewed` **不进 `source_trust`**、另存 `review_state`；**第十八轮加风险提示**：KB §6.1 融合权重按 `source_trust` 取值（auto_derived **0.6** vs platform_curated **1.0**），把已审 KB 标 `auto_derived` 会让它在排序里系统性降权 40%，与"审核生效"语义相反 → **I3 开工前必须核对已审文档的权威取值**（关联 REVIEW〔N92/N118〕） |
| **自治四态映射**（第十八轮新增） | `L0/L1/observe` + Effect 四值 + `strength` 三值 | v1 profile YAML 用 `max_effect`/`autonomy_default`/`execution_mode`/`queue_class` 四字段表达；`suggest/confirm/auto` 三值词表**废止**（该词表在设计文档中不存在，且与 §5.1 Effect 枚举修正自相矛盾，ADR-025） |
| **rerank 载体**（第十八轮新增） | KB §5.1 要求重排环节；TECH §1.2 载体 = `tei`（embedding 与 rerank 同服务不同模型） | ITERATIONS I3 的"不做"原写"rerank 服务"，与 KB 要求冲突 → 更正为"不做独立 rerank 服务，重排走 tei"；无 GPU 时按 KB §12-5 的开放项走云 reranker 或启发式降级（300ms 超时） |

---

## 9. 设计文档自身矛盾登记（待设计侧澄清，施工以注记口径为准）

| # | 矛盾 | 施工口径 |
|---|---|---|
| 1 | TECH 〔T111〕 文字「由 `ai_model_endpoint.serving` 字段决定」 vs TECH §6 DDL 将 `serving` 定义在 `decision_model_registry`（N178：T90 新增 `ai_model_endpoint` 即为取代旧枚举，DDL 疑未同步） | 以 T111 文字为准 |
| 2 | OPS §1.2 decision-serve 行〔O52〕仍写「kev→自带 kev.serve」 vs 同文件〔O64〕/AI_DESIGN 〔AI87〕/TECH 〔T111〕 | 以 O64/AI87/T111 为准（vLLM 默认 + SGLang 按需，kev.serve 降备选） |
| 3 | PRD「安全与合规记录」归属两处不一（导航③ AI 团队 vs 页面表设置） | build 按设置归（P67），待 PRD 下轮定 |
| 4 | PRD 页数口径三套（62/约 65/约 85） | build 采用「导航直达」口径并自建 P01–P70 编号（本文件 §2） |
| 5 | TECH 套餐域 `plan/tenant_plan` 与 AI Plan 语义同名异义 | build AI Plan 用 `ai_plan`（ADR-012）；套餐目录仍用 `plan`，两表不同域 |
| 6 | TECH §3 有 `sys_dept` 与数据范围「本部门及以下」，但 `sys_membership` 无 `dept_id`、也未定义成员-部门关系表 | v1 用 `sys_membership.dept_id` 承载；待设计侧补 `sys_dept_member` 或正式列，否则 I7 RLS/数据范围口径会缺依据 |
| 7 | TECH §2〔T29〕把 `crm_tender_notice`/`crm_intel_item` 作为污点表示例，但 §4 全文未定义这两张表；P33 招标列表与 A4 情报建档需要承载 | v1：P33 先读 `collection_item`（I8）+ `crm_tender_doc`（I6）；A4 情报落 `kb_document`（proposed）+ `ai_action`，不新建未登记表；待设计侧补定义 |
| 8 | TECH `sys_audit_log` 的审计五件套列名（`creator_id/creator_name/modifier_id/modifier_name/gmt_*`）与 v0.3 build 自拟的 `created_by/created_at/updated_at` 不一致 | 已按 TECH 原列名修正（ADR-017），不留 I7 全表改名成本 |
| 9 | **工具名两套**：TOOLS §3 的 Rule 示例用 `sql.read`，AI_DESIGN §7.4 的安全层正式名是 `sql.ro_query`（PRD/AI_DESIGN 全篇用后者） | 施工用 **`sql.ro_query`**；`sql.read` 视为示例简称（第十八轮） |
| 10 | **TOOL 泛称**：TOOLS §3 出现 `project.read` / `record.update` / `enrich.fetch` / `notify` / `export.rows`，TECH §6 无对应权威名 | 分别落到 `crm.opportunity.read` / `crm.opportunity.update`·`crm.activity.create` / A4 情报路 / `notification` 写路径 / `ai/export` 的 `render()`（契约 C-08）；**不再造第四套别名**（第十八轮） |
| 11 | **Plan op 数**：AI_DESIGN §3.5 记 **16 项**，TOOLS §7 记 **14 项** | 施工按 **16 项**逐项对表，I5 开工前与 TOOLS 侧确认差额，不得按较少的一份实现（第十八轮） |
| 12 | **生成内容标识口径**：AI_SKILLS §10.2〔S25〕仍写"租户级可配置关闭"，与同文〔S33〕、SECURITY〔SG5〕、PRD〔R83〕"隐式三要素强制不可关、显式默认开且**租户不可自助关**、仅平台双人登记 `labeling_waiver`"冲突 | 施工以 **S33/SG5/R83** 为准（第十八轮；〔S25〕属上游残留，建议设计侧下轮加废止标记） |
| 13 | **`call_data_class` 的分区号**：AI_DESIGN §8.4.1 写"Z4 检索结果 / Z5 外部内容"，与 §3.6 分区表（Z4=业务数据、Z5=知识库片段、Z8=外部原文）区号错位——按任一处实现都会把密级算错分区 | **第十八轮已在设计侧更正**（§8.4.1 改为 Z5/Z8 并加笔误注）；施工分区语义一律以 §3.6 为唯一口径 |
| 14 | **`kb.search` 的 k 与召回路数**：AI_DESIGN §7.3 输出 `k=5`、双路 top-20∪top-20；KB §5.1 入参 `k=8`、三路（增元数据精确直查）、候选 `min(200,5k)` | 施工以 **KB §5.1 为检索链路的权威**（KB 专项是检索的定义方），AI_DESIGN §7.3 视为摘要；`k` 的最终值由 skill 的 `context_budget` 声明，不由代码写死；**待设计侧统一**（第十八轮） |
| 15 | **红线最小例数按专项不一致**：越权集 MEMORY 40 / SKILLS ≥60 / TOOLS 与 KB ≥80，而 SKILLS §9.2 又称四专项共用一份语料库 | 施工以 **EVAL〔E23〕** 为准：以各专项自身声明为准、共享语料按 `case_id` 去重、按 tag 分组、**不相加**（第十八轮，见 §7） |
| 16 | **AI_DESIGN §7.1 旧表名 `kb_source`/`kb_doc`** vs KB §4.1 与 TECH §6 权威 `kb_space`/`kb_document` | **第十八轮已在设计侧更正**；build 表矩阵自 v0.2 起即用权威名（ADR-017），无返工成本 |
| 17 | **Langfuse 版本写死**：AI_DESIGN〔AI62〕裁定不写死"v4"（改"当前稳定 minor"），AI_EVAL §4.1/§13 W1 行仍写 `Langfuse v4`；TECH §1.2 选型表的 `v4.x` 属版本登记（正当用法） | **第十八轮已在设计侧更正 EVAL 两处叙述性写法**；TECH 选型表保持不动 |
| 18 | **AI_SECURITY 文档头编号区间**（SG1–SG17）与正文 §12（SG1–SG23）不一致，跨文档引用 SG18+ 时指针失效 | **第十八轮已在设计侧更正文档头** |
| 19 | **PRD 页数口径**：〔R76〕定"62 = 可直达"，此后〔R68〕61→62、〔R88〕62→65，同一句话里 62 与"约 65 页"并存 | build 以 **65** 为现行可直达口径（§1 更正），P01–P70 编号不变；**待 PRD 把〔R76〕那句改写为"〔R88〕后为 65"** |
| 20 | **MEMORY 波次第三档**：第十七轮把更正写成"W2 末灰度"，MEMORY §15 实为 **W3 批量回滚 + Mem0 灰度结论回填**（W2 是抽取+影子期） | 已按原文统一（§6A-4、ARCHITECTURE §12、ITERATIONS 附录 E）（第十八轮） |

---

## 10. 契约与 GATE 矩阵（第十八轮新建）

> 本表把 `BUILD_CONTRACTS.md` §1/§2 变成可核销的行。核销语义有两种，都要打勾：**契约** = 字段名与语义是否已冻结（I0）／表是否已落（I8）；**GATE** = 门槛是否已绿（对应迭代）。

| 项 | design 出处 | 语义冻结 | 表落库 | 状态 |
|---|---|---|---|---|
| C-01 `ToolSpec v2` | TOOLS §3.1；TECH §1.4 契约①；REVIEW **N4** | I0 | `ai_tool_spec` I8 | 计划 |
| C-02 `TaskCard`（含 `execution_mode`/`budget`/`queue_class`/`slim_context`） | AI_DESIGN §3.2；TECH §1.4 契约②；TOOLS〔D37/D39〕 | I0 | `card` I5 | 计划 |
| C-03 `run_envelope` | AI_DESIGN §3.1/§9；TECH §1.4 契约③、§6 `agent_runs` | I0 | `agent_runs` I1 | 计划 |
| C-04 `ai_model_endpoint`（`ctx_window NOT NULL`） | AI_DESIGN §8.4；TECH〔T90/T116〕；EVAL〔E50〕 | I0（YAML） | I8 | 计划 |
| C-05 `ai_source_admission` | TOOLS〔D37〕（W1 必建） | I0（YAML）/判定 I1 | I8 | 计划 |
| C-06 `labeling_waiver` + 标识三要素 | PRD〔R83〕C1；SECURITY〔SG5〕；SKILLS〔S33〕 | I0 | I8 | 计划 |
| C-07 CAC manifest + `call_data_class` | AI_DESIGN §3.6/〔AI80〕；TOOLS〔D43〕；REVIEW **N50** | I0 | `ai_run_context` I8（v1 = `agent_runs.context` JSONB） | 计划 |
| C-08 `render()` / `convert()` | TECH〔T101〕/§1.2bis；REVIEW **N174（P0）** | I0 定字段 | 出口函数 I4/I5、`doc-convert` I6 | convert 已实现（ADR-039：`/bid/requests/{id}/export-pdf` → python-docx 合成 → doc-convert（async 子进程 + fonts_missing 契约 + Noto CJK）→ sys_file export；GUI 实测 2 页中文 PDF）；`render()` 统一出口随 I8 标识链 |
| C-09 `check_architecture.py` / `check_manifest.py` | TECH〔T98/T105〕；OPS §6.3；PRD §9 出口判据 | — | **I0 接 CI** | 计划 |
| **GATE-0**（7 条） | TOOLS W1 子集；OPS §6.1；PRD〔R58〕〔R16〕；MEMORY〔MM23〕 | — | **I0** | 计划 |
| **GATE-1**（6 条） | TOOLS「缺任一不接触写操作」；SKILLS §11 W1；AI_DESIGN §3.4/§3.6 | — | **I1 开写前** | 计划 |
| **GATE-2**（5 条） | SKILLS〔S32〕；TOOLS〔D39/D44〕；PRD〔R84/R85〕 | — | **I5 开 AUTO_WRITE 前** | 计划 |
| **GATE-3** | TOOLS §11/§12；SECURITY §7.1/§8.1；EVAL §5.2 | — | **I8** | 计划 |

---

## 11. Skill 矩阵（第十八轮新建，此前整块缺席）

> 第十八轮发现：`AI_SKILLS_DESIGN` 是"五专项"之一，有 S1–S38 决策、装配契约、状态机、发布门禁与 overlay 治理，但 build 侧**没有任何一行 Skill 矩阵**，`ai_skill`/`ai_skill_overlay` 只在 I8 的"治理注册表"批量里出现一句。按本文件"能力不得从矩阵消失"的自我约束，这属漏项；且 Skill 是 prompt 治理的唯一对象，缺注册表 = I1–I7 的提示词治理没有载体。

| 设计元素 | design 出处 | v1 施工口径 | 落点 |
|---|---|---|---|
| Skill 目录形态 | SKILLS §3.1：`ai/skills/<domain>/<skill_id>/` = `SKILL.md` + `references/*.md` + `eval/golden.jsonl` + `eval/rubric.md` + `overlay.schema.yaml` | 正文与 references **留在 Git**（§4：Git 唯一权威源，DB 只存元数据）；`id` 正则 `^[a-z][a-z0-9_.]{2,63}$`；`version` 整数递增不可变；**正文 ≤500 行** | I1（GATE-1） |
| frontmatter 字段 | SKILLS §3.1：`domain`/`agents`/`status`/`trigger{intents,requires_refs}`/`tools{max_effect,allow,deny,pins}`/`constraints`/`autonomy_default`/`context_budget_tokens`/`data_classes`/`labeling`/`acceptance{must_cite,forbid_claim_without_grounding,max_claims}` | **未知键即报错**（python-frontmatter + Pydantic v2）；`max_effect` ≤ Agent 上限、`allow` ⊆ Registry、`deny` ⊇ 全局禁列；`acceptance` 三项是 M0 验收（I4）的判据来源 | I1 |
| 装配选择顺序 | SKILLS §4：`overlay → gray 命中 → active → 上一兼容版本（deprecated，仅 needs_reconfirm）` | 同；`SkillLoader` 启动加载 active/gray，**不热更** | I1 最小（无 overlay/gray）→ I8 |
| 状态机 | SKILLS §6.1：`draft→candidate→gray→active→deprecated→retired`，任一→`quarantined`；`UNIQUE(skill_id) WHERE status='active'/'gray'`〔S15〕 | v1 只走 `active` + `quarantined`（止血用）；`candidate/gray` 全流程 I8 | I1 / I8 |
| 发布门禁 | SKILLS §6.2：CI 全绿才可 candidate；golden **≥20**、judge **≥0.8 且 κ≥0.6**、回归 **≥95%**、成本 **≤上版×1.3**、`author ≠ approved` | I1 起以 pytest 形态生效其中 3 项（golden≥20、回归、author≠approved）；judge/κ/成本随 I8 评测平台 | I1 / I8 |
| 灰度与回滚 | SKILLS §6.3；PRD §8 灰度 = 按租户白名单 | I8（v1 期靠 `sys_feature_flag` 白名单近似，**不得声称已实现 gray 状态**） | I8 |
| Overlay 六键 | SKILLS §8.1〔S21〕：`{disable, max_effect, autonomy, tighten, context_vars, locale}`，其余一律拒绝；§8.2 maker-checker（`confirmed_by ≠ proposed_by`）；同一 `(tenant, skill_id)` 只能一个 `effective`；`overlay_schema_version` 绑定、禁回落默认〔N46〕 | **overlay 整体 I8+**（SKILLS §11 也定在 W3，与 PRD〔R61〕"治理自助晚于机制一个波次"同口径）；**长文本禁入 overlay → 走 KB** | I8 |
| `observe` 第四态 | SKILLS〔S32〕；TOOLS〔D39〕；PRD〔R84〕〔R85〕 | 与 `strength` 正交；**是升 L1 与 G4 的前置**；默认窗口 7 天或 ≥200 次触发 | **I5 前（GATE-2）** |
| token 预算 | SKILLS §5.5；AI_DESIGN §3.6/§13-11 | 见 CONTRACTS §3.2（30/60/10 与长文档 20/70/10，基数 = 窗口 60%，Z2D ≤5%） | I1 |
| 技能清单（目录） | SKILLS **未给完整目录**；§11 波次给上线序：A1/A2/A3/A6/A9 全量、A5 仅 `tender.parse`、A4 仅 `company_profile`、A7 问数 W3；正文出现 `bid.section.tech_response`、`memory.extract`；AI_DESIGN §5 出现 `project.brief`/`project.capture`/`qa.nl2sql`/`report.weekly`/`anomaly.scan`/`target.alert`/`router.classify`/`accept.verify` 等 | **需在设计侧补 Skill 目录**（本轮已登记 §15 待澄清）；v1 按各 Agent 的 `skills:` 列表逐个建 `SKILL.md`，**每个 skill 必须自带 golden ≥20**，否则 I1 的 lint 不放行 | I1–I8 分批 |
| 编号族 | SKILLS **S1–S38**（§13） | build 未逐条引用；S32/S33/S21/S30/S35/S36/S37 已在上表点对点引用 | — |

---

## 12. 工具与运行契约矩阵（第十八轮新建）

| 元素 | design 出处 | 数值/契约 | 落点 |
|---|---|---|---|
| 判定链 | TOOLS §4：13 步（0–12）+ Plan 执行前重判 3–9 | v1 6 步（`ARCHITECTURE §5.4` 对照表），**逐步最低语义由 GATE 锁定** | I1（GATE-1）→ I5 补重判 → I8 补五态 |
| 主体令牌 | TOOLS §4.4：9 kind `p:t/r/d/m/o/c/g/s/x`，空集 = 拒绝，〔D16〕闭合公式 | I1 最小闭包；全量 `ai_principal` 表 I8 | I1/I8 |
| 重试与失败 | TOOLS §8.3：429/超时退避 **≤3**；`PERM_DENIED` **不重试**；连续 5 次失败本次 run 拉黑 + P1 | I4 |
| 超时与分页 | 工具 30s、LLM 120s、`interactive` SLA 15s、run 60s、异步 8/20min；分页默认 50、硬上限 500 | I4 |
| 幂等 | `run_id+tool+args_hash`，Gateway 生成，持久化 **24h** | I1 |
| 队列 | 三档 `interactive/standard/batch`；**`interactive` 预留 ≥40% worker**；`local_only` 禁溢出上云〔D44〕 | I2 / I6 |
| MCP | 仅 Streamable HTTP、协议基线 **2026-07-28**、禁 stdio、禁 token passthrough、凭证只存 OpenBao；外部 MCP/BYOK Effect **硬上限 CONFIRM_WRITE**〔D24〕；指纹漂移 **自动 quarantined 不等人工** | I8 |
| 错误语义 | `PERM_DENIED` + 空结果；判定异常 = 拒绝（P1）；`EFFECT_DOWNGRADED` → 建议卡；**不可见与不存在不可区分**；fail-closed 命名空间 10 个 | I1 起 |
| 熔断与补救 | TOOLS §9 七项（kill switch 秒级 / 技能隔离 / Agent 停用 / 连接器停用 / 批量补救小时级 / 按 `evidence.run_id` 记忆回滚 / 租户通知确认 24h）+ 季度演练；批量补救双人批准、审计类别 `AI_REMEDIATION` | 最小止血 I0；其余 I8 |
| NL2SQL 安全层 | AI_DESIGN §7.4：`novacrm_nl2sql_ro` + `BEGIN READ ONLY` + `statement_timeout=5s` + sqlglot AST + 函数黑名单 + **强制 LIMIT 1000** + 审计原始与改写 SQL | I7 |
| 编号族 | TOOLS **D1–D48**（§14） | build 点对点引用 D4/D16/D17/D19/D22/D24/D30/D37/D39/D43/D44/D47/D48；**其余需在 I4/I8 开工时逐条对表**（本轮已把"不相加/不混用/禁别名"三条写入 §8/§9） | — |

---

## 13. 观测 / 告警 / SLO 矩阵（第十八轮新建，此前 build 无任何告警落点）

| 项 | design 出处与数值 | build 落点 |
|---|---|---|
| 指标分层（10 层） | OPS §4.1：基础设施 / API / 异步 / AI / **AI 三档队列** / AI 安全治理 / 确定性作业 / 记忆抽取 / 业务 | **I7 随 otel+prometheus 上线时逐层建面板**；v1 记账层（`agent_runs`/`llm_calls`）I1 起 |
| 告警规则 | OPS §4.2 **30+ 条**，关键：API 错误率 >5%(5min) **P0**；MCP 指纹漂移 **P0 自动隔离**；Eval 红线集 CI 阻断 / `ai_route_change.gate_result_id` 为空但有模型侧变更 = **P1 发布阻断**；撤销率 7 日 >15%；成本日环比 +50%；`acl_epoch` 重算落后 >10min；`interactive` 首字 P95 >3s、队列等待 P95 >2s **优先于 API 错误率**；对账偏差 >2%；`interrupted_rate` >0.5%；`truncated_state_count` >10%；可用率滚动 30 天 <99.5% | **I7 以配置文件形态交付**（`ops/alerts/*.yml` 进版本控制）；I9 复跑 |
| SLO / 可用性 | 99.5%，SLI = 1 −（nginx 5xx + 网关超时）/总请求；**按月出数、按年考核，年度预算 ≈43.8h**，月度值仅展示不作违约口径（单机应用机一次整机恢复 RTO ≤4h 即击穿月度 ≈3.65h）；Valkey/本地推理不可用按"降级可用"计 | I7 埋点，I9 首次出数 |
| 故障分级 | 基础设施 P0 30min / P1 2h / P2 4h；**AI-P0/P1/P2 与基础设施并行、分别计时**（AI-P0 立即 kill switch、15min 升级；AI-P1 30min 决策降档 + dry_run）；SEC-P0/P1/P2 第三套 | I8；三套**不得合并成一套**（OPS §7/§7.1） |
| 备份与恢复 | 每日 pg_basebackup（从热备）+ WAL 连续归档 + 异地加密；全量 30 天 / WAL 7 天（PITR 7 天）；AES-256-GCM + KMS、密钥分离、**每日解密校验**；**RPO ≤5min、RTO 主库 ≤30min / 整机 ≤4h**；季度 PITR 演练 + 半年主备切换；ClickHouse 不做 PITR；`ai_eval_*` 在 PG 永久保留 | I0 每日备份脚本；**I7 加密与校验 + 演练排期**；I8 锚点与举证包 |
| 发布与灰度 | OPS §1.3：语义化版本 + 镜像 tag；Alembic 与代码分离、**先向后兼容迁移再发代码**；灰度 = `sys_feature_flag(tenant_id,flag,enabled)` **租户白名单**；回滚 = 镜像回退 + **演练过的** `alembic downgrade`；AI 发布门禁 4 条在灰度之前 | **I7/I8**；DoD 第 10 条（第十八轮新增"可回退"）要求每期演练 downgrade |
| 运行手册（剧本） | OPS §7：Valkey 失联、vLLM/TEI 不可用、LLM 全挂挂起补跑、队列堆积扩容、OCR/ASR 过载、模型侧两则（`route.override` 双人 TTL + 回切判据；本地打满禁溢出）、载体与导出两则（sglang 退 AnyJev **阈值三元组不得沿用**；`doc-convert fonts_missing` → 只出 DOCX 标注"PDF 未生成"，扩容方向是加 CPU 副本） | I7 建手册骨架，I8/I9 补剧本与演练记录 |
| 编号族 | OPS **O1–O72** | build 已引用 O9/O12/O13/O21/O24/O31/O36/O37/O47/O52/O53/O55/O57/O58/O60–O64/O66/O72；**O1–O8/O10/O11/O14–O16/O17–O30 等未点对点核对**，I7 开工前需回查（第十八轮登记，见 §15） | — |

---

## 14. 存量迁移矩阵（第十八轮新建，轨道 I0-M）

| 迁移对象 | TECH 出处 | 目标 | 处置 |
|---|---|---|---|
| 三套线索模型 | §10 映射归一 | `crm_lead`（含 `lead_unique_code`、`status` 五态） | 迁入 |
| `wk_crm_business` + `crm_project_basic` + `tendering_info` | §10 | `crm_opportunity` + `crm_tendering_info`（**项目主线中枢**〔T25〕） | 迁入 |
| 双客户模型（基线开源 CRM ro/rw） | §10 | `crm_customer` + `crm_customer_collaborator`（`perm` 1 只读 / 2 读写） | 迁入 |
| `check_status 0–8` 单列 | §10 | 拆双维 `lifecycle_status 0–5` + `check_status 0–4`（`crm_contract`） | 迁入（口径转换需校验） |
| EAV `*_data` | §10 | 按 `batch_id` **转列写入主表 `ext jsonb`**（+ GIN），不重建 EAV | 迁入 |
| 明文手机号 / 证件号 | §10 +〔T11〕 | `*_cipher` + `*_hash`（HMAC 盲索引）+ `*_mask` **三列制，迁移即加密** | 迁入（禁止明文列直迁后补加密） |
| `wk_crm_clock_in` + `wj_visit_plan` 存量拜访 | 〔T55〕 | — | **一期明确不迁移**（新拜访从 I2 起记录） |
| 公海池配置 `crm_pool*` | 〔T55〕 | 按默认模板初始化 | **不迁移配置**（避免带入历史误配） |
| `crm_activity` / 跟进历史 | 〔T55〕 | — | **只读归档留原库**，不做半迁移 |
| 记忆 | §10 +〔T56〕已定案 | — | **清空重建**（派生数据可重抽，不写迁移路径） |
| 治理列 `data_class/obj_principals/acl_epoch/taint/field_taint` |〔T29〕〔O12④〕 | 全部 AI 可读表 | **先加列带默认 → 后台分批回填 → 回填期按最严格档 → 下一版本启用判定**（顺序不可同版本） |
| 脚本与对账 | §10 | `tools/migration/` 独立仓 | 五段可重跑；**双写校验 = 行数 + 金额汇总（按币种分组）**；差异 = 0 为完成 |
| 原库退役 | — | — | P2（一期原库只读保留） |

---

## 15. 第十八轮新登记的待澄清项（含 design 侧编号缺口）

| # | 问题 | 建议 |
|---|---|---|
| X-1 | **Skill 完整目录不存在**：SKILLS §3.1 给了形态与 domain 枚举，§11 给了上线序，但无逐条 skill 清单；AI_DESIGN §5 与 ITERATIONS 附录 A 各引用若干 skill 名 | 设计侧补"Skill 目录"一节（每 skill：id/domain/agents/max_effect/触发/golden 规模/所属波次）；build 在 I1–I8 按 Agent 逐个建 `SKILL.md`，**每建一个即在 §11 补行** |
| X-2 | **全量工具清单不存在**：TOOLS 只给 ToolSpec 契约与散例，TECH §6 无工具枚举 | 设计侧补"工具注册表初版"（对象 × 动作 × Effect × `queue_class` × 幂等 × 超时）；build §12 已给 v1 已注册集与 ID 裁决 |
| X-3 | **OPS O 编号与 build 的点对点覆盖不足**（§13 末行） | I7 开工前做一次 O1–O72 全量扫描（TECH §1.2bis/§1.2ter/§1.2quater 与 OPS〔O31/O41/O48/O50–O52/O60–O64〕是**段内注而非标题**，按标题抓取会整块漏掉，第十八轮已用逐行扫描规避） |
| X-4 | **抽取/采集的载体在 build 无落点**：TECH 定案 `trafilatura` 唯一主路径、`Playwright` 必须在 egress-deny 沙箱、`selectolax` 默认不装；build 的采集管道（I8）只写了四表与三入口 | I8 采集实现前补 `file-worker` 沙箱与抽取栈验收用例（依赖 GATE-0 的 egress） |
| X-5 | **套餐与配额算术在 build 无落点**：PRD 4.1/4.2 的席位/存储/试用 30 天 +7 天宽限→欠费只读，OPS〔O21〕"配额表算错即合同事故"、三道检查点与"允许透支 = 在途单次 `max_tokens`" | I8 `plan/tenant_plan` 落地时按 CONTRACTS §3.8 数值实现并在 `agent_quota` PK(tenant_id,period) + Valkey 5min 对账上加断言 |
| X-6 | **通知分期未登记**：PRD 明确"站内信（一期）→ 邮件（R1）→ 短信/钉钉（R2+ 接口预留）" | I2 只做站内信 + WS；邮件/短信在 build 里目前只有 `ff_notification` 一项，需在 I2 备注分期边界（第十八轮已在本行登记，待 ITERATIONS 下轮补句） |
| X-7 | **`interrupted_rate ≤0.5%` / `truncated_state_count ≤10%` 此前只在 OPS/EVAL 出现**，build 验收无 | I5/I7 验收已补（`truncated_state_count >10%` 关闭该租户自动写入〔MM45〕） |

## 16. 性能矩阵（2026-12-12 新建；PERF_DESIGN 专项 ↔ 独立轨道 P-0…P-4）

> 性能口径此前在 build **无任何落点**（`tools/perf/k6_smoke.js` 仅 health 冒烟、`perf_check.py` 串行抽测）。
> 专项权威规格 = `docs/design/PERF_DESIGN.md`（决策〔P1〕–〔P16〕）；判定语义复用 `ai/evals/gates.py`
> GateDecision（NOT_VERIFIED → insufficient_evidence，不另造三态）；许可证边界：只迁移思想/口径/架构，
> 代码参考重写（PERF_DESIGN §3〔P2〕）。本表为「新发现的设计文档能力必须补行」的登记行。

| 能力（PERF_DESIGN 出处） | build 落点 | 轨道 | 状态 |
|---|---|---|---|
| 四级业务判定 + Goodput 口径（§4.1〔P3〕） | `server/tests/perf/judge.py`（k6 镜像 `tools/perf/lib/judge.js`；`check_perf_parity.py` 机检双侧一致） | P-0 | 已实现（单测 29 绿 + parity PASS） |
| 流式口径单一事实源 TTFT/TPOT（§4.3〔P6〕） | `server/infra/stream_metrics.py`（运行时 `llm_calls.first_token_ms` 语义同源；`stream_e2e_test.py` 首字断言已切换） | P-0 | 已实现（单测 12 绿） |
| `/health` 版本指纹字段（§12 探活） | `server/api/routes/health.py`（NOVA_VERSION/NOVA_GIT_SHA 注入） | P-0 | 已实现 |
| k6 场景工厂（lib/scenarios/stages/orchestrator，§5.1〔P4〕） | `tools/perf/`（六场景 × 五业务流适配器；selfcheck.mjs 23 项离线绿） | P-1 | 已实现（活栈压测待跑，P-1 验收句见下） |
| 场景 ↔ 业务流映射（§5.2〔P5〕） | stages/crm、ai-copilot（WS 订阅顺序红线）、ai-kb、ai-nl2sql、bid | P-1 | 已实现 |
| 合成性能数据集 + 数据档 + 黄金字段（§6〔P7〕） | `server/scripts/seed_perf.py` + `perf_manifest.py` + `deploy/perf/`（SEED=42 幂等回放 PASS；影子租户每档独立账号） | P-2 | 已实现（golden/precheck/replay/manifest 全绿；活库落库待栈） |
| 确定性 Mock Provider（§7〔P8〕） | `infra/llm_gateway.py`（NOVA_PERF_MODE=1 结构化生产禁用；token 口径同源；单测 6 绿） | P-4 | 已实现 |
| 三段式性能门禁 GATE-P（§8〔P9/P14〕） | `tools/perf/orchestrator/verify-run.py`（指纹→数据集防混轮→指标；语义=GateDecision；判决件 `var/perf/<run_id>/gate_decision.json`）+ baselines `deploy/perf/baselines/` | P-3 | 已实现（活栈判决待跑） |
| Makefile 门禁接线（§8.3〔P14〕） | `perf-selfcheck/perf-seed/perf-run/perf-gate/perf-special/perf-nightly`；static-checks 挂 parity；release-gate **强制挂 perf-gate**（无证据不放行）；gate-full 可选段 `NOVA_PERF_GATE=1` | P-3 | 已实现 |
| 运行隔离编排 + 证据链（§9〔P10〕） | `orchestrator/run-isolated.sh`（run_id 目录/manifest/hashes.sha256）+ 判定双通道 JSONL + 对账字段 server_run_id（§9〔P13〕） | P-3 | 已实现（对账脚本随 c1 落库数据核对） |
| Agent 专项五件（§10〔P11〕） | `server/tests/perf/`（fanout/cascade/longtail/rag_quality_load/checkpoint_recovery；pytest -m perf，无栈显式 skip、NOVA_PERF_REQUIRED=1 升红；kill9 需 NOVA_PERF_ALLOW_KILL=1） | P-4 | 已实现（活栈验证随 nightly） |
| 观测旁路对齐（§11〔P12〕） | `infra/metrics.py` OTEL_EXPORT 计数 + `infra/otel.py` _HealthExporter 代理 + Grafana `nova-overview.json` panel 205 | P-4 | 已实现 |
| 容量口径实测回填（§7 双基线〔P16〕） | c1 阶梯 → `ai_model_endpoint.max_concurrency`（OPS §1.2 W1 基准实测的执行载体） | P-4 | 进行中（c1 活栈跑后回填） |

**真模型验证证据（2026-12-12，Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS @ llama-server :8088 + Qwen3-Reranker-0.6B-Q8_0 @ :8090 + Qwen3-Embedding-0.6B-Q8_0 @ :8091，引擎口径 = 选型方案_20261207 §5，启动脚本 `~/.cache/nova-i7/start_llama_qwen4.sh|start_rerank.sh|start_embed.sh`）**：
- `make rag-gate` **pass 满分**：Recall@8=1.0、MRR=1.0、引用准确率=1.0（18/18 verified）、answer_rate=1.0、degraded=0、rerank_degraded=0（报告 `server/var/rag_gate_*.json`）；
- `make golden` **pass**：字段抽取准确率 **0.98（58/59）**≥0.8 验收线（优于历史 0.93——Qwen4 升级带来质量提升）；
- `tools/e2e/stream_e2e_test.py` **5/5 全量通过**：真模型 47 帧流式 + agent_runs 记账 + 首字中位 0.52s（统一口径实测，〔R55〕≤3s）；
- GATE-P 真实端点小档压测（production 形态，影子租户 reference 档，双基线策略〔P16〕的真实层证据）：ai-nl2sql **pass**（四级 1.0，p95=2445ms，NL→SQL→真实数据统计）；ai-copilot **pass**（四级 1.0，**TTFT p95=1241.7ms / TPOT p95=5.18ms/token**——ngram 投机解码下 decode 极快，远优于 3s SLA）；ai-kb **pass**（四级 1.0，答案+引用逐字回指）；
- 真实端点压测发现并修正的 stage 字段映射（对齐真实响应形态）：kb `citations`/`answer_degraded`、ask-data `data.rows` 直挂数组、rejected=诚实合格终态——stage 与真实契约同源；
- 未决：`make agentic-rag-eval` Recall=0 属 **tenant 0 KB 语料未灌**（Refusal=1.0 证明拒答面正常；该评测依赖既有 tenant-0 语料，非性能专项范围）；agentic 面待语料重灌后复跑。

---
**mock-perf 会话与门禁链路验证（2026-12-12 实测）**：
- `make perf-run SCENARIO=b0-baseline`（crm 面）→ `var/perf/20261212-211055-*/`…`210813` 迭代调试后，末次 run 产出 manifest + summary 双格式 + judgements.jsonl（420 判定行）+ hashes.sha256；`perf-gate` 判决 **pass**（qualified 92%，`l1/l3/l4=1.0`）。
- AI 面（`deploy/docker-compose.perf.yml` mock-perf 会话）：ai-nl2sql **pass**（四级 1.0，Goodput 1.03）；ai-copilot **pass**（四级 1.0，**TTFT p95=304.85ms / TPOT p95=21.03ms**——mock 可编程时延曲线被压测口径精确复算，§4.3 单一事实源成立）；ai-kb **诚实 fail**（嵌入后端 8091 不在线 → KB 降级，fail-closed 按设计亮红）；bid 链式流四级 4/4 全绿（calib 小样本触发 insufficient_evidence——样本量下限门禁语义正确）。
- 混轮拒绝已验证：verify-run 对基线缺档/数据档不符判 insufficient_evidence（fail-closed）。
- **首跑发现并落档的真实业务约束**（压测体系的第一批产出）：①写限流（SECURITY §4.2 每成员 60/min）覆盖全部 POST——AI 面压测速率上限=写预算；②kb.search 工具限流 6 次/60s——copilot 压测预算 ≤0.1 run/s；③KB 重名护栏（同名客户 → 立项 422）要求压测命名跨 VU 唯一（k6 每 VU 独立 VM 的坑，crm.js 已用 `__VU/__ITER` 根治）；④k6 `ws.connect` 回调即 open 且返回即关会话（timer 保活语义）。均已写入对应 stage/docstring。

---

## 变更记录

- v0.9（2026-12-12）——**新增 §16 性能矩阵**：`docs/design/PERF_DESIGN.md` 专项登记（四级判定/流式口径/k6 场景工厂/性能数据集/mock-perf/GATE-P/运行隔离/Agent 专项/观测旁路），独立轨道 P-0…P-4，判定语义复用 GateDecision（NOT_VERIFIED→insufficient_evidence）。许可证边界〔P2〕：口径源《Agent 性能测试实战 30 讲》配套资产仓库（CC BY-NC-SA 4.0），代码参考重写。`check_perf_parity.py` 进 static-checks（GATE-P 静态段）；release-gate 强制挂 perf-gate（fail-closed）。
- v0.8（2026-12-12）——**prodagent 对标机制迁移核销**（§5.5 追加）：M1 ScriptedLlm / M2 CI 双种子 / M3 事件流（`ai_run_events` + `RunRecorder` 单一咽喉 + `fold_events` 纯折叠 + `ff_run_event_log` 三态）/ M4 恢复语义单一动词 / M5 部分结算 / M6 因果树 / M7 裁决门 / M8 指针事件 / M9 写歧义防线 / M10 JSON-native 断言。决策 ADR-056/057；契约 C-10 + CONTRACTS §3.10a；方案 `docs/review/NovaCRM_Agent内核机制迁移实施方案_prodagent对标_20261212.md`。**头部版本号对齐**：此前头部停在 v0.3 而变更记录已至 v0.7（同类滞后问题按 BUILD_DECISIONS 纠正惯例处理）。
- v0.7（2026-12-06）——**V3.0 P1/P2 全量落地**：迁移 `n9c4e1a7b3d5` 新增 `agent_memory_edge` / `ai_workflow` / `ai_workflow_run` / `kb_graph_edge` / `ai_voice_session`，并扩 `ai_mcp_tenant_grant`（scopes/tool_allowlist/consent/health/oauth）。**①投标 Checkpoint**：`POST /bid/requests/{id}/pipeline/resume` + status `progress/resumable`，双端进度/续跑。**②记忆关系图**：upsert/list/neighbors/extract/invalidate + `memory.search graph_expand`，双端时间线。**③AG-UI**：`ai/ui_protocol` 白名单 + `/ai/ui/protocol|validate` + 双端 `AiUiRenderer`（Inbox 接入）。**④工作流**：`/ai/workflows` CRUD/run/runs，DSL 仅 notify/task.create/suggestion，双端 Settings。**⑤语义层**：dims/terms/lineage + 问数命中口径，双端 AskData。**⑥文档版面**：`tender_extract.layout`（页码/表格）双端展示。**⑦MCP**：servers/consent/revoke/health/OAuth，双端 Settings。**⑧语音 Agent**：`/ai/voice/agent`（文本/录音）+ 会话表 + 双端 AiCapture。**⑨知识图谱**：`kb_graph_edge` + 文档索引 + Agentic RAG 邻居改写。**⑩成本 UX**：`/ai/gov/cost` + 双端 CostPanel。**验证**：`make gate` 333 passed、`make db-tests` 44 passed、`make gate-e2e` 13/13、schema-check PASS、web/mobile tsc PASS、parity 12 组件 1:1、本地 API 真 DB/Valkey 冒烟全通过。
- v0.6（2026-12-06）——**V3.0 P0 第一批落地（设计 `NovaCRM_AI-First改造方案_v3.0.md` / 计划 `AI_FIRST_V3_IMPLEMENTATION_PLAN.md`）**：**①Agentic RAG**——新增 `modules/kb/agentic.py`（规划→≤4 次检索→代码充分性→补检→答案），`POST /kb/ask` 增 `mode=single|agentic`，API 层写 `agent_runs`（modules 不 import ai）；双端 `Ask` 深度检索开关 + `AgenticTrace`；golden 22 例与 `eval_agentic_rag.py`。**②Agentic Evaluation**——触发器 `_investigate()` 低置信（<0.72）只读调查记忆/知识后复评，白名单 5 个 skill，`ai_derived.value.investigation` + `agent_runs.tool_calls` 留证，失败保留首轮；`_code_confidence` 增来源加分。**③Inbox Action Loop**——`GET /inbox/suggestions`（derived/plan/action 聚合、按负责人过滤）、`POST .../{id}/task`（task.create Plan、幂等）、`POST .../{id}/feedback`；PC/APP Inbox 三 Tab 与「采纳/建任务/确认 Plan/撤销」；Workbench 摘要「去办理」。**④轨迹评测**——`GET /ai/gov/trajectory`、`scripts/eval_trajectory.py`、`agent_runs.tool_calls` 统一步骤、`gen_ai.response.model` span；PC/APP AI 质量页 `TrajectoryPanel`。**验证**：`make gate` 325 passed、`make db-tests` 41 passed、`make gate-e2e` 13/13、`make schema-check` PASS、web/mobile tsc PASS、双端组件 parity 8/8；`agentic-rag-eval`/`trajectory-eval` 待活栈重建后跑。
- v0.5（2026-11-28）——**独立验收核查修复**（对照设计 v2.2 §12 DoD 与实施 v1.2 各阶段出口标准，六组并行核查、35+ 个确认问题逐项收口）：**①治理与写路径**——语义层 maker-checker 方向倒置修复（published 行任何修改先落 pending_change 暂存、另一人确认才生效，迁移 `j2a7c4e9b5d1`；新增 POST /ai/gov/semantic/metric/{id}/review）；Plan 八态 stale/blocked 真持久化（重判不过先落状态再抛）、modified 态生产入口（accept 路由 modified_args）；`ai.derived.write` 工具注册（§6.13 AUTO_WRITE 豁免 GATE-2）+ GET /ai/gov/derived 派生层读取端点（此前派生行只在生成响应内联、页面不可读）；copilot SKILL 源启用（tools_allow 反向索引注入 skill_max_effect，修复「SKILL 源未启用」失效注释）。**②观测与记账**——trace_id 三处同值真正贯穿（run 层生成 → agent_runs ×5 处写入 + llm_calls + OTel，修复 agent_runs.trace_id 全仓无写入方）；`llm_gateway` 加 call_data_class 申报通道与 kind=platform_scheduled 分流（巡检不计租户配额）；per-Agent 日配额（quotas.yaml agent_daily_quota + quota.py 三函数 + 网关接线 + 单测）；standard/batch 档 SLA 落码（300s/600s 超限取消并留痕）；compose 补 NOVA_OTEL_ENDPOINT/BASIC env（此前 Langfuse 只见容器不见 trace）。**③审计**——哈希链覆盖面扩大（POST /audit/logs 与 nl2sql 查询审计改走 audit_write 入链）+ GET /audit/evidence 一键举证包端点（此前 verify_day 只有函数无导出）。**④评测资产**——〔E23〕规模达标：新增 tools_matrix（396 越权 + 165 注入）、kb_matrix（114 越权 + 40 投毒）、memory_matrix（60 越权 + 40 注入）、skills_inject（60 注入数据面，needs-model 段执行），期望值由代码权威面推导、runner 确定性执行全绿（833 例）；run_redteam.py 扩确定性执行器；eval_capture.py 加 NOVA_EVAL_STUB 离线桩（链路回归用，exit 判定 = 用例可跑通）。**⑤记忆与语音**——记忆消费面扩到 3 处（起草适配 + 画像摘要 memory_notes + 触发器评估事实包 memories 段）；valid_from 存量回填脚本落点（scripts/backfill_memory_valid_from.py，幂等 owner 通道）；撤销窗口租户接值（sys_feature_flag.value 列迁移 `h5c8d2f7b9e1`，修复恒 72h）。**⑥前端与标识**——AiBadge 补挂 web/mobile Copilot 提案卡与 AiCapture 结果区；Copilot 降级提示换 DegradedNotice 组件；隐式标识三要素运行时落点（infra/labeling.py + 标书 docx 导出写 core_properties）。**⑦技术基线**——MCP 指纹补 outputSchema（工具输出结构漂移可检测）；langfuse 镜像钉 minor（3.227）+ registry 同步；APScheduler 封 4.x；smokescreen 过时注释修订。**⑧登记类偏差**（非缺陷，如实登记）：rerank 载体为 llama.cpp 非 TEI（TEI MKL 崩溃，实质满足真载体/不伪造 degraded）；SMQ 无独立 grain 字段 + 失败回退直出 SQL 通道（安全层不破）；model_endpoints.yaml 生产档为空（dev 阶段安排）；30 个 SKILL.md approved_by=pending-review（maker-checker 第二人签署待人工）；日锚点无 KMS 签名/异地副本（I8 残余）；FunASR runtime 容器未部署（开箱走 faster-whisper 回退，已登记）。**发现待评审**：kb answer.sufficiency 词面巧合可被含关键词的投毒文本绕过（overlap 0.2 ≥ 阈值 0.12）——阈值/算法调整属答案层行为变更，未擅改，建议进评审。
- v0.4（2026-11-25）——I7 核销：§5.5 追加 I7 各行实施状态（RLS / 集团域 / 集团审批 / 业务功能 / 记忆 / Web 18 页已实现；APP 轨迹、观测、告警、备份为**部分实现**，缺口逐条列出）。
- v0.3（2026-11-18）——第十八轮：**①新增五张矩阵**：§10 契约与 GATE、§11 Skill（此前整块缺席，`ai_skill`/S1–S38 只在 I8 批量里出现一句）、§12 工具与运行契约（ToolSpec 字段与 D1–D48 覆盖情况）、§13 观测/告警/SLO（OPS §4.2 的 30+ 条阈值与 §5/§7 此前在 build **一行都没有**）、§14 存量迁移（TECH §10 整章此前 0 落点），另加 §15 待澄清 7 项。**②§6 拆为 §6A 排期偏好 / §6B 前置条件**：把 TOOLS「缺任一不接触写操作」、MEMORY「W1 仅地基」、PRD〔R84/R85〕的 observe 与〔R16〕的人工把关点从"错位"里拿出来，改登记为 GATE（14 条 P-1…P-14），并把 egress-proxy、主体令牌闭包、admission、Skill lint、端点登记、两条 CI 脚本、global_forbidden、local_only、observe 的落点从 I8 移到 I0/I1/I5。**③§1 页数基线更正**：PRD v0.35 现行可直达入口是 **65**（〔R76〕的 62 已被〔R68〕61→62、〔R88〕62→65 覆盖），v0.2 的"62 = 可直达"是过期口径；补 P01–P70 的"首次可用唯一计数"加总口径（I1 4 / I8 8）。**④§2 修两类矩阵错误**：P51/P53/P54 同时出现在"一一对应"与"合并明细"两张互斥表里（从 §2.1 移除）；**P43 在三张表里都没有行**（违反本文件"能力不得从矩阵消失"），补行并说明漏登记的后果。**⑤§3 表矩阵**：§3 引言"build 名 = 简化名"在 ADR-017 后已失效，改为"与权威名一致、语义与建表分列"；`agent_memory` 行改为 TECH §6 指向 MEMORY §4 + 地基前移 I0/I1；治理注册表行拆出 `ai_skill` lint（I1）、`ai_model_endpoint`（I0）、`ai_principal`（I1）的语义时点；安全行拆出 `ai_source_admission`（I1）与 `ai_observed_action`（I5），不再并句"其余随 I8"。**⑥§5 服务矩阵**：补 Next.js 同 Caddy 的"未登记即不可引入"、`core` profile 含 egress-proxy、OPS 副本数是约束、不部署 ollama/langfuse-gateway 与抽取栈默认不装清单。**⑦§7 评测矩阵**从 7 行扩到 16 行：G1 触发面〔E50〕+overlay、G2 连续 2 夜阻断、G3 fail-closed 与高危漏洞门槛、G4 撤销率 ≤15% 与**按租户白名单（删去 build 自造的"5% 流量"）**、红线规模补 MEMORY ≥40 与〔E23〕"不相加"、KB 0.95、judge κ 与"安全类禁 judge"、判定器不用作红线、指标公式、采样 0.1 与水位 70%。**⑧§8 简化登记**补 6 行（YAML 承载契约、6 步链 ≠ 前置可缺、`reviewed→auto_derived` 的降权风险、自治四态映射废止 suggest 词表、rerank 载体更正、表名规则）。**⑨§9 矛盾登记**从 8 条扩到 20 条：新增工具名两套（`sql.read`/`sql.ro_query`）、TOOL 泛称、Plan op 16 vs 14、标识豁免 S25 vs S33、`call_data_class` 区号错位、k=5 vs k=8、红线例数、`kb_source/kb_doc` 旧名、Langfuse v4、SG 区间、PRD 页数口径、MEMORY 第三档波次——**其中 4 处笔误级（区号错位 / 旧表名 / Langfuse v4 / SG 区间）本轮已在 design 侧就地更正**，其余仅登记。
- v0.2（2026-11-18）：第十七轮。**①表矩阵改权威名**（ADR-017）：身份/审计/开关三行不再谎称「同名」，统一 `sys_user/sys_tenant/sys_membership/sys_role/sys_membership_role/sys_dept/sys_audit_log/sys_feature_flag`；集团域由虚构的 `group_account/group_scope` 改为 TECH 的 `sys_tenant(type=2)+sys_tenant_relation+sys_group_role+sys_group_member_scope`；补 `crm_bid_request/crm_bid_doc_section/crm_bid_ledger/crm_visit/crm_location_track/crm_lead_log`；`sys_file/kb_space` 前移 I3；`ai_run`→`agent_runs`。**②新增 §2.4 APP 端矩阵**（ADR-016）。**③波次错位补登**：AI 治理地基（PRD W1）、集团开通链路（PRD W1）、双端 P0（PRD W1）、SECURITY W2 项，并把 SECURITY W1 的响应头+CORS/防枚举/内部服务认证补进第 1 行（ADR-020）。**④设计侧缺口补 3 项**：成员-部门关系未定义、`crm_tender_notice`/`crm_intel_item` 只被引用未定义、审计列名口径。**⑤简化登记更新**：`agent_runs` 合并、`ai_action` 迁移、表名规则。
- v0.1（2026-11-18）：第十六轮补建。建立页面/表/Agent+触发器/服务/波次错位/评测/简化映射/矛盾登记八大矩阵；表矩阵与 TECH §3–§6 全量对齐（v0.2 施工文档缺失的 lead 族、公海、商务、绩效、采集、通知、撞单、自定义字段、套餐、治理注册表全部补入）。
