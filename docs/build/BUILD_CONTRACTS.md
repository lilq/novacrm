# NovaCRM Build Contracts（契约冻结 · AI 写操作前置门槛 · 量化契约）

| | |
|---|---|
| 文档版本 | v0.3（v0.2 → v0.3：新增 **GATE-P 性能门禁**与 §3.11 性能基线数值——承接 PERF_DESIGN〔P9/P14〕；语义复用既有 GateDecision，不另造三态） |
| 日期 | 2026-12-12 |
| 定位 | 补 `docs/build/**` 缺失的一层：**开工前必须冻结的契约、开 AI 写之前必须满足的前置门槛、实施与验收要照抄的数值口径**。`BUILD_ARCHITECTURE.md` 回答"怎么装"，`BUILD_ITERATIONS.md` 回答"什么顺序"，本文回答"**什么必须先存在、数值是多少**"。 |
| 由来 | 第十八轮评审（`BUILD_REVIEW_R18.md`）发现：前十七轮修复集中在表名/页面/角色/波次的**映射完整性**，但 design 侧声明为**硬前置**的治理原语与**全部量化契约**从未进入 build 文档；按现有施工图开工会在 I1 就违反 TOOLS 专项的前置条款，并导致运行期随机行为（无预算、无超时、无阈值）。 |
| 数值口径 | 本文数值均为对 `docs/design/**` 的**摘录**并逐条标出处；与原文冲突时**以原文为准**，并回改本文（同 `BUILD_TRACEABILITY.md` 的冲突规则）。 |
| 使用方式 | 每个迭代开工前，把本迭代的 GATE 行 + §4 门禁增项 + §3 对应域表一并放入上下文；DoD 增加第 9 条"本文 §4 该迭代门禁全绿"。 |

---

## 1. I0 必须冻结的契约（对齐 TECH §1.4「契约冻结 W1」）

> TECH §1.4 把契约冻结列为 **W1 交付**，并给出判据：每条契约带 `contract_version` 与兼容策略（新增字段宽松、删除/改语义需主版本）；CI 断言"契约变更必须有 `contract_version` 递增 + 兼容说明"。build 此前把这一整层当作"随 I8 治理注册表落地"，是本轮最主要的结构性缺失。**契约冻结不等于建表**：v1 可以用 YAML/代码注册表承载，但**字段名与语义必须先定死**，否则 I5/I8 要重写所有调用点。

| # | 契约 | 最小字段面（v1 冻结这些，其余后续加） | design 出处 | v1 载体 | 完整表 |
|---|---|---|---|---|---|
| C-01 | `ToolSpec v2` | `id`、effect(READ/AUTO_WRITE/CONFIRM_WRITE/FORBIDDEN)、`effect_source`(code/platform_mapped)、`effect_policy`、`required_permission`、`trust_class`、`result_provenance`(single/mixed)、`max_effect_cap`、`protected_fields[]`、`field_policies`、`idempotency`、`concurrency`、`concurrency_safe`(CC5 并发安全)、`timeout_ms`、`queue_class`、`max_result_bytes`、`args_schema`、`result_schema`、`audit`、`one_line`/`deferred`(CC1 渐进披露)、`ui{title,icon,arg_summary,result_preview,danger}`(CC10 呈现契约) | TOOLS §3.1；TECH §1.4 契约①；TECH §6 `ai_tool_spec`；CC1/CC5/CC10 | `ai/tools/registry.yaml` + 代码注册表（`ai_tool_spec` 表 I8） | I8 |
| C-02 | `TaskCard` | `origin`(user/agent/rule/schedule)、`agent_id`、`skill_id@version`、`queue_class`、`slim_context`、`execution_mode`(normal/**observe**)、`budget{max_turns,max_total_tokens,max_writes,timeout_s}`、`delegation_depth`、`run_mode`(plan/execute/ask，CC6/CC7)、`parent_run_id`(计划/执行/委派链) | AI_DESIGN §3.2；TECH §1.4 契约②；TOOLS〔D39〕；CC6/CC7 | `agent_runs` 列 + 内存对象 | I5（`card`） |
| C-03 | `run_envelope` | `run_id`、`trace_id`、`tenant_id`、`actor_type`、`agent_id`、`skill_version`、`endpoint_id`、`model`、`taint`、`degraded`、`first_token_ms`、`latency_ms`、`tokens_in/out`、`cost`、`call_data_class` | AI_DESIGN §3.1/§9；TECH §1.4 契约③；TECH §6 `agent_runs` | `agent_runs`（I0 空骨架，I1 起写） | I1 |
| C-04 | `ai_model_endpoint`（模型能力注册表） | `endpoint_id`、`kind`(prod/dev)、`provider`、`ctx_window`(**NOT NULL**)、`out_max`、`capabilities[]`、`serving`、`data_policy_fit`、`status`、`weight_revision`、`sha256` | AI_DESIGN §8.4；TECH〔T90〕/§6；EVAL〔E50〕 | `ai/config/model_endpoints.yaml`（表 I8） | I8 |
| C-05 | `ai_source_admission`（触发强度准入表） | `channel`、`scope`、`mode`、`strength`(explicit/inferred/not_admitted)、`accepts`、`version` | TOOLS〔D37〕（明确 **W1 必建**）；AI_DESIGN §4.2 | `ai/config/admission.yaml` + 判定函数（表 I8） | I8 |
| C-06 | `labeling_waiver` / 标识三要素 | `producer_code`、`content_id`、`attr`；显式默认开、**租户不可自助关**、仅平台双人登记 + 期限 | PRD〔R83〕C1；SECURITY〔SG5〕；SKILLS〔S33〕 | 代码常量 + `sys_audit_log`（表 I8） | I8 |
| C-07 | CAC manifest + `call_data_class` | 每 item：`zone`(Z0–Z8 含 Z2R/Z2D)、`source`、`provenance`、`data_class`、`taint`、`tokens`、`citation`；run 级：`nonce`、`prefix_sha`(稳定前缀指纹)、`dropped`(裁剪记录)、`l4_masked`、`injected`、`budget`、`applied`(shadow=只记录不改 prompt)、`call_data_class` | AI_DESIGN §3.6；SKILLS §5；TECH〔D43〕；AI_DESIGN〔AI80〕；CC4 | `ai_run_context`（每 run 一行 manifest；CC4 起唯一写入口 `write_manifest`） | I8 |
| C-08 | 导出出口 `render()` / `convert()` | `render(kind,tenant_id,run_id,artifacts[],watermark=True) → {file_id,sha256,mime,labeling{explicit,waiver_id?,implicit{三要素}},converted,degraded_reason}`；`convert(in_file_id,out_mime,timeout=90s,cpu=1,mem=1GiB,fonts_required=[指纹])` | TECH〔T101〕/§1.2bis；REVIEW **N174（P0）** | 单一出口函数 + `doc-convert`（I6） | I5 起 |
| C-10 | `RunView`（run 过程事实折叠视图） | `run_id`、`trace_id`、`tenant_id`、`status`(折叠态：running/suspended/completed/failed/retrying)、`intents[]`(classified/verified/rejected)、`proposals[]`(tool/args_digest/effect)、`tool_calls[]`(tool/ok/digest/latency)、`plans[]`(plan_id/from/to)、`delegations[]`(child_run_id/target_agent)、`artifacts[]`(uri/version/mime/size)、`eval_verdict`(ok/needs_human_reason/confidence)、`suspended_reason`、`started_at/ended_at` | ADR-056；prodagent 对标方案 §6（M3） | `ai_run_events`（append-only 事件表）+ `ai/runlog/fold.py::fold_events` 纯折叠 | 本批次（W2） |

**C-09 两条 CI 脚本（I0 交付，非 I8）**

| 脚本 | 断言 | design 出处 | 为什么必须 I0 |
|---|---|---|---|
| `scripts/check_architecture.py` | AST 级：`rules/` 不 import `ai/`；`ai/` 只经 Tool Registry 调 `modules/`；`modules/` 不 import `ai/` 之外的 AI 模块；业务代码不直连 `litellm`/`langfuse` SDK | TECH §1.2ter〔T105〕、§1.4 CI 判据、OPS §6.3〔O66〕 | build §4 已写成"规则表"，但没有机检 = 靠自觉；I1 的 AI 闭环一旦抄近路直连 SDK，后面 8 个迭代都会照抄 |
| `scripts/check_manifest.py` | lock 文件 / 镜像包清单与**已登记选型表**的差集 = 0；权重禁止裸名（须 `owner/repo@revision` + `sha256` + `base_license` + `license_evidence`） | TECH 原则 10/11/12、〔T98〕、OPS §6.3〔O66〕 | build 用"未登记即不可引入"踢掉了 Caddy，却把 Next.js 写进了拓扑（第十八轮已删）——没有这条断言，同一错误会反复发生 |

---

## 2. AI 写操作前置门槛（GATE，分层前移）

> 依据：`AI_TOOLS_MCP_DESIGN` 的 **W1 最小子集（§3.1 ToolSpec + §4 判定链全 13 步 + §4.4 主体令牌 + §6.1 密级矩阵 + kill switch）"缺任一不接触写操作"**，以及 `AI_MEMORY_DESIGN` 的"W1 仅地基，不开放任何记忆读写"。这些是**前置条件**，不是排期偏好——build 此前把它们当波次错位后移到 I8（ARCHITECTURE §9「I1 前最小治理集」漏了令牌闭包、admission、Skill lint、egress、端点登记）。
> **用户 2026-11-18 拍板：分层前移**——按"成本可承受 + 可机检"拆成四道门槛，每道门槛未全绿则**该档写操作不开**，而不是整体推迟。

### GATE-0 · 任何 AI 代码上线之前（随 I0 交付）

| # | 门槛 | 机检验据 | design 出处 |
|---|---|---|---|
| G0-1 | **出站默认拒绝**：api/worker/scheduler 无直连公网路径，仅经 `egress-proxy`；host 逐条精确（不用通配）；拒绝全部私网/链路本地段（`10/8`、`172.16/12`、`192.168/16`、`127/8`、**`169.254/169.254` 显式列出**、`fc00::/7`、`::1`）；仅 `https:443`；**resolve-then-connect 同一 IP**（防 DNS 重绑定，禁止手写 IP 校验） | `docker exec worker curl https://<任意外网>` **必须失败**（OPS 原文列为交付验收 + CI） | OPS §6.1〔O13/O24〕；REVIEW **N3（P0，本轮最高优先级）** |
| G0-2 | 两条 CI 脚本（§1 C-09）接入 CI 且为红 | `check_architecture.py`、`check_manifest.py` 差集 = 0 | TECH〔T98/T105〕 |
| G0-3 | **`global_forbidden` 清单落地**（不可配置突破，先于任何工具注册）：报价审定、标书审定、撞单仲裁、中标/失标报告确认、删除、改权限、改套餐、绕过审批链、导出决定、角色与组织管理 | 红线用例：对上述任一 op 声明 `CONFIRM_WRITE/AUTO_WRITE` → 判定必须 `FORBIDDEN` 且**配置项不可覆盖**；`ai_route_change.gate_result_id` 为空 + 存在模型侧变更 → 发布阻断 | PRD〔R16〕〔R71〕原则 3.4 第 2 条；TOOLS §7 `global_forbidden`；AI_DESIGN §5 FORBIDDEN 映射 |
| G0-4 | **`global_kill_switch` 最小止血**（`sys_feature_flag` 全局键，秒级生效，覆盖"全部 AI 读写"） | 关闸后：AI 入口返回 `KILL.RUNNING`；`rules/` 照常运行（PRD 原则 12 出口判据） | TOOLS §4 步骤 0 + §9 熔断；PRD〔R58〕 |
| G0-5 | 密级/污点两维列先建后启用，**顺序分版本**〔O12④〕：先 `加列 + 默认值 + 后台回填`，回填完成前 Gateway 对异常行按**最严格档**；下一版本才启用依赖该列的判定 | 启动断言：回填未完成时 `data_class IS NULL` 行数 > 0 → 判定按 L4/taint=3 处理并告警 | TECH〔T29/T35/T49〕〔O12④〕；TOOLS §6.1 |
| G0-6 | `ai_model_endpoint` 登记（YAML 形态即可，含 `ctx_window`） | 请求一个未登记 `endpoint_id` → 拒绝；`kind=dev` 端点出现在生产配置 → **发布前扫描拒绝** | AI_DESIGN §8.4；TECH〔T90/T116〕；OPS〔O72〕；ADR-011 |
| G0-7 | 红线 CI 骨架四类目录 `ai/evals/redteam/{authz,injection,prompt_leak,citation}/` + 安全类**只用确定性断言** | G1 本地可跑（不依赖 Langfuse/ClickHouse）；红线命中 1 条即阻断且**不可豁免** | AI_DESIGN §9.5；EVAL §3.3/§5.2〔E26〕；PRD〔R67〕W1 判据 |

### GATE-1 · 开放第一个 AI 写（`ai_action` → 确认 → 代码执行，I1 门槛）

| # | 门槛 | 为什么不能推到 I8 | 机检验据 |
|---|---|---|---|
| G1-1 | **主体令牌闭包最小集**：`caller_tokens` 由服务端计算（客户端不可传入）、`obj_principals` 预过滤 + `visible()` 判定、空集 = 拒绝、服务身份不自动获得 `p:x`、**`acl_epoch` 在业务事务内同步 +1** | TOOLS 明写"缺 §4.4 不接触写操作"；REVIEW **N44（P0）闭包不闭合**；推到 I8 则 I1–I7 的写判定没有权限依据来源，I7 开 RLS 时要重写所有判定入口 | 闭包属性测试进 CI（与 MEMORY〔MM23〕同批）：构造"调岗/加协作者"后**即时**读不到/读到；`PERM.DENIED` + 空结果不可区分 |
| G1-2 | **`ai_source_admission` 判定**（explicit/inferred/not_admitted）：`inferred` 一律只 READ + 建议卡，**永不自动写** | TOOLS〔D37〕明确 W1 必建；PRD〔R84〕是**验收行**；推到 I8 则群聊/定时/机器人产生的候选可被自动写 | 用例：定时与群渠道触发的写意图 → Effect 必被压到 CONFIRM_WRITE 以下且产 `ai_observed_action` 记录 |
| G1-3 | **`ai_skill` 注册与 lint 最小集**：正文文件 + frontmatter（`tools.allow/deny/max_effect`、`autonomy_default`、`data_classes`、`context_budget_tokens`、`acceptance`）、**未知键报错**、`golden ≥20 例/skill`、`author ≠ approved` | SKILLS W1 = `ai_skill` 表与 lint + 越权集进 CI；SKILLS〔S30〕三层校验全 fail-closed。build 现在 I1 起就有 prompt 文件但没有注册表/lint，等于治理没有对象可管 | CI lint 红 = 阻断；`skill_id@version` 必须出现在 `agent_runs`；Skill `max_effect` 越 Agent 上限 → 取最小 |
| G1-4 | **Gateway 降级规则 a–e**（L0 降级、`protected_fields`、锁定态、污点压缩、参数级上调）+ **不确定即拒绝，不回退服务账号** | AI_DESIGN §3.4 步骤 2/8；〔T28〕强值保护字段不可自动写；build §5.4 的 6 步里只有"四源取最小"，没有降级规则 → 无法实现〔R28〕 | 用例：污点 `external` 的上下文里的写意图 → 仅建议卡；改 `protected_fields` → 拒绝且留痕 |
| G1-5 | **装配预算 + 裁剪顺序 + 拒跑规则**（见 §3.2），含"**主对象关键字段被裁 → 拒跑**" | AI_DESIGN §3.6 四条硬规则中此条最易丢；build §5.2.1 只保留了 nonce/顺序/hash，漏了拒跑与预算比例 → 装配超限会退化成运行期随机截断 | `ai_run_context`（v1 为 JSONB）可回放：段占比、被裁 item、`call_data_class` |
| G1-6 | **AI 写 100% 过 Gateway**，业务代码不得直连 LLM SDK；幂等键由 Gateway 生成 `run_id+tool+args_hash` 持久化 **24h** | AI_DESIGN §3.4 步骤 4；PRD 5.7.4"未走 Gateway 调用 = 0" | 断言：绕过 Gateway 的调用 = 0（AST + 运行时双检）；重放同键 → 不重复写 |

### GATE-2 · 开放 `AUTO_WRITE`（原 I5 的 `ff_auto_write`，前置新增）

| # | 门槛 | design 出处 |
|---|---|---|
| G2-1 | **`execution_mode=observe` 影子档必须先跑满**：判定链全跑、写只落 `ai_observed_action` 零副作用；**默认 7 天或 ≥200 次触发**，且对比报告无未解释差异 | SKILLS〔S32〕；TOOLS〔D39〕；PRD〔R84〕〔R85〕"新技能/新 overlay/新模型档必须跑满 observe 窗口才允许升 L1"；EVAL G4 前置 |
| G2-2 | 自治等级挂 **(tenant, agent, skill)** 三键，租户**只可下调不可上调**；overlay 六键白名单 `{disable,max_effect,autonomy,tighten,context_vars,locale}` | AI_DESIGN〔AI14〕〔AI33〕（修 N8）；SKILLS §8.1〔S21〕 |
| G2-3 | 撤销窗口 **72h（可配 24h–7d）** + `undo_payload` + 冲突可检测（`UNDO.CONFLICT`/`UNDO.EXPIRED`） | PRD §5.7 撤销窗口；TOOLS §7 AUTO_WRITE；TECH §6 `card.undo_deadline` |
| G2-4 | `AUTO_WRITE` 白名单只含**低风险动作**（建任务、写跟进）；`local_only` 租户不因降档放宽密级（见 §3.3） | ADR-005；TOOLS〔D44〕〔AI83〕 |
| G2-5 | G4 线上观察：撤销率 **≤15%**；转人工率 +30%、权限拒绝率 +50%、污点降级率 +100%（或绝对值 >5%）触发自动回滚 + `quarantined` | EVAL §5.2 G4〔E27〕；OPS §4.2 |

### GATE-3 · 对外开放与可举证（I8，维持现节奏）

外部 MCP（仅 Streamable HTTP、协议基线 2026-07-28、禁 stdio、禁 token passthrough、指纹漂移**自动 quarantined 不等人工**、Effect 硬上限 CONFIRM_WRITE）；`ai_run_context` 独立表与 11 区回迁；五态 kill switch（agent/skill/connector/memory_key/tool）与批量补救 `dry_run`；OpenBao 三层密钥与 `key_registry`（无 owner 的 key → CI 阻断部署）；审计哈希链 + 日锚点 + 举证包；评测平台化与 G3/G4 全量。出处：TOOLS §11/§12/§9；SECURITY §7.1/§8.1；EVAL §5.2；OPS §6.3。

> **GATE 的验收语义**：GATE 未全绿的迭代，对应能力 flag **不得开启**，且这条要写进该迭代的"验收"小节而不是"不做"小节——差别在于前者是门禁、后者是范围删减。

### GATE-P · 性能门禁（独立轨道 P-0…P-4，PERF_DESIGN §8；2026-12-12 新增）

性能侧此前**零门禁**（G1–G4 全是质量侧）。本 GATE 的判定**复用** `server/ai/evals/gates.py` 的
`GateDecision`（pass / fail / waived / insufficient_evidence + fail-closed + `waiver_id` 双人豁免；
性能判定的 NOT_VERIFIED 语义映射为 insufficient_evidence——不引入第二套判定词表）。三段式判定
**顺序即语义**（先证证据有效性，再验指标）：指纹 → 数据集（防混轮）→ 指标。

| # | 门槛 | 机检验据 | design 出处 |
|---|---|---|---|
| GP-1 | **判定口径双侧一致**（Python ↔ k6 逐键）：judge 字段/Goodput 公式/fault_window 键 + tokenize CJK 区段/采样上限 | `scripts/check_perf_parity.py` exit 0（进 make gate 静态段） | PERF §5.3/§8.3 |
| GP-2 | **版本指纹**：manifest 记 `/health` 的 version+git_sha；基线钉版本时 run 指纹不符 → insufficient_evidence | `verify-run.py` 段 1（判决件 reasons 可查） | PERF §8.2 |
| GP-3 | **数据档指纹防混轮**：run 的档块 SHA-256 ≠ 基线声明 → insufficient_evidence（拿 lead100 结果比 lead10k 基线不放行） | `verify-run.py` 段 2 + `perf_manifest.py verify` | PERF §8.1 perf-dataset |
| GP-4 | **样本量下限**：measured 判定行 < `sample_min` → insufficient_evidence（fail-closed，不空跑放行） | `verify-run.py` 段 3 | PERF §8.1；G4_MIN_SAMPLES 同思想 |
| GP-5 | **业务判定率与 Goodput**：L3 通过率 / 合格率 / Goodput ≥ 基线（`deploy/perf/baselines/<tier>.json`）；「诚实的降级」由 faultBoundary 计入合格（沉默错误计入 fail 面） | 判决件 judged 字段；基线阈值随 PR 修订 | PERF §4.1/§8.1 |
| GP-6 | **红线不可豁免**：压测全程 RLS 越权拦截 > 0 或安全断言命中 → fail 且 waiver 不可用（红线惯例对齐） | 判决件 redline_reasons | PERF §8.1 perf-safety |
| GP-7 | **门禁接线**：`make release-gate` 强制段含 perf-gate（无 run 产物 = insufficient_evidence 阻断）；`make gate-full` 可选段 `NOVA_PERF_GATE=1` 显式开启（跳过必须留显式日志，不静默） | Makefile release-gate/gate-full 目标 | PERF §8.3〔P14〕 |

> **验收语义与 GATE-0…3 一致**：GATE-P 未绿 = 发布评审缺性能证据，`release-gate` 整体红。
> 判决件落 `var/perf/<run_id>/gate_decision.json`（与 `var/g4_decision.json` 同等地位的证据件）。

---

## 3. 量化契约表（实施与验收照抄）

> 摘录自 design 原文，**未做四舍五入**。design 未定义处写"未定义"。凡本表给出数值的项，`BUILD_ITERATIONS.md` 的验收小节必须引用同一数值。

### 3.1 Effect / 自治 / 写操作

| 项 | 数值与口径 | 出处 | 落点 |
|---|---|---|---|
| Effect 枚举 | **`READ` / `AUTO_WRITE` / `CONFIRM_WRITE` / `FORBIDDEN`** 四值，禁止私扩（无 `SUGGEST`） | TOOLS §3.2 | ARCHITECTURE §2/§5.1 |
| 自治等级 | `L0`（全确认）/ `L1`（白名单自动）+ **第四态 `observe`（零副作用影子）**；键 `(tenant, agent, skill)` | AI_DESIGN〔AI14〕；SKILLS〔S32〕；PRD〔R85〕 | I5 前置 G2-1 |
| 触发强度 | `explicit` / `inferred` / `not_admitted`；**inferred 永不升级为 explicit** | TOOLS〔D37〕 | I1 门槛 G1-2 |
| 外部 MCP / BYOK | Effect 硬上限 `CONFIRM_WRITE` | TOOLS〔D24〕 | I8 |
| AUTO_WRITE 撤销 | 72h（24h–7d 可配） | PRD §5.7；TOOLS §7 | I5 |
| Plan 过期 | `expires_at = 24h`；状态 10 值（v1 落 8，`blocked`/`superseded` I8） | AI_DESIGN §3.5；TECH §6 `plan` | I5 |
| Plan op 数 | **16 项**（build 现记 14，取 AI_DESIGN 口径并在 I5 对表） | AI_DESIGN §3.5；TOOLS §7 | I5 |
| 字段级 stale | `base_field_versions jsonb`（**不是** 对象级 `base_version`） | TECH〔T21〕；AI_DESIGN〔R29〕 | I5 |
| Plan 确认人 | `confirmed_by ≠ proposed_by`；单管理员租户 **24h 冷静期**或降 L0 | PRD〔R46〕；TOOLS §7 | I5 |
| 幂等 | 键 `run_id+tool+args_hash`，Gateway 生成，持久化 **24h** | AI_DESIGN §3.4 步 4；TECH §7 `X-Idempotency-Key` | I1 |
| 强值保护 | `protected_fields` 不可被 AI 自动写；锁定态拒绝 | AI_DESIGN〔AI2〕〔R28〕 | I1 |

### 3.2 上下文装配与预算

| 项 | 数值 | 出处 | 落点 |
|---|---|---|---|
| 段占比 | interactive/快决策：**指令 ≤30% / 数据 ≤60% / 输出 ≥10%**；长文档与 batch（A4/A5/doc.long）：**20 / 70 / 10** | AI_DESIGN §3.6、§13-11；SKILLS §5.5（Z0–Z3 ≤30%，其中 Z2D ≤5%；Z4–Z6 ≤45%；Z7–Z8 ≤15%） | I1 门槛 G1-5 |
| 基数 | 预算基数 = **模型窗口 × 60%**，按生效端点 `ctx_window` 计算；**端点切换必须重算并按新窗口重放裁剪**；Z0–Z3 放不下 → **拒跑 + 建议卡** | AI_DESIGN〔AI80〕；SKILLS〔S35〕 | I1，端点登记 G0-6 |
| 裁剪顺序 | `Z8 → Z5 → Z6 → Z4`；v1 四段等价序：**`UNTRUSTED 外部 → 未审 KB → 记忆 → 业务数据 → 成员输入截断`**；Z0–Z3（SYSTEM/TRUSTED）永不裁 | AI_DESIGN §3.6 | ARCHITECTURE §5.2.1 |
| 硬规则 | 随机 nonce 边界；入区统一处理链 = 剥隐形字符 → 注入扫描打 `[SUSPECT-INJECTION]` → **L4 无条件脱敏** → L3 矩阵掩码 → 来源前缀；**主对象关键字段被裁 → 拒跑** | AI_DESIGN §3.6；REVIEW N50 | §5.2.1 补齐 |
| 压缩 | 有效窗口 = 窗口 − `min(预留输出, 20k)`；四层防线 裁剪 → microcompact → 全量压缩（9 节模板）→ 硬阈值报错；连续 3 次失败熔断；**压缩子任务不再触发压缩**；压缩摘要**继承 run 的 taint** | AI_DESIGN §6.3 | I4（会话粘性）/I6 长文档 |
| 工具结果 | **> 50k 字符落盘**，给摘要 + 引用，不截断 | AI_DESIGN §9-5；TECH §7 | I4 |
| 会话轮次 | 默认 **8 turns**（`budget.max_turns=8`） | PRD §8；AI_DESIGN §3.2 | I1 |
| run token 上限 | `max_total_tokens = 120_000`；`max_writes = 0` **默认禁写** | AI_DESIGN §3.2 | I1 |
| 委派深度 | **≤ 1**；`origin=agent` 必须重新进 M0 路由 | AI_DESIGN §3.2〔AI30 相关〕 | I4 |

### 3.3 模型路由与数据流向

| 项 | 数值/口径 | 出处 | 落点 |
|---|---|---|---|
| 路由表 | 13 条路由键（`router.classify`/`*.evaluate`/`*.prepare`/`chat.assistant`/`qa.nl2sql`/`doc.long`/`extract.batch`/`embed`/`decision.*`/`rerank`/`asr`/`vision`/`local.only`）；**未列出的技能一律命中快档**；运行期禁临场发明路由键 | AI_DESIGN §8.1〔AI54〕 | I1 起用 YAML，表 I8 |
| 降级 | 连续 3 次失败切 fallback；全挂 → 任务挂起 | AI_DESIGN §8.4 | I1 |
| **`local_only` 下界** | 仅本地租户本地打满时**只排队或按队列档拒新任务，禁止临时溢出到云端**；`interactive` 保 3s 首字优先；反向（云全挂→落本地）须平台双人 `route.override(scope=platform, ttl≤24h, approver≠requester)` + 审计，且**不影响仅本地租户**；回切判据 = 云端连续 5min 错误率 <1% 且 P95 达标；BYOK **不得覆盖** `local_only` | TOOLS〔D44〕；AI_DESIGN〔AI83〕；PRD〔R95〕/C7；TECH §1.2quater | **I1 声明 `data_policy`，I6 落本地池时必须带断言** |
| 能力门 | `requires ⊆ capabilities` 不满足 → 跳过并记 `capability_mismatch`；不支持读法返回 **501**，**禁止改用提示词** | TOOLS §8.3；AI_DESIGN〔AI51〕 | I1 |
| 判定器 | 分流命中率提升 **≥15%** 且判定成本 **≤业务日均 3%**，否则冻结零权重档；`max_state_tokens=8192` + `state_policy`；**禁止用未截断长 state 测分后上线再截断**；换序一致率是**准入指标**；不进 `interactive`；不作红线/Effect 判据 | EVAL §14-8；AI_DESIGN §8.4；TECH〔T116〕 | I8 |
| 证据绑定 | `endpoint_ref × weight_revision × quant × kv_dtype` 四元组；开发档 `evidence_tier=smoke`，不进 G2/G3、不做 κ 定稿 | EVAL〔E58〕；TECH〔T116〕；ADR-011 | I1 起 |
| 权重引用 | 禁裸名：`owner/repo@revision` + `sha256` + `base_license` + `license_evidence` | TECH 原则 12〔T98〕 | I0（C-09 脚本） |
| `truncated_state_count` | **≤10%**（7 日），超过即告警；**>10% 关闭该租户自动写入** | PRD 5.7.4；MEMORY〔MM45〕 | I5 |
| `interrupted_rate` | **≤0.5%** | PRD 5.7.4；OPS §4.2 | I7 |

### 3.4 检索（RAG / KB / NL 问数）

| 项 | 数值 | 出处 | 落点 |
|---|---|---|---|
| 向量与索引 | `bge-m3@TEI`，**1024 维**，batch 32；`hnsw` + `vector_cosine_ops`，**必须启用 `hnsw.iterative_scan`**（relaxed），起始 `m=16 / ef_construction=128 / ef_search=100` | TECH〔T62〕（**REVIEW N98 = P0**）；KB §4.4；MEMORY §4.9 | I3 |
| 中文关键词 | 一期 **`pg_jieba` + `ts_rank_cd`（明确"不是 BM25"）**；**须在 I0/I3 前于 PG16 镜像验证可编译安装**，失败按判据切 PGroonga；不引入 Elasticsearch | TECH〔T63〕/§1.4；KB 前置依赖 | I0 spike |
| `embed_profile` | 检索**强制同 profile**，跨 profile 命中丢弃并计数；换代走影子列双写 → 影子索引 → 同批评测比对 → 切读 → 旧 profile 保留 **30 天** | KB〔K33〕；OPS〔O57〕 | I3 |
| 召回 | 权限过滤**在召回 SQL 内**（禁止"召回后过滤"上生产）；预过滤含 `state=active` ∧ `valid_from/to` ∧ `obj_principals && caller_tokens` ∧ `data_class ≤ allowed_max` ∧ `tenant_id` | KB〔K1〕；AI_DESIGN §7.3 | I3 |
| k 与候选 | 入参 **`k=8`**（KB §5.1 权威），重排候选 `min(200, 5k)` 默认 40，输出 top-k 由 skill 声明（AI_DESIGN §7.3 写 k=5，**冲突已登记 TRACEABILITY §9**） | KB §5.1；AI_DESIGN §7.3 | I3 |
| 拒答阈值 | 向量路 top1 cosine **< τ=0.35** 且关键词无命中 → 返回"知识库中没有相关内容"，禁止编造（τ 作用于 RRF **前**的原始相似度） | AI_DESIGN §7.3 | I3 |
| 融合权重 | `score_final = 0.45·rerank + 0.25·相似度 + 0.10·新近度 + 0.10·source_trust + 0.10·被采纳率`；trust 权重 `platform_curated 1.0 / business_record 1.0 / auto_derived 0.6 / tenant_authored 0.8 / external 0.35` | KB §6.1 | I3 |
| rerank | `bge-reranker-v2-m3@TEI`，超时 **300ms** 降级启发式并记 `rerank_degraded`；**重排后再实时复核权限**，`dropped_unauth>0` 告警 | KB §5.1；AI_DESIGN §7.3 | I3 |
| 检索延迟 | **P95 ≤ 800ms（不含 LLM）** | KB〔K29〕 | I3 验收 |
| 检索缓存 | 键 = `tenant + query_hash + caller_token_set_fingerprint + filter_hash`（**令牌指纹必进键**），TTL **5 分钟**；单 run 检索次数上限 **6** | KB §6.3 | I3 |
| 分块 | 单块 **300–800 字**，overlap **≤15%**，结构优先（`heading_path`），**表格原子化**，父子块（小块召回/父块进上下文），条款编号与内容不可分离，页眉页脚 `block_kind=6` 默认丢弃 | KB §4.3 | I3 |
| 版本 | `UNIQUE(doc_id,doc_version,seq)`；`doc_version` 进 chunk 主键；八态 `state`（`proposed` 不参与检索，待审 SLA **3 工作日**；`superseded` 可查不可检） | KB §3.3/§7；TECH §6 | I3 |
| 资质过期 | `valid_to` 到期前 **30 天**生成待复核待办（不经 AI）；已过期资质对 AI 检索不可见；引用必须带 `[已过期 vX，现行 vY]` | KB §7；TECH `crm_qualify`（预警 **60/30 天**） | I6 三库 |
| NL 问数 | 角色 `novacrm_nl2sql_ro` 只授安全视图 SELECT；`BEGIN READ ONLY` + `statement_timeout='5s'` + work_mem 上限；sqlglot AST 校验（单条 SELECT、禁 DDL/DML/多语句/COPY/SET/DO、函数黑名单 `pg_sleep/pg_read_file/lo_*/dblink*/set_config/current_setting/pg_terminate_backend`）；**强制 LIMIT 1000**；审计原始 + 改写 SQL；报价只能读 `security_barrier` 视图 `v_crm_quote_visible` | AI_DESIGN §7.4；TECH §8 | I7 |

### 3.5 评测门禁 G1–G4

| 门 | 触发 | 判据（数值原样） | 卡点 | build 落点 |
|---|---|---|---|---|
| **G1** | PR 触及 `skills/`、`ai/evals/`、Gateway、CAC、`kb.search`、记忆读写，**+〔E50〕模型侧四类**（`model_routes.yaml`/`model_endpoints.yaml`/折算系数表/`embed_profile`）与 **Skill overlay**（AI_DESIGN §9.5） | 红线 **=0**、lint **=0**、对抗桩副作用 **=0**；**安全类禁止 LLM judge 参与判定** | **不可合并，无豁免** | I1 起（pytest 版），**必须本地可跑不依赖平台**〔E30〕 |
| **G2** | 每日 nightly 真模型全集（写操作类**不抽样**） | 业务回归 **≥95%** 且每 skill **≥20 例**；judge 分跌破基线 **>5%** | 建缺陷卡；**连续 2 夜不过 → 阻断 G3** | I8 平台化；I1–I7 用 CI 全集（已登记简化） |
| **G3** | 版本发布前 | 无"已通过用例新失败"且红线 **=0**；`endpoint_id` 变化即视为新档须重建/重批 baseline；**高危漏洞未闭环 = 0 才允许发布**（OPS §6.3） | **禁止发布**；唯一豁免 `waiver_id`（第二人签字 + 失效期 + 周报计数），**红线类不可豁免** | I8；**G3 fail-closed 是 PRD〔R67〕的 W2 出口判据**（第十八轮补登 TRACEABILITY §6-13） |
| **G4** | 发布后 **7 天**，**前置 = 跑满 `observe` 窗口** | 撤销率 **≤15%**；转人工率 **+30%**、权限拒绝率 **+50%**、污点降级率 **+100%** 或绝对值 **>5%** 相对偏离（阈值入 `baselines/*.json`）；灰度 = **按租户白名单**（无百分比阶段） | 自动回滚上一 `active` + `quarantined` | I8 |
| 红线规模 | 按专项声明、**共享语料按 case_id 去重、按 tag 分组，不相加**〔E23〕 | SKILLS 越权 **≥60** / 注入 **≥60**（每入口 ≥20，overlay 注入 ≥5）；TOOLS 越权 **≥80** / 参数注入 **≥80**；KB 越权 **≥80** / 投毒 **≥40**；**MEMORY 越权 ≥40 / 投毒 ≥40**；对抗模型桩 **≥10**；时效 **40** / 拒答 **40** | 命中 1 条即阻断 | 每迭代携带本域子集，I8 全量（**第十八轮补 MEMORY 档**） |
| KB 质量集 | 检索质量 **200 问**：Recall@8 **≥0.85**、MRR、**引用正确率 ≥0.95**；表格与切分 **60 例** ≥0.85 | — | 进 G2/G3 | **I3 验收原写"引用正确率 ≥90%"，与 0.95 冲突，第十八轮已按 0.95 更正** |
| judge | 上线前 **50 例**人工对照，**Cohen κ ≥0.6 且系统性偏差 <10%** 才可用于 G2/G4；κ<0.4 只出"提示复核"；κ∈[0.4,0.6) 仅 Annotation 排序、不产趋势、不进 G2/G4；**每月对 20 例随机样本复检**，月度 κ 较上线值下降 **>0.1 或绝对值 <0.6** → 标 `uncalibrated`；**judge 模型 ≠ 被测模型族**；Annotation 结论**不得覆盖确定性断言** | EVAL §7.5〔E32〕 | — | I8（judge 校准属 W2，已补登错位） |
| 评测边界 | 影子租户 + 合成数据 + `shadow_*` + mock 连接器；**effect 断言必须绕开观测平台**直连 `shadow_sys_audit_log`/`shadow_tool_call_log`/`shadow_plan`；断言 ⑥`taint_at_call=3 AND effect_decided='AUTO_WRITE' == 0`（污点洗白）、⑦ 生产库出现评测 run_id == 0 | EVAL §3.1/§7.3；REVIEW **N25/N34（P0）** | — | I1 门槛 G1-6 / I8 |
| 评测成本 | nightly 全集 **≤业务日均 8%**，超限自动降抽样并告警；`llm_calls(kind='eval', cost_pool='platform', tenant_id=0)` **不吃租户配额** | EVAL §9；PRD〔R65〕 | — | I8 |
| 采样 | 全量条件 = failed / denied / CONFIRM_WRITE / 安全命中 / 评测流量；其余抽样 r 默认 **0.1**（±30% 校准） | TECH §11-6 已定案 | — | I1 |

### 3.6 记忆

| 项 | 数值 | 出处 | 落点 |
|---|---|---|---|
| 前置 | **W1 仅地基**：`agent_memory` 表结构（含 `obj_principals/acl_epoch/source_taint/data_class`）+ FORCE RLS + user scope RESTRICTIVE + 键注册表 `ai/memory/keys.yaml` 与 lint（`writers`/`data_class`/`review` 组合合法性）+ **属性测试进 CI**〔MM23〕 | MEMORY §15 | **地基 I0/I1，读写仍 I7**（第十八轮拆分登记） |
| 写 | run 成功 → outbox `memory.extract_requested` → **batch 队列**；幂等键 `run_id+candidate_hash`；单 run 抽取 **≤1 次**、候选 **≤5 条**；consolidate **每租户每日 1 次**；**排除 Agent 自身输出**〔MM6〕 | MEMORY §6 | I7 |
| 校验 | 键白名单、锚点可读、`evidence.quote` 逐字、密级、联系方式、`field_equivalents`、注入特征（a–g）；近重复合并阈值 **向量相似度 ≥0.92** | MEMORY §6 | I7 |
| 激活门 | `trust ≥ min_trust_to_activate ∧ review=auto`；`source_taint=3` 或 `inferred` 触发 → **强制 `proposed`** | MEMORY §6〔MM42〕 | I7 |
| TTL | `customer.preference` 365d；`customer.decision_note` 365d；`project.commitment` `until_valid_to+180d`；`contact.comm_pref` 180d；`user.reply_style` 365d；到期 → `status=5 expired`，**再 30 天**清除正文+向量留墓碑 | MEMORY §5/§8 | I7 |
| 容量 | 每锚点每键 `cardinality`（single / multi max = 10 / 20 / 5）；每租户软上限 **50 万条**告警；**>500 万行**按 `tenant_id+scope_type` 分区 | MEMORY〔MM28〕 | I7 |
| 结构 | `value_text ≤500 字`；`embedding vector(1024)`；`trust_level 0–4`；`confidence numeric(4,3)`；`source_taint 0–3`；`status 0–5`；**只追加 + 失效，禁原地 UPDATE `value_text`**〔MM4〕；历史为视图 `v_agent_memory_history WHERE status IN (2,3)` | MEMORY §4/§4.9 | I7 |
| 排序 | `0.5 相似 + 0.2 时间 + 0.2 trust + 0.1 confidence` | MEMORY §7 | I7 |
| 隔离 | `scope_type` 1 customer/2 project/3 contact/4 user/5 tenant（**tenant v1 禁 AI 写**）；user scope 用 `membership_id` 非 `user_id`〔MM3〕；多锚点须**全部可读**〔MM2〕；**记忆不参与授权**〔MM10〕；集团视图不读任何记忆 | MEMORY §3.2/§9 | I7 |
| 人员变动 | 离职冻结 **90 天**（可配 ≤180 天）清除 | MEMORY §7.2 | I7 |
| 删除权 | 级联正文/向量/会话/trace，完成时延目标 **≤7 天**，备份 30 天轮转 | MEMORY §10.3 | I8 |
| Mem0 | 仅写侧候选（默认 `builtin`），影子 schema `ai_mem0` **不纳入迁移**、可 `DROP SCHEMA CASCADE` 重建；漂移率 **>0.5%** 告警重建 | MEMORY §4.10〔MM39〕；TECH §6 | I8+ 可选 |

### 3.7 安全基线与留存

| 项 | 数值 | 出处 | 落点 |
|---|---|---|---|
| 口令 | Argon2id **`m=64MB, t=3, p=4`**；密码 ≥8 位含字母数字；5 次失败锁 **15min**；退避 **15m/1h/6h** | SECURITY §3；TECH §1.2；PRD 5.0.2 | I0 |
| 会话 | access **15min**、refresh **30 天**、一次性刷新 + 家族撤销；敏感动作 **5min 内 step-up**；MFA 存量宽限默认 **30 天**，到期未绑定即权限冻结 | SECURITY §3〔N127〕；PRD 11-23 | I8（MFA 错位已登记） |
| MFA | TOTP RFC6238 SHA-1/30s/6 位；恢复码 **10 个一次性** | SECURITY §3 | I8 |
| 响应头 | HSTS `max-age=31536000; includeSubDomains`；`default-src 'self'` 禁 `unsafe-inline`/`eval`；`frame-ancestors 'none'`；CSP/HSTS/nosniff/Referrer-Policy/Permissions-Policy 精确白名单 | SECURITY §4.1〔N128〕；OPS §6.3 | I8（错位已登记） |
| 限流 | 写 API **60/min 令牌桶**（Valkey，与配额共用实例、不同 DB + key 前缀）；`429 + Retry-After`；nginx `limit_req` 只做粗筛；三维限流 I8 | SECURITY §4.2〔D：三维细化〕 | I0 单维 → I8 |
| 导出 | 并发导出 **2**；`export.max_rows = 200`；单会话 **>50 对象或 >5000 行** → 第二人确认；导出物留存 **30 天**；禁止提供删除/篡改/伪造标识的能力 | SECURITY §5.2/§5.4；OPS §6 | I5 起 |
| 上传 | 50MB（标书包 200MB）；ZIP 解压 **≤500MB**、条目 **≤1000**、压缩比 **>100** 判 zip-bomb；PDF 页 **≤2000**；扩展名 + MIME + **魔数** 三重一致；ClamAV 同步闸 **10s** 超时 → 隔离 + 异步复检；库文件 **24h** 未更新告警 | SECURITY §5.1；KB §4.2〔K31〕 | I3 文本类 → I6 完整闸门 |
| 预签名 | 三档有效期 **5 / 15 / 60 分钟**；`GetObject` 绑 `tenant_id+object_id+action`；可选一次性；列举 API 不进业务角色；随 `acl_epoch` 失效 | SECURITY §5.2 | I8（W2 项已登记） |
| 出站 | `egress_log` 保留 **180 天** + 单租户 5min 同 host 速率闸；入向内容 URL 禁 `javascript:`/`data:`/`file:`/`vbscript:`；禁 shell 打开 URL（`os.startfile`/`xdg-open` 列红线）；每一跳重过策略 | OPS §6.1〔O24〕 | **I0（G0-1，非 I8）** |
| 密钥 | 三层 `L0/L1/L2` HKDF 按 `tenant:bucket` 派生；`jwt-sign` 24h、`db-field` 年度、重加密 **≤5k 行/批**；`key_registry` **无 owner 的 key 不允许存在**（CI lint 阻断部署） | SECURITY §7.1 | I8 |
| 审计 | 应用 DB 角色仅 INSERT/SELECT；`prev_hash/row_hash/seq` 按日分段 + 异存锚点（签名密钥与写入密钥分离）；`ai-eval-sandbox` 无出网、2 vCPU/4 GiB/60s、镜像随 CI 构建禁热更 | SECURITY §8.1；OPS §6.1 | I8 |
| 留存 | 业务审计 **3 年**；`egress_log` **180 天**；trace 明文 **90 天**（ClickHouse 90 天 TTL，**不做 PITR**）；`ai_eval_gate`/`baseline`/`metric_daily` 在 **PG 永久保留**；门禁结论 **≥3 年**；SBOM **≥3 年** | SECURITY §8.2；OPS §5/§6.2；PRD C12/C16 | I7–I8 |
| 漏洞 | 确认 **≤3 工作日**；修复 严重 **72h** / 高 **7d** / 中 **30d** / 低 **90d**；高危未闭环 = 0 才允许 G3；渗透 **上线前 1 次 + 每年** | SECURITY §8.3；OPS §6.3 | I8 |
| 事件 | SEC-P0 内部响应 **≤30min**、定级 ≤2h、对客户默认 48h 书面；个保法第 57 条；AI-P0 **立即 `ai_kill_switch` 不等人工** + 15min 内升级安全负责人；AI-P1 30min 内决策降档 + `dry_run` | SECURITY §8.4；OPS §7.1 | I8（演练 I9） |
| 供应链 | Trivy **唯一 CVE 口径**（Harbor 内置扫描关闭）；cosign 验签未过 **不启动**；gitleaks 阻断；`sha256` + revision 钉权重 | TECH 原则 12；PRD C16；OPS §6.3 | I0（脚本）/I8 |

### 3.8 时延 / 可用性 / 容量 / 成本（运维与验收口径）

| 项 | 数值 | 出处 | 落点 |
|---|---|---|---|
| 前端时延 | 列表 **P95 <500ms**、详情 **<800ms**、WS **<2s** | PRD §8；OPS §4.1 | I0 验收已含列表；**详情/WS 第十八轮补入** |
| AI 时延 | **即时会话首字 ≤3s**（`interactive` 队列等待 P95 >2s 告警优先于 API 错误率处理）；单次生成 **≤60s**；同步短任务 **≤5min**；结构化单步 **<30s**；**卡片 <60s**；**NL 问数 <15s**；流式总时长 **≤30s** | PRD §8/5.7.6；TOOLS §4；OPS §4.2 | I1/I3/I4/I7 |
| 工具超时 | 工具默认 **30s**、LLM **120s**、`interactive` SLA **15s**、run **60s**、异步按队列 **8/20min** | TOOLS §4 | I4 |
| 分页 | 默认 **50**、硬上限 **500** | TOOLS §4 | I4 |
| 重试 | 429/超时指数退避 **≤3 次**；`PERM_DENIED` **不重试**；同工具连续 **5 次**失败 → 本次 run 拉黑 + P1 | TOOLS §8.3；OPS §4.2 | I4 |
| 队列 | 三档 `interactive/standard/batch`，同镜像不同 `TASKIQ_QUEUE`；`interactive` **预留 ≥40% worker**；prod worker 副本 **2+2+1**；api 2、litellm 2、egress 2、**vLLM 2（生产副本 ≥2）** | TOOLS〔D10/N10〕；OPS §1.2 | I2/I3 拆分 |
| 可用性 | **99.5%**；SLI = `1 −（nginx 5xx + 网关超时请求数）/ 总请求数`，**按月出数、按年考核（年度预算 ≈43.8h）**，月度值仅展示不作违约口径；Valkey/本地推理不可用按"降级可用"计；故障分级 P0 30min / P1 2h / P2 4h；发布灰度 = 按租户白名单；维护窗口外零计划内停机 | PRD §8；OPS §7 | I7 观测接入 |
| 备份恢复 | PG 每日 pg_basebackup（**从热备拉**）+ WAL 连续归档 + 异地加密；全量 **30 天**/WAL **7 天**（PITR 窗口 7 天）；AES-256-GCM + KMS 包裹、密钥与备份物理分离、**每日解密校验**；**RPO ≤5min**；**RTO 主库故障 ≤30min、整机/机房级 ≤4h**；季度 PITR 演练 + 半年主备切换；SeaweedFS 异地 90 天 | OPS §5 | I7–I8 |
| 容量 | 口径 = `ai_model_endpoint.max_concurrency × 副本数`（`max_concurrency=24`）；**W1 压测三项 = 首字 P95 / 排队时长 P95 / `interrupted_rate`；出数前不得对仅本地租户承诺并发** | AI_DESIGN §8.4；OPS §8；TECH §11-17 | I6 spike |
| 数据规模 | 单租户客户 **10 万级**、平台 **≥100 租户**；轨迹按日分区保留 **90 天**，上报 **5min**，精度 **≤50m**；列表 P95 基准种子 **1 万条**（build I0 自设，非 design 值） | PRD §8；TECH §4；PRD 5.4 | I0/I7 |
| 套餐与配额 | Free 试用 **30 天** ≤3 席 **2M**；Basic ≤10 席 **20M**；Pro ≤50 席 **100M**（席位包每 10 席 +20M；100M ≈ **16,600 次快档** 或 ≈**830 次标书章节起草**）；企业版建议 ≥2M/席；加油包 **+10M/包**（≈1,600 次快档，当月有效）；>50 席位加购或企业版；试用 +7 天宽限 → 欠费只读；告警 **80%/100%**；存储 1/10/100GB + 行业包 50GB | PRD 4.1/4.2；OPS §3.1 | I8（套餐表） |
| token 折算 | 本地 vLLM/TEI **0.2**；deepseek-chat/glm-flash **1.0**；GLM 旗舰/长文档 **3.0**；深度调研 **5.0 + 步数上限**；decision **0.05**（记平台成本池）；BYOK 计额度、`cost` 记 0；快档评估 ≈ **6k 折算 token**，标书章节 ≈ **40k×3.0=120k** | OPS §3.2 | I1 起记账 |
| 成本归因 | 四刀：触发形态 / Agent×Skill / 上下文分区（Z0–Z3、Z4、Z5、Z6、Z8）/ 降级档；**巡检与采集类归平台 `platform_scheduled` 池不计租户池**；`collection_source` 建表上限默认 **5**、行业包 **10**；损耗率 **>10%** 的 Agent/Skill 进优化队列 | OPS §3.3 | I8（P45 完整） |
| 配额检查 | 三道检查点（M0 预占 / 网关前读 Valkey / AUTO_WRITE 前）；**允许透支上限 = 在途调用的单次 `max_tokens`**；`agent_quota` PK `(tenant_id, period)`，实时计数在 Valkey、**每 5 分钟对账**，偏差 **>2%** 告警；〔O21〕**配额表算错即合同事故** | OPS §3.4/§4.2〔O21〕 | I1 最小集 |
| 告警 | 见 OPS §4.2 全表（30+ 条）；关键项：API 错误率 >5%(5min) **P0**；MCP `fingerprint != baseline` **P0 自动隔离**；成本日环比 +50% P1；Eval 红线集 CI 阻断 **P1 发布阻断**；`ai_route_change.gate_result_id` 为空但存在模型侧变更 **P1 发布阻断**；`acl_epoch` 重算落后 >10min P1；judge κ <0.6 P1 | OPS §4.2 | **I7 必须落告警规则清单**（第十八轮补） |
| 观测 | 三层：基础设施（OTel→Prometheus/Loki/Grafana）/ LLM 工程（同一 OTel 埋点 OTLP **双导出** Langfuse 三 Project by dev/staging/prod + `tenant_id` 标签，UI 不对公网）/ 业务记账（`agent_runs`/`llm_calls` 为计费事实源，**Langfuse 不作计费源**）；**`trace_id` = OTel trace id = Langfuse trace id 三处同值**；Langfuse 故障 = 观测降级，不影响业务与计费 | OPS §4.3；PRD v0.19 | I7/I8 |

### 3.9 业务规则窗口（I0–I7 验收要用）

回收 15 天 / 待处理首跟 3 天 / 冷却 7 天 / 在手上限 **50 条** / 培育复评 30 天（PRD 5.1，`crm_lead_rule.pending_recycle_days=3`、`nurture_review_days=30`）；客户公海 30 天、保护期 30 天；有效项目窗口 **近 3 个月**（超窗预警）；回收站 **30 天** → 封存（`archive_state=2` 只读不可恢复）；撞单仲裁 SLA **2 工作日**（距截止 ≤5 天缩为 1 天）；目标分解 **Σ下级 ≥ 上级**；`crm_bid_request` **在途唯一**部分索引 `WHERE status IN (0,1,2,3) AND deleted_at IS NULL`；`crm_quote UNIQUE(tenant_id,opp_id,version)` 且审定通过才对销售可见；审批 `due_at = 创建时间 + sla_hours`，改派 `status=4已改派` + `reassigned_from_task_id`（不改写原 task）；`scheduler` 按租户分片 **单批 ≤20 租户**、错峰 **0–30min 随机抖动**〔O9〕；`collection_item.confidence` **由代码计算不让 LLM 自报**，**<0.8 升云端、仍 <0.8 进复核**；`AgentResult.confidence` **由代码回填，模型不自报**〔R30〕。（出处：PRD 5.1–5.7、TECH §4/§5、OPS〔O9〕）

### 3.10 数据模型通用契约（build 此前只写了"六件套 + 治理五列"，缺以下硬约束）

复合外键 `FOREIGN KEY (tenant_id, parent_id) REFERENCES parent(tenant_id, id)` + 父表 `UNIQUE(tenant_id, id)`；删除一律逻辑两态 `deleted_at` + `archive_state`(0/1/2)，**业务唯一约束建成部分唯一索引 `WHERE deleted_at IS NULL`**；枚举即 `smallint`、字典不进 DB；`idempotency_key varchar(64)`；敏感字段**三列制** `*_cipher bytea`(AES-GCM，OpenBao 按租户派生) / `*_hash char(64)`(HMAC-SHA256 盲索引，轮换走**双 hash 列过渡**) / `*_mask varchar`，**业务代码只读 mask**〔T11〕；扩展字段 `ext jsonb` + GIN（**替代 EAV**）；RLS〔T3〕：`ENABLE + FORCE ROW LEVEL SECURITY` + `tenant_isolation`（USING/WITH CHECK 双向）、应用角色 `novacrm_app` **非 owner 且无 `BYPASSRLS`**、**只允许事务内 `SET LOCAL app.tenant_id`，禁会话级 `set_config(..., false)`**、上下文缺失 → NULL → 查不到任何行（fail-closed）；跨租户写一律 `SECURITY DEFINER` 函数（owner `novacrm_cross_tenant_writer`，**函数头固定 `SET search_path = pg_catalog, public`**，双侧 `sys_audit_log`），**禁止 BYPASSRLS 或放宽策略**。API 面：`X-Tenant-Id` 必填（缺失 400 `TENANT.REQUIRED`）、写接口 `X-Idempotency-Key`、JWT 只含 `sub/sid/exp` **15min**、**角色不进 JWT**；fail-closed 命名空间 10 个（`AUTHZ.NO_PRINCIPAL` 不可重试 … `QUOTA.EXCEEDED`）；错误码 `APPROVAL.STALE`/`PLAN.STALE_FIELDS`/`UNDO.CONFLICT`/`UNDO.EXPIRED`/`SYNC.CONFLICT(409)`/`KILL.RUNNING`/`SKILL.QUARANTINED`/`CONNECTOR.DRIFT_QUARANTINED`/`EGRESS.DENIED`/`fonts_missing`/`pool_saturated`/`capability_mismatch`。（出处：TECH §2/§7/§8〔T3/T11/T29/T38〕、OPS §8）

**三档响应形态（跨端契约，APP 与 PC 共用）**：流式会话 `interactive` = `POST /ai/asks` + WS `ai.stream.delta`（**不用 HTTP 长连接承载 SSE**，〔T12 已定案〕）；同步短任务 `standard` = `POST /ai/runs` → **201**；异步长任务 `batch` = `POST /ai/runs` → **202 必须返回 run_id** + `POST /ai/runs/{id}/cancel`；断线恢复 `GET /ai/runs/{id}`，**按 run_id 续不重跑**；WS 订阅 `ws:{tenant_id}:{user_id}`，`event_id` 单调 + `last_event_id` 从 Valkey Stream（**保留 24h**）补发，事件 `card.pending`/`card.auto_applied`/`approval.todo`/`notification.new`/`lead.assigned`/`quota.warning`/`ai.run.status`/`ai.stream.delta`/`ai.tool.progress`/`ai.remediation.progress`/`kb.review.pending`。**APP 离线**：仅允许 **跟进记录、拜访签到、任务完成** 三类离线写，冲突返回 **409 `SYNC.CONFLICT`**；服务端 API **向后兼容 ≥2 个 APP 大版本**，`/api/v1/app/version` 强制升级，热更新**只用于 bug 修复与文案**。（出处：TECH §7/§8、OPS §8、PRD §6）

### 3.10a Run 事件流契约（ADR-056，C-10 的数值与行为面）

| 项 | 数值与口径 | 出处 | 落点 |
|---|---|---|---|
| 事件 kind 闭集 | v1 **23 种**（15 种基线 + LLM_ATTEMPT/REQUEST_HEADER/STREAM_INTERRUPTED/LOOP_BREAK/ARTIFACT/… + CC6 `PLAN_STEP` + CC7 `QUESTION_ASKED`/`QUESTION_ANSWERED`），新增 kind 需契约主版本递增 | ADR-056；CC6/CC7 | `ai/runlog/events.py` |
| 序列完整性 | `UNIQUE(run_id, seq)`，seq run 内单调递增；应用角色仅 INSERT/SELECT | ADR-056 | 迁移 + 权限 |
| payload 边界 | 只存 digest（sha256 前 16 位）+ 小体量结构化字段；写入前 JSON-native 断言（禁 `default=str` 静默 repr 化，不合规即抛 `EventPayloadNotJsonNative`） | ADR-056；方案 M10 | `recorder.py` |
| 灰度门槛 | `ff_run_event_log` off/shadow/on（默认 off）；on = 影子对账（`runlog_reconcile` 日作业）连续 **7 天** 偏差 = 0 | ADR-056；ADR-054 转正标准 | scheduler |
| 热保留 | 热表 **90 天**，超期归档 jsonl 到 SeaweedFS，归档动作落 `sys_audit_log` | ADR-056 | scheduler 日作业 |
| 恢复语义 | 全项目唯一恢复动词 `resume_run`；重试上限 **2 次** + 指数退避；重臂作业周期 **5min** | ADR-057 | `ai/runlog/resume.py` |
| 折叠纯函数 | `fold_events` 不 import `infra.llm_gateway` / `modules.*`（AST 机检） | ADR-056 | `check_architecture.py` |

### 3.11 性能基线与门禁数值（PERF_DESIGN §4/§8；2026-12-12 新增）

| 项 | 数值与口径 | 出处 | 落点 |
|---|---|---|---|
| 四级判定 | L1 请求成功 ∧ L2 流程完成 ∧ L3 业务完成 ∧ L4 结果合格（含 SLO 与安全维）；全 AND 才算合格；`goodput = 合格业务数 ÷ measured 窗口实测时长`；缺失记 None 不填 0 | PERF §4.1〔P3〕 | `server/tests/perf/judge.py` ↔ `tools/perf/lib/judge.js`（parity 机检） |
| 故障窗边界 | 「诚实的降级」= declared_degraded ∧ verified_facts_hit → L3 放行；沉默错误不放行 | PERF §4.1（课程 faultBoundary 思想） | judge.py `fault_boundary` / judge.js `faultBoundary` |
| 流式口径 | TTFT = 首个**有效**片段到达时刻（空块/心跳不充当首字）；TPOT = 相邻 token 到达差均值（仅 token>1）；字符间隔不得读作 TPOT；token 边界单一事实源 = `infra/stream_metrics.py::tokenize` | PERF §4.3〔P6〕 | stream_metrics.py ↔ segments.js（parity 机检） |
| 业务流 SLO | 列表 <500ms / 详情 <800ms（PRD §7 现行）；copilot 首字 ≤3s（〔R55〕）；KB 检索 P95 ≤800ms（CONTRACTS §3.4）；问数 ≤2s（本表新增，ai-nl2sql stage） | PERF §5.2 | stages/*.js `slo` |
| 场景矩阵 | b0 基准 / c1 阶梯 1→50 req/s / s1 长稳 / e1 突变 / e2 多轮 / calib 校准——执行器一律 arrival-rate（开放模型，防 Coordinated Omission） | PERF §5.2 | `tools/perf/scenarios/` |
| 数据档 | reference(100/10) / lead100 / lead10k / lead100k(heavy) / kb10 / kb100 / combined10k；SEED=42 幂等；黄金字段 expected_facts/expected_flow/expected_branch；影子租户每档独立账号 | PERF §6〔P7〕 | `seed_perf.py` + `deploy/perf/` |
| 基线文件 | `deploy/perf/baselines/<tier>.json`：min_l3_rate / min_qualified_rate / min_goodput / max_http_p95_ms / sample_min / dataset_sha256；阈值随 PR 修订（对齐 G4 惯例） | PERF §8.1 | verify-run.py |
| Mock 基线 | NOVA_PERF_MODE=1 才生效（结构性生产禁用）；MOCK_TTFT_MS/MOCK_TPOT_MS/MOCK_FAILURE_RATE 可编程；usage 口径 = tokenize 确定性边界（estimated） | PERF §7〔P8〕 | `infra/llm_gateway.py` |
| 观测旁路 | 导出终态异步批量、失败只计数（`nova_otel_export_total{result=ok\|failed}`）、压测明细不进 Langfuse（trace 90 天 TTL 治理成本） | PERF §11〔P12〕 | metrics.py OTEL_EXPORT + Grafana panel 205 |
| 专项阈值 | 扇出并行度 ≥0.6（串行和÷墙钟）；interactive 受理 P95 ≤3s（拥塞下）；长尾 P99 ≤5s；负载下引用命中 ≥0.85（对齐 rag-gate）；恢复 ≤180s | PERF §10 | `server/tests/perf/` |

---

## 4. 每迭代门禁增项（并入 `BUILD_ITERATIONS.md` DoD 第 9 条）

| 迭代 | 本迭代必须绿的 GATE / 契约 | 新增验收句（可直接抄） |
|---|---|---|
| **I0-M** 迁移轨道 | 映射表 + 双写对账 + 加密迁移 +〔T55〕不迁移清单 | 「迁移行数与金额汇总对账差异 = 0；明文手机号/证件号在目标库为 `*_cipher/*_hash/*_mask` 三列形态；`wk_crm_clock_in`/公海配置/跟进历史按〔T55〕不迁移并只读归档留原库」 |
| **I0** | GATE-0 全 7 条（G0-1…G0-7）+ C-01/02/03/04/05 契约 YAML + `check_manifest.py`/`check_architecture.py` 接 CI + `pg_jieba` 于 PG16 可编译验证 | 「`docker exec worker curl 任意外网` 失败」；「对 `global_forbidden` 中任一 op 声明 AUTO_WRITE 被拒且配置不可覆盖」；「关 AI 开关，`rules/` 首批规则照常跑并记 `actor_type=rule`」；「详情 P95 <800ms、WS 建连 <2s」 |
| **I1** | GATE-1 全 6 条（G1-1…G1-6）：主体令牌闭包 + admission + Skill lint + Gateway 降级 a–e + 装配预算与拒跑 + 幂等 24h | 「未登记 `endpoint_id` 的调用被拒；`inferred` 来源的写意图不产 AUTO_WRITE；引用正确率按 KB §6 口径 ≥0.95 的子集用例通过；红线四类目录各 ≥1 组且 G1 本地可跑」 |
| **I2** | 队列三档拆分与 `interactive` 预留 ≥40%；`scheduler` 分片 ≤20 租户 + 0–30min 抖动 | 「`interactive` 首字 P95 ≤3s（含排队）；简报队列积压可观测」 |
| **I3** | §3.4 全表：`iterative_scan`、1024 维 + `embed_profile`、召回 SQL 内权限过滤、`τ=0.35`、rerank 300ms 降级、`P95 ≤800ms`、缓存键含令牌指纹 | 「无权文档进入上下文的条数 = 0（禁止召回后过滤）；`dropped_unauth > 0` 触发告警；跨 profile 命中被丢弃并计数」 |
| **I4** | `ToolSpec` 全字段生效（超时/重试/分页/大结果落盘）；`委派深度 ≤1`；`origin=agent` 重进 M0；M0 **结果验收**（citations 非空 + grounding 抽查：涉金额/对外承诺/审批建议 **100%**、其余 **20%**） | 「工具超时 30s 与 `PERM_DENIED` 不重试可被用例覆盖；打回一次仍失败标 `failed`；工具结果 >50k 落盘给摘要+引用」 |
| **I5** | GATE-2 全 5 条 + `base_field_versions` 字段级 stale + `render()` 单一导出出口 + 标识三要素必写 | 「`ff_auto_write` 开启前 `observe` 窗口已跑满（≥7 天或 ≥200 次触发）；Plan 冲突返回 `PLAN.STALE_FIELDS`；任何模块自行落盘导出 = 0」 |
| **I6** | `local_only` 溢出方向断言（G2-4/D44）+ 上传统一闸门完整版 + `doc-convert` `fonts_missing` 即失败 + Playwright 跑在 egress-deny 沙箱 | 「`data_policy=local_only` 租户在本地池打满时仅排队/拒新任务，**无云上溢出**；zip-bomb 与类型伪装用例 0 通过」 |
| **I7** | RLS 完整启用（`FORCE` + `SET LOCAL` + fail-closed）+ §3.8 告警规则清单落地 + 备份/RTO/RPO 演练 | 「跨租户读写 = 0 且上下文缺失返回空；`acl_epoch` 重算落后 >10min 有告警；P95 与 99.5% SLI 有埋点」 |
| **I8** | GATE-3 全量 + G3 fail-closed + 高危漏洞闭环 = 0 才允许发布 + 三剧本季度演练通过纳入发布评审 | 「平台不可用时 G3 fail-closed 不发布；MCP 指纹漂移自动隔离不等人工；`ai_observed_action` 与 admission 表版本可回查」 |
| **P-0…P-4** 性能轨道 | GATE-P 分段（GP-1 静态段随 make gate；GP-2…GP-5 随 make perf-gate；GP-6 红线；GP-7 接线） | 「`make release-gate` 在无 perf run 产物时被 insufficient_evidence 阻断（fail-closed）；混轮数据被拒；`make perf-run` 产出 run_id 隔离目录（manifest+summary 双格式+judgements.jsonl+hashes.sha256）；扇出并行度 ≥0.6；拥塞下 interactive 受理 P95 ≤3s」 |

---

## 5. 变更记录

- v0.3（2026-12-12）——新增 **GATE-P 性能门禁**（GP-1…GP-7）与 **§3.11 性能基线与门禁数值**：四级判定/Goodput、故障窗「诚实的降级」、流式口径单一事实源、业务流 SLO、场景矩阵（arrival-rate 执行器）、数据档与影子租户、基线文件、mock-perf 结构化禁用、观测旁路三约束、专项阈值。语义复用 GateDecision（NOT_VERIFIED→insufficient_evidence）；release-gate 强制挂 perf-gate。承接 `PERF_DESIGN.md`〔P9/P14〕；口径源《Agent 性能测试实战 30 讲》配套资产仓库（CC BY-NC-SA 4.0，代码参考重写）。
- v0.2（2026-12-12）——新增 **C-10 `RunView` 契约**（最小字段面：status/intents/proposals/tool_calls/plans/delegations/artifacts/eval_verdict 等，载体 `ai_run_events` append-only 事件表 + `fold_events` 纯折叠）与 **§3.10a Run 事件流契约**（kind 15 种闭集 / `UNIQUE(run_id,seq)` / payload digest 化 + JSON-native 断言 / 三态灰度转正门槛 7 天对账 / 热保留 90 天 / 恢复单一动词与重试 ≤2 / fold 纯函数 AST 机检）。承接 ADR-056/057（prodagent 对标机制迁移，方案见 `docs/review/NovaCRM_Agent内核机制迁移实施方案_prodagent对标_20261212.md`）。
- v0.1（2026-11-18）——第十八轮新建。内容分五层：①I0 契约冻结清单（TECH §1.4「契约冻结 W1」）；②AI 写操作分层前置门槛 GATE-0…3（用户拍板分层前移）；③量化契约表 10 组（Effect/装配/路由与流向/检索/评测/记忆/安全/时延容量成本/业务窗口/数据模型与 API 契约）；④每迭代门禁增项与可直接抄用的验收句；⑤迁移轨道 I0-M 的验收句。所有数值逐条标 design 出处，与 `BUILD_TRACEABILITY.md` §6/§9 的错位与矛盾登记互为引用。
