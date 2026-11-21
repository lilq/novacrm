# 第十七轮评审报告（build ↔ design 全量复核）

| | |
|---|---|
| 日期 | 2026-11-18 |
| 评审对象 | `docs/build/BUILD_ARCHITECTURE.md` v0.3、`BUILD_ITERATIONS.md` v0.3、`BUILD_TRACEABILITY.md` v0.1、`BUILD_DECISIONS.md` v0.1 |
| 核对基准 | `docs/design/**` 全 11 份（PRD / TECH / OPS / AI_DESIGN / 五专项 / SECURITY / REVIEW_FINDINGS） |
| 评审方式 | 逐文档核对声明与引用：表名/列名、页面/角色/Agent、波次、服务清单、简化映射；对每条 build 声称回到 design 原文取证据 |
| 处置 | 四份 build 文档升级（ARCHITECTURE v0.4 / ITERATIONS v0.4 / TRACEABILITY v0.2 / DECISIONS v0.2），新增 ADR-016~020；本报告记录问题、原因与处置 |
| 用户拍板 | ①APP 纳入迭代；②核心表全面对齐权威名；③I0 补角色与组织 |

---

## 1. 总体判断

**方案骨架不需要推翻**：模块化单体 + 纵向切片 + feature flag + AI 只提案/代码执行 + 四段上下文 + 三标签，与设计文档的治理语义一致；本轮没有发现需要改变架构形态的问题。

本轮问题集中在三类：

1. **范围缺口**：build 自述「不缩小业务范围」，但把 PRD 明确要求的能力静默丢了（APP 客户端、5 角色与组织树）；
2. **事实性错误**：对 design 的表名、列名、章节引用写错，且追踪矩阵把错误写成「同名/已核对」；
3. **内部矛盾**：同一套 build 文档里页数、Agent、Effect 枚举、字段状态数互相打架。

第 1 类会直接导致验收不通过；第 2 类会让实施方按错误契约建表；第 3 类会让 AI 开发时按哪一段都可能错。三类都已修订并留痕。

---

## 2. 硬伤（已修）

### H1 APP 客户端整体缺失（最严重）

- **问题**：build 拓扑只有 `Browser / Mobile Web`，I0–I9 无 React Native 客户端、无移动端页面、无签到/轨迹/拍照/语音/推送落点。
- **依据**：
  - PRD §6「客户端形态」：APP 为**功能主场**、与 PC **双端 1:1**、W1 **双端全部 P0 页面**交付；签到/轨迹/定位/拍照/语音**仅 APP**；
  - PRD §5.5 / TECH §4.6：`crm_visit`（签到 GPS/照片）、`crm_location_track`（按日分区）；
  - TECH §1.2/§9：React Native（bare workflow）已定案；SECURITY §6 有移动端加固基线。
- **原因**：把「移动端」误当成响应式 Web，等于把产品的主战场降级为辅助端；这不是实现简化，是范围缩小，且会让 W1 出口判据「双端主线流程跑通」无法验收。
- **处置**（ADR-016）：新增 APP 轨道（ITERATIONS §1.1）：I0 壳/登录/主线只读、I1 拍照/语音、I2 推送/Inbox/签到、I5 审批、I6 拍照 OCR/语音纪要、I7 轨迹、I8 移动端加固；TRACEABILITY 新增 §2.4 APP 端矩阵；明确 APP 不占常驻服务、不入 compose。

### H2 核心表名系统性偏离 TECH，追踪矩阵谎称「同名」

- **问题**：§6 用 `app_user/workspace/membership/customer/contact/opportunity/activity/task/document/chunk/audit_log/feature_flag/ai_run/lead`；TRACEABILITY §3 把身份/审计/开关三行标「同名」。
- **依据**：TECH §3 权威名是 `sys_user/sys_tenant/sys_membership/sys_role/sys_dept`；§4 是 `crm_lead/crm_customer/crm_contact/crm_opportunity/crm_activity/crm_task`；§6 是 `kb_document/kb_chunk/agent_runs/sys_audit_log/sys_feature_flag`。TECH §2 的审计列名是 `creator_id/creator_name/modifier_id/modifier_name/gmt_create_time/gmt_modify_time`，不是 `created_by/created_at/updated_at`。
- **原因**：TECH §6 自我声明「表结构唯一事实源」；别名不会立刻报错，但会在 I7 开 RLS（策略按表名写）、OPS 审计脚本、I8 迁移三处同时返工；这与 ADR-012 自己写的「表名是跨文档契约」直接冲突。
- **处置**（ADR-017）：19 张核心表全部改权威名；通用列按 TECH §2；补租户列例外（统一身份/平台资产/套餐目录）；TRACEABILITY §3 逐行改真实映射；登记 TECH 未定义「成员-部门」关系的缺口（见 D1）。

### H3 只有 3 角色、无组织树，P48 与投标双视角无法落地

- **问题**：§5.1 v1 角色 `admin/manager/sales`，无 `sys_role/sys_dept`；而 I0 排了 P48 组织与角色，I6 排了投标双视角。
- **依据**：PRD §3.1 每个业务租户内置 **5 角色**（租户管理员/销售经理/销售代表/**投标部负责人/投标人员**），且一期支持「复制后裁剪」自定义角色；§3.2 明确投标两角色按行业包生效；§6 P48「组织、角色」；TECH §3 `sys_role.data_scope`。
- **原因**：3 角色是**实现简化**但没有任何登记；它会让「本部门数据范围」缺部门树、I6 的「投标部负责人审定」无人可配、P48 无对象可管。
- **处置**（ADR-018）：I0 落 `sys_role/sys_membership_role/sys_dept` + 5 内置角色 + 复制裁剪；投标两角色按行业包开关显示；复杂度预算按 ADR 例外。

### H4 Plan 账本双轨，字段级 stale 无承载

- **问题**：v1 `ai_action` 与 I5 `ai_plan/card` 关系未定义（迁移/双写/状态映射都没有）；`ai_action` 没有 `base_field_versions`。
- **依据**：TECH §6 `plan` 有 `base_field_versions` 与 10 个状态；〔T21〕/PRD〔R29〕要求按**字段级版本**判 stale；AI_DESIGN §3.5 要求 Plan 冻结授权快照。
- **原因**：若双写，两套账本必然漂移；若无字段级版本，I5 只能退化成对象级 stale——活跃商机几乎天天有新跟进，Plan 永远 stale。
- **处置**（ADR-019）：`ai_action` 预留 `base_field_versions`；I5 建 `ai_plan` + `card` 后把 `kind=plan` 一次性迁入并切换读写，不双写；给出状态映射表（ARCHITECTURE §5.3）。

### H5 PRD W1「AI 治理地基」与「集团开通链路」错位未登记

- **问题**：TRACEABILITY §6 只登记了 SECURITY §13 的 5 项；PRD §9 的 W1 还要求四源交集与两闸、主体令牌、装配契约、密级/字段可见性、治理列回填、fail-closed 与止血判点、红线 CI、出站代理，以及「集团账户+子公司开通链路跑通」。
- **原因**：build 把这些推到 I1/I7/I8 本身可以接受（单人开发），但附录 E 用「I0 骨架 + I8 完整」一句带过，等于把可验收的 W1 承诺变成了模糊表述；更危险的是 I1 就可能在没有四源/密级/止血的情况下上线 AI 录入。
- **处置**（ADR-020）：TRACEABILITY §6 新增第 9/10/11 行；ARCHITECTURE §9 增加「I1 前最小治理集」：四源交集、`data_class`、L4 脱敏、`taint`、AI 写全审计、全局止血（`sys_feature_flag`）、红线用例。

### H6 SECURITY §13 W1 登记漏项

- **问题**：ADR-013 与 TRACEABILITY §6 只列了 MFA/限流/上传闸门/哈希链/SG23，漏了同属 W1 的 §4.1 响应头+CORS 精确白名单、§4.3 防枚举、§7.3 内部服务认证。
- **原因**：漏登的后果不是「晚做」，而是「以为已经登记过」，W1 验收时才发现三项没做。
- **处置**：TRACEABILITY §6-1 补全；§9 表补「移动端」「AI 治理内核」两行；SECURITY W2 项（预签名/DLP/标识豁免/移动加固/事件流程/SCA/SBOM）新增第 12 行登记。

---

## 3. 事实性错误（已修）

| # | 错误 | 依据 | 处置 |
|---|---|---|---|
| F1 | §5.2.2 把 `trust_class` 五值引到 TOOLS §3.3 | 词表定义在 TOOLS §6.3〔D19〕（键名 `source_trust`），§3.3 是参数级 Effect 规则 | 引用改为 §3.2 字段 + §6.3 词表 |
| F2 | §5.1 Effect 上限写 `READ / SUGGEST / CONFIRM_WRITE / FORBIDDEN` | TOOLS §3.2 权威枚举是 `READ/AUTO_WRITE/CONFIRM_WRITE/FORBIDDEN`，无 `SUGGEST` | 改为四值，与 §2 原则 4 一致 |
| F3 | TRACEABILITY 身份/审计/开关三行标「同名」 | TECH 实际为 `sys_*` 前缀 | 改真实映射（H2） |
| F4 | 集团域写 `group_account/group_scope` | TECH 是 `sys_tenant(type=2)+sys_tenant_relation+sys_group_role+sys_group_member_scope` | 全部替换 |
| F5 | 投标域漏 `crm_bid_request/crm_bid_doc_section/crm_bid_ledger` | TECH §4.3/§4.4 | 补入表矩阵与 I6 落点；P26 投标申请终于有承载表 |
| F6 | `sys_file` 排在 I8 | I3 就有文档上传、I6 有附件/OCR，必须有文件登记表 | 前移 I3 |
| F7 | 协同域漏 `crm_visit`/`crm_location_track` | TECH §4.6；P21 拜访、P22 轨迹 | I2 补 `crm_visit`、I7 补轨迹表 |
| F8 | 附录 A 工具 ID 与 §7.2 不一致（`lead.establish`、`crm.project.read`、`crm.record.update`） | §7.2 是 `crm.lead.establish`、`crm.opportunity.read` | 统一 ID；注明附录 A 为完整期能力面 |
| F9 | A8 只给只读工具 | PRD §5.7.7：A8 是「全量工具（权限交集内）」的前台分身 | 改为「全量工具 ∩ 权限交集」，v1 以已注册集为限 |

---

## 4. 内部矛盾（已修）

| # | 矛盾 | 处置 |
|---|---|---|
| C1 | I8 正文「页面（5）」只列 5 个，总览与附录实际 9 个（P67–P70 已排 I8） | 正文改 9 并补列 P67–P70 |
| C2 | I9 概览仍写「65 页」，与 P01–P70 及 62/65/85 口径冲突 | 改「P01–P70」 |
| C3 | I9 写「9 个 Agent Profile」，但编制是 M0 + 9 | 改「M0 + 9」 |
| C4 | I4 范围列出 a2，附录 A 标 A2 首次 I5；I4 又未列 M0（M0 在 I4 完整） | I4 改 M0 + a1/a3/a8 |
| C5 | §5.1 字段策略三态，PRD §6 与 TECH `ai_field_policy` 是四态（缺 `aggregate_only`） | 改四态 |
| C6 | P68–P70 归「投标」模块，PRD §6 导航①把采集入口放在「项目线索」下 | 归位「线索/采集」 |
| C7 | MEMORY 波次转述为「W1 建表/W2 抽取/W3 灰度」，原文是 W1 建表+RLS+lint、W2 抽取+影子、W2 末灰度 | 附录与映射同步更正 |

---

## 5. 简化未登记（已补登记）

| # | 简化 | 原文 | 处置 |
|---|---|---|---|
| S1 | `sensitivity` 4 值压 `data_class` 5 级 | TOOLS §6.1 L0–L4 | 明确 `restricted→L3`（取高），避免把 L2/L3 一起当低档放行 |
| S2 | `agent_runs` 合并 `llm_calls` 记账列 | TECH §6 三表 | TRACEABILITY §8 登记；I8 拆出 |
| S3 | `ai_action` 单账本 | TECH `plan`+`card`+`tool_call_log` | 状态映射 + I5 迁移（ADR-019） |
| S4 | `ai_plan` 别名 | TECH `plan` | 仅避开套餐目录同名；两表不同域，注明 |
| S5 | `provenance` 的 `reviewed` 在原文 `source_trust` 无对应值 | TOOLS §6.3〔D19〕五值 | 固定 `reviewed→auto_derived` + 另存 `review_state`，不改信任值 |
| S6 | MEMORY 波次转述偏差 | MEMORY §15：W1 建表+RLS+lint、W2 抽取+影子、W3 结论 | 引用与落点已按原文更正 |

---

## 6. 设计文档侧待澄清（build 已给施工口径，不改 design）

| # | 问题 | build 施工口径 |
|---|---|---|
| D1 | TECH §3 有 `sys_dept` 与「本部门及以下」数据范围，但 `sys_membership` 无 `dept_id`，也未定义成员-部门关系表 | v1 用 `sys_membership.dept_id`；建议设计侧补 `sys_dept_member` 或正式列 |
| D2 | TECH §2〔T29〕引用 `crm_tender_notice`/`crm_intel_item`，§4 未定义 | P33 先读 `collection_item`+`crm_tender_doc`；A4 情报落 `kb_document`(proposed)+`ai_action`，不建未登记表 |
| D3 | TECH §6 出现两个 `plan`（AI Plan 与套餐目录） | AI Plan 用 `ai_plan`；套餐目录保持 `plan`（ADR-012） |
| D4 | TECH〔T111〕文字 `ai_model_endpoint.serving` vs §6 DDL 在 `decision_model_registry.serving` | 以 T111 文字为准（沿用上轮登记） |
| D5 | OPS〔O52〕仍写 kev 自带 `kev.serve`，与 O64/AI87/T111 不一致 | 以 O64/AI87/T111 为准（沿用上轮登记） |
| D6 | PRD「安全与合规记录」导航挂 AI 团队、页面表挂设置 | build 按设置归（P67） |
| D7 | PRD 页数 62/约 65/约 85 三套口径 | build 用 P01–P70 施工编号并声明口径 |

---

## 7. 修改文件清单

| 文件 | 版本 | 主要变更 |
|---|---|---|
| `BUILD_ARCHITECTURE.md` | v0.3 → v0.4 | 拓扑加 APP；§5.1 Effect/5 角色/字段四态；§5.2.2 引用与映射；§5.3 Plan 迁移；§6 全部表名与通用列重写；§7.2 工具 ID；§9 治理最小集与错位；§11 预算例外；§12 映射；§13 ADR-016~020；变更记录 |
| `BUILD_ITERATIONS.md` | v0.3 → v0.4 | 新增 §1.1 APP 轨道；I0 角色/组织/APP；I1 拍照语音；I2 签到；I6 投标角色；I7 轨迹表；I8 页数 5→9；I9 口径；附录 A/B/C/D/E 修正 |
| `BUILD_TRACEABILITY.md` | v0.1 → v0.2 | §2.4 APP 矩阵；§3 表矩阵按权威名重写；§6 错位补 4 行；§8 简化登记；§9 设计缺口 3 项 |
| `BUILD_DECISIONS.md` | v0.1 → v0.2 | ADR-012/013 扩写；新增 ADR-016~020 |
| `BUILD_REVIEW_R17.md` | 新建 | 本报告 |

---

## 8. 未做与边界

1. **未改 design 文档**：D1–D7 属设计侧问题，build 只给施工口径并登记；建议随下一轮设计修订（新增 T/N/O 编号）澄清。
2. **未改外部行业实践结论**：本轮问题均可由 design 原文判定（表名、页面、角色、波次），不需要引入社区资料做方案对比；若后续要评估「模块化单体 vs 微服务」「RN vs Flutter」等，应单独立项而非混在一致性修复里。
3. **APP 工期未细化**：APP 轨道只给迭代落点与验收，未拆到人日；I0 需先做一次后台定位 spike，未过则 I7 轨迹降级为前台签到轨迹并登记。
4. **历史版本保留**：`BUILD_REVIEW_R16_DRAFT.md` 保留为第十六轮记录，本轮结论以本报告与四份文档的 v0.4/v0.2 为准。
