# 变更记录

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [SemVer](https://semver.org/lang/zh-CN/)。

> 时间线说明：仓库于 2026-12-08 公开，属于把本机长期迭代的成果整理后开源。本文档按**里程碑**汇总，不按提交日期罗列；过程证据（评审快照、问题清单 N1–N192、ADR、追溯矩阵）见 `docs/review/` 与 `docs/build/`。

## [Unreleased]

### Added（2026-12-13：参考开源 AI Agent 的 CC1–CC20 补强，`AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN.md`）

- **上下文工程**：`ai/tools/catalog.py`（L1 目录 + 确定性检索 + deferred 激活）、`ai/runners/result_governor.py`（4k 预览/大结果落盘/`artifact.get` 回查）、`ai/context/compactor.py`（超预算压缩 + 重注入 + 3 次失败熔断）、`ai/context/assembler.py`（Z0–Z8 分区、随机 nonce、L4 丢弃、稳定前缀 `prefix_sha`、`ai_run_context` manifest）
- **交互与调度**：`ai/tools/scheduler.py`（只读并发、写独占、有序回填、兄弟中止）、`ai/planning/`（任务计划 schema/落库/批准创建执行 run，表 `ai_task_plan`/`ai_task_plan_step`，迁移 `dd2b3c4d5e6f`）、`ai/questions.py`（run 内提问、每 run ≤2、超时降级；迁移/事件 `QUESTION_ASKED/ANSWERED`）、`ai/ui_protocol.py::build_tool_component`（双端 ToolCard 契约）
- **会话与拒绝**：`ai_session_index` 投影（迁移 `cc1a2b3c4d5e`）、列表/搜索/标题 API；拒绝原因 `reason_code/hint` + 拒设计数熔断（`ff_denial_budget`）
- **扩展生态**：`ai/hooks/`（6 类生命周期 Hook、fail-closed、`ai_hook_config` 迁移 `ee3c4d5e6f70`）、`ai/packages/`（声明式技能包 manifest/HMAC 签名/安装/回滚/准入，三表迁移 `ff4d5e6f7081`）、`infra/mcp_client.py`（resources/prompts + per-agent grant，迁移 `aa5e6f708192`）、`ai/endpoint_presets.py` + `infra/endpoint_probe.py`（预设/测速/配置快照）
- **团队与记忆**：`ai/team/board.py`（SKIP LOCKED 认领、租约、fencing、失败重试、人工重试、事件折叠、触发器入板消费与 run 回填，迁移 `cc6e708192a3`）、`ai/skillify/miner.py` + `ai/skillify/service.py`（成功轨迹→技能草案落库：`intent=create`/`source_kind=trace`/`trace_run_id`，≥3 golden、相似度合并建议，迁移 `dd7f809203b4`）、`ai/context/memory_extract.py`（决策/偏好/纠正/承诺信号门控、候选 proposed、固化门控）+ `scheduler/memory_consolidate_jobs.py`（24h+5 会话门控的摘要固化作业）
- **运维与工作区**：`infra/managed_config.py`（HMAC 签名快照/ETag/版本/回滚，迁移 `bb6f708192a3`；发布/回滚 step-up，回滚要求第二确认人）、`infra/workspace.py`（`workspace/{tenant}/{run}/` 草稿隔离、发布提升、14 天 TTL 清理与审计）+ `scheduler/workspace_jobs.py`
- **双端 UI**：`ToolCard` / `PlanCard` / `TodoList` / `QuestionCard` / `DiffView` 共享组件（PC `aiui.tsx` + App `aiui.tsx`，1:1 机检）；AiTeam「计划与问答」「生态与运维」页签（技能包/Hook/任务板/草案/工作区）；治理台技能草案审核与托管配置版本面板；AiEndpoints 预设/测速/导出/路由预览；Settings MCP per-agent 授权；App 会话恢复/fork 与任务板认领
- **门禁联动**：run 事件闭集 20→23、新增 flag 全部登记、生成式目录重算、`check_component_parity` 支持拆分组件再导出；`check_contracts` 新增 CC4 CAC 契约断言（manifest 字段/L4/nonce 不进正文/prompt 路径接入）；`.py/.js/.sh` 包内容与 L4 入 prompt 均被机检/单测拦截
- **验证**：新增 CC1–CC20 单元用例与 CC6/CC7/CC16/CC17/CC19 DB 集成用例（含 CC7 suspend→answer→续跑→timeout 全链路）；`make gate` PASS（819 passed / 3 skipped）、`make db-tests` PASS（87 passed）、`make web-check` PASS（tsc + 17 vitest + build）、`make mobile-bundle` / `schema-check`（116 表缺列 0）/ `verify_catalog` PASS；活栈业务链 E2E：主干 30/30、Copilot 提案→确认 26/26（step-up on/off 各一遍）、I5 计划/审批 31/31、I6 投标链 57/58（唯一失败为 ASR 未单独同意）、I7 RLS/集团 170/181（失败项为 LLM 离线/分区环境）——详见设计文档 §11.3 与 §11.4
- **修复（活栈验证发现）**：Plan 确认与工具执行曾同事务——确认写审计时持有租户审计链 advisory lock，工具处理器用独立事务写审计会自锁到 statement timeout（任务已建、Plan 记 `execution_failed`）。现确认先提交再执行，并补 DB 回归用例 `test_accept_commits_before_executing_tool`；Copilot/I5 E2E 对齐「低风险本人验收」与 EV8 逐笔授权契约

### Added（2026-12-13：AI 洞察与报告治理，`AI_INSIGHT_GOVERNANCE_DESIGN.md`）

- **报告制品化（P0）**：`ai_fact_bundle` / `ai_report` / `ai_report_revision` / `ai_report_publish_attempt` / `ai_report_render_metric`（迁移 `ia1b2c3d4e5f`）——周报从“覆盖写 `ai_derived`”升级为版本化制品：事实包 sha、正文 sha、生成方式、降级原因、复核批次、发布尝试全部可追溯；新增 `/api/v1/insight-reports` 生成/列表/详情/版本/复核/批准/发布/重生成接口
- **事实包质量契约（P0）**：`modules/report/facts.py` 独立捕获每个指标查询失败 → `data_quality.missing_sources`；缺数据不伪装为 0；`renderer.py` 强制 claims/risks 带 `evidence_key`，未命中证据索引标 `unverified` 并在比例超阈值时整报告降级；LLM 不可用走确定性 fallback 且 `degraded=true`
- **可解释排序（P0）**：`modules/insights/scoring.py`（多信号 + 趋势/新颖度 + components/reasons/version）接入 `GET /brief`；`ff_ranking_v2` 三态（off/shadow/on）——shadow 只附加分数不改顺序，on 才按价值排序
- **分层预筛与 taxonomy（P1）**：`modules/collection/prefilter.py`（强/弱/负向 + 词边界 + drop/review/pass）在入池前生效；`modules/semantic/taxonomy.py` 多标签加权 + 覆盖度/新标签建议；配置 `ai/config/{prefilter,taxonomy}.yaml` 版本化
- **批量复核（P1）**：`ai_review_batch` / `ai_review_item` + `/api/v1/reviews/batches`——稳定 `item_key`、部分批准、幂等 commit、`REVIEW.STALE` 乐观校验；报告复核批次复用同一协议
- **发布治理（P1）**：报告须 `approved` 才可外发；`idempotency_key` + 部分唯一索引（sent 至多一条）+ attempt_no 重试审计 + `dry_run`；站内 `inbox` 为逻辑渠道，飞书/webhook/Telegram 复用 distribution（未配置即 skipped）
- **MCP token 轮换（P2）**：`sys_oauth_client` 增 `previous_secret_hash/previous_expires_at`；`resolve_client` 支持 24h 宽限；新增 `/api/v1/mcp-server/clients/rotate`
- **联系人影响力（P2）**：`modules/crm/influence.py`（互动/决策角色/商机参与/最近度/层级）输出分数、分项、理由、排名、份额与决策链缺口；`/insights/governance/customers/{id}/contacts/influence` 查询与刷新
- **人机协作度量（P2）**：`ai_content_provenance` 侧表 + `modules/insights/provenance.py`（改写率/一次采纳率/平均编辑距离）；`/ai/quality/report` 增加 `collaboration` 与 provenance 覆盖率
- **人工改判台账（P2）**：`ai_decision_ledger` + 记录/查询/高频改判聚合接口，供 EV6/EV7 读取
- **Agent 入职文档（P2）**：仓库根 `AGENTS.md` + `tenant_agent_manifest` 版本化/审批/`context_text`；API 管理，CAC 装配接入留后续
- **双端 UI**：P35 报表中心新增「AI 经营周报」页签（PC 可生成/逐项复核/批准/发布；移动只读列表与正文）；不新增路由，页面矩阵不变
- **验证**：`make gate` PASS（738 passed / 3 skipped）、`make web-check` PASS（tsc + 17 vitest + build）、`make mobile-bundle` PASS、`schema-check` PASS（105 表缺列 0）；新增 16 项单元 + 2 项 DB 集成用例（报告全链路、MCP 轮换）
- **附带修复**：`packages/shared/src/stepupFlow.ts` 循环依赖（vitest 下 `ERROR_CODES` undefined）、移动端 5 处裸色值、`generated.ts` 文件大小基线

### Added（2026-12-13：deepseek-harness 对标迁移 HM1–HM14，`AI_HARNESS_MIGRATION_DESIGN.md`）

- **会话层可回放（HM1）**：`ai_session_events` append-only 事件表（RLS + 权限级只插 + UNIQUE(session_id,seq)）、`SessionEventRecorder` 单一写入咽喉、历史 = `derive_messages` 纯函数派生、压缩 = 遮蔽不删除、**fork 前缀继承**（`POST /ai/sessions/{id}/fork`）；`ff_session_event_log` 三态灰度——copilot 会话从 Valkey 24h 滚动窗口升级为可审计/可分支/不过期
- **并行委派与控制面（HM2）**：`delegate_batch` fanout（Valkey 并发槽 + 信号量双层闸、深度 ≤1 不变、失败不整批回滚）、`FANOUT_SETTLE` 波次结算事件（可由 runlog 重放）、`agent_list/agent_wait/agent_interrupt` 控制工具与 `/ai/delegate/batch`·`/interrupt` 路由
- **守卫管线阶段化（HM3）**：`ToolRegistry.call` 拆 PRE/GUARD/APPROVAL/EXECUTE/POST 五阶段（行为与 v1 逐行等价，680+ 既有测试零改动）；GUARD 顺序机检基线（顺序即安全）；配置驱动 PRE/POST checker 注册表（内置 `business_hours_only`）
- **留痕补强（HM4/5/6/9）**：runlog kind 闭集 15→20——死循环守卫（同参重复提醒/熔断）、失败 attempt 单独留痕（不进模型历史）、**请求快照 REQUEST_HEADER**（进模型即可重建，paired replay 装配一致性断言）、**流式中断定格**（`llm_calls.interrupted/delivered_chars`，断连不再零记账；连带修复 `_llm_span_stream` GeneratorExit 不向内层传播的缺陷）
- **生成式目录（HM7）**：工具/事件/ff 开关三目录由代码真实枚举生成，`verify_catalog.py` 入 `make gate`（文档=代码，fail-closed）
- **凭证引用模式（HM8）**：`sys_credential` 表（平台/租户双层 + RLS）+ `$ENV:`/`$REF:` 引用语法，每次 resolve 不缓存（轮换即时生效），check_contracts 拒绝配置明文凭证
- **LLM 压缩可选（HM10）**：`ff_session_compact_summarize` 三态（默认 off）；shadow 双摘要并行 + 数字要点保留率对比指标；on 态 LLM 摘要失败回落确定性摘要
- **三通道投递（HM11）**：steer（step 边界插话改变走向）/ inject（背景补充不唤醒）会话通道与 API；followup = 既有受理
- **PTC 编排（HM12）**：JSON 步骤 DSL（白名单 op set/call/foreach/if/return）+ 沙箱解释器（无 eval/exec/IO、步骤/墙钟/深度三重预算）+ draft→approve→run 三段（`ff_workflow_ptc` 默认关），子调用全走 ToolRegistry 治理链
- **MCP 前缀消歧（HM13）**：`mcp_{alias}_{tool}` 命名契约（alias 无下划线保证分隔点无歧义）与解析助手——多源挂载的规范依据（MCP 2026-07-28 聚合消歧）
- **配套**：3 个 Alembic 迁移（llm_calls 加列 / sys_credential / ai_session_events）；OpenAPI 类型重新生成（291 路径，web/app 共享 `@nova/api-client` 双端生效）；web build + mobile tsc/jest 全绿；业务冒烟（chat→fork→steer→PTC 门禁→并发闸校验）经 nginx 真实栈全链通过

### Planned

- W2：预签名 URL / DLP / 移动端加固 / SCA-SBOM / 判定器试点
- W3：密钥轮换 / 恢复演练 / 记忆时序旁路 / 外部 MCP 接入
- 会话事件流转正（HM1：shadow diff 率 <1% ×7 天 → flag on）/ HM10 LLM 压缩过 G3 质量门后租户开放 / PTC 灰度
- 双端 UI 接入：会话 fork 分支 / 长任务插话 / PTC 编排台 / 并行委派进度（API 面与类型已就绪）
- 行业包（垂直行业）阶段模板覆盖

### Added

- **AI 工程化增量（迁移自 ai-knowledge-base v2–v4 的五项点状能力，2026-12-12）**：
  - **预算用量预警**（P1-1）：`quota.maybe_warn` 接入 `accrue` 记账链——用量越 `warn_ratio: 0.8` / `critical_ratio: 0.95` 两档（`quotas.yaml` 预留锚点首次接线）触发站内信通知全部 tenant_admin + 哈希链审计（`QUOTA/quota.warn`），每租户每档每月最多一条（Valkey SETNX 当月锁），fail-open；另修复存量缺陷 `period_used`/`agent_period_used` 缺 `await`（redis.asyncio 客户端同步调用致实时读数恒 0——`check_budget` 只剩预估项在拒新）
  - **RSS 订阅采集通道**（P1-2）：collection 第三通道 `rss_import`（trust=0.5）——`modules/collection/rss.py`（标准库 XML 解析 RSS2.0/Atom，零新依赖；DOCTYPE/实体子集剥离防 XXE；httpx `trust_env=False` 出网，域名须登记 Smokescreen ACL）；编排 = 三段短事务（事务外出网）；调度 `scheduler/rss_jobs.py` 每日 08:30 + 手动 `POST /ai/collection/fetch-rss`；落池继承同源同题幂等 / confidence / maker-checker
  - **采集条目注入初筛**（P1-3）：`modules/collection/guard.py` 中英注入模式正则初筛（零 token 成本）——命中即把行级 `taint` 提到 3（对齐 run 级 TAINT_CAP 压 AUTO_WRITE），污点模型的入口增强
  - **对外只读 MCP Server**（P2-4，W3 T39 预留表落库）：`sys_oauth_client` + `mcp_call_log`（迁移 `a3b5c7d9e1f3`）；网关 `api/mcp_gateway.py` 挂 `/api/v1/mcp-server/mcp`（Streamable HTTP；`NOVA_MCP_SERVER_ENABLED` 默认关）——kb_search/kb_get/kb_stats 三只读工具（scope 闭集 `kb.read`、`data_class_max=2`、限速、逐调用留痕）；client 签发/吊销 `/api/v1/mcp-server/clients`；OAuth 2.1 全量与 crm.* scope 留 W3
  - **外部渠道分发**（P2-5）：`modules/distribution`（webhook HMAC 签名 / 飞书 / Telegram 三发布器抽象）+ `scheduler/distribution_jobs.py` 周 AI 用量摘要（llm_calls 真实聚合，周一 09:05）+ 配额预警外推接线；`NOVA_DISTRIB_*` 默认关，生产启用须先登记 egress ACL
- **设计系统全量落地**（ADR-053）：19 个原子组件 + `components/ui/index.ts` 唯一入口；55 条路由调色板→语义 token（62 文件 856 处）；新增 `check_ui_atoms.py` 机检（禁裸原子标签与中性/品牌色阶），接入 `make static-checks`
- **双端页面能力矩阵**（ADR-055）：`docs/build/page_parity.yaml` + `check_page_parity.py` 六段断言（路由闭合/屏存在/可达性闭包/豁免有据/无孤儿屏/**动作缺口逐条定级**）；补齐 mobile P39「出处与失效」屏，**缺口 0 屏**；动作缺口从 8 组收敛到 **1 组**——mobile 已补 `/approvals/done`（已办只读）、`/leads/:id/status`（转培育/标记无效）、`/leads/:id/delete`（软删进回收站）、`/ai/memory/keys` 与键级熔断、`/ai/skills/registry` 只读查看、`/bid/templates`（P34 模板）与 `/bid/tendering`（P33 招标信息）只读 Tab；唯一剩余 `/security/keys` 属平台运营（`require_platform_admin`，实测租户管理员 403），按 `platform_ops` 登记
- **Maestro 五链路实跑通过**：5 条 yaml 在 Android 模拟器 **5 passed / 0 failed（38 步）**（Maestro CLI 2.13.0，镜像下载 + `sha256` 校验）；修复合规缺陷：`inbox` 断言错屏（`inbox-summary` 在工作台）→ 新增 `inbox-screen`、`leads` 断言与 Tab 同值 → `leads-screen`、emoji 文本点入口不被 Maestro 匹配 → 新增 `workbench-ai-capture` / `shortcut-*` testID、冷启动补 `NovaCRM` 等待
- **本地真模型 golden**：`llama-server` + `Qwen3-8B-Q4_K_M` 于 `172.30.0.1:8088` 跑通 `make golden`——字段抽取准确率 **0.93（53/57）**，验收线 0.8 PASS，含 1 例幻觉拦截
- **runner 转默认可执行门禁**（阶段 3.6）：`make runner-default-gate` 把「shadow ≥200 样本 / worse ≤15% / G4 verdict=pass / 平台 `value='on'`」四项硬条件做成机检，任一不满足 exit 1——转默认不再靠人读报告（G4 的 7 天滚动指标属运行期累积，当前实测为拒绝，属设计预期）
- **共享逻辑目录化**（阶段 4.2）：`packages/shared/src/ws/`（`frames.ts` 帧协议 + `session.ts` 的 `WsSession`/`EventDeduper` + 统一出口）与 `packages/shared/src/ai-ui/index.ts`，双端只留渲染；重构后 web-check 与 mobile jest / Metro bundle 全绿
- **视觉基线全站入库**（阶段 0.3）：`playwright:v1.65.2-noble` + `fonts-noto-cjk` 容器内生成 55 条需登录路由基线（+ 登录页共 56 张）；CI 的 `web-e2e` 切同一镜像并打开 `NOVA_VISUAL_ALL=1`，生成与对比同镜像，字体光栅化不再跨环境漂移
- **Runner 治理上下文与三态开关**（ADR-054）：`GatewayCallContext` 透传 12 个治理参数（此前 `response_json` 写死 False、密级/截断/服务约束全丢）；`run_skill` 支持 off/shadow/on；新增 `ai_runner_shadow_pair` 影子对比表（只存指针与差异）
- **前端门禁**：`make web-check`（tsc + vitest + build，CI web job 同为一条命令）+ `make gate-all`；文件大小棘轮扩到 `apps/*/src`
- **依赖登记补齐 npm 面**：`registry.yaml` 新增 `node_packages`，`check_manifest.check_node` 差集断言（48 项直接依赖）；对账记录见 `docs/build/NPM_DEPENDENCY_AUDIT.md`
- **视觉基线基建**：确定性 mock + `page.clock` 冻结时间 + 容器内重录 workflow（`playwright:v1.65.2-noble` + `fonts-noto-cjk`）

### Fixed

- `infra/quota.reconcile()` 聚合补齐 `kind='business'` 过滤——此前 eval/judge/ingest 的成本每 5 分钟被算进租户额度，与实时累加口径不一致
- **runner 三态开关读不到 `shadow`**：api/worker 启动时注入的是布尔版 `is_flag_on`，`sys_feature_flag.value` 列的 `off/shadow/on` 从未被读取，三态被压平（shadow 只能靠环境变量），且平台默认开后租户无法回退——新增 `is_flag_value`（租户行 > 平台行 > 环境变量，`value` 优先）并改为注入；`ff_runner_pydantic` 补登记进 `I0_FLAG_KEYS`，`/flags/set` 支持写 `value`
- 模型出口**白名单机检**：`check_architecture.py` 新增第 5 条断言——白名单（网关自身/`infra/model_call`/`ai/runners`/`scripts`/保留 legacy 的 `copilot` 与 `docparse`）外出现 `chat_completion` / `stream_chat_completion` 直调即红
- **Maestro 五链路流程缺陷**：`inbox` 断言挂在工作台卡片（切 Tab 后必崩）、`leads` 断言与 Tab 标签同值（等于无断言）、三条流程 `clearState` 后未等登录页渲染；已分别改为 `inbox-screen`/`leads-screen` 断言与 `NovaCRM` 等待，并在 Android 模拟器以 adb + uiautomator 实跑 10 条断言全 PASS
- 设计 token 在生产构建中丢失（`:root` 自定义属性被构建链丢弃）——改为 `@theme` 直接声明，Playwright 读 `getComputedStyle` 断言实际颜色
- 文字按钮「蓝底蓝字不可见」（`<Button className="text-primary">` 落在 primary 变体上）：新增 `link` 变体，全站同类 14 处修正，浏览器复验对比度 5.3:1

- **RN 设计 token 与组件层**（阶段 4.3/4.5）：`tokens.json` 为唯一事实源，RN 侧 1224 处裸 hex 收敛为 token（1023 处迁移 + 201 处登记为业务标签色）；新增 `apps/mobile/src/components/ui`（Card/Button/Notice/EmptyState/Badge），`check_tokens.py` 双向校验并禁止未登记色值
- **双端 WS 内核与 ai-ui 逻辑同源**（阶段 4.2）：`ws-session.ts`（`WsSession`/`EventDeduper`）收敛四处重连实现；`ai-ui.ts` 下沉 `AI_BADGE_TEXT`、`formatCitationQuote`（截断统一 60，修正 web/mobile 60 vs 50 不一致）、`formatCitationSource`、`formatScore`、`formatPercent`、`normalizeDegradeReason`、`formatUndoDeadline`；`check_component_parity` 新增两条断言防回流
- **mobile 共享表单 schema**（阶段 4.4）：RN 侧 `safeParse` 生效；修通 Metro 对 zod v4 ESM 的转译（babel 插件 + transformIgnorePatterns + 子路径映射），`make mobile-bundle` 实证产物 2.18MB

### In progress

- RHF+Zod 表单收口：Login / Register / AiCapture 已切 RHF；LeadImport 按形态定案为「逐行 schema 校验」（非 RHF 场景）；mobile 侧 Login / LeadImport 已接共享 schema（Register 在 mobile 无独立表单，P47 引导至 web）
- RN 组件层已铺开：26/34 屏接入 `EmptyState`，局部空态样式清零（`check_ui_atoms` 新增 RN 段机检）
- Maestro 五链路已写就（`tools/ci/maestro-ios-*.yaml` + `make mobile-e2e`），待 macOS 模拟器 + 演示种子账号执行
- Runner 转默认：24/26 文件已迁到 `run_skill`（流式 copilot 与同步 docparse 按 ADR-054 保留 legacy，白名单机检兜底），G2 成对对比 + canary 待运行证据

## [0.1.0] - 2026-12-10

首个公开里程碑：I0–I8 迭代主体落地，业务主线「线索 → 立项 → 投标 → 合同 → 回款」可在本地演示闭合。

### Added

- **AI 治理地基**：M0 主 Agent + 9 个子 Agent 的 hub-and-spoke 编制；Plan/确认/撤销三段式；低风险写操作自动执行、中高风险人确认
- **权限与隔离**：权限四源交集（执行人 ∩ Agent 能力 ∩ Skill 白名单 ∩ 全局禁列）+ 密级/污点两闸；多租户 RLS、集团/子公司/事业部多级组织与跨租户审批
- **Agentic RAG**：五类知识源 + 混合检索（pgvector 向量 + pg_jieba 全文 + 权限过滤）+ 重排 + 出处引用
- **评测门禁平台**：红线对抗集（越权/提示注入/上下文边界）+ Skill golden set + LLM judge 校准，G1–G4 阻断发布
- **双端 1:1**：React 19 SPA 与 React Native 0.88 共享 TS 逻辑层（WS / ai-ui / 表单 schema）
- **观测三层**：业务记账层 + Langfuse trace 层 + OTel 基础设施层，`trace_id` 三处同值
- **文档资产**：11 份设计文档（PRD / TECH / AI 总纲 + 五份 AI 专项 / 安全 / 运营）与 `docs/build/` 施工图、契约、追溯、ADR

### Changed

- iOS 补齐原生工程，改为云端 macOS（Xcode 16）构建 + 模拟器「登录→工作台」Maestro E2E，产物 `ios-e2e-artifacts`
- CI 加固：pnpm workspace 统一、uv 生成 base/dev/heavy 三份锁、deps-check 依赖自检、静默 except 与文件大小棘轮
- 文档与实现偏差处置：能力未到位的条目在 README / `TECH_DESIGN.md §1.2` 显式标注「接入中」

### Security

- 安全基线 SG1–SG23 加固：P0 台账、下载 ticket、内部服务认证、写限流、导出闸、step-up、容器加固
- 审计哈希链覆盖写路径；gitleaks / Trivy / SBOM 纳入 CI（报告制，非阻断）

### Notes

- 本地演示凭据（`demo@nova.cn`）仅用于开发档种子数据，生产环境须替换并从密钥管理注入。
- 依赖版本由 `make gen-locks` 与 pnpm 锁统一管理，不按单包机器人 PR 升级。
