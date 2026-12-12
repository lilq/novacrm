# NovaCRM Build Decisions（施工决策记录）

| | |
|---|---|
| 文档版本 | **v0.4**（v0.1 → v0.2 为第十七轮新增 ADR-016~020；v0.3 为第十八轮新增 ADR-021~026 并修正本文档头部版本号长期未随正文更新的问题。第十八轮同时新建 `BUILD_CONTRACTS.md`，ADR-021/023 的正文表在那份文件里展开。v0.4 为实施批次十二：新增 ADR-038（I6 批次 1–3）与 ADR-039（I6 全量测试与批次 4 细化）） |
| 日期 | 2026-11-18 |
| 定位 | `BUILD_ARCHITECTURE.md` §13 索引中 ADR 的**正文展开**。每条含：背景 / 决策 / 理由 / 影响 / 参考。新决策先入索引后入本文。 |

> **版本元数据更正（第十八轮）**：v0.2 时本文头仍写"v0.1"，而正文已含 ADR-016~020、变更记录也已登记 v0.2、`BUILD_REVIEW_R17.md` §7 的文件清单按 v0.2 登记——三份材料对同一文件给出两个版本号。头部元数据是文档的第一行可机检事实，错了会让人怀疑其它版本的可靠性，故本轮显式纠正并保留这条说明（不是静默改写）。
>
> **指针更新（第十八轮，适用于本文全部 ADR）**：①所有"TRACEABILITY §6"引用现读作 **§6A（排期偏好类错位）** 或 **§6B（前置条件类 GATE）**——同一句"已登记错位"对两类条目的含义不同，ADR-013/020 里涉及出站管控、主体令牌、admission、端点登记、global_forbidden、observe 的部分一律改归 §6B；②所有"ARCHITECTURE §9 的最小治理集"引用现读作 **`BUILD_CONTRACTS.md` §2 的 GATE-0/1/2/3**；③所有数值口径（阈值、超时、窗口、比例、样本量）现以 **`BUILD_CONTRACTS.md` §3** 为唯一施工引用处，本文与 ARCHITECTURE 不再各自复述数字。

---

## ADR-001 模块化单体，不拆微服务

- **背景**：OPS §1.2 目标态约 27 个常驻服务（含观测/AI 基础设施），单人 + AI 工具开发无法同时运维。
- **决策**：v1 以模块化单体 + 一个 worker 起步；仅当出现独立运行时需求（GPU 推理、解析沙箱、外部网关）才按迭代加服务。
- **理由**：模块边界（ARCHITECTURE §4）先行、物理拆分后置；这使「最终长成参考架构」与「今天能跑」不冲突。
- **影响**：I0 仅 6–7 个服务；拆分条件写入 ITERATIONS 附录 A（QPS/长任务/GPU 独占）。
- **参考**：OPS §1.2、ARCHITECTURE §2/§3。

## ADR-002 一个 AgentRunner + 多 Profile（含 M0）

- **背景**：PRD §5.7.7 定义 M0 主 Agent + A1–A9 子 Agent 两级编制；若按 Agent 拆运行时则 10 个服务。
- **决策**：一个 `AgentRunner`，M0 与 A1–A9 都是 Profile；M0（`m0_copilot`）是唯一成员入口，只路由与答疑、不持写工具。
- **理由**：Profile 差异只在配置（prompt/skills/tools/autonomy），不在运行时；v0.2 曾漏 M0，导致 PRD 的 hub-and-spoke 结构在施工图上失真（第十六轮修复）。
- **影响**：I1 起 M0 以意图分类最简形态上线，I4 完整；拆分条件同 ADR-001。
- **参考**：PRD §5.7.7、ARCHITECTURE §7.1。

## ADR-003 四个内容段替代 11 分区

- **背景**：AI_DESIGN §3.6 / SKILLS §5.2 的 CAC 是 11 个分区（Z0–Z8 含 Z2R/Z2D）+ nonce 分隔 + 固定裁剪顺序。
- **决策**：v1 用 SYSTEM/TRUSTED/BUSINESS/UNTRUSTED 四段粗分，**语义映射与硬规则保留清单见 ARCHITECTURE §5.2.1**（Z2D 落 BUSINESS 带租户标记；nonce/裁剪顺序/hash 计量保留）。
- **理由**：物理分区数量是装配实现细节；指令性与注入防线语义不能丢。第十六轮补齐映射，消除「简化=丢语义」的漂移风险。
- **影响**：`ai_run_context(+_item)` 独立表 I8 落，此前以 `agent_runs.context` JSONB 承载。**第十八轮补充**：粗分不得吞掉装配的**数值契约**——段占比（30/60/10，长文档档 20/70/10）、基数 = 生效端点 `ctx_window` × 60%、端点切换必须重算重放、以及"**主对象关键字段被裁 → 拒跑 + 建议卡**"这条硬规则，v0.4 的 §5.2.1 只保留了 nonce/裁剪顺序/hash 三项。四段下的等价裁剪序与全部数值见 `BUILD_CONTRACTS.md` §3.2，落地时点为 **GATE-1（I1 开写前）**。另：§5.2.1 的 Z2D 落位标记原写 `provenance=tenant`（本文件词表无此值），已更正为 `provenance=user → source_trust=tenant_authored`。
- **参考**：AI_DESIGN §3.6、SKILLS §5.2、ARCHITECTURE §5.2.1。

## ADR-004 三个标签替代五套等级词表

- **背景**：原文五套正交词表（data_class L0–L4 / taint 4 级 / trust_class 5 值 / trust_level 0–4 / Effect 4 值），v1 全上成本高。
- **决策**：v1 用 `sensitivity/provenance/action_risk` 三标签粗分；**词表映射与回填计划见 ARCHITECTURE §5.2.2**；Effect 由权限四源交集取最小、标签闸门只向下压（PRD §3.4 语义不变）。
- **理由**：粗分可回填；静默改语义不可回填。
- **影响**：I5 字段级策略切回 data_class 五级；`AUTO_WRITE` 白名单 I5 起生效——**但生效前提是 `BUILD_CONTRACTS.md` §2 GATE-2 全绿（尤其 `observe` 影子窗口跑满），第十八轮明确**（v0.4 只写"I5 起白名单"，未挂前置，与 PRD〔R85〕"新技能/新 overlay/新模型档必须跑满 observe 才允许升 L1"冲突）。`restricted→L3` 取高的口径见 `ARCHITECTURE §5.2.2`，本轮另在该节加了"已审 KB 标 `auto_derived` 会被 KB §6.1 融合权重系统性降权 40%"的 I3 前核对项。
- **参考**：TOOLS §3.2/§6.1/§6.3、PRD §3.4。

## ADR-005 v1 所有 AI 写操作需确认

- **背景**：AI 写操作直接落库在 CRM 场景不可接受（数据是企业核心资产）。
- **决策**：v1 所有 AI 写操作一律 `proposed` → 人确认 → 确定性代码执行；I5 起仅白名单低风险动作（建任务/写跟进）支持 `auto_applied + undo`。
- **参考**：PRD §3.4、AI_DESIGN §5、ARCHITECTURE §5.3。

## ADR-006 `ai_action` 统一动作账本

- **背景**：AI 的 capture/plan/draft/task/query 五类动作若各建各的表，审计与撤销无法统一。
- **决策**：一张 `ai_action` 账本（kind/diff/evidence/status/confirmed_by/undo_payload），I5 的 `ai_plan` 复用其字段位。
- **参考**：ARCHITECTURE §5.3、TRACEABILITY §3。

## ADR-007 多租户字段先建、RLS 后启

- **决策**：I0 起所有业务表带 `tenant_id` + 审计五件套；应用层过滤先行，I7 启用 PostgreSQL RLS 与 `acl_epoch`。
- **理由**：后补列 = 全表重写；RLS 先行 = 单工作区阶段调试成本高。
- **参考**：TECH §2、ARCHITECTURE §6。

## ADR-008 评测先 `ai_eval_gate` 字段子集 + pytest，后 Langfuse

- **决策**：I1 起用 `ai_eval_gate`（v1 字段子集，表名对齐 TECH §6）+ Git 用例库 + pytest/CI；I8 升级完整表族并接 Langfuse/ClickHouse。
- **理由**：表名对齐避免 I8 迁移；门禁语义从 I1 起以 pytest 形态生效——**精确口径（第十八轮更正）**：**G1 自 I1 生效**（红线 = 0、不可豁免、本地可跑不依赖平台、安全类禁 judge、触发面含模型侧四类与 overlay）；**G2 在 I1–I7 是"CI 跑 golden 全集"的简化形态**（无 nightly 调度与 judge 分基线对比）；**G3/G4 完整语义 I8**（baseline/waiver/fail-closed/observe 前置/租户白名单灰度）。v0.4 写"G1–G4 从 I1 起生效"与 TRACEABILITY §7 自己的"G2/G3/G4 → I8"互相矛盾，且会让人误以为 I1 就有发布门禁。G3 fail-closed 属 PRD〔R67〕的 **W2** 判据，后移到 I8 已在 TRACEABILITY §6A-13 显式登记。
- **参考**：EVAL §5.2/§16、TECH §6、ARCHITECTURE §8。

## ADR-009 记忆先一表 + builtin，后 Mem0

- **决策**：I7 落 `agent_memory` 单表（TECH/MEMORY 权威结构）+ builtin 抽取；Mem0 仅作写侧抽取候选、I8+ 可选；Graphiti 不引入为记忆服务。
- **理由**：MEMORY §4 定位 Mem0 为写侧候选且可一键关闭；读路径永远走 `agent_memory`。
- **影响**：与原文 W2 影子/W3 灰度的时点错位显式登记（TRACEABILITY §6-4）。
- **参考**：MEMORY §4/§13、TRACEABILITY §6。

## ADR-010 MCP/OCR/ASR/多模型按迭代加服务

- **决策**：解析类/语音/本地推理服务按 I6/I8 迭代启用（compose profile），此前用云 API 替代但接口不变。
- **参考**：OPS §1.2、ITERATIONS 附录 C。

## ADR-011 开发档推理与生产档证据分离

- **决策**：开发机（llama.cpp，RTX 5090 24GB，GGUF 量化 + KV q8_0）与生产档（BF16/FP8 + FP16 KV）**证据分离**：判定器证据绑定「载体 × 权重 × 量化 × KV 精度」四元组；`kind=dev` 端点不进生产路由与 fallback；开发档评测结果只作 `smoke` 级、run 只能标 G1。
- **理由**：量化分布不同则判定阈值不可迁移（TECH §1.2quater 明示「精度不同即分布不同，不可混作同一门禁证据」）。
- **参考**：TECH §1.2quater 〔T114–T117〕、EVAL 〔E58〕、SECURITY 〔SG23〕、OPS 〔O72〕。

## ADR-012 表名对齐 TECH 权威名（第十六轮新增，第十七轮扩为全表）

- **背景**：v0.2 的 `plan`（AI Plan）与 TECH 套餐域 `plan/tenant_plan` **同名异义**；`eval_run` 在 TECH 中不存在（权威名 `ai_eval_gate` 族）。若 v1 落库用自创名，I8 对齐时要做数据迁移。
- **决策**：AI Plan 表名用 **`ai_plan`**；评测落库用 **`ai_eval_gate`**（v1 字段子集：gate/env/cases/metrics/verdict/envelope，I8 补 `case_set_sha`/`baseline_ref`/`waiver_id` 等并升级为完整表族）。**ADR-017 进一步把「对齐权威名」扩到全部核心表**，本条不再是局部例外。
- **理由**：表名是跨文档契约；同库两套 `plan` 会直接制造 SQL 与代码歧义。
- **参考**：TECH §6（746/751 行）、ARCHITECTURE §6/§8、TRACEABILITY §3。

## ADR-013 安全基线错位显式登记（第十六轮新增，第十七轮补全）

- **背景**：SECURITY §13 将 MFA、三维限流细化、上传统一闸门、审计 DB 角色+哈希链、SG23 排在 **W1**（与治理地基同期）；build 原计划推至 I6/I8，v0.2 未登记该错位。
- **决策**：维持 build 节奏（闸门类 → I6，MFA/哈希链/OpenBao/egress → I8），但**显式登记**于 TRACEABILITY §6 并列明窗口期风险与 v1 缓解（Argon2id/单维限流/上传类型大小校验/append-only 审计/密钥不入仓）。用户 2026-11-18 拍板。**ADR-020 补齐原登记漏项**（响应头+CORS/防枚举/内部服务认证、PRD W1 治理地基与集团开通、SECURITY W2 项）。
  > **第十八轮修订（见 ADR-021）**：本条中的**出站管控（egress）不再属"可后移的安全加固"**——REVIEW 把 N3 定为"本轮最高优先级 P0"、OPS §6.1 要求它落在 compose 网络形态上，而 I3 起就摄取外部文档、I6 起有解析与抓取。现移入 **GATE-0（I0）**。其余项（MFA/哈希链/OpenBao/内部服务认证/三维限流/防枚举/响应头精确白名单）维持本条原决定，属"晚做不改变业务正确性"的排期偏好类，登记在 TRACEABILITY §6A。
- **理由**：单人开发优先业务闭环；错位本身不是错误，**静默下修**才是。
- **参考**：SECURITY §13、ARCHITECTURE §9、TRACEABILITY §6。

## ADR-014 简化映射登记（第十六轮新增）

- **决策**：所有 build 对参考文档的简化（CAC 4 段、3 标签、判定链 6 步、agent_runs 合并记账、eval 子集）必须附**到原文的映射与回填计划**（ARCHITECTURE §5.2.1/§5.2.2/§5.4、TRACEABILITY §8）。
- **理由**：简化不可回溯 = 后续迭代重写时无锚点；第十六轮核对发现 v0.2 的简化均未登记映射，判定链 6 步甚至无步骤清单。
- **参考**：见上列小节。

## ADR-015 设计文档归位 `docs/design/`（第十六轮新增）

- **背景**：build 文档 §1 写 `docs/design/**` 而设计文档实际在仓库根目录；REVIEW 十五轮登记为「需用户拍板」的缺口。
- **决策**：11 份设计文档（PRD/AI_DESIGN/TECH/OPS/五专项/SECURITY/REVIEW_FINDINGS）移入 `docs/design/`；`docs/design/**`（需求与参考架构）与 `docs/build/**`（施工）分层。用户 2026-11-18 拍板。
- **理由**：§1 权威清单自此有效；构建文档主上下文引用不再悬空。
- **参考**：REVIEW §6.16（十五轮）、ARCHITECTURE §1。

## ADR-016 APP 客户端纳入迭代（第十七轮新增）

- **背景**：PRD §6 明确 APP（React Native）为功能主场、与 PC 双端 1:1、W1 双端 P0 页面交付，签到/轨迹/定位/拍照/语音仅 APP；TECH §9 已定 RN。v0.3 build 只画 Browser/Mobile Web，无移动端迭代，等于静默缩小范围。
- **决策**：新增 APP 轨道（ITERATIONS §1.1）：I0 RN 壳/登录/主线只读；I1 拍照/语音；I2 推送/Inbox/签到；I5 审批；I6 拍照 OCR/语音纪要；I7 外勤轨迹；I8 移动端加固。APP 不占常驻服务、不入 compose，与 PC 共用 REST+WS。
- **理由**：移动端是营销人员真实工作场景；用 Mobile Web 替代会失去后台定位、拍照直传、推送到达率，且与 PRD 验收条款冲突。
- **影响**：I0 增加 RN 工程骨架与一次后台定位 spike；页面总数不变（复用 P 编号）。
- **参考**：PRD §6/§9、TECH §9、SECURITY §6、TRACEABILITY §2.4。

## ADR-017 核心表全面对齐 TECH 权威名（第十七轮新增）

- **背景**：v0.3 §6 用 `app_user/workspace/membership/customer/contact/opportunity/activity/task/document/chunk/audit_log/feature_flag/ai_run/lead`，与 TECH §3–§6 权威名不一致；TRACEABILITY 还把前三行标「同名」，属事实错误。TECH §2 的审计列名是 `creator_*`/`gmt_*`，build 写成 `created_by/created_at`。
- **决策**：v1 核心表直接用 `sys_user/sys_tenant/sys_membership/sys_role/sys_membership_role/sys_dept/crm_lead/crm_customer/crm_contact/crm_opportunity/crm_activity/crm_task/kb_document/kb_chunk/agent_runs/ai_action/sys_audit_log/sys_feature_flag/ai_eval_gate`；通用列按 TECH §2 六件套 + `version/deleted_at/archive_state` + 治理五列。仅 `ai_plan`（避开套餐 `plan`）与 `ai_action`（v1 账本）为显式例外。
- **理由**：TECH §6 自称表结构唯一事实源；别名会在 I7 RLS、OPS 审计脚本、I8 迁移三处同时返工。
- **参考**：TECH §2/§3–§6、ARCHITECTURE §6、TRACEABILITY §3。

## ADR-018 身份/组织域一次落 6 表 + 5 内置角色（第十七轮新增）

- **背景**：PRD §3.1 每个业务租户内置 5 角色（含投标部负责人/投标人员），一期支持「复制后裁剪」自定义角色；§3.2 投标双视角与 I6「投标部负责人审定」依赖这两个角色；数据范围「本部门及以下」依赖组织树。v0.3 只有 3 角色、无 `sys_role/sys_dept`。
- **决策**：I0 落 `sys_user/sys_tenant/sys_membership/sys_role/sys_membership_role/sys_dept` 六表；内置 5 角色 + `builtin=0` 复制裁剪；投标两角色按行业包开关显示。突破「每能力 ≤2 表」预算，理由见下。
- **理由**：角色与组织是数据范围、审批、投标、AI 权限四源的共同前置；拆批会迫使 I5/I6 重做权限模型并返工已建数据。
- **参考**：PRD §3.1/§3.2/§6（P48）、TECH §3、ARCHITECTURE §6/§11。

## ADR-019 Plan 账本单轨迁移（第十七轮新增）

- **背景**：v1 用 `ai_action` 统一记账，I5 又要建 TECH `plan`/`card`；若不定义关系，会出现 `ai_action` 与 `ai_plan` 双写或状态两套口径；且 `ai_action` 缺 `base_field_versions`，无法支撑字段级 stale。
- **决策**：v1 `ai_action` 单账本；I5 建 `ai_plan`（TECH `plan` 别名）+ `card` 后，把 `kind=plan` 一次性迁入并切换读写，**不双写**；`kind=draft/task/capture` 逐步转 `card`，`query` 由 `agent_runs` 记账。状态映射 `proposed→pending` 等见 ARCHITECTURE §5.3。
- **理由**：两套账本比一次小规模迁移危险得多；迁移量与 I5 前的数据量都小。
- **参考**：TECH §6 plan/card、AI_DESIGN §3.5〔AI30/R29〕、ARCHITECTURE §5.3。

## ADR-020 W1 治理地基与 SECURITY 基线错位补登（第十七轮新增）

- **背景**：ADR-013 只登记了 SECURITY §13 的 5 项，漏了同属 W1 的响应头+CORS、防枚举、内部服务认证；PRD §9 的 W1 还要求 AI 治理地基（四源/令牌/装配/密级列/回填/fail-closed/止血/红线 CI/出站代理）与集团开通链路，build 把它们推到 I1/I7/I8 却未登记。
- **决策**：全部按 build 节奏后移，逐项登记 TRACEABILITY §6-1/9/10/11/12；同时在 I1 前落「最小治理集」（四源交集、data_class、L4 脱敏、taint、AI 写全审计、全局止血、红线用例）。
  > **第十八轮修订（见 ADR-021）**：本条的"最小治理集"**废止**，改为四道 **GATE** 并逐条给机检。原因有二：①那份清单缺主体令牌闭包、`ai_source_admission`、`ai_skill` 注册与 lint、出站默认拒绝四项，而它们在 TOOLS/MEMORY/SKILLS 原文里是**写操作的前置条件**（"缺任一不接触写操作"），不是可登记的排期差异；②ARCHITECTURE 承诺"I1 前落"，但 `BUILD_ITERATIONS.md` 的 I1 小节没有任何对应交付物与验收句——承诺存在而计划里没有，与第十七轮 H5 修的是同一类问题，只是这次发生在治理维度。登记位置相应改为 TRACEABILITY **§6B（前置条件）** 与 **§10（契约与 GATE 矩阵）**，"已登记"不再等价于"已排期"。
- **理由**：错位可接受，**漏登**会让 W1 验收时才发现“承诺项没做”，也会让 I1 的 AI 能力绕过治理直接上线。
- **参考**：PRD §9、SECURITY §13、ARCHITECTURE §9、TRACEABILITY §6。

---

## ADR-021 AI 写操作分层前置门槛（GATE）（第十八轮新增）

- **背景**：`AI_TOOLS_MCP_DESIGN` 对 W1 最小子集（§3.1 ToolSpec + §4 十三步判定链 + §4.4 主体令牌 + §6.1 密级矩阵 + kill switch）的原文措辞是「**缺任一不接触写操作**」；`AI_MEMORY_DESIGN` §15 是「**W1 仅地基，不开放任何记忆读写**」；REVIEW 把 N3（出站）、N44（令牌闭包）、N4（Effect 采信自声明）、N166（降级方向）、N25/N34（副作用评测与评测越权）定为 **P0**。v0.4 把这些统一推到 I5/I8，并用 ARCHITECTURE §9「I1 前最小治理集」一句带过——而那份清单恰好漏了其中四项，且 `BUILD_ITERATIONS.md` 的 I1 小节没有任何对应交付物。
- **决策**（用户 2026-11-18 拍板：**分层前移**）：四道门槛 **GATE-0（I0）/ GATE-1（I1 开写前）/ GATE-2（I5 开 AUTO_WRITE 前）/ GATE-3（I8）**，逐条给机检验据（`BUILD_CONTRACTS.md` §2、`BUILD_TRACEABILITY.md` §6B）。I0 落可机检低成本项（egress 默认拒绝、两条 CI 脚本、`global_forbidden`、全局止血、治理列分版本启用、端点登记 YAML、红线 CI 骨架）；I1 开写前落主体令牌闭包、admission 三档强度、Skill 注册与 lint、Gateway 降级 a–e、装配预算与拒跑、幂等 24h；I5 开 AUTO_WRITE 前落 `observe` 影子窗口。
- **理由**：**"排期偏好"与"前置条件"是两类问题**。前者的代价是承诺晚到一个窗口；后者的代价是在治理缺位下真实写入客户数据，且一旦代码按不完整的判定链长出来，补齐时要在 8 个迭代的调用点上重做权限判定。把两者都写成"错位可接受 + 已登记"，等于用登记语言把 P0 洗成排期差异——这正是 v0.4 的实际状态。
- **影响**：I0 约 +3–5 人日，I1 顺延约一周；I0 常驻服务从 6 增至 7（加 `egress-proxy`），仍在 §11 预算内；ITERATIONS 的 DoD 增第 9 条（GATE 与契约），验收小节新增可直接抄用的机检句；TRACEABILITY §6 拆为 §6A/§6B。
- **参考**：TOOLS §4/§4.4/§11 W1；MEMORY §15〔MM14/MM23〕；SKILLS §11 W1；OPS §6.1；TECH §1.4；REVIEW N3/N4/N25/N26/N34/N44/N50/N166；ARCHITECTURE §5.4/§9；ADR-013/020（本条部分取代其中"出站代理与主体令牌"的后移决定）。

## ADR-022 存量数据迁移纳入一期，新增 I0-M 轨道（第十八轮新增）

- **背景**：项目本身叫"CRM **改造**"，`TECH_DESIGN` §10 给了完整一期迁移策略（〔T16〕只参照业务语义、DDL 重写；映射归一；`tools/migration/` 独立仓；双写行数与金额对账；明文号码迁移即加密；〔T55〕明确不迁移清单；〔O12④〕治理列"先加列回填、下一版本才启用判定"）。v0.4 全文**没有任何迁移落点**，只有 P06 的 Excel 导入向导（那是用户自助录入，不是存量迁移）。
- **决策**（用户 2026-11-18 拍板）：新增 **I0-M 存量迁移轨道**（`BUILD_ITERATIONS.md` §3.5 + `BUILD_TRACEABILITY.md` §14），与 I1 并行、**不得推到 I8**；验收 = 对账差异 0 + 明文残留 0 +〔T55〕三类"未被迁入"有断言。
- **理由**：越晚迁，双写窗口与口径漂移成本越高；且 I2 起的公海规则、简报、超窗预警都要在**真实历史数据**上才有效果，否则前六个迭代的验收全部建立在种子数据上。〔T55〕的三类"明确不迁移"必须写成断言而不是沉默——沉默会被实施方理解成"顺手搬过来更完整"，从而带入历史误配与半迁移状态。
- **影响**：新增一个可并行切片（1–2 周全职）；ARCHITECTURE 的"非目标"与"目标"两行更正（迁移属一期范围）；迭代编号引入 `I0-M`。
- **参考**：TECH §10、〔T16〕〔T55〕〔O12④〕、〔T56〕记忆清空重建；ITERATIONS §3.5；TRACEABILITY §6A-14、§14。

## ADR-023 契约冻结在 I0、载体可后置（第十八轮新增）

- **背景**：TECH §1.4 把「契约冻结」列为 **W1 交付**并给出判据（8 项版本化契约 + `contract_version` 递增 + 兼容说明 + CI 断言 + `check_architecture.py` 依赖方向 + `check_manifest.py` 差集 = 0）。v0.4 把契约与治理注册表一起推到 I8，且 §4 的模块边界四条规则**没有任何机检载体**。
- **决策**：I0 用 `ai/config/*.yaml` + 代码注册表**冻结字段名与语义**（ToolSpec v2、TaskCard、run_envelope、`ai_model_endpoint`、`ai_source_admission`、`labeling_waiver`、CAC manifest + `call_data_class`、`render()`/`convert()`），表落库仍 I8；两条 CI 脚本 I0 接入并为红即阻断合并。
- **理由**：**冻结 ≠ 建表**。建表要等 RLS/治理台就位，但字段名与语义一旦有 8 个迭代的调用点在其上生长，改名成本就从"改配置"变成"改全线"。而没有差集断言的"唯一事实源"只是建议清单（TECH〔T98〕原话）——本轮的反例就是同一份 build 文档一边用"未登记即不可引入"淘汰 Caddy，一边把未登记的 Next.js 写进拓扑。
- **影响**：I0 交付物增加（配置目录 + 两条脚本 + 契约版本规则）；G1 的"模型侧四类"触发面自 I1 起可执行（否则要等 I8 的注册表）；ARCHITECTURE §2 新增原则 11。
- **参考**：TECH §1.4、原则 10/11/12、〔T98/T101/T105〕；OPS §6.3〔O66〕；PRD §9 W1 出口判据；REVIEW N174/N175/N176/N183；CONTRACTS §1。

## ADR-024 Tool 接口升级为 ToolSpec v2 最小字段面（第十八轮新增）

- **背景**：v0.4 的 `class Tool` 只有 6 个字段，**没有 `effect`**——而 §5.4 判定链第 2 步就叫"Effect 定级"，没有读取来源；也没有 `protected_fields`（〔R28〕强值保护）、`result_provenance`（§5.2.2 自己标注"同名不同义、代码内禁混用"）、`idempotency`/`timeout_ms`/`queue_class`/`max_result_bytes`。此外 §7.2 声称"ID 以本清单为准"，附录 A 却使用了 9 个不在该清单中的工具 ID。
- **决策**：`Tool` 接口按 ToolSpec v2 补 12 个字段（ADR-023 的契约面）；工具 ID 三处 design 冲突给出施工裁决：`sql.ro_query`（AI_DESIGN §7.4 权威）胜 `sql.read`（TOOLS 示例简称）；TOOLS 的 `project.read`/`record.update`/`enrich.fetch`/`notify`/`export.rows` 视为泛称示例并逐一对应到已注册工具；附录 A 的 `bid.draft`/`tender.parse`/`report.read`/`approval.read`/`kb.precedent`/`config.read`/`config.write` 标注为 **build 施工命名**，保留不改名、所属迭代开工时逐个补 ToolSpec 与红线用例。
- **理由**：`action_risk`（静态三值）与 `Effect`（运行期四值）是"粗分/回填"关系，**不能互相替代**；缺字段会让实施方把 Effect 写进 handler 或从风险标签反推，从而在 I5/I8 拆分判定层时重写全部工具。再造第四套工具别名比保留施工命名更糟——那会让 design→build 的对账永久失效。
- **影响**：ARCHITECTURE §7.2 重写；ITERATIONS 附录 A 加注；TRACEABILITY §12 建工具与运行契约矩阵、§9-9/10 登记冲突。
- **参考**：TOOLS §3/§3.1/§4；TECH §6 `ai_tool_spec`；AI_DESIGN §7.4；PRD〔R28〕〔R45〕；REVIEW N4/N45/N47。

## ADR-025 自治词表对齐与 `observe` 引入（第十八轮新增）

- **背景**：v0.4 的 profile YAML 写 `autonomy: suggest  # suggest | confirm | auto`。这套三值词表在设计文档中**不存在**，且与同一份文档刚做过的修正冲突——第十七轮 F2 才把 `SUGGEST` 从 Effect 枚举删除并注明"不引入自造档位"。真实口径是三轴：Effect 四值、自治等级 `L0/L1` + 第四态 `observe`（〔S32/D39/R85〕）、触发强度 `strength` 三值（〔D37〕）；且自治等级的挂载点是 **`(tenant, agent, skill)`**（〔AI14〕〔AI33〕修 N8），不是 Agent 级。`observe` 在 v0.4 全文 **0 次出现**，而它是升 L1 与 G4 的硬前置。
- **决策**：profile 改为 `max_effect` / `autonomy_default` / `execution_mode(normal|observe)` / `queue_class` / `budget{}` 五字段表达；`suggest|confirm|auto` 废止；I5 开 `ff_auto_write` 前必须跑满 observe 窗口（默认 7 天或 ≥200 次触发）并出对比报告；overlay 六键 `{disable,max_effect,autonomy,tighten,context_vars,locale}` 只可下调。
- **理由**：用不存在的词表描述存在的机制，后果是"按哪一份都可能错"——v0.4 的 `confirm` 无法映射到 Effect，`auto` 掩盖了 observe 这一档证据。挂载点降到 profile 级会让"允许自动写跟进"与"允许自动改任务状态"变成同一个开关，正是〔R54〕要修的缺陷。
- **影响**：ARCHITECTURE §5.2/§7.1 改写（"降级为仅建议"改为用 Effect=READ + 建议卡表达）；TRACEABILITY §8 登记词表废止；新增 flag `ff_observe_shadow`；I5 验收增加 observe 窗口可回查项。
- **参考**：SKILLS §7/§7.4〔S32〕〔S21〕；TOOLS〔D37〕〔D39〕；AI_DESIGN〔AI2〕〔AI14〕〔AI33〕；PRD〔R54〕〔R84〕〔R85〕；REVIEW N8/N140。

## ADR-026 前端栈回归登记载体（第十八轮新增）

- **背景**：v0.4 的 §3.1 拓扑画了「`PC Web（React 19）`」之外**另有一层 `Next.js / React`**。TECH §1.1/§9 的载体是 `apps/web`（React 19 + **Vite** + TS + shadcn/ui + TanStack Query），PRD §6 客户端形态定案写「PC Web = React 19 **SPA**」；Next.js 未在 TECH §1.2 或 OPS §1.2 登记。
- **决策**：从拓扑删去 Next.js，客户端回归 `apps/web`（Vite SPA）+ `apps/mobile`（RN）；同时补 design 已登记但 build 漏写的两项载体：`ws/`（事件扇出与 Valkey Stream 补发）与 **`pg_jieba`**（中文分词，TECH〔T63〕，并加 I0 的 PG16 可编译验证 spike）。
- **理由**：本文自己淘汰 Caddy 用的就是 TECH 原则 10「未登记即不可引入」+ `check_manifest.py` 差集断言——同一份文档不可能对一条规则既执行又违反，违反的原因恰恰是那条规则没有机检载体（ADR-023 解决它）。额外代价更实际：引入 SSR 框架会同时改变部署形态（多一层 Node 运行时）、鉴权方式（`X-Tenant-Id` 与 JWT 由谁注入）与 OPS §1.2 的服务清单，而这三处都不在施工图的控制之下。中文不分词则关键词路基本失效，"混合检索"只剩向量一条腿。
- **影响**：拓扑与服务分层表更正；I0 增加 `pg_jieba` spike；TRACEABILITY §5 补"未登记即不可引入"的第二个案例。
- **参考**：TECH §1.1/§1.2/§9、〔T63〕；PRD §6；OPS §1.2；ARCHITECTURE §3.1/§3.2；ADR-010（同一条"载体必须登记"原则的早期应用）。

## ADR-027 国内外用户场景与部署地域基线（2026-11-21 用户澄清）

- **背景**：用户拍板「用户遍布全国各地和国内外」。经澄清，实际业务场景为 **国内子公司的业务人员去国外出差找项目**——即用户（数据主体）是国内租户成员，在海外项目部/出差期间远程使用系统；不是国外公司作为独立租户注册。
- **决策**：
  1. **一期单区域部署（国内云）**，不建多区域；数据全部驻留国内（符合 PRD v0.21「合规基线中国为主」）。
  2. 生产部署选型（I7/I9）必须包含**国际链路质量**作为厂商选型维度（优质国际带宽或全球加速产品）；静态资源走 CDN 缓解海外访问延迟。体验不达标再触发多区域评估（与 TECH §1.6「≥2 条触发才外抽」同款逻辑，不预建）。
  3. 出差场景的既有设计保障按迭代落实：APP **离线写三类**（跟进记录/拜访签到/任务完成 + 409 `SYNC.CONFLICT`，TECH §7〔T14〕，I2/I8）覆盖跨国弱网；WS 断线 `last_event_id` 补发（Valkey Stream 24h，I0 已实现）；`crm_lead` 的 `intl_continent/intl_country` 国际线索字段（TECH §4.1）承载海外项目录入；APP 自身 GPS 定位（国外不依赖国内地图 SDK，TECH §1.2 商业例外仅国内测绘口径）。
  4. 语言与时间：一期仅简体中文、文案 i18n 资源文件化（PRD §11，已执行）；时间展示默认 Asia/Shanghai（国内口径一致），用户偏好时区设置项随 P2 多语言开放。
- **理由**：数据主体在国内、合规在国内，「用户在海外」是网络可达性与弱网容错问题，不是数据驻留问题——用 CDN + 国际链路 + 离线能力解，不用多区域部署解。多区域会引入数据同步、租户数据驻留分离、集团跨区域仲裁三个架构级问题，业务上无对应需求。
- **影响**：OPS §1.1 开放问题 1（厂商待定）新增选型维度；I0 前端新增 i18n 资源文件与 fmtTime/fmtDate（本次执行）；后端无需变更（UTC 存储已合规）。
- **参考**：PRD §5.9（海外工程新闻采集源）、§11（i18n 预留）、v0.21（合规基线）；TECH §1.2（商业例外）、§4.1（intl 字段）、§7〔T14〕（离线同步）；OPS §1.1；TRACEABILITY §2.4（APP 矩阵）。

## ADR-028 公海基础版落库范围与本次修复批次（2026-11-22 实施记录）

- **背景**：I1 AI 录入闭环后启动 I2 基础能力。按 `BUILD_ITERATIONS` §5（I2）与 TECH §4.2 多公海模型、PRD §5.1 公海规则，选择「线索/客户公海」作为首个 I2 纵向切片；同批对已交付 I0/I1 做了一次全量测试与缺陷修复。
- **决策**：
  1. **公海基础版落 2 表**（符合复杂度预算）：`crm_pool`（规则参数内嵌 `rule jsonb`，默认模板 pending_days=3 / follow_days=15(线索)、30(客户) / cooldown_days=7 / protect_days=30 / limit_hold=50）+ `crm_pool_relation`（进出留痕 + 原负责人冷却截止）；`crm_pool_rule`/`crm_pool_setting` 独立表随 I2 完整版拆出。
  2. **自动回收由 rules/ 确定性执行**（`rules_builtin.pool_recall`，〔R3〕不经 LLM）：线索待处理 3 天未首跟 / 跟进中 15 天未更新退池（培育/已立项/无效不回收，〔R19〕）；客户 30 天无跟进退池，**回收判定含名下商机跟进**，且〔R13〕名下有进行中商机（end_type IS NULL）豁免。
  3. **API 面 `/pool/*` 受 `ff_pool_rules` 门控**（附录 D：默认关闭）；领取校验冷却期（任意一条退池记录的原负责人冷却未到期均不可领）与在手上限（50 条）。
  4. **flag 写入改为租户级默认**（`scope=tenant|platform`）：此前 `/flags/set` 一律写平台级行，租户管理员可影响全平台（越权面）；止血判定（G0-4）改为平台级 + 本租户级两层同查。
  5. **同批修复**（测试驱动）：`ai/` 记账模型从 `modules/ai_support` 迁回 `ai/ledger.py` + `infra/outbox.py` + `rules/models.py`（消除 ai→modules AST 违规）；AI 录入幂等键改内容寻址（Valkey 24h，此前键含 new_id 幂等失效）；`run_id` 贯穿 agent_runs/llm_calls（此前两表各生成 id，对账断裂）；线索 status=3 只能经立项事务（此前手动置 3 产生无客户/商机的脏状态）；详情接口补行级数据范围（IDOR）；KILL.RUNNING / LLM.UNAVAILABLE 可解释错误（此前裸 500）；dev 端点配置拆分 `model_endpoints.dev.yaml`（〔O72〕扫描对象=生产文件，此前检查恒红形同虚设）。
- **理由**：公海是 I2 中最能演示「规则引擎确定性运行（PRD 原则 12）+ 账对得上」的切片；两表 + jsonb 参数在基础版足够，完整版拆表不迁移数据（rule jsonb 平移）。冷却期取「任意历史退池记录」而非「最近一条」，因为多轮退池后只查最近一条会让更早的负责人绕过冷却。
- **影响**：Alembic `a1c3e5f70123`；web 新增 P05/P09 合一入口（`/pool`，双 Tab）；`ff_pool_rules` 进 I0_FLAG_KEYS；`crm_visit` 时间线归属修正（关联商机时商机+客户双落）。
- **参考**：BUILD_ITERATIONS §5；TECH §4.2；PRD §5.1〔R3〕〔R13〕〔R19〕；OPS 〔O72〕；CONTRACTS §3.1（幂等 24h）。

---

## ADR-029 I2 批次二：调度、通知与看板基础版（2026-11-22 实施记录）

- **背景**：公海基础版交付后，I2 剩余闭环中最关键的缺口是「规则引擎没有任何自动触发点」（E2E 只能手跑）与「WS 扇出已实现但零业务事件」。
- **决策**：
  1. **Scheduler 落 S06**：APScheduler 单实例（`scheduler/main.py`，compose 独立容器），30 分钟一轮把活跃租户（status≠4）逐个经 taskiq kiq 入队，规则本体仍在 worker 执行（〔R3〕确定性、actor_type=rule）；启动 60s 先跑一轮。〔O9〕的分片 ≤20/批与 0–30min 错峰抖动留 I2 完整版（单机全量入队暂够）。
  2. **通知中心基础版**：`notification` 表（迁移 `b7d92aa44561`）+ `modules/notification/service.notify()`——业务事务内落行 + `infra/events.publish_event` 实时推送（Stream 24h 补发 + pub/sub）；推送失败不阻断业务。事件源 v1 最小集：任务派发/完成、公海自动回收/手动退回、公海领取（通知上一手负责人）。category 词表封闭枚举。Inbox `/inbox/messages` 接真数据（未读数/单条已读/全部已读，越权 404）。
  3. **事件发布下沉 `infra/events.py`**：publish_event/stream_key/channel_key 从 api/ws_gateway 移入 infra——模块层要发事件，模块 import api 属反向依赖；ws_gateway 只承载 WS 会话。
  4. **商机看板 P12**：按默认模板阶段分列 + HTML5 拖拽（仅进行中商机、终态列不渲染）；`update_opportunity_stage` 补模板校验（此前任意字符串可写入 stage_code）。
  5. **同批修复（调度接线暴露的三个真 Bug）**：① worker 崩溃循环——redis-py 8 阻塞池默认 5s 读超时打断 brpop 长阻塞，`ListQueueBroker(socket_timeout=None)` 修复（worker 自 I0 起静默 crash-loop，无人入队故未暴露）；② taskiq 子进程 `import rules` 失败——`import_object` 的 `add_cwd_in_path` 上下文在导入后把 /app 从 sys.path 移除，fork 子进程继承缺路径；路径自举必须在**任务执行时**做（模块顶层自举会被清掉）；③ **雪花 ID 跨进程冲突**——所有容器默认 machine_id=1 且 worker 子进程继承生成器状态，同毫秒同序列重复 ID（rule_job_log 主键冲突实证，TECH §11-3「worker 节点用环境变量区分 machine_id」的实际落实）：machine 位改为 `env 基数×32 + pid%32`，compose 分配 api=1/worker=2/scheduler=3，实测 20/20 任务 ID 全唯一。
- **理由**：通知走「落库为主、推送为辅」保证不丢；调度入队与执行分离保持 scheduler 无业务写；雪花 machine 位按服务基数 + PID 散列在单机部署下零冲突，跨机多副本的正式分配随 I2 完整版（OPS 主机拓扑）落。
- **影响**：compose 新增 scheduler 服务；`ff_pool_rules` 之外新增通知不设 flag（站内信属 P0 基础能力，PRD §5.0.5）；web 新增 /board 路由与 Inbox 消息 Tab 真数据（30s 轮询，WS 客户端接入随迭代补）。
- **参考**：BUILD_ITERATIONS §5（I2）；TECH §6（notification）、§7〔T13〕（WS 补发）、§11-3（雪花）；OPS §1.2（S06）、〔O9〕；PRD §5.0.5（站内信 P0）、原则 12。

---

## ADR-030 商机阶段准入闸门（2026-11-22 用户业务定案）

- **背景**：用户验收看板拖拽时指出——阶段推进只改状态不体现业务价值：进「投标中」需要投标报价、标书等投标信息齐备，中标/失标后才谈合同；裸拖拽把这些业务门槛架空了。这与 TECH §4.3 `crm_opportunity_stage` 的 `system_driven`/`auto_from` 设计语义一致（投标中应由投标申请受理自动推进，TECH 〔T26〕由 rules/ 执行）。
- **决策**（I2 先落闸门框架，I6 升级为投标申请驱动）：
  1. **阶段准入闸门**（`crm/service.py STAGE_GATES`，代码内置配置 + `check_stage_gate` 确定性校验，不经 LLM）：
     - 进「投标中」：投标三要素必填——预计投标时间 `estimate_bid_date` / 招标方式 `bidding_type` / 开标时间 `tender_opening_time`（字段 I0 已有）；标书/报价的完整承载在投标中心（I6 `crm_bid_doc_section`/`crm_quote`），届时补「标书归档 + 报价审定」闸并把 bid 升级为 `system_driven`（投标申请受理自动推进，人工不可拖入）。
     - 进「合同谈判」：必须已走过「投标中」（`ext.stage_history` 轨迹判定，回退不抹轨迹防绕过）——未投标不谈合同（用户原话口径）。
     - 终态（赢单/输单）按 TECH 口径核心模板不强制中标/失标报告归档（行业包才强制，〔T10〕/TECH §4.3 report_archived），I6 落报告表后按行业包加闸。
  2. **拦截体验**：推进失败返回结构化缺失清单（422 `STAGE.GATE_NOT_PASSED` + `missing[]`），PC 看板拖拽被拦 → 当场弹「进阶补全」表单（动态渲染缺失字段）→ PATCH `/opportunities/{id}` 保存 → 自动重推进；APP 看板同款（弹窗内嵌表单）。拒绝裸 422 文案。
  3. **商机编辑接口**：`PATCH /opportunities/{id}`（投标关键字段白名单编辑 + 数据范围 + 审计），是补全的落点；`_audit` 补 JSON 安全序列化（datetime 等）。
  4. **阶段轨迹**：每次推进 append 到主表 `ext.stage_history`（不新增表，〔T12〕ext jsonb 口径），同时是前置闸判定依据。
- **理由**：闸门把「状态变化」变成「业务要素齐备的过程记录」，回复了裸拖拽丢业务语义的问题；配置放代码内置是 I2 最小实现（租户自定义准入属流程配置器 I5+ 的 `fields_flow` 域），I6 数据化到 `auto_from` 由 rules/ 消费。
- **影响**：看板推进的 422 结构新增 `missing`；PC/APP 看板各加补全表单；`crm_activity` 阶段轨迹在 ext；E2E 闸门套件 8 例。
- **参考**：TECH §4.3（system_driven/auto_from/〔T10〕〔T26〕）；PRD §5.1 阶段细化（v0.12 ⑰⑱：投标受理自动推进、开标日联动、报告归档后置终态）；PRD 原则 12；BUILD_ITERATIONS I6（投标域）。

---

## ADR-031 阶段流程对齐权威口径：默认模板重塑 + 分析报告归档闸（2026-11-22 用户定案）

- **背景**：用户指出看板拖拽的两个问题——①招标方式下拉显示 1/2/3 无中文；②只给投标中加了准入，「每个阶段转换都要有信息」：初步接触→方案研究、方案编制→投标中、投标→合同谈判（应填中标/失标分析报告）。要求按文档与参考系统（基线开源 CRM）原流程对齐。
- **依据**（文档侦察）：legacy PRD §5.3 权威阶段流 = `有效项目 → 投标中 → 已开标 → 中标（终态）/失标（终态）`——有效项目立项必填预计投标时间；投标中由投标申请受理自动推进；已开标待填写分析报告；**中标/失标分析报告归档后方可置位终态**；输单必填输单原因；**阶段只能顺序推进或回退一格**（防跳阶段）。TECH §4.4 `crm_win_loss_report` 权威字段（type 1中标/2失标、sections jsonb、status 0草稿/1已确认/2已归档、ai_citations），归档后回写 `report_archived=true` 并允许置 end_type；报告确认 FORBIDDEN 给 AI。此前种的基线式八段模板（初步接触→…→合同谈判）与业务不符。
- **决策**：
  1. **默认模板重塑**（迁移 `c4e61bb77234`，幂等）：`valid 有效项目(20) → bidding 投标中(50, system_driven=true) → opened 已开标(70) → won 中标(100,终态) / lost 失标(0,终态) / closed 关闭(终态)`；存量商机 stage_code 映射（init|research|proposal→valid、bid→bidding、negotiation→opened）；seed 同步更新。
  2. **准入闸门 v2**：bidding=投标三要素（预计投标时间/招标方式/开标时间）；opened=开标时间 + 须走过 bidding；**顺序闸：非终态只能顺序推进或回退一格**（防跳阶段，legacy PRD §5.3 规则 3）；**终态闸：置中标/失标须对应分析报告已归档 + 失标必填输单原因（枚举+备注）**；置终态时 stage_code 同步 won/lost。
  3. **crm_win_loss_report 提前落库**（TECH 权威表，I2 最小字段版——用户拍板报告归档闸提前至现版本；I6 扩展 AI 起草 status 0→1→2 流程与 ai_citations）。`POST /opportunities/{id}/win-loss-report` 人工归档；商机详情返回 reports。
  4. **立项必填预计投标时间**（create_opportunity 强制，legacy PRD「有效项目立项时必填」）。
  5. **拦截体验**：PC 看板拖到中标/失标列 → 弹报告表单（摘要必填 + 赢点/输点四维度 + 输单原因枚举）→ 归档+置终态一次完成；招标方式下拉显示中文（公开招标/邀请招标/定向议标）；APP 同款。
- **理由**：把「状态变化」还原为「业务要素齐备的过程记录」；模板重塑是数据迁移而非新建（存租户商机已映射，演示数据无损）；报告表提前落权威表避免 I6 迁移。
- **影响**：看板出现终态列（赢单/输单置终态后卡片灰化划线）；存量租户模板名保留旧叫法（赢单/输单，语义同中标/失标），新租户为新名；E2E 闸门套件重写为 11 例（含顺序闸/开标闸/双报告流程）。
- **参考**：legacy PRD §5.3/§5.10；TECH §4.3/§4.4/〔T10〕〔T22〕〔T26〕；PRD v0.12 ⑰⑱。

---

## ADR-032 知识库基础版与 embedding 开发档载体（2026-11-22 实施记录）

- **背景**：I2 收尾后进入 I3 知识库。AI_KB_DESIGN 权威口径（bge-m3@TEI 1024 维、HNSW iterative_scan、jieba 混合检索、τ=0.35 拒答、结构感知切分）需在无 GPU/TEI 的开发机上先跑通闭环。
- **决策**：
  1. **embedding 开发档载体 = 本地 Qwen3-Embedding-0.6B**（1024 维，与 bge-m3 同维度规格），sentence-transformers 进程内加载（CPU 单条 ~0.5s），模型目录 compose 只读挂载 /models；`embed_profile=dev_qwen3_emb_0.6b_1024` 入 chunk（〔K33〕同档强一致）。TEI@bge-m3 生产档上线时新增 profile + 影子双写，不混用索引。
  2. **容器依赖离线安装**：egress 默认拒绝（GATE-0 正确行为）下容器 pip 无外网——WSL 侧 `pip download --platform manylinux --python-version 312` → docker cp → `pip install --no-index`。requirements.txt 照常登记（生产镜像 build 时有网）。
  3. **kb_chunk 的 vector/tsv 列不入 ORM 映射**（SQLAlchemy 无法解析 PG 专有类型注解），service 层 SQL 语句读写（`CAST(:v AS vector)`——psycopg 命名参数后跟 `::` 会被误解析为类型转换）。
  4. **阶段闸门之外的知识入库不受 ff_rag 管**（管理员先建内容，检索开关只管问答面）；检索拒答/命中/时延全量落 kb_search_log。
- **影响**：迁移 `f2b93cd90124`；P02/P37 两页上线（ff_rag 开启后可见）；tools/e2e 新增 kb 套件 13 例。
- **参考**：AI_KB_DESIGN §4/§5/§6；TECH 〔T62〕〔T63〕；REVIEW N98（P0）；BUILD_ITERATIONS §6（I3）。

---

## ADR-033 I3 批次 2 收尾：生命周期 / 检索契约 / 双端补齐 + 两处缺陷修复（2026-11-22 实施记录）

- **背景**：ADR-032 的 I3 基础版只落了 P02/P37 与「能检索」，代码注释自标「随批次 2」的欠账（待审 maker-checker、八态、obj_principals 过滤、缓存、上限、回原文、反馈、P38/P39/P40、移动端 1:1）全部未还；本轮按 ITERATIONS §6 验收面收尾。
- **决策**：
  1. **多头迁移合并**：本会话与并行会话各建了一个批次 2 迁移（`a3d71e05cb84` / `a7c51e92f834`，同 down_revision 造成 alembic 双 head）。裁决：**采纳并行会话的列命名**（`reviewer_id`、feedback `useful/query/comment`、`valid_from/valid_to`——有效期参与召回过滤本就是契约 §3.4 项），本会话迁移续后（`f2b93cd90124→a7c51e92f834→a3d71e05cb84`），只补 `reviewed_at`（待审 SLA 3 工作日计时）、`doc_version`（反馈版本归因）、GIN 索引、obj_principals 回填、search_log 留痕列。存量文档必须回填 `obj_principals={p:t:<tenant>}`，否则新召回过滤会把全部存量拒掉。
  2. **入库状态闸 v1 简化**：competitor/policy 空间 → proposed 入待审；其余空间 active 直接生效（含 active 文档的更新直接生效，不重走审核——重走会让日常维护不可用，审核语义留给 policy/competitor 两类）。maker-checker 只强制「审核人≠创建人」，驳回必须带理由；rejected 文档修订后重回 proposed。
  3. **八态 → v1 落 4 态**：active/proposed/rejected/invalidated；`superseded` 不显式存状态而由「检索只命中 `c.doc_version = d.doc_version`」达成（旧版可查不可检 + `[已过期 vX，现行 vY]` 标注）；draft/retired/quarantined 随 I8 治理台启用。
  4. **rerank 载体缺位的显式降级**：开发档无 TEI bge-reranker → `_rerank()` 以 RRF 名次归一占位并**恒记 `rerank_degraded=true`** 落 kb_search_log——契约允许 300ms 超时降级，但不允许静默降级；生产换模型只替换该函数。融合权重按 KB §6.1 全式实现（被采纳率来自 kb_feedback 聚合，冷启动 0）。
  5. **「单 run ≤6 检索」的窗口等价**：v1 没有会话 run 载体（Ask 每问独立 HTTP 调用），以 `user×tenant 60s 窗 kb_search_log 计数 ≤6` 实现，超限 429 `KB.RATE_LIMIT`+Retry-After。登记为等价实现，I4 有 run 语义后改挂 run_id。
  6. **两处缺陷修复（测试暴露）**：① nginx 入口粗筛限流回 503+HTML，违反统一 JSON 错误契约且打断客户端解析——改 `limit_req_status 429` + `error_page 429 = @rate_limited` 返回 `COMMON.RATE_LIMITED`（服务端自产 429 如 AUTH.RATE_LIMITED 透传不受影响，proxy_intercept_errors 默认 off）；② 双端 WS 断线重连不续期 access token，过期后 5s 高频空转刷 401（API 日志实证）——重连前主动 `refreshNow()/refreshSession()`，续期失败退 60s 慢重连。另：E2E 套件接入 `RetryingClient`（429 仅对 `COMMON.RATE_LIMITED` 退避 ≤3 次，业务级 429 不重试以免把上限契约测成永不撞限）。
  7. **双端 1:1 边界**：移动端补齐 Ask（回原文+反馈）/Knowledge（状态徽标+失效+待审入口）/Review（批准/驳回）/Settings ff_rag 开关；文件上传保持 Web-only（PRD §6：复杂编辑类 APP 只读或简化）。
- **验证**：单测 49（新增 test_kb_units 8）；红线 41（新增 authz/test_kb_overreach 6：召回内过滤/缓存指纹/τ 位置/无权不可区分）；E2E 108（kb 套件 13→33：maker-checker、版本 supersede、失效、obj_principals 越权、缓存命中、429 上限、反馈统计）；CI 三脚本绿；web `tsc -b && vite build` 通过并经 Playwright 实机验证 P38/P39/Ask 反馈闭环；mobile `tsc --noEmit` 通过。
- **参考**：BUILD_ITERATIONS §6（I3 验收）；AI_KB_DESIGN §5.1/§6.1/§12；BUILD_CONTRACTS §3.4。

---

## ADR-034 I4 工具化 Copilot：ToolSpec 生效 + M0 提案制 + 运行期契约（2026-11-22 实施记录）

- **背景**：I3 收尾后按 ITERATIONS 进入 I4。GATE-1 已绿（I1 起 AI 写在提案制下运行），I4 的口径是「AI 不只回答，还能做事——但仍需确认」：注册表从 `tools: []` 变成可执行工具面，运行期契约（超时/退避/拉黑/落盘/分页）从文档数字变成代码里可被用例覆盖的行为。
- **决策**：
  1. **依赖方向的机器化**：`ai/` 禁 import `modules/`（G0-2）→ 工具 handler 由 **api 组装层注入**（`api/tool_handlers.py` 在 router 装载时 `register_all()` 绑定 crm service 现成函数）；registry 只持有抽象 handler。这样「AI 经 Tool 接口反向调业务」由 CI 断言保证，不靠自觉。
  2. **权限源启用**：`SysRole.permissions` 此前种子写入但从不评估（配置存在但无效）——`resolve_membership` 聚合角色权限并集入 `PrincipalContext.permissions`（缓存 key 升 v2 防旧形状丢权限），`ai/policy/rbac.py::has()` 成为判定链步骤 2 的功能权限源；required_permission 词表与内置角色对齐（crm.read/crm.write）。
  3. **M0 不持写工具（PRD §5.7.7）**：copilot 的全部写意图 → `ai_action(kind=copilot, status=proposed, diff.tool_call)`；确认走 `ai_action_confirm` 新增分支 → `registry.call()` 确定性执行（超时 30s/幂等 run_id+tool+args_hash 24h/PERM_DENIED 不重试产受限回执/同工具连 5 败拉黑/>50k 字符落盘 var/large_results 给摘要+引用）。I5 的 Plan/撤销窗口不在本期。
  4. **意图路由双保险（〔AI1〕）**：LLM 分类（结构化 JSON，含证据逐字回指）；llama-server 离线 → 确定性关键词兜底；无对象上下文的跟进/补要素意图 **不瞎猜**（clarify 反问）；验收不合格打回一次 → 仍失败标 failed 升级人工。涉金额 grounding 100%、其余 ~20%（每 5 取 1，确定性抽样）。
  5. **run 载体缺位的等价实现**：v1 无 TaskCard/队列 run 对象——「单 run 检索 ≤6」已在 I3 用窗口计数；「同工具连续 5 次失败本次 run 拉黑」以 ToolCallContext（每次 copilot 调用/每次确认执行一个上下文）承载并单测覆盖；run 语义完整化随 I5 Plan。
  6. **ff_tools 门控（附录 D 补列）**：默认关闭；三处登记（flags.py I0_FLAG_KEYS + web/mobile Settings 开关清单）；止血对 copilot 入口同样生效（E2E C11 验证）。
  7. **网关重试契约**：llm_gateway 对 429/读超时指数退避 ≤3（尊重 Retry-After，上限 15s）；连接拒绝不重试（快速降级给 keyword 兜底/LLM.UNAVAILABLE）；valkey 客户端补 socket 超时 2s（WSL 实测未监听端口会黑洞 ~5s，卡死所有降级分支）。
- **验证**：单测 61（新增 test_tool_units 12：超时/拉黑/落盘/参数回执/rbac 矩阵/兜底分类/验收 grounding）；红线 45（新增 test_tool_registry_redlines 4：注册表无 AUTO_WRITE、global_forbidden 无工具化、伪造 tool_id 在验收拦截、未登记工具 fail-closed）；E2E copilot 套件 18 例（提案→确认→落库→时间线可见、重放幂等、越权 403 不重试、止血 503、agent_runs.tool_calls 双记可回放）。CI 三脚本绿（check_architecture 87 文件）。
- **遗留（显式，不静默）**：M0 的 `router.classify` 未建 SKILL.md（提示词在代码内，GATE-1 skill lint 载体待补）；`tool_call_log` 独立表与 `effect_declared/decided` 落库随 I8；AUTO_WRITE/observe 影子档/撤销窗口属 I5 GATE-2，本期红线断言「注册表不得出现 AUTO_WRITE」；`/ai/copilot` 前端入口：Web Dashboard 助手面板 + Mobile CopilotScreen 已落，⌘K 全局会话入口随 I5 增强。
- **参考**：BUILD_ITERATIONS §7（I4 范围/验收/M0 验收）；BUILD_CONTRACTS §3.5（超时/重试/分页数值）；AI_DESIGN §4.2/§5；TOOLS §4/§8.3。

---

## ADR-035 I3/I4 全量测试与缺陷修复（2026-11-22 实施记录）

- **背景**：I3/I4 功能面完成（ADR-032/033/034）后，按用户要求对两个迭代的全部功能做一轮全面测试（文档验收清单逐条对照 + 单测/红线/E2E/浏览器实机四层），在基线全绿（106 单测、kb 33 + copilot 18 E2E 全过）之下挖出 12 处真实缺陷并全部修复。基线全绿说明既有套件覆盖的是「正常路径」，本轮补的都是「闸门真的被压到时」的路径。
- **缺陷清单与修复**（按严重度）：
  1. **权限闸失效（高危，I4）**：`kernel._min_effect` 的实现返回 order 较大一档，对 FORBIDDEN 语义碰巧正确、对 cap 场景完全反向——`_min_effect(CONFIRM_WRITE, cap=READ)` 返回 CONFIRM_WRITE，skill/overlay 上限「只降不升」（〔S32〕/〔D39〕）压不住任何写档；且 `registry.decide` 在写档被压后返回 `allowed=True` 的低档 Decision，调用继续执行。修复：`_min_effect` 改能力交集语义（FORBIDDEN 参与任何组合一律 FORBIDDEN，否则取 order 较小）；`decide` 的 cap 判定改为「工具声明档 > cap → FORBIDDEN/SKILL_CAP」——不把 CONFIRM_WRITE 压成 AUTO_WRITE 放行（「需人确认的写」降为「自动写」是风险升级不是降级）。I5 overlay 六键挂载点依赖此原语，必须先修对。
  2. **工具 handler 绕过行级数据范围（高危，I4）**：`_task_create`/`_activity_create` 直调 crm service，REST 路由层的 `ensure_owner_visible` 闸不生效——scope=1 成员可给他人商机建任务/写跟进（activity 还会刷新他人对象的 last_time/last_content）。修复：`tool_handlers._ensure_obj_visible`（与路由同口径，PERM_DENIED 不重试）；E2E C13/C13b/C13c/C14 锁定。
  3. **告警日志静默丢失（中危，I3/I4）**：`log.awarning/aerror` 是 structlog 协程方法，12 处调用中 7 处未 `await`——全部静默丢失且报 RuntimeWarning，含 P1 拉黑告警（OPS §4.2）、KB dropped_unauth 告警、LLM 退避、向量路降级。修复：async 上下文补 `await`（kb/llm_gateway/registry 共 6 处），同步方法（`_count_failure`/`_spill_large_result`）改同步 `log.warning`。
  4. **切分器三处违反 300–800 契约（中危，I3）**：①文档以表格结尾时表格被 flush 成普通块（`block_kind=2` 原子化丢失，flush 与收口顺序错误）；②过短块合并无上限（290+799 → 1098 字超限块）；③overlap 补充无条件 +60 字（800 字块被撑到 860）；④无句读超长串（代码/URL/base64）整块超限。修复全部落 `chunker.py`，单测 4 例锁定。
  5. **审核流程缺内容依据（中危，I3）**：P38 待审区审核人只能看到标题/分块数——maker-checker 审不了内容；后端也无文档详情端点，`get_chunk_text` 对 proposed 非创建人一律 404。修复：新增 `GET /kb/documents/{doc_id}`（元数据+全文 chunk 序列；proposed/rejected 仅创建人与审核人〔data_scope≥2〕可见，其余与不存在不可区分）；`get_chunk_text` 同口径放行审核人；前端 P38 加「看内容」展开（已浏览器实机验证：入库 → 看内容 → 他人审核 → 已通过）。
  6. **留痕失真（低危，I3）**：检索缓存命中路径 `rerank_degraded` 硬编码 True（缓存内已有真实值）；`invalidate_document`/`update_document` 的审计 `before.state` 在赋新值后取值，误记新状态。修复为真实值。
  7. **缓存不可用未降级（低危，I4）**：`copilot.run_copilot` 的幂等 get/set 无 try/except，valkey 不可达时入口直接 500（registry/KB 均有降级，copilot 漏了）。修复：幂等降级继续（宁可重跑一次不挡入口）。
  8. **前端错误可读性（低危）**：web `ApiError` 只显示内部码（`KB.INVALID (422)`），服务端可读文案（errors[0]/message）被丢弃；mobile 端已有可读文案。修复：message 优先取服务端文案，code 保留在字段。
- **验证**：单测+红线 **113 全绿**（新增 7 例：`_min_effect` 交集语义 / decide cap 拒绝 / call 层 SKILL_CAP / chunker 表格尾部 / 合并上限 / 无句读硬切 + 既有 awarning 告警消失）；E2E **kb 36 / copilot 22 / 通用 30 / 闸门 12 / 公海 14 / 简报 10 / 通知 9 = 133 全过**（kb 新增 K15b/c/d 审核内容三态鉴权，copilot 新增 C13–C14 行级闸）；web `tsc -b && vite build` 通过（nginx 挂载 dist 即时生效）、mobile `tsc --noEmit` 通过；CI 三脚本绿；浏览器实机验证 P38 审核看内容闭环（创建人自审 422 → 审核员乙看内容 → 批准 → 已通过）。
- **影响**：无迁移、无契约变更；`tools/e2e/{kb,copilot}_e2e_test.py` 用例数计入追踪矩阵（下一版更新 §5.5）。
- **参考**：BUILD_ITERATIONS §6/§7（I3/I4 验收）；AI_DESIGN §4.2/§4.3；TOOLS §4/§8.3；AI_KB_DESIGN §4.4/§5.1/§12。

---

---

## ADR-036 I3/I4 双端对照补齐 + I0–I4 全流程实测（2026-11-22 实施记录）

- **背景**：I3/I4 后端契约与单测/红线/E2E 全绿后，用户要求双端（PC/APP）逐页对照需求与设计查遗漏，再按业务流程对两端做全流程实测（I0→I4 闭环），修复发现的问题。
- **双端遗漏补齐（对照 ITERATIONS §6/§7 页面清单 + ADR-033 双端 1:1 边界）**：
  1. **P43 提案记录双端缺 UI**（最重）——提案只存在于发起当次响应，刷新/换设备后未处理提案丢失，违反 I4「提案制 + 可回放」闭环。补：PC AiTeam 新增「提案记录（P43）」Tab（/ai/actions 全量 + 未处理可确认/拒绝）；移动 CopilotScreen 新增「待确认的历史提案」区（useFocusEffect 加载 proposed，同口径确认/拒绝）。
  2. **P42 运行记录缺 I4 回放面**——表无状态/降级/tool_calls 列。补：状态徽标 + degraded/error 列 + 「回放」展开（effect_declared/effect_decided/args_hash 逐条呈现——「100% 工具调用可回放」的呈现面）。
  3. **工具透明面（GET /ai/tools）无前端落点**——补 AiTeam「工具透明面」Tab（三工具 × effect/超时/权限/available_to_me）。
  4. **文档详情双端缺**——GET /kb/documents/{id} 此前只有 PendingReview 用。补：PC Knowledge「查看」行展开、移动 Knowledge 行点按展开（chunk 全文 + heading）。
  5. **移动 ReviewScreen 缺「看内容」**（PC 已补、APP 未对齐 1:1）——补同款看内容/收起。
- **全流程实测暴露并修复**（PC 浏览器实机 + 模拟器 APP，llama-server 在线）：
  1. **审计/creator_name 全链路落「成员{ID}」**——`actor_of` 是 I0 简化，`PrincipalContext` 无 realname。修复：PrincipalContext 加 realname（resolve_membership 取 SysUser.realname）、缓存键升 v3、actor_of/ToolCallContext/copilot/capture/inbox 全链路传真名（缺名兜底「成员{ID}」）。审计留痕、各业务表创建人、待审区显示均恢复真名。
  2. **M0 验收误杀提炼型标题**（LLM 在线实测）——`_verify_intents` 逐字比对把 LLM 合理提炼的 title（重排/省略连接词）判为幻觉，打回一次仍失败直接标 failed，用户拿不到任何提案。修复：① `_grounded` 实体级判定——数字/日期段必须逐字来自原文（编造红线），中文按 2 字滑窗步进比对（与双字词对齐）命中 ≥0.6 视为合理提炼；② 打回仍失败降级确定性关键词兜底（产出为规则生成、evidence 原文截取，比继续信任 LLM 更保守），兜底也无线索才 failed——「升级人工」的初衷是拦幻觉产出，不是拒绝服务。
  3. **LLM 在线时编造/改指对象 id**——无 context 时 LLM 仍产 activity/opp 提案（编造对象），context 之外的对象值混进 args。修复：`_align_ctx_args` 对象定位**只认页面上下文**——context 有则覆盖 LLM 输出，无则剥离/丢弃该 intent 转 clarify（「无把握 → 反问，宁可不猜」〔AI1〕，keyword 兜底同口径）；`_ensure_obj_visible` 查无此对象同样 PERM_DENIED（不回显对象存在性，此前 502「商机不存在」暴露了存在性）。
  4. **e2e_test「LLM 离线 503」用例前提失效**（llama-server 上线后 capture 成功 201）——用例环境条件化：在线断言提案 201，离线断言 503 LLM.UNAVAILABLE；C8 放宽 clarify 为合规行为（LLM 谨慎反问与 keyword「仅定位对象」提案均符合「宁可不猜」口径）；C10b 精确取含 effect_declared 双记的 run。
- **验证**：
  - **API 全量**：单测+红线 **114 全绿**（新增 `_grounded` 提炼/编造对照 6 断言）；E2E **7 套件 133 全绿**（通用 30/闸门 12/公海 14/简报 10/通知 9/copilot 22/kb 36）；CI 三脚本 PASS。
  - **PC 浏览器实机（新租户全流程）**：注册 → 组织建成员 → 建线索（手机号脱敏）→ 立项（客户+联系人+商机）→ 记跟进 → 建任务 → 审计可见 → I1 AI 录入（LLM 431/150 tokens · 9.3s · 证据回指，确认后线索落库）→ I2 简报/公海/看板/Inbox → I3 开 ff_rag 入库（含「查看」详情）→ 待审 → 问一问（top1 0.80/686ms ≤P95 800ms/拒答 0.08<0.35）→ 反馈 → P39 统计 → I4 开 ff_tools AI 助手（LLM 模式提案 → 确认 → 任务落库）→ P43 提案记录 → P42 回放（effect 双记）→ 工具透明面，全链路无阻断。
  - **APP 模拟器实机**：重建 debug APK 安装（nova_avd，Metro + adb reverse 同源接口）→ 登录 → 工作台（PC 端数据同步可见）→ 知识库行展开看内容 → AI 助手（模型意图分类 → 提案卡 → 历史提案区 → 确认执行「已执行 ✓」）→ 待审区看内容（创建者显示真名）。
- **影响**：无迁移、无契约变更；P43/P42 前端补齐计入 ITERATIONS §7「增强 P42/P43」验收面；`_grounded`/`_align_ctx_args` 为 M0 判定链新增原语，I5 overlay/Plan 复用。
- **参考**：BUILD_ITERATIONS §6/§7；AI_DESIGN §4.1/§4.2/§4.3；PRD §5.7.7；ADR-033 决策 7（双端 1:1 边界）。

---

## ADR-037 I5 Plan/审批/撤销 + 商务基础（2026-11-22 实施记录）

- **背景**：I4 后按 ITERATIONS §8 进入 I5——「高风险动作可治理：人确认、可撤销、可举证」。GATE-2（开 ff_auto_write 的五条前置）与 Plan 账本、审批流、商务四表、overlay 六键同批落地；APP 轨道 I5 = 审批中心 + 卡片撤销，双端 1:1。
- **决策**：
  1. **Plan 账本单轨切换（ADR-019 兑现）**：新建 `ai_plan`（TECH §6 `plan` 施工别名；v1 落 8 态，blocked/superseded 随 I8）后，copilot 的 CONFIRM_WRITE 写意图**不再新增 ai_action 卡**，一律产 ai_plan（pending，expires_at=24h）；确认走 `/ai/gov/plans/{id}/accept`（maker-checker：多成员租户确认人≠发起人，单管理员租户 24h 冷却后允许自确认——验收句 4 简化版）；执行前重判步骤 3–9（止血/权限/Effect 重判）+ **字段级 stale**（`base_field_versions` 存 diff 字段值快照，重判逐字段比对，值变即 `PLAN.STALE_FIELDS` 409——对象级版本会让活跃商机闸门形同虚设〔T21/R29〕，值级比对是字段级语义的确定性等价实现）。
  2. **GATE-2 机检（G2-1/G2-2）**：`ai_observed_action` 影子档（判定链全跑零副作用留痕）；`ff_auto_write` 开启时机检 observe 窗口（≥7 天或 ≥200 次）未达成 → 403 `GATE2.NOT_SATISFIED` + gate2.reject 审计留痕（E2E I5-1）；`ai_agent_overlay` 六键白名单 {disable,max_effect,autonomy,tighten,context_vars,locale}、(tenant,agent,skill) 三键、只降不升、双人确认（〔R46〕非单管理员自确认 422，E2E I5-9b/d）。
  3. **auto_applied + 撤销（G2-3/G2-4）**：白名单仅低风险（task.create/record.create/comment.create/task.recordOutcome）；ff_auto_write ∧ overlay=L1 ∧ 白名单 → registry 确定性执行 + ai_action(status=auto_applied, undo_payload)；撤销 `/ai/gov/actions/{id}/undo`：窗口 72h（可配 24h–7d，越界夹取）→ `UNDO.EXPIRED` 410 / 目标已变更 `UNDO.CONFLICT` 409 → 软删回滚 → undone + card.undo 审计（E2E I5-7d/e/f）。
  4. **审批流（TECH §5 v1）**：四表落库（approval_flow/flow_node/instance/task；approval_log 并入 sys_audit_log）；biz_type=contract/receivables；单节点 dept_manager（解析兜底租户管理员；sys_user.status=0 为正常——修复期排查记录）；同单据唯一进行中实例；拒绝必填理由；审批通过回调（contract lifecycle 0→1、回款核销 received_money 累加 + 首笔转执行中）；P18 三视图 + 移动 ApprovalScreen 双端 1:1（APP I5 验收「审批中心 + 卡片撤销」）。
  5. **商务基础（TECH §4.5）**：crm_contract（〔T9〕双维状态 lifecycle×check_status；建合同前置=赢单阶段/中标终态）+ crm_receivables_plan/crm_receivables/crm_invoice；P15/P16/P17 PC 页；flag=ff_commerce。
  6. **P06 导入向导**：CSV/XLSX（openpyxl，egress-deny 下走 WSL wheel → docker cp 离线安装，ADR-032 流程）→ 列映射预览 → 查重（招标编号精确 + 项目名前 12 字相似 + **文件内重复行**，实测暴露补齐）→ 确认导入（≤2000 行；来源=7；〔R20〕按来源区分必填）。
  7. **P44 AI 治理台**：止血/AUTO_WRITE 状态、Plan 确认记录（P43 合并视图：ai_plan + auto_actions + capture 历史卡）、自动执行与撤销（undo_rate + G2-5 阈值 0.15 展示）、overlay 管理（发起/确认/拒绝）、observe 窗口达成表（机检证据源）；P50 配置页（公海规则只读 + AI 开关 + 撤销窗口口径 + 强值保护字段清单〔R41〕；规则编辑走 config.write Plan 随批次开放）。
  8. **字段的字段级策略四态**（visible/masked/hidden/aggregate_only）：`ai_field_policy` 表与 Gateway 投影随 I7 RLS 批次落地（I5 范围登记：策略引擎接口位 + P50 强值保护清单展示）——显式登记不静默缩范围。
- **测试暴露并修复**（实施期）：ai_plan/商务表迁移漏 TenantMixin 治理列（field_taint/acl_epoch）→ 迁移修正 + 现库 ALTER；ApprovalFlowNode/ApprovalTask 转裸 Base 后漏显式 tenant_id → 补；sys_user.status=0 为正常语义（登录判定 status==0）→ 审批人解析 SQL 修正；非单管理员租户 overlay 自确认未拒（〔R46〕只在冷却分支体现）→ maker-checker 全局化；copilot `principal` 引用与 utcnow 未调用 → 修正；导入文件内重复行查重 → 补齐。copilot/审批 E2E 全面切换 ai_plan 确认端点（C4a maker-checker / C13b/C14 重判行级闸 409 PLAN.BLOCKED）。
- **验证**：单测+红线 **119 全绿**（新增 test_plan_units 5：op 16 项权威清单/白名单低风险/六键 fail-closed/只降不升/撤销窗口夹取）；**I5 E2E 32/32**（GATE-2 机检/overlay 五例/合同审批六例/回款核销/发票/Plan 单轨六例/auto_applied 撤销四例/导入三例）；回归 **I0–I4 全部套件绿**（通用 30/闸门 12/公海 14/简报 10/通知 9/copilot 23〔确认端点切换后重录〕/kb 36）；CI 三脚本 PASS；PC 浏览器实测（P44 治理台 Plan 账本/observe 达成/maker-checker 可读拒绝、P18/P15/P06 渲染）+ 移动 ApprovalScreen（tsc + 入口）。
- **影响**：迁移 `b8f42d1c9a55`（11 新表 + ai_action kind=plan 存量迁入）；requirements +openpyxl；flags +ff_observe_shadow/ff_commerce/ff_auto_write（机检）；TRACEABILITY §5.5 随下版核销。
- **不做（ITERATIONS §8 口径）**：集团审批、复杂审批流设计器、跨租户；ai_field_policy 表/Gateway 投影随 I7。
- **参考**：BUILD_ITERATIONS §8 + §1.1 APP 轨道；BUILD_CONTRACTS §2 GATE-2 + §3.1/§3.10 + §4 I5 行；TECH §5/§6/§4.5；AI_DESIGN §3.5（16 op）；PRD §5.4/§5.7.1〔R28/R76〕/§5.11；ADR-012/019/025。

---

## 变更记录


- v0.15（2026-11-23）——实施批次十二：新增 ADR-038（I6 批次 1–3：上传统一闸门 + 投标域全链 + local_only 断言 + 三库/语音 + 双端投标页）与 **ADR-039（I6 全量测试与批次 4 细化）**：P33 招标信息 CRUD+节点提醒规则、P31 分析报告 AI 起草+人工归档、分册 AI 起草（〔R43〕排除将过期资质）、图片 OCR/拍照建档（EXIF 剥离）、分册评论、三库改删、受理自动推进商机〔ADR-030 收尾〕；实机测试修复十类缺陷（local_only 断言漏网〔合规〕、闸门三口绕过、预签名签名缺陷、解析隔离失效〔taskiq 双 broker〕、事件循环阻塞、三处死代码、权限矩阵七处、〔R22〕状态机反转、Float→Numeric 迁移 d5f6a7b8c9d0、APP EROFS/CAMERA 与 PC 雪花 ID 精度/漏迁 export-pdf）；单测 99 / E2E 210 / CI 三脚本 PASS，迁移升降级演练，PC 浏览器 + Android 模拟器实机闭环。
- v0.14（2026-11-22）——实施批次十一：新增 ADR-037（I5 Plan/审批/撤销 + 商务基础：ai_plan 单轨切换〔8 态 + base_field_versions 字段级 stale + 执行前重判〕、GATE-2 机检〔observe 影子档 + ff_auto_write 门禁〕、overlay 六键只降不升〔双人确认/单管理员 24h 冷却〕、auto_applied 白名单与 72h 撤销〔UNDO.EXPIRED/CONFLICT〕、审批流四表与 P18 双端、商务四表与 P15/P16/P17、P06 导入向导〔openpyxl 离线安装〕、P44 治理台/P50 配置页；单测 119 / I5 E2E 32 / 回归全绿，PC 实机闭环）。（2026-11-22）——实施批次十：新增 ADR-036（I3/I4 双端对照补齐：P43 提案记录双端、P42 回放面、工具透明面、文档详情双端、移动待审看内容；I0–I4 全流程实测修复：realname 全链路、M0 grounding 提炼判定与 keyword 降级、对象定位只认 context、查无对象 PERM_DENIED；单测 114 / E2E 133 / CI 三脚本全绿，PC 浏览器 + APP 模拟器实机闭环）。
- v0.12（2026-11-22）——实施批次九：新增 ADR-035（I3/I4 全量测试与缺陷修复：`_min_effect` 交集语义与 decide SKILL_CAP 权限闸修复〔高危〕、工具 handler 行级数据范围补齐、7 处 awarning 告警静默丢失、chunker 四处切分契约违反、P38 审核看内容〔详情端点+前端〕、缓存命中留痕失真、copilot 缓存降级、web ApiError 可读文案；单测+红线 113 / E2E 133 全绿）。
- v0.11（2026-11-22）——实施批次八：新增 ADR-034（I4 工具化 Copilot：ToolSpec 注册生效 + api 组装层 handler 注入 + rbac 权限源启用 + M0 提案制 + 运行期契约〔超时/退避/拉黑/落盘/幂等〕 + ff_tools；单测 61/红线 45/copilot E2E 18）。
- v0.10（2026-11-22）——实施批次七：新增 ADR-033（I3 批次 2 收尾：多头迁移合并裁决 / 待审 maker-checker / 版本化 supersede / 检索契约全项 dev 档实现 / 双端 1:1 补齐 / nginx 429 契约修复 / WS 重连续期修复；单测+红线+E2E 扩至 49/41/108；追踪矩阵 §5.5 更新）。
- v0.9（2026-11-22）——实施批次六：新增 ADR-032（I3 知识库基础版：Qwen3-Embedding-0.6B 开发档载体 / 五表迁移 / 混合检索与拒答；E2E 套件入仓 tools/e2e；追踪矩阵 §5.5 核销）。
- v0.8（2026-11-22）——实施批次五：终态命名与合同签订（用户定案）——赢单→中标、输单→失标、关闭→**合同签订**（对应合同管理；前置=中标报告归档，关联合同强制校验随 I5）；迁移 `e9a4c2d85517` + 中标后允许补置合同签订（end_type 1→3 特例放行，报告天然已归档）。
- v0.7（2026-11-22）——实施批次四：新增 ADR-031（默认阶段模板重塑为业务流程 + 中标/失标分析报告归档闸 + 顺序推进闸 + crm_win_loss_report 提前落库 + 招标方式中文化）。
- v0.6（2026-11-22）——实施批次三：新增 ADR-030（商机阶段准入闸门：投标三要素/谈判须过投标中/拦截即补全即推进；I6 升级投标申请驱动）。
- v0.5（2026-11-22）——实施批次二：新增 ADR-029（Scheduler S06 + 通知中心基础版 + 商机看板 P12；同批修复 worker 崩溃循环〔brpop 5s 超时〕、taskiq 子进程 sys.path 缺失、雪花 ID 跨进程冲突三处基础设施 Bug）。
- v0.4（2026-11-22）——实施批次：新增 ADR-028（公海基础版落库范围 + 幂等/记账/状态机/IDOR/错误码/flag 作用域六类修复；`modules/ai_support` 迁移至 `ai/ledger.py`、`infra/outbox.py`、`rules/models.py`）。
- v0.3（2026-11-18）——第十八轮：**新增 ADR-021（AI 写操作分层前置门槛 GATE）**、**ADR-022（存量迁移入一期，新增 I0-M）**、**ADR-023（契约冻结在 I0、载体可后置 + 两条 CI 脚本）**、**ADR-024（Tool 接口升级为 ToolSpec v2 + 工具 ID 三处冲突裁决）**、**ADR-025（自治词表对齐 L0/L1/observe 与 (tenant,agent,skill) 粒度）**、**ADR-026（前端栈去 Next.js，补 `ws/` 与 `pg_jieba`）**。**部分取代关系**：ADR-021 取代 ADR-020 中"出站代理 + 主体令牌 + 治理地基"的后移决定（改为分层前移）；ADR-024 落实 ADR-014 对"简化必须可回溯"的要求到工具层；ADR-026 与 ADR-010 共用 TECH 原则 10。**同时修正本文档头部版本号长期停在 v0.1 的问题**（正文与变更记录、以及 `BUILD_REVIEW_R17.md` 的文件清单均已按 v0.2 登记，三份材料对同一文件给出两个版本号）。新建 `BUILD_CONTRACTS.md` 承接 ADR-021/023 的正文表格。

- v0.2（2026-11-18）：第十七轮。新增 ADR-016（APP 轨道）/ADR-017（全表权威名）/ADR-018（身份组织域六表+5 角色）/ADR-019（Plan 账本单轨迁移）/ADR-020（W1 治理地基与 SECURITY 基线错位补登）；ADR-012 扩为全表适用，ADR-013 补漏项指向。
- v0.1（2026-11-18）：第十六轮补建。展开 ADR-001~011（自 ARCHITECTURE §13 索引），新增 ADR-012（表名对齐）/ADR-013（安全基线错位登记）/ADR-014（简化映射登记）/ADR-015（目录归位）。

---

## ADR-038 · I6 纵向切片实施决策（投标/上传闸门/local_only/语音）

**日期**：2026-11-22 ｜ **状态**：已实施（I6 批次 1–3）

1. **上传统一闸门落位 `infra/upload_gate.py`**：七步闸门前四步（大小/三重判定/ZIP+PDF 结构闸/ClamAV
   同步闸）为纯函数 + 门控结果对象（allow/quarantine/reject × scan_status × quarantined 位）。
   魔数表用纯 Python 常量而非 python-magic——容器无 libmagic 系统依赖（ADR-032 同款离线原则），
   覆盖 pdf/zip/office/图片/音频 16 类。ClamAV 语义三分：clean 入库；**未配置（dev permissive）
   → allow + scan_status=pending**（文件可用、审计留痕、巡检消费——不阻断解析/转写链路）；
   **超时/不可达 → 隔离（quarantined=1）+ file-worker 异步复检**（禁未扫入库）；enforce（生产）
   扫描未完成一律拒。病毒库 24h 未更新走 freshclam 卷 mtime 检查（TECH §1.2ter）。
2. **存储双轨**：`infra/storage.py` boto3（SeaweedFS S3，S3v4 路径式）+ 预签名三档
   （5/15/60min，attachment 强制下载）；dev/离线环境 60s 熔断退本地目录（`local:` key scheme，
   预签名改走鉴权受限下载路由）；prod S3 不可达直接抛错不静默降级。
3. **投标域表按 TECH §4.4 权威 11 表落地**（迁移 c7d81e92f446；mixin 表带 GATE-0 治理列）。
   状态机〔T22〕以 `BidRequest.TRANSITIONS` 显式迁移表表达（fail-closed：非法流转 409）。
   报价审定制〔T54〕：UNIQUE(tenant,opp,version) + status∈{2,3} 才对非投标角色可见
   （`quote_visible_to` 数据层谓词，单测锁定）；审定同步 CRM 回写商机 estimate_amount + 台账。
4. **报价审定/打回无 AI 路径**（global_forbidden〔R16〕）：service/api 层无工具注册、无 LLM 调用，
   UI 明示「人工把关」。
5. **local_only 溢出断言执行点选在 `infra/llm_gateway.chat_completion(require_serving=...)`**：
   选中端点 serving 与 require 不符即 ContractError（在发起 HTTP 前 fail-closed——即使调用方误传
   云端 endpoint_id 也不可能外发）；本地池并发闸为进程内信号量（v1 单进程；Valkey 计数随 I8
   多副本接管），池满抛 LocalPoolFull → interactive 路由层转 429 QUEUE.FULL（Retry-After 30）。
   租户口径 = ff_local_only flag（租户级）；BYOK 无豁免（serving 校验对任意端点一致）。
   E2E 断言：ff_local_only 开启后 llm_calls 云端调用数 = 0、local 端点有记账。
6. **招标解析落位 `modules/bid/extract.py`**（worker file-worker 队列执行体）：PDF 文本层
   （pypdf）/docx XML/xlsx；平均每页 <20 字符判扫描件 → need_ocr 人工兜底（doc-parse 挂载点
   留 NOVA_OCR_URL，未部署即兜底队列，不给「降级 OCR」路径）。LLM 五要素抽取（项目/截止/资质/
   评分点/保证金）+ 逐字段原文回指 citations；缺失 ≥2 → parse_low_confidence=1 + 人工兜底。
   LLM 服务经 infra.llm_gateway（modules 不直接调 LLM，BUILD §4）。
7. **worker 任务会话无外层提交方**：parse/recheck/voice 三任务执行体在 session 块尾部显式
   commit（实测发现：不 commit 随 close 回滚，抽取结果丢失——E2E I6-10b 抓获）。
8. **asr 路由档**：NOVA_ASR_URL（FunASR/faster-whisper-server OpenAI 兼容）优先 → 本地
   faster-whisper（manifest 登记，MIT）兜底；两者皆不可用 → 任务挂起 pending_asr，**不外发
   云端**（〔D44〕同款方向约束）。纪要：LLM 结构化（要点/承诺/风险/下一步/任务建议）→
   跟进时间线 + 任务生成；LLM 不可用降级为转写原文前 500 字。
9. **compose**：clamav + file-worker 进 `docs` profile（BUILD §10.1 口径）；file-worker 同镜像
   独立 TASKIQ_QUEUE=file-worker + NOVA_CLAMAV_ADDR，仅内网（egress-deny 拓扑天然满足）。
   nginx client_max_body_size 210m（标书包 200MB 档）。
10. **已知留待**：doc-convert（LibreOffice fonts_missing 契约）与 vllm 独立容器随 GPU 节点部署
   （本批次验证了 serving=local 路由契约与 dev 档 llama.cpp 端点的等价路径）；P29 富文本差异
   视图、P31 分析报告页、APP 拍照 OCR（ADR-016）随 I7/后续批次。

---

## ADR-039 · I6 全量测试与批次 4 细化（2026-11-23 实施记录）

**日期**：2026-11-23 ｜ **状态**：已实施（双端实机测试 + 缺陷全修复 + I6 收尾）

**背景**：用户指令「完成 I6 未完成的功能，并对 I6 的 app 和 pc 的所有功能全面测试，修复发现的问题」。对 ADR-038 批次 1–3 做文档口径对照（PRD §3.2/§5.10、TECH §4.4、SECURITY §5.1、ADR-030），补齐未完成功能；PC 浏览器实机 + Android 模拟器实机全流程测试，逐缺陷修复。

### A. 新增（I6 收尾）
1. **P33 招标信息 CRUD + 节点提醒**（PRD 5.10 规则 4）：`POST/PATCH /bid/tendering`（公告链接入
   ext、1 商机 1 条）+ 规则 `tendering_reminder`（投标/开标节点前 7/3/1 天写时间线 + 通知商机
   负责人，ext.warned 每档一次）——此前 P33 只有只读合并视图。
2. **P31 分析报告 AI 起草**（PRD §5.10 AI 能力表）：`modules/crm/win_loss_draft.py` 聚合本项目
   报价/标书分册/跟进时间线/竞对 → LLM 起草各维度 → `crm_win_loss_report` status=0 草稿 +
   ai_citations；**人工确认归档接口** `POST .../reports/{id}/archive`（可带人工修订）——报告确认
   FORBIDDEN 给 AI（TECH §4.4），归档回写 report_archived 与人工直录同一套语义。
3. **分册 AI 起草**（`modules/bid/draft.py`）：资信标从资质库（〔R43〕only_valid）+业绩库组装、
   将过期资质（≤60 天窗口）不进正文单列废标警示；技术标基于技术库；商务标报价测算建议。
   带引用返回**草稿不落库**——人审核编辑保存后才成正式版本（PRD「人审核编辑后才算正式版本」）。
4. **图片 OCR 与拍照建档**（APP 拍照 OCR 收尾，ADR-016）：`infra/ocr.py`（RapidOCR 线程安全
   单例/150dpi/像素与页数上限）+ `POST /ai/ocr` 入队（file-worker 执行，`modules/kb/ocr.py`）
   + `GET /files/{id}` 轮询元数据；拍照上传（purpose=ocr_card）服务端剥 EXIF/GPS
   （TECH §1.2bis）；KB 解析器补 docx。
5. **分册评论**（PRD 5.10 规则 5「版本快照+编辑+评论」）：落商机时间线
   （crm_activity category=bid_comment，related_ids 指回申请/版本——TECH §4.4 十一表无评论表，
   评论属通用流水）。
6. **三库/模板改删**：PATCH/DELETE（软删）资质/业绩/技术/模板；低置信人工兜底确认
   `POST /bid/requests/{id}/extract/confirm`（覆写抽取 + 清低置信标记 + 回填商机预计投标时间）。
7. **受理自动推进商机**（ADR-030 收尾）：受理 0→1 时商机自动进「投标中」（bidding
   system_driven——人工拖入被拒 422、离开投标中须先撤回/拒绝申请）；规则 `tendering_reminder`。

### B. 修复（实机测试发现，逐条留痕）
1. **【合规】local_only 断言漏网**：招标抽取与语音纪要两处 chat_completion 未传 require_serving——
   仅本地租户的招标文件与音频文本会被外发云端（〔D44〕合规级错误）。修复：断言集中到网关自身
   （`set_flag_resolver` 组装层注入，api/worker 两进程一致），调用方传参与租户 flag 取并集，
   判定失败（Valkey 不可达）fail-closed；批处理类新增 pool_wait_s「只排队不溢出」。
2. **【安全】上传闸门三处**：KB 上传与线索导入绕过 run_gate（N129「恶意文件的真实入口永远是
   没被想到的上传口」）→ 全部接入；用途×类型声明式约束（purpose=voice 可传 PDF、ocr_card 可传
   压缩包）→ PURPOSE_TYPES 白名单；OOXML 主部件缺失伪装（docx 改名 xlsx）→ 主部件校验；
   文本类反魔数（PDF 文本伪装 md 仅查 NUL 漏网，K11 实证）；ClamAV 10s 为总预算而非单 socket
   操作超时；PDF 危险对象按词边界匹配（/JS 裸子串误伤 /JSON）。
3. **【安全】预签名 URL 签名缺陷**：内网端点签名后改写 host → S3v4 签名含 Host 头，对外端点
   不同时 SignatureDoesNotMatch（预签名直链必失效）→ 对外端点专用签名客户端。
4. **【隔离失效】解析队列从未隔离**：taskiq 0.13 无「标签→队列」路由，TASKIQ_QUEUE 环境变量
   无任何代码消费——交互 worker 与 file-worker 共听同一队列，解析任务会落交互进程（SECURITY
   §5.1 步骤 6 名存实亡）→ 双 broker 实例（broker/file_broker），file-worker 命令行改监听
   file_broker + 并发 2 + mem_limit 3g。
5. **【阻塞】事件循环被同步调用卡死**：闸门（ClamAV ≤10s）/boto3 落盘/受限下载全部裸跑在
   async 路由里 → run_in_threadpool；doc-convert 服务 soffice 同理 → asyncio 子进程 + 超时杀
   孤儿进程 + /healthz 探活。
6. **【功能死代码】**：隔离复检 recheck_quarantined 只有定义无调用点（超时隔离永久滞留）→
   隔离时入队复检；LLM 超时重试分支在 (ConnectError, HTTPError) 之后（TimeoutException 是其
   子类）——重试死代码 → 分支调序；scheduler 只入队规则 → 挂起 ASR 定时重试（≤5 次）。
7. **【权限矩阵】（PRD §3.2 对照）**：递交要求负责人权限（实为营销线动作）→ 发起人/管理员；
   分册编辑未区分查看/制作面（发起销售可编辑分册）→ can_edit_sections（被分配人+负责人）；
   报价提交无创建人校验（可提交他人报价）→ 创建人本人；list_requests view=mine 漏被分配项目
   → 数据范围过滤统一；docs 登记不校验用途/隔离区 → purpose=tender + 未隔离校验；报价转
   字符串 ID（bigint_safe 双端契约）。
8. **【状态机】（PRD〔R22〕对照）**：撤回允许 1/2（PRD：受理前）且 0 不可撤回——完全相反 →
   TRANSITIONS 0:{1,20,21}/1:{2}/2:{1,3}；同步 CRM 未校验审定报价 → BID.QUOTE_NOT_APPROVED
   （报价必须审定）；报价状态 2→3 同步标记缺失 → 补。
9. **【数据/可靠性】**：报价/台账/保证金 Float → Numeric(18,2)（迁移 d5f6a7b8c9d0，升降级
   演练 + 行数对账）；OCR 成功抽取齐全仍标低置信（need_ocr 一票否决误判）→ 仅 missing≥2；
   OCR 文本回指比对去空白归一化（OCR 吞空格致 citations 误判）；语音 activity 挂 object_id=0
   （孤儿时间线）→ visit 按关联对象推导；纪要字段类型不兜底（数组/字符串/null 混写）→
   _norm_note；挂起即永久丢失 → scheduler 重试；whisper 模型路径硬编码开发机绝对路径 →
   NOVA_MODEL_DIR 离线发现；同音频重复入队产生重复纪要/任务 → note_done 幂等。
10. **【双端实机】**：APP 录音相对路径写根目录（EROFS）→ 库默认缓存目录；CAMERA Manifest 声明
    但运行时未请求（image-picker 8 硬校验）→ PermissionsAndroid；react-native-audio-recorder-
    player 3.6.12 与 RN 0.88 的 Kotlin API 不兼容 → patch-package（postinstall 固化）；PC 雪花
    ID Number() 精度丢失（>2^53）致投标申请 409「关联商机不存在」→ 大 ID 全部字符串传递
    （Bid 申请/分配、BidLibrary P33）；PC 分配按钮错位在 status=0 分支（受理后才有分配权）；
    **export-pdf 端点在批次 4 重写 bid.py 时漏迁**（GUI 实测 404 暴露，openapi 120 条核对）→
    补回并对齐新契约；WSL2 bind mount 下 uvicorn --reload 事件不可靠（部分文件变更丢失，运行
    进程混跑新旧代码）→ 改为重启容器后全套重验。

### C. 验证（2026-11-23）
- 单测 **99**（+10：闸门用途策略/OOXML/反魔数/PDF 词边界/JSON 容错/〔R22〕撤回/同步前报价
  校验/网关兜底断言×2/OCR 分派）；CI 三脚本 PASS（109 文件）；迁移 upgrade→downgrade→upgrade
  演练 + 行数对账（quote 9/ledger 7/tinfo 0/tdoc 3 不变）。
- E2E **210/210**（e2e 30 / pool 14 / notify 9 / brief 10 / gate 13 / kb 36 / copilot 23 / i5 35 /
  i6 40）——gate/notify 按〔R22〕+ADR-030 适配（人工拖 bidding → 申请受理路径），容器重启后
  **纯新代码**重验全绿。
- PC 浏览器实机（Playwright）：发起申请→受理→分配→AI 起草分册（引用技术库、「待补充」不编造）→
  保存即审定→报价录入→审定→招标文件上传→file-worker 五要素抽取全中→申请审定同步 CRM
  （报价回写商机）→P31 AI 起草（素材缺失标注）→人工归档→递交→导出 PDF（2 页中文版式完整）。
- Android 模拟器实机（nova_avd）：登录→投标中心列表/详情→状态机操作（提交审定→审定通过→
  递交）→分册版本预览→报价跟踪→三库查看（60/30 红黄标）→AI 录入三入口：语音纪要（权限弹窗
  →录音→上传 201→file-worker 隔离队列→faster-whisper 真实转写→静音「转写为空」正确降级）、
  拍照 OCR（相机→上传→RapidOCR done 置信 0.563→低置信提示正确触发）。
- 环境修复：doc-convert 动态分配到 egress-proxy 静态 IP 172.30.0.10（Address already in use）
  → 固定 172.30.0.14；compose file-worker 并发/资源限制/模型路径对齐。

### D. 已知留待（随 I7+）
- P29 富文本 diff（当前行级文本比对）、评论富文本；bid draft 商务标报价测算的历史业绩引用
  （当前仅本申请报价序列）；nl2sql `v_crm_quote_visible` 安全视图（TECH 〔T17〕，I7 RLS 批）；
  vllm/doc-parse GPU 完整版随节点；APP 资质拍照附件上传（入口已有，资质行挂 file_id 的 UI 随
  三库完整版）。

---

## ADR-040 · I6 全量测试第二轮：闸门绕过 / ClamAV 协议 / 投标权限矩阵（2026-11-24 实施记录）

**日期**：2026-11-24 ｜ **状态**：已实施（缺陷全修复 + E2E 210→233）

**背景**：用户指令「仔细阅读文档与已完成代码，对已完成的 I6 功能进行测试和 Bug 修复」。本轮对 ADR-038/039 的代码做逐文件自查 + 线上栈实测（对真实 clamd、file-worker、PostgreSQL）。**每条缺陷在修复前都有失败用例**（单测 `tests/test_i6_hardening.py`、`test_plan_units.py`；E2E `i6`/`copilot` 套件）。

### A. 实证并修复的缺陷

1. **【安全】上传统一闸门可被绕过（6 处，修复前全部放行）**——`infra/upload_gate.py`
   - ZIP 闸只信压缩包头声明的尺寸：伪造 header（声明 1000 字节、实为数 MB）可同时骗过「解压 ≤500MB / 压缩比 >100 / 条目 ≤1000」→ 改为绕开声明值、把原始 deflate 流喂解压器数**真实输出**（按块限量读取防内存膨胀），头声明与实际不符即拒；
   - ZIP 条目名 `../`、绝对路径、符号链接、加密条目均未检查 → 补齐；
   - PDF 危险对象检测是对原始字节做正则：PDF 1.5+ 把 Catalog/Action 放进 Flate 压缩的**对象流**即无任何明文 → 改为 pypdf 结构化遍历对象图（权威）+ 字面正则兜底；名字对象 `#xx` 十六进制转义（`/Open#41ction`）同样躲过正则 → 补转义名识别；需口令的加密 PDF 无法安检 → 拒收。
2. **【合规】local_only 溢出断言可被显式参数放宽**——`infra/llm_gateway.py:_required_serving` 见显式 `require_serving` 即返回、不再查租户级 `ff_local_only`：仅本地租户 × 调用方误传 `cloud` × 云端点 → 外发（〔D44〕合规级错误）。改为租户级开关压过一切。
3. **【可用性·P0】ClamAV 同步闸线协议从未工作**——`clamav_scan` 有三处独立错误：命令发 `zinSTREAM\n`（clamd 要求 `zINSTREAM\0`，回 `UNKNOWN COMMAND`）；应答按 `startswith("OK")` 判断（实际是 `stream: OK`）；接收循环等 `\n`（应答是 NUL 结尾，必然等到 10s 超时）。**只要给进程配上 clamd，enforce 模式下所有上传都会被拒**。此前未暴露：dev 的 api 没配 clamd、用例只断言「未配置 → pending 放行」。另：镜像默认 `StreamMaxLength 25M` 小于闸门允许的 50MB/200MB → compose 置 210M。
4. **【运维】病毒库 24h 未更新告警是死代码，且库已 5 天未更新**——`clamav_ping_stale` 读 `/var/lib/clamav` 文件 mtime，而该卷只挂在 clamav 容器，api/file-worker 里路径不存在 → 恒为 False。实测 clamd `VERSION` = `ClamAV 1.4.7/28188/Thu Nov 19`（当日 11-24）。改为取 VERSION 第三段（不依赖共享卷）。
5. **【安全】待扫描文件永不复检**——只有「超时隔离」才入队复检；dev 未配置 clamd 而放行的文件标了 pending 却没有任何后续扫描（带毒附件可下载可解析）；复检失败写「下轮再试」而没有下一轮；复检命中不通知不审计 → 待扫一律入队 + scheduler 低频重试 + 命中通知/审计。
6. **【权限】投标权限矩阵与 PRD §3.2/§5.10 不符（7 处）**——三库增改删无任何校验（规则 6：编辑权限 = 管理员 + 被授权者）；对他人商机发起申请不校验归属（受理后还会把他人商机推进「投标中」）；投标部负责人可代销售递交而销售经理不能（矩阵相反）；`/bid/tendering` 不做行级过滤而 `/bid/requests` 做；`get_doc`/`reparse_doc` 不校验可见性（可按 ID 读他人抽取结果并反复触发重解析）；确认抽取结果时无商机写权限者也回填商机字段。
7. **【可靠性】解析任务入队先于提交**——`register_doc`/`reparse_doc` 在 `commit()` 前 `kiq`（文件模块已修同类问题，投标漏改）→ 文档可能永久停在「解析中」；任务超时/异常无终态（客户端永远轮询到「进行中」）→ worker 外壳加 `on_fail` 钩子；OCR/转写入队失败回滚状态并返回 503。
8. **【错误契约】**导出标书时业务拒绝未映射（`BidError` 直抛 → 500）；同商机在途唯一只靠唯一索引、`IntegrityError` → 500；分配成员 `user_id` 不校验（非数字 → 500，他租户成员可被登记）；报价金额无上限（DB 溢出 → 500）。
9. **【部署】本地兜底存储跨容器不一致**——`uploaddata` 卷只挂在 file-worker，api 经源码挂载写到宿主 `server/var/uploads`，S3 不可达时解析/OCR 一律「原文不可读」→ api/worker 同卷。
10. **【I4/I5 遗留】Plan 账本**——`crm.opportunity.update` 缺 op 映射，确认后用 `crm.activity.create` 执行 → 必然 `execution_failed`；字段级 stale 三重失效（快照恒空 / `target_type` 命名对不上 / `sql_text` 未导入）；`_lazy_expire` 协程未 await（过期 Plan 可被接受）；撤销「写跟进」软删的是 `crm_task`（跟进留在时间线而卡片标已撤销），且无冲突检测 → 目标表随工具 + 乐观锁版本条件回滚（`UNDO.CONFLICT` 生效）。

### B. 测试资产自身的缺陷
- 永真断言：I6-8b 用 `endpoint_id LIKE '%cloud%'` 计数（登记表里没有云端点，恒为 0）、I6-8c 断言 `>= 0`、单测 `test_gateway_byok_not_exempt` 只有 `assert True` → 全部改为真实行为断言；
- copilot C8b 仍打 I4 的旧端点 `/ai/actions/{id}/confirm`（I5 已单轨切换到 `ai_plan`）→ 改为 Plan 确认端点，并新增 op 映射、自确认 422、越权确认 409、正常执行四例；C13 对 LLM 反问敏感 → 明确指令 + 至多重试一次。

### C. 验证（2026-11-24）
- 单测 **163**（原 144；新增闸门绕过 10 + 病毒库时效 2 + clamd 线协议 2 + Plan 账本 5）；CI 三脚本 PASS。
- E2E **233/233**（e2e 30 / pool 14 / notify 9 / brief 10 / gate 13 / kb 36 / copilot 24 / i5 35 / **i6 62**）；copilot 连跑三遍稳定。
- 线上闭环：EICAR 样本上传 → 异步复检命中 → 隔离 + 禁止下载 403；待扫文件转 clean；四种绕过样本 422；容器重建后纯新代码重验。

### D. 已知留待与需用户决策
- **freshclam 更新链不通**：clamav 容器在 internal 网络，出站被 egress-proxy 默认拒绝，`database.clamav.net` 不在白名单——库会持续过期。修法 = 出站白名单加域名 + 给 clamav 配代理；**出站 ACL 变更按仓内规则须走 PR + 双人 + G1，未擅自修改，待用户决定**。
- 文件下载鉴权以**租户**为边界（未按数据范围裁剪）：同租户内知道 file_id 即可下载他人附件。改为按对象鉴权涉及投标文档的可见性口径，需产品决定。
- dev 拓扑下 api 不配 clamd（同步闸 = pending，由 file-worker 异步复检兜底）；**生产须给 api 配 `NOVA_CLAMAV_ADDR` + enforce**（协议已修复）。
- 线索导入（P06）的 xlsx 解析仍在 api 进程内（非 file-worker 隔离），受 10MB/2000 行上限约束。
- Android 模拟器实机：本轮以接口级 E2E 为主，见 ADR-041 的最终说明。

## ADR-041 · I7 多租户 / 集团 / 记忆 / 报表：实施记录与实测修复（2026-11-25 实施记录）

**日期**：2026-11-25 ｜ **状态**：主体已实施并提交（`911dda1`）；观测 / 告警 / 备份为部分实施（提交之后的改动仍在工作区）

**背景**：用户指令「对已完成的 I6 功能进行测试和 Bug 修复，修改完成后开发 I7 的功能迭代」，中途追加「代码都先提交掉」
「快速把 I7 剩余的功能开发完成」。本记录只写**设计文档未定、或实施中不得不做的取舍**与**实测发现**；与设计文档一致的实现不赘述。

### A. 施工口径（设计未定或需显式确认的取舍）

1. **RLS 的租户绑定只在事务内**：`TenantSession` + `after_begin` 事件执行 `set_config(..., is_local = true)`，只认显式绑定、
   不读 ContextVar（greenlet 下不可靠）；上下文缺失 → `NULLIF(...,'')::bigint` 为空 → 查不到任何行。启动断言：应用角色非超管、
   无 BYPASSRLS，租户表 82/82 全部 FORCE。跨租户读写只有三条受控通道：owner-definer 安全视图、`SECURITY DEFINER` 函数、
   只出聚合数的指标 / 治理汇总函数。
2. **集团视图纵深防御**：视图 WHERE 同时要求 `tenant_id = ANY(app.tenant_ids)` 与「租户在当前集团关系表内」，两个会话参数只由服务端写入；
   `novacrm_group_reader` 只授视图、不授基表。
3. **集团审批的裁决授权校验放进数据库函数**（`fn_group_approval_guard`：持有待办 ∧ 发起租户在管辖内）。曾误写成「持任一集团角色
   或 租户在管辖内」，E2E 实测发现被收回管辖的审批人仍可裁决——属越权，已修并保留回归用例。
4. **〔需确认〕撞单败诉的终态**：现行阶段闸门里「closed」= 合同签订，PRD〔R21〕的独立「关闭」状态未实现。败诉方商机按**失标**处理
   （`end_type=2`、`stage_code=lost`、原因「竞对」，系统驱动、不要求先归档分析报告）。若产品侧希望是独立「关闭」，需先补状态模型。
5. **记忆**：一表 + 只追加 + 失效；单值键「新值取代旧值 / 被更高信任的旧值压成待审」，**多值键的不同值并存到容量上限**（首版对多值键也
   套用取代与阻塞，会让成员说的第二条偏好抹掉第一条或永远待审——实测修正）；〔MM45〕的统计口径落在 `llm_calls.state_truncated`
   而非 `agent_runs.context.truncated`（后者全后端没有任何写入方，且标书抽取等真实会截断状态的路径根本不产生 `agent_runs` 行）。
6. **审批节点解析补全**：`users_or`（指定人员）与 `dept_manager`（提交人所在部门向上 N 级负责人，负责人即本人时继续向上、不自审）
   此前**从未按配置生效**——解析函数只有集团审批一个分支，其余一律落到租户管理员兜底。已补实现，配置页（P62）才敢提供这两个选项。
7. **平台级指标不引入 `prometheus_client`**：进程内指标（请求量 / 时延 / 模型池排队 / 首字）按 Prometheus 文本格式自行输出，
   不新增依赖；跨租户的 AI / 作业 / 治理计数由 `fn_metrics_snapshot()`（SECURITY DEFINER，专用 NOLOGIN 角色）返回**聚合数**。
   `/metrics` 只在容器网络内可达（nginx 不转发）。**otel-collector 未部署**：应用侧没有任何 OTel 埋点，部署一个收不到数据的收集器
   等于「接了就算完」。
8. **告警只交付能响的**：OPS §4.2 共 36 条，v1 有数据源的 16 条进入正式加载的规则文件；其余 26 条逐条写明缺什么，放在不被加载的目录。
   比例类规则带最小样本量（小样本下 1/1 即触发会把新租户误判成故障）；通知载体为 webhook（运维群 / 短信网关适配器）。
9. **备份加密用 `cryptography`（AES-256-GCM）**：`openssl enc` 不支持 GCM 这类认证加密模式。备份目录同时被容器内 postgres 与宿主机
   脚本写入：有 `setfacl` 用 ACL 精确授权，没有则退化为全员可读写（仅限开发环境）。热备、观测栈各自是独立的 compose profile。
10. **前端**：租户 id 全程按字符串处理（雪花 ID 过 2^53，`Number()` 会丢精度）；新增 `GET /auth/me` 提供当前主体（角色 / 数据范围 /
    是否集团账户），只用于导航与入口的呈现，授权仍以服务端为准；集团页面守卫只控制呈现，且无权限时不发请求。
11. **APP 轨迹为前台采集**：ITERATIONS §1.1 要求先做 RN 后台定位技术验证，未通过则降级为前台轨迹并登记。该验证没有做过，
    本轮也不具备真机验证条件，因此只实现「轨迹页打开且 App 在前台时定位上报」，并在页面上如实告知成员。

### B. 实证并修复的缺陷

**后端（记忆批次，2026-11-24）**

1. **【可用性】记忆检索只要命中一条就 500**——`update(...).where(<条件>, use_count=...)` 把更新值写成了 `where()` 的关键字参数（应为 `.values()`）。
2. **【可用性】记忆抽取任务与每日作业一执行就 NameError**——`worker/main.py`、`scheduler/main.py` 用了 `tenant_session` 但没导入
   （这两个文件的惯例是函数内局部导入，启动时不报错）。同批修：撞单超时升级作业漏 `UTC`、MM45 守卫漏 `notify`。
3. **【可靠性】抽取的运行记录永远停在「运行中」**——`memory_extract` 从不回写 `AgentRun` 终态；现落 1 成功 / 2 失败并加时长上限。
4. **【功能】多锚点记忆召回不了**——要求调用方恰好列全记忆的所有锚点，与设计「逐条复核全部锚点**可读**」不符；改为按读权限复核。
5. **【功能】抽取提示词把无权写的键也列为可用**（`project.commitment` 写入者仅 A3），模型产出后必被校验拒掉，成员发起的抽取一条也落不下。
6. **【可靠性】轨迹分区维护函数从上线起就不可用**——动态建表不带 schema 前缀落到 `pg_catalog`、维护角色缺 schema 的 CREATE 权限；
   分区已存在时走不到创建分支，所以此前测试一直「通过」。每天首次维护必挂。
7. **【数据】轨迹日期随时间来源的时区而变**——采信的设备时间带 `+08:00`、被替换的服务端时间是 UTC，本地 00:00–08:00 的点会落到前一天。
8. **【回归】合同 / 回款审批「同意」即 500**——批 4a 抽出 `apply_biz_result` 时误写成经**包**访问服务函数（`from modules import crm`），
   当时只单跑了 I7 套件没跑全量，I5 套件回归时才暴露。
9. **【I5 遗留】线索导入上传 .xlsx 即 500**——字典推导式里引用了未定义的 `v`；E2E 只覆盖过 CSV 路径。
10. **【前端契约】bigint 数组元素丢精度**——中间件正则只认「键: 数字」，数组里的元素（如集团成员管辖范围）匹配不到。

**后端（Web 页面开发时顺带发现）**

11. **【权限】审批节点 `users_or` / `dept_manager` 从不按配置解析**（见 A.6）。
12. **【权限】子部门路径缺分隔符**——`f"{parent_path}{id}"` 把 `/1` 与子部门 5 拼成 `/15`；路径用于「本部门及以下」的令牌展开与子树过滤，
   二级及以下部门的该范围实际不成立。已修 + 存量数据按 `parent_id` 递归重算的迁移。
13. **【数据】集团层目标的归属名未解析**，树里显示成「对象{id}」。

**前端 / App（PC 浏览器实测发现）**

14. **【可用性·严重】切换租户后全部请求 403**——`switchTenant(Number(value))` 把 18 位租户 id 转成 JS 数值丢精度（既有缺陷；
   集团账户让「切换到集团租户」成为常用路径才暴露）。
15. AI 问数结果表的列头显示成单个字符（把报表页的 `[字段, 中文名]` 格式套到了列名数组上）；子公司浏览首屏 422（空 `tenant_id=`）；
    侧边栏溢出不可滚动、前缀路由双重高亮；无权限的集团页面仍发请求；撞单弹窗内外的重复回执。
16. App：租户 id 类型声明为数值（运行时靠字符串透传才没出错）；AI 录入按钮的解析中文案读取了不存在的属性（既有）。

**观测 / 备份（本轮新增脚本与配置自身的缺陷，均在演练中暴露）**

17. **告警规则「用量日环比」永不触发**——Prometheus 向量运算按全部标签匹配，今日 / 昨日序列的 `day` 标签不同，结果为空集；单元测试没覆盖到这条，
    真实演练才发现。另：`max()` 聚合丢了 Agent / 规则标签，通知里不知道是谁。
18. **备份「看似成功却恢复不出来」**——加解密首版按固定长度分帧，文件超过一个分块（8 MB）时解密失败；改为长度前缀分帧并新增回归自测
    （各尺寸往返、逐字节篡改、截断、尾部追加）。
19. **启用脚本误报成功**——`docker exec` 不带 `-i`，psql 读到空输入什么也没执行却返回 0；改为带 `-i` 并以数据库回读为准。
21. **分区维护函数遇到一个删不掉的分区就整体中止**（含预建未来分区，事务一起回滚）——为补「90 天后 DROP PARTITION 有验证」这条验收而造超期分区时
    暴露；此前没有任何用例真正造过超期分区。已改为逐分区容错并报出 `skipped`。
20. 其余：热备被主库连接白名单拒绝；compose 会先吃掉命令里的 `$变量`；备份目录属主是容器内用户导致宿主机脚本无权读写；
    校验行格式写反；`recovery_target_time` 不接受 `T…Z`；演练脚本把「恢复期间拒绝连接」误判为失败。

### C. 验证（2026-11-25）

- **提交点 `911dda1`**（I6 修复 + I7 批 1–4b + Web 18 页）：E2E 十套件 **436/436**；单测 193；CI 三脚本通过；Web 与 App 的 TypeScript 类型检查通过；
  I7 各迁移降级再升级演练通过；PC 浏览器实测 18 个页面（合并 / 撞单申请 / 目标制定提交 / 问数 / 记忆治理 / 审批流配置 / 集团裁决 / 审批 / 目标分解做了交互实测）。
- **提交之后（未提交）的改动**：全量 E2E 再次 **436/436**（含指标中间件、主库重建为归档模式、热备在线的状态）；其后新增的分区删除用例
  （I7-T8b / T8c）单组验证通过（`business_cases` 23/23）——I7 套件现为 205 例，**未再整套重跑**；单测 193、CI 三脚本 + 新增的
  `check_undefined_names.py`（173 个文件 0 未定义名）通过。
- **观测**：`/metrics` 可抓取；16 条告警规则中 10 条在真实栈触发并送达通知、6 条 promtool 单测覆盖（`ALERT_DRILL_RECORD.md`）。
- **备份**：从热备拉取全量备份 + 解密校验通过；篡改检测通过；PITR 演练对账 5/5 一致、RTO 7 秒（`BACKUP_DRILL_RECORD.md`）。
- **未验证**：APP 轨迹页未做真机验证；staging 环境上的告警触发与生产通知通道未验证；生产量级下的 RTO 未测。

### D. 已知留待与需用户决策

1. **【需确认】告警规则「30+ 条」未达成**：实际可加载 16 条（10 条在真实栈触发、8 条 promtool 单测覆盖）。其余 26 条的缺口见
   `deploy/observability/prometheus/rules-pending/README.yml`，主要是：配额账本、Valkey 配额计数、acl_epoch 重算、污点 / capability 计数、
   流式中断、评测平台（I8）、MCP 指纹（I8）、postgres / node exporter、证书到期、APP 崩溃率。
2. **【设计缺口】发件箱没有派发器**：`domain_events` 只写不派，实测 253 条里 0 条被标记 `dispatched_at`；实时通知走的是另一条 WS 通道。
   OPS〔O9〕「outbox 积压」告警在当前代码上会永远触发，故未接入。是否实现派发器（含可靠重投）需产品 / 架构决定。
3. **【安全·未完成】备份的异地同步与 KMS 包裹密钥**未做：备份只在本机，单机损毁时一起丢——这是备份侧最大的缺口。
   主备切换演练、`archive_timeout`（低写入量时 RPO 不保证 ≤ 5 分钟）、生产量级 RTO 同样未做。
4. **【需确认】APP 轨迹**：后台定位的技术验证未做，当前为前台采集；轨迹页**未在真机 / 模拟器上验证**，只过了类型检查。
   「签到 / 轨迹 / 定位仅 APP」的验收仍缺实机证据。
5. **观测覆盖面**：worker / scheduler 进程的排队与时延没有指标端点；Loki 的日志只有容器 ID 标签（取容器名需挂 docker 套接字，未做）；
   调用池排队告警只覆盖 API 进程内的调用；成本按 token 口径近似（本地模型金额成本为 0）。
6. **【需确认】撞单败诉终态**（见 A.4）。
7. **记忆**：MEMORY §6 校验 a 的「该键未被租户关闭」没有载体（未定义开关位置与界面），未实现——v1 以 `ff_memory` 整体开关为准；
   MM45 在小样本下 1/1 即触发关闭自动写入（保守方向）；按 run 批量回滚、`kill_switch(scope='memory_key')` 属 W3。
8. 沿 ADR-040 仍未决：freshclam 更新链不通（病毒库过期，出站白名单变更须走 PR + 双人）；文件下载鉴权以租户为边界、未按数据范围裁剪；
   生产须给 api 配 clamd；sqlglot 已装进运行容器但镜像未重建；Android 模拟器实机未做。
9. **环境注意事项**：观测栈（`--profile observability`）与热备（`--profile backup`）默认不启动；compose 变量插值须带 `--env-file .env`；
   主机重启后本地 llama-server 不会自启（脚本在 `~/.cache/nova-i7/start_llama.sh`），AI 相关端到端用例依赖它在线。
10. **未提交**：`911dda1` 之后的改动（APP 轨迹页、指标端点与迁移、观测栈、告警规则、备份脚本、本文档）留在工作区，等待指令。

## ADR-042 · 阶段 A：CI 载体落地（A-01）与 RLS 用例常驻（A-07）（2026-11-25 实施记录）

**日期**：2026-11-25 ｜ **状态**：已实施并本地验证（`make gate-full` 全绿）；Woodpecker 服务器未接入，接入后 `.woodpecker.yml` 即生效

**背景**：实施路线 v1.2 §3.1 阶段 A 开工。P0-1 的结论是「CI 载体不需要新设计，是 ADR-008 / CONTRACTS C-09 的落地」——本记录只写设计未定的取舍与实测发现。

### A. 施工取舍（设计未定）

1. **门禁分两级**（`Makefile`）：`make gate`（静态机检四脚本 + `check_undefined_names` + 单测 `-m "not db"`，无环境依赖，提交前人工跑）与 `make gate-full`（探活后追加治理列断言 + RLS db 用例 + golden + gate E2E）。分级是 fail-closed 而非 skip：环境不满足直接红，排除只允许显式发生（`-m`），不做自动 skip——与「不允许静默降级」（ADR-033）同口径。
2. **`pytest.ini` 落在 `server/`**：`markers=db` + `asyncio_mode=strict`（既有单测已用显式 `@pytest.mark.asyncio`，不换 auto）；`asyncio_default_fixture_loop_scope=function` 消 deprecation 警告。
3. **主库回环端口映射（`127.0.0.1:5432`）**：本地跑治理断言 / db 用例 / golden 需要宿主机直连 PG。**实测发现 Docker 对 `internal: true` 网络忽略端口发布**（`NetworkSettings.Ports` 为 null、无 docker-proxy）——主库必须同时挂 default 网端口映射才生效。nginx 本就经 internal 网可直连主库，此改动不新增容器间暴露面；绑定回环不出主机。
4. **`governance_baseline.py` 快速失败**：连库异常原先裸抛（traceback 后 exit 1 但要等 psycopg 默认连接超时，流水线挂 2 分钟以上）；现 `connect_timeout=5` + 异常捕获 → 显式 FAIL + exit 1（5 秒出红）。`infra.db.get_engine` 加 `override_connect_args` 参数（引擎已建时 warning 不静默忽略）。
5. **golden 的报告载体**：`eval_capture.py` stdout 即报告；`make nightly` 落盘 `var/nightly_golden_<ts>.txt`。G2 的 judge 分基线对比与调度属 B-G05 评测平台，本轮不涉及。
6. **Woodpecker 流水线**：两段（`gate` 每次 push/PR；`gate-full` 的库侧段仅 main/cron，起 `novacrm-postgres:pg16-jieba` 服务容器 + alembic 迁移后跑治理断言与 db 用例）。每夜 golden 段注明「真模型 runner 才启用，无模型 runner 显式 SKIP 并标注，不得伪造成通过」。CI 主机前置写进文件头注释。

### B. 实测发现并修复的缺陷（均为 CI 落地即暴露）

1. **【门禁失效】`governance_baseline.py` 连不上库却可能被误判**：管道中 `exit=$?` 取的是 `tail` 的退出码，此前「验证通过」的记录存在假绿风险——门禁脚本的退出码必须无管道直取（本条即 CI 载体的存在价值：四脚本 5 个月没有强制调用方，没有任何机制阻止这类问题）。
2. **【可用性】幂等缓存挂掉让智能录入 500**：`ai/capture.py` 幂等键 get/set 裸调 Valkey；`is_flag_on`（kill switch 检查在一切 AI 入口之前）的缓存读写同样裸调。Valkey 不可达时整个 AI 录入不可用，违反「缓存不可用→降级继续」与「默认 AI、降级确定」。已修：缓存读写包降级（同 `nl2sql._streak` 口径），缓存挂 = 查库 / 跳过幂等，入口不挂。
3. **【golden 自 I7 RLS 启用后从未跑通】**：`eval_capture.py` 用 `tenant_id=0` 写记账行但不绑租户 GUC，RLS WITH CHECK 拒绝——ADR-041 验证段记的「单测 193 / E2E 436」均不含 golden，I7 RLS 启用后 golden 实际处于必挂状态且无人发现（P0-1「GATE 有判据、无载体」的实证）。已修：`bind_tenant(session, 0)`。
4. **【文档口径】ADR-041 的「单测 193」与实测不符**：当前 tests 目录 131 个测试函数、pytest 收集 148（含参数化）；tests 自 `911dda1` 起 git 无差异，193 的统计口径无法复现。自本 ADR 起以 `make gate` 实际输出为准（148 passed + 5 db = 153 collected），不再沿用 193。
5. **【环境】本地模型绑定 docker 网关 IP**：llama-server 绑 `172.30.0.1:8088`（容器网关），宿主机 `127.0.0.1:8088` 的「成功响应」来自本机 HTTP 代理（7890），是假象；且 **httpx 不认 `172.30.*` 形式的 NO_PROXY 前缀通配**（那是 curl 语法），走代理即超时。`make golden` 显式 `env -u` 全部代理变量并探活 `172.30.0.1:8088`。

### C. 验证（2026-11-25）

- `make gate`：静态四脚本 PASS + 单测 **148 passed, 5 deselected**。
- `make gate-full`：+ governance_baseline PASS（17 表 / NULL=0 / 无 BYPASSRLS）+ **RLS db 用例 5/5**（FORCE 全量 / 跨租户读=0 / 跨租户写被 WITH CHECK 拒 / 缺上下文 fail-closed / SET LOCAL 事务级）+ **golden 0.97（57/59，验收线 ≥0.8）** + **gate E2E 13/13**。
- 失败路径实测：库不可达时 governance_baseline 5 秒红 exit=1；PG 端口未映射时 gate-full 在探活步红并给出提示。

### D. 留待与登记

1. Woodpecker 服务器接入（Forgejo 已定）后按 `.woodpecker.yml` 起真流水线；PR 红灯阻断合并的机制在接入前由「提交前人工 `make gate`」承担——这是**显式登记的过渡态**，不是 G1 已完整生效的声明。
2. `make nightly` 的每夜调度随 Woodpecker cron 配置，本轮只有入口。
3. golden「用例全对 5/20」与 ADR-028 时代的口径（关键字段完全匹配计 1 分）并存；真正按 skill acceptance 的 judge 分基线属 B-G05。

## ADR-044 · A-06 检索正确性三修与 rerank 载体（2026-11-25 实施记录）

**日期**：2026-11-25 ｜ **状态**：已实施并实测（对应实施路线 A-06；顺延表原 ADR-043 位）

1. **〔N98〕收口的实况修正**：`SHOW hnsw.iterative_scan` 验证发现开发库上该参数**已经生效**
   （`ALTER DATABASE novacrm SET hnsw.iterative_scan=relaxed_order` 曾在 I3 部署时手工执行）——但仓库无载体，
   正是 N98 定性「重建即丢」的实锤。处置：迁移 `b6f1c8a3e5d2` 把三个 hnsw 参数（iterative_scan/max_scan_tuples/
   ef_search）显式写入迁移链，检索会话再以 `SET LOCAL` 兜底；幂等（同值重复执行无副作用）。
2. **rerank 载体三选一（设计未定，实施实测取舍）**：〔K25〕原定 `TEI@bge-reranker`，§2-8 改
   Qwen3-Reranker-0.6B 后载体候选依次实测——**TEI cpu-1.7 在 AMD/WSL 上 MKL SGEMM 崩溃**
   （容器日志实证，官方 AMD 兼容 issue）；**Infinity latest 的 transformers 不识别 qwen3 架构**
   （启动失败日志）；**llama.cpp rerank 端点可用**（`--rerank` + `/v1/rerank`，语义实测正确）。
   处置：权重本地 `convert_hf_to_gguf.py` 转 f16（1.2GB），llama-server --rerank GPU 常驻
   （`~/.cache/nova-i7/start_rerank.sh`，:8090，与主生成模型同形态）。生产化时 vLLM/TEI 双载体随 TECH §1.2。
3. **200 问集 A/B 显式登记**：Qwen3-Reranker vs bge-reranker-v2-m3 的 A/B 需要 KB §8.2 的 200 问集，
   该资产不存在（评测资产仅 1 个 skill 的 20 例，P0-11）——**不做无样本对比**，直接采用 Qwen3-Reranker
   （与 embedding 同族零迁移、§2-8 默认取新）；A/B 待 B-R08 评测生产线交付问集后补。
4. **τ 出处修正**：`TAU` → `REFUSE_COSINE_TAU`（出处改为 AI_DESIGN §7.3 步⑥ / CONTRACTS §3.4）——
   KB §6.1 的 0.35 是 external 来源权重，同名同值不同义的炸弹拆除（附录 B 原案）。

## ADR-046 · A-05 流式通路与首字真值（2026-11-25 实施记录）

**日期**：2026-11-25 ｜ **状态**：已实施并实测（对应实施路线 A-05；顺延表原 ADR-045 位）

1. **M0 直接答疑补齐**：附录 A 定义 M0 职责含「直接答疑」，此前代码只有意图分类（结构化输出）无答疑路径。
   本轮新增 `POST /ai/copilot/chat`（202 受理）+ `stream_chat_reply` 生成器，**流式的首个真实消费者**。
2. **run_id 单源（实测缺陷修复）**：首跑发现 WS 帧的 run_id 三处不一致——begin/end 帧用受理层 id、
   delta 帧用生成器自造 id、agent_runs 记账又是一个。客户端按 run_id 过滤帧会拿到残缺流。
   处置：受理层预生成单一 run_id，全链（帧/agent_runs/llm_calls）同值。
3. **首字 SLA 口径**：`first_token_ms` 真值不含池排队（排队时长另在 FIRST_TOKEN 观测里叠加）——
   「首字 P95 ≤3s」是用户感知口径，观测与记账两个数字分开保留。
4. **WS 帧协议**：`ai.stream.begin/delta/end`（AG-UI RUN_STARTED/TEXT_MESSAGE_CONTENT/RUN_FINISHED
   的语义映射，传输走既有 ws:chan pubsub + Stream 24h 回放，§2-21 口径不变）。

## ADR-048 · A-09 依赖与选型对齐：移除 LiteLLM、taskiq 钉版、ASR 定案核对（2026-11-25 实施记录）

**日期**：2026-11-25 ｜ **状态**：已实施（对应实施路线 A-09；顺延表原 ADR-047 位）

1. **移除 LiteLLM（设计 v2.2 §2-12 的落码）**：OPS §1.2 服务行标记移除（原 litellm proxy ×2）、
   TECH §1.2 网关行与拓扑、AI_DESIGN §8.2「LiteLLM 前置薄封装」标题与 §4.1/§10 引用全部改写。
   理由（§2-12 原案）：①2026-03 PyPI 包投毒（1.82.7/1.82.8 恶意 .pth）；②自研 `infra/llm_gateway`
   已承担端点登记/路由键解析/记账/降级/local_only 断言，多一层代理 = 多一跳多一个策略执行点；
   ③代码从未引入 litellm——文档有而代码无，正是「文档与代码不能各说各话」。保留处：
   `check_architecture` 的「业务代码禁直连 litellm/langfuse SDK」断言与变更记录原文——前者是防回归机检，后者是历史。
2. **taskiq 钉 0.13.x**：requirements `>=0.11` → `>=0.13,<0.14`（环境实测 0.13.0；0.13 为 Pydantic v2-only，
   本项目已是 v2，全量回归通过）；registry.yaml 同步版本基线说明。
3. **ASR 定案核对（无需改码）**：TECH §1.5「FunASR 默认档 / faster-whisper 备用」与代码形态**已经一致**——
   `NOVA_ASR_URL` 远程路径即 FunASR runtime 的 OpenAI 兼容端点（`NOVA_ASR_MODEL` 默认 `sensevoice`），
   faster-whisper base@int8 为本地回退。部署侧缺口显式登记：FunASR runtime 容器未部署（当前无音频转写
   实时链路在跑，I6 验证按本地 whisper 完成）；上线语音功能前以 compose 服务接入。

## ADR-050 · A-02 观测补全（阶段一）：Promtail→Alloy 与镜像钉 digest（2026-11-25 实施记录）

**日期**：2026-11-25 ｜ **状态**：部分实施（本 ADR 范围内已落地；OTel 与镜像版本升级显式登记，见 §3）

### A. 已实施

1. **Promtail → Grafana Alloy**（Promtail 2026-03-02 EOL，官方替代）：`promtail-config.yaml` 等价转换为
   `config.alloy`（local.file_match + loki.source.file + loki.process + loki.write；形态保持——只读挂
   `/var/lib/docker/containers` 文件采集，**不挂 docker.sock** 口径不变；cid 标签 = 容器 ID 前 12 位不变）。
   实测：alloy fmt/validate 通过 → 容器运行 → `dockerlogs` 流进入 Loki（cid/stream 标签齐）。
   历史 json.log 回放的旧行被 Loki `entry too far behind` 拒收——预期防污染行为，实时流正常。
2. **观测栈镜像钉 digest**（TECH 原则 4；验收「compose 无 EOL 组件、镜像带 digest」）：
   prometheus v2.53.4 / alertmanager v0.27.0 / loki 3.3.2 / grafana 11.4.0 / alloy latest 全部带
   `@sha256:`。digest 取自当前运行镜像（`docker images --digests`），升级 = 改 digest 一次发布。
3. **实测并修复潜伏 YAML 缺陷**：钉 digest 触发 prometheus 容器重建时暴露——compose 里 prometheus 的
   `volumes:` 键被吞进上一行注释（HEAD 里即如此）。旧容器从不重建所以 I7 以来没炸；这是 ADR-042
   「重建即暴露」的又一实证。已修复并留注释。

### B. 验证

- 观测栈 5 容器全部 Up；prometheus 规则组 5 个 / 规则 16 条加载正常（I7 的 16 条告警证据载体未破坏）；
- Alloy→Loki 实时链路通；`docker compose config` 解析无错。

### C. 显式登记（本 ADR 不覆盖、不静默）

1. **OTel SDK 埋点 + otel-collector**：随 B-G03（Langfuse + ClickHouse）同批——ADR-041 A.7 口径不变
   （应用侧无埋点不部署空壳 collector）；「trace_id 三处同值」验收随该批落地。
2. **镜像版本升级**（prometheus 2.53→3.x、alertmanager 0.27→0.35、loki 3.3→3.7）：属发布事件〔R96〕，
   需在 staging 重放 16 条告警触发证据后进行——当前无 staging 环境，登记为环境就绪后的待办。
3. **rules-pending 26 条**：口径不变（数据源落地一条、迁一条、触发一次）；当前无新数据源落地，不迁。

## ADR-051 · 前端选型翻转与“目标态/接入中”标注（W0.5 / 全局改进方案 §0）

**日期**：2026-12-09 ｜ **状态**：已决策（翻转 `docs/review/NovaCRM_技术架构选型复核与开发决策_20261208.md` §3.3/§6 的“暂缓”）

### A. 决策

1. **shadcn/ui（保 Radix 底座）→ 实施**：`apps/web/components.json` 用 `-b radix` + `style=new-york`；已落地 Button/Card/Input 与视觉回归基线（Linux 容器生成入库）。RHF+Zod 表单替换逐步推进（Login/Register/LeadImport/AiCapture）。
2. **React Hook Form + Zod → 实施**：schema 下沉 `packages/shared/src/schemas`，错误码 `COMMON.INVALID` 加契约断言防漂移。
3. **ECharts → 按需（不列必做）**：契约条件（Dashboard/Reports 无图表）曾不成立；仅在出现趋势图需求时用 `echarts/core` 轻封装，**不用 `echarts-for-react`**。
4. **openapi-typescript → 维持暂缓**：只生成 path/query 参数类型；`response_model` 治理登记为 backlog。

### B. 原则 10 收窄（显式声明）

登记差集从“lock 全集”**收窄为“直接依赖已登记”**：传递依赖不可能也不应全部等于登记表，原口径不可执行；`check_manifest.py` 的 `check_python` 固定读直接依赖源。

### C. 文档回写

README（技术栈表）与 `TECH_DESIGN.md §1.2` 对这些项标注“目标态 / 接入中”，实现后转“已实现”；**不把 WS 改 SSE**（TECH §11〔T56〕）。

## ADR-052 · iOS 双端原生工程 + 云端 macOS 构建/模拟器 E2E 与 CI 门禁加固（2026-12-09）

**日期**：2026-12-09 ｜ **状态**：已实施（iOS 构建 + 端到端验证 CI 全绿；依赖升级已合并）

### A. iOS 原生与端到端
- 补齐 `apps/mobile/ios/`（RN 0.88.1 模板；`displayName=NovaMobile`、bundle id `com.novamobile`）；`Info.plist` 加相机/相册/麦克风/定位用途说明 + `NSAllowsLocalNetworking` ATS 本地放行。
- 跨平台后端主机：新增 `apps/mobile/src/api/host.ts`（iOS 模拟器直连宿主 `127.0.0.1:8000`；Android 走 `adb reverse tcp:18080→8000`），`client.ts` 统一使用。
- 云端验证：`.github/workflows/ios-build.yml`（`macos-latest` / Xcode 16）——`pnpm install → pod install → xcodebuild(Release) → simctl 启动`；内置最小后端桩 `tools/ci/ios_api_stub.py` + Maestro `tools/ci/maestro-ios-login.yaml`，实测「登录→工作台」并截图（artifact `ios-e2e-artifacts`）。
- 边界：本机 2016 Intel / macOS12 / Xcode14 无法构建 RN0.88，故 iOS 走云端；Android 走本地模拟器。

### B. CI 门禁加固（`ci.yml` / `Dockerfile` / `Makefile`）
- `Makefile`：`PY` 守卫改 `command -v`，使 `make gate PY=python3` 生效（此前误报“Python 不存在”→ server gate 长期红）。
- `check_deps.py`：`rapidocr-onnxruntime/pypdfium2/pillow` 移入非阻塞 `OPTIONAL_HEAVY`（精简 CI 缺库只提示）；`infra/ocr.py` 的 `strip_exif` 懒加载 PIL。
- Playwright `webServer`：`pnpm exec vite --host 127.0.0.1` + 超时 180s，修 CI 视觉回归 webServer 超时。
- `Dockerfile`：**先升级 pip**（基础镜像 pip 过旧致 `ResolutionImpossible` 误判）并用 **`&&` 串联**（此前 `;` 把 `pip install` 失败掩盖成“构建成功”→ 产出缺依赖的坏镜像）。
- `image-scan`：仅 main push 触发 + 构建/扫描 `continue-on-error`（报告制，CVE 频繁变动不阻断合并）。

### C. 依赖升级（合并 dependabot）
- GitHub Actions → v7、trivy-action → v0.36.0；pip：`sqlglot 30.38`、`mpmath 1.4.1`、`nvidia-cufft 12.5`、`nvidia-cufile 1.20`、`otel-exporter-otlp-proto-http 1.46.1`（锁文件取 dependabot 生成的正确 version+hash 块）。sqlglot 30 已过 NL2SQL guard 运行时回归与全量单测。


## ADR-053 · 设计 token 的实现形态与视觉基线策略（阶段 0–2）

**日期**：2026-12-10 ｜ **状态**：已实施

### A. 决策

1. **token 用 `@theme` 直接声明字面值**，不用 shadcn 的「`:root` 存变量 + `@theme inline` 映射」。
   原因：本仓（Vite 7 + `@tailwindcss/vite`）构建时会把 `:root` 里的自定义属性整块丢掉——产物里
   `.bg-primary{background-color:var(--primary)}` 有规则、`--primary` 无声明，浏览器按透明处理；
   dev 正常、prod 全错，属最难发现的一类回归（实证见 §C）。
2. **token 取值 = 迁移前实测色值**（`--primary #2563eb` / `--border #d1d5db` / `--muted-foreground #6b7280`
   / sidebar `#111827` 等），不用 `shadcn init` 的 neutral 默认值（其 `--border ≈ #e5e5e5` 会全站偏色）。
3. **`--background` 是表面色（白），页面底色仍由 `body bg-gray-50` 负责**：两者混用一个 token 会让输入框变灰。
4. **Radix 底座保留**：shadcn 自 2026-07 默认 Base UI，但官方声明 Radix 不废弃、新组件双底座同步；
   本仓 `components.json` 固定 `"base": "radix"`，`components/ui/index.ts` 作唯一入口。
5. **`<select>` 用 NativeSelect**：57 处都是简单枚举，原生控制在移动端与性能上更优；Radix Select 接
   RHF 需 `Controller`，成本与风险都更高。需要搜索/多选时才引入 Radix Select（当前 0 处）。
6. **表格只引 `table` 原语**，不引 `@tanstack/react-table`：65 张表都是服务端分页、结构各异。
7. **视觉基线必须在与 CI 同一镜像内生成**：CI 的 web-e2e 无后端、字体栈在 Linux 全缺、6 个页面以
   当前日期为默认周期——因此 0.3 改为「确定性 mock（`e2e/_mocks.ts`）+ `page.clock` 冻结时间 +
   容器内生成（`.github/workflows/visual-baseline.yml`，`playwright:v1.65.2-noble` + `fonts-noto-cjk`）」。
8. **机检替代人看**：`scripts/check_ui_atoms.py` 禁裸原子标签与中性/品牌色阶（状态色 green/amber/red/
   indigo 放行，它们承载含义），接入 `make static-checks`。

### B. 边界

- 暗色主题未立项，仅留 `.dark` 钩子。
- 全站 55 条路由的基线需在容器内重录（本机无 docker），`screens.spec.ts` 默认 `NOVA_VISUAL_ALL=1` 才跑。

### C. 验证

- 产物断言：`--color-primary:#2563eb` / `--color-sidebar:#111827` 出现在 `dist/assets/*.css`。
- 运行时断言：Playwright 读 `getComputedStyle`，选中导航项 `rgb(37,99,235)` + 白字、侧栏 `rgb(17,24,39)`。
- `check_ui_atoms: PASS（67 个前端文件）`；`make web-check` 绿（tsc + 13 单测 + build）。

## ADR-054 · Runner 三态开关、影子对比与记账口径（阶段 3）

**日期**：2026-12-10 ｜ **状态**：已实施（默认仍为 `off`，转默认待 G2/G4 证据）

### A. 决策

1. **三态而非布尔**：`ff_runner_pydantic` 解析为 `off / shadow / on`。原因：`is_flag_on` 是
   「平台级或租户级任一开即 on」，平台默认开后租户无法回退；runner 用 `sys_feature_flag.value`
   表达三态，并写专用解析函数（`ai/runners/dispatch.resolve_backend`），不改全局语义。
2. **优先级**：租户行 > 平台行 > `NOVA_RUNNER_BACKEND` 环境变量；平台级默认开只能走 Alembic
   数据迁移（`flags.py` 对 `scope=platform` 直接 403）。
3. **治理上下文对象**：一次调用的 12 个治理参数收进 `GatewayCallContext`，由 `run_skill` 透传；
   `GatewayModel` 每 run 构造（禁止跨 run 复用，否则 `run_id/trace_id` 串号）。
   契约单测断言「两条路径落到网关的 kwargs 完全相同」。
4. **记账分层**：
   - `llm_calls` 是唯一成本事实源；shadow 调用落 `kind='shadow'` → `cost_pool` 由 kind 派生为
     `platform`，且 `accrue` 只对 `kind='business'` 生效（不污染租户实时配额）。
   - 新建 `ai_runner_shadow_pair` 只存**指针与差异**（`legacy_call_id/shadow_call_id/field_diff/verdict`），
     **不存 tokens**——否则会出现第二套账本。
   - `reconcile()` 聚合补 `AND kind = 'business'`：这是**既有缺陷**（eval/judge/ingest 的成本每 5 分钟
     被算进租户额度，与实时累加口径不一致），阶段 3.2 一并修。
5. **verdict 用确定性规则**（解析成功 → 字段数 → 延时 20% 阈值），不引入 judge：对比报告要可重放。

### B. 迁移顺序

`off → shadow（双跑，legacy 生效）→ G2 成对报告 → canary（租户白名单）→ default（迁移数据）`。
批 1 建议卡类 8 文件 → 批 2 问答类 3 文件 → 批 3 抽取类 8 文件 → 批 4 平台类（含流式单列决策）。
永久白名单：`scripts/` 评测脚本、`GatewayRunner` 自身、`pydantic_ai_model.py`。

### C. 验证

- `tests/test_runner_dispatch_units.py`（13 例）：三态解析、flag 优先于 env、kwargs 全字段透传、
  降级打折置信度（0.7）、shadow 双跑且对外返回 legacy、对比表无 token 列、reconcile 含 kind 过滤。

## ADR-055 · 「双端 1:1」的定义与机检（阶段 0.1 / 4.1）

**日期**：2026-12-10 ｜ **状态**：已实施

### A. 决策

1. **定义取 TECH §9〔R6〕**：「1:1 指功能可达，不等于交互对等」；7 类豁免（批量导入、标书分册/版本对比、
   审批流设计器、字段/阶段配置、报表大屏、目标分解树、三库维护）在矩阵里必须显式引用。
2. **唯一登记表**：`docs/build/page_parity.yaml`（61 行），`check_page_parity.py` 五段断言：
   路由闭合 / 屏存在 / 可达性闭包（tab·workbench·all_features·nested·dialog）/ 豁免有据 / 无孤儿屏。
3. **缺口显式化**：`parity: missing` 必须 `open_gap: true`，不允许静默留空；本次补齐 P39 后缺口为 0。
4. **动作级缺口单列**：8 组接口（`/leads/:id/status`、`/bid/templates`、`/security/keys` 等）登记在
   `actions_gap`，由机检打印——「屏都在、但某个动作没接」这类问题不再靠人看。

### B. 验证

- `check_page_parity: PASS`，输出「已登记缺口：0 屏 · 动作缺口 8 组」。
- mobile `tsc --noEmit` 干净；`jest` 4 例通过；`AllFeatures` 入口覆盖新增屏。

## ADR-056 · Run 过程事实源 `ai_run_events` 与观测四载体分工（2026-12-12 实施记录）

**日期**：2026-12-12 ｜ **状态**：本批次实施（prodagent 对标机制迁移 M3/M10；方案见 `docs/review/NovaCRM_Agent内核机制迁移实施方案_prodagent对标_20261212.md`）

### A. 决策

1. **新建 `ai_run_events` append-only 事件表，作为 AI run 过程的唯一事实源**（方案 M3）：
   - 列面：`id`（雪花）、`tenant_id`（FORCE RLS 同 `agent_runs` 口径）、`run_id`（→ `agent_runs.id`）、
     `parent_run_id`（委派链 D-06 同源）、`seq`（run 内单调递增，`UNIQUE(run_id, seq)`）、`kind`（v1 固定 15 种枚举）、
     `payload jsonb`、`trace_id`（B-G03 第四处同值）、`gmt_create_time`；
   - 事件 kind v1 闭集：`RUN_STARTED / RUN_COMPLETED / RUN_FAILED / RUN_INTERRUPTED / RUN_RESUMED /
     INTENT_CLASSIFIED / INTENT_VERIFIED / PROPOSAL_CREATED / TOOL_CALLED / TOOL_RESULT /
     PLAN_LIFECYCLE / DELEGATION / ARTIFACT_WRITTEN / EVAL_VERDICT / STATE_DELTA`；
   - payload 只存摘要（digest + 小体量结构化字段），大产物指针化（`ARTIFACT_WRITTEN`），密级正文不进事件；
   - 应用 DB 角色只授 INSERT/SELECT（append-only 在权限层保证，与「只改状态不删数据」审计哲学一致）；
     热表 90 天，超期归档 jsonl 到 SeaweedFS（归档动作落 `sys_audit_log`）。
2. **写入唯一入口 `server/ai/runlog/recorder.py`（单一变异咽喉）**：事务内取 seq + JSON-native 断言（方案 M10，
   对齐 prodagent `file_store.py:19`——禁 `default=str` 静默 repr 化）+ checker 链（方案 M7 裁决门，
   checker 抛错 = 否决该事件，fail-closed）；折叠唯一入口 `runlog/fold.py::fold_events` **纯函数**
   （不 import 网关 / `modules.*`，静态机检断言 import 面），live 提交与 replay 走同一折叠。
3. **三态 flag `ff_run_event_log`（off/shadow/on，默认 off）**，复用 `ff_runner_pydantic` 的验证法（ADR-054 同构）：
   shadow 双写不驱动行为、`agent_runs`/`ai_plan` 仍为唯一真相；on 的门槛 = 影子对账作业（`runlog_reconcile`
   日作业）连续 7 天偏差 = 0；on 后摘要表状态列改为由折叠驱动更新，事件写入失败 = 该步动作不提交（fail-closed）。
4. **观测四载体分工固定（本 ADR 的核心口径，后续文档统一引用）**：

   | 关注点 | 载体 | 服务对象 |
   |---|---|---|
   | 合规取证（谁在何时改了哪条业务数据） | `sys_audit_log` 哈希链（B-G02） | 人工审计 / 监管 |
   | 执行重建（run 为什么走到这一步） | `ai_run_events` | 机器：replay / 恢复 / 回放 / 归因 |
   | 对外通知 / 触发 | `domain_events` outbox | 下游订阅者 |
   | 模型观测（prompt / 成本 / 延迟） | `llm_calls` + Langfuse span | 排障 / 评测工作台 |

5. **事件流不建第二套哈希链**：两链内容一旦重叠，漂移时无法仲裁谁是真相；`UNIQUE(run_id, seq)` +
   权限级 append-only 已足够防篡改防重排；合规取证继续由哈希链独占。

### B. 理由

- 对标 prodagent（`src/kernel/eventlog.py`、`run.py:321` 单一咽喉、`replay.py:30` 纯重放）核验出的四个短板：
  中断即丢（`agent_runs.status` 无过程事实）、无可重放决策流、多步编排难测、回放靠 DB 拼查询；
  事件流是恢复语义（ADR-057）、因果树（M6）、确定性对账的共同前置。
- 事件溯源的取舍是**混合式**（事实流 + 读模型），不搞纯 ES 全量重建——CRM 强关系型业务用关系模型承载，
  事件流只补「行为可重放」一层，这是社区（Fowler Event Sourcing / Temporal durable execution）对
  「ES 用于行为审计/重放/归因，不替代关系模型」的共识。

### C. 参考

`docs/review/NovaCRM_Agent内核机制迁移实施方案_prodagent对标_20261212.md` §6（M3）/§13（M10）；ADR-054（三态 flag 模式）；ADR-042（make gate 分级）；BUILD_CONTRACTS C-10（RunView 契约）；OPS §4.3（观测三层）；TECH 〔T3〕（RLS 口径）。

### D. 验证（2026-12-12）

- 单测：runlog 19 例（events/fold/trace/checks/recorder/artifacts/resume 全离线）+ db 集成 5 例（FORCE RLS、**权限级 append-only 实测**、落库→回读→折叠对账、跨租户隔离、`UNIQUE(run_id,seq)` 并发兜底）；
- **db 用例抓到真缺陷并修复**：建表默认授权含 UPDATE/DELETE（`novacrm_app=arwd`）——`GRANT SELECT, INSERT` 只是叠加，append-only 是纸面声明；迁移改为 `REVOKE ALL` + `GRANT SELECT, INSERT`，升降级演练三连通过；
- `check_schema_drift`：ai_run_events 缺列 = 0（迁移与 ORM 列面一致）；
- 静态机检：新增断言 6（`check_fold_purity`——fold.py 禁 import infra/modules，replay 纯函数性进 CI）+ 既有五脚本全绿（326 文件）；
- 接线面：copilot（RUN_STARTED/INTENT_CLASSIFIED/INTENT_VERIFIED/PROPOSAL_CREATED/RUN_FAILED/RUN_COMPLETED）、plan_service（PLAN_LIFECYCLE 全 8 态流转 + RUN_RESUMED 喂值 + TOOL_CALLED/TOOL_RESULT + M9 advisory lock）、delegation（DELEGATION + 子 run 事件流）；`ff_run_event_log` 三态（off 默认，shadow 形态全量回归绿）。

## ADR-057 · 恢复语义统一为 resume = replay + 喂值（2026-12-12 实施记录）

**日期**：2026-12-12 ｜ **状态**：本批次实施（prodagent 对标机制迁移 M4/M5）

### A. 决策

1. **全项目不得有第二套恢复动词**：Plan 批准、失败重试、崩溃重臂三条恢复路径统一走
   `server/ai/runlog/resume.py::resume_run(run_id, value)`——重放事件流 → 校验（`_recheck_preconditions`
   + 字段级 stale，既有的「喂值时重新校验」机制升级为任何恢复路径的唯一闸门）→ 落 `RUN_RESUMED` 事实 →
   再提交执行。参照 prodagent `scheduler.py:173`（resume 是 (events, value) 的纯函数，崩溃恢复同入口，
   在飞节点重臂 at-least-once）。
2. **at-least-once 的安全网依赖既有幂等键**（GATE-1：`run_id+tool+args_hash` 24h 持久化），重臂重复执行
   不产生重复副作用，不另建幂等；重试上限 2 次 + 指数退避，耗尽才终态（与网关「退避 ≤3 次」同节制度量）。
3. **多意图提案改为波次屏障式部分结算**（方案 M5）：每意图独立结算落事实（`PROPOSAL_CREATED` /
   `INTENT_VERIFIED(rejected)`），失败不打断后续，run 收尾 `EVAL_VERDICT` 携带部分成功清单——
   对齐 prodagent `scheduler.py:281-286`「失败先停 Run，但已启动节点照样结算成事实」。
4. **Plan 过期兜底**：scheduler 增加批量过期作业（现 `_lazy_expire` 读时判定保留为双保险），
   兑现 `plan_service.py:482` 注释里「随 I7」的欠账。
5. **恢复路径机检**：`check_architecture.py` 增 AST 断言——`ff_run_event_log=on` 形态下
   `execute_plan` 仅可被 `resume.py` 与显式人审 API 调用（防绕过事件驱动恢复）。

### B. 理由

「中断恢复不健壮」的根源是三条恢复路径行为不一致（批准一条路、超时另一条、崩溃无人管）；
单一恢复入口把「第二套恢复逻辑」这类结构性缺陷从源头消除。重臂价值集中在 `file_broker` 600s 级任务
（招标解析、语音转写）：worker 被杀后 5min 内被发现并幂等重跑，用户无感。

### C. 参考

`docs/review/NovaCRM_Agent内核机制迁移实施方案_prodagent对标_20261212.md` §7（M4）/§8（M5）；ADR-037（Plan 账本与字段级 stale）；BUILD_CONTRACTS §3.1（重试 ≤3 / 幂等 24h）；§3.8 `interrupted_rate ≤0.5%`（本机制是该 SLI 的结构性保障）。

### D. 验证（2026-12-12）

- 恢复语义：resume_run（内存形态）5 例（replay 折叠挂起态 / 喂值重判回调 / 重判拒绝落 `RUN_RESUMED(refused=True)` / 终态拒绝）；Plan 过期兜底作业 + 悬挂 run 清扫作业注册进 scheduler（`runlog_jobs.register`，逐租户 tenant_session 口径）；
- **〔AI51〕口径调和**：Plan 层保留「不复活本条，重试走新 Plan」既有定案——`execute_plan` 失败落 `RUN_FAILED`/`PLAN_LIFECYCLE(execution_failed)` 事实留痕（含重试提示），ADR-057 决策 2 的「失败重试」路径限定为 run 级长任务（worker/解析），不适用于 Plan 单据；
- M9：create_plan 的 `pg_advisory_xact_lock(hashtext(tenant:target:op))` 关闭 superseded 竞态窗口；`detect_write_ambiguity`（同 run 同对象同工具双提案）进对账作业，命中即 `degraded` 留痕；
- M5：copilot 多意图循环 per-intent 独立结算（`except (PlanError, ToolError)`——业务级失败独立结算，DB 意外异常冒泡保事务原子性），相关回归 47 例全绿。
