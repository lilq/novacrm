# NovaCRM Build Architecture（实施架构）

| | |
|---|---|
| 文档版本 | v0.5（v0.4 → v0.5：第十八轮——**契约层与写操作前置门槛补建**（新增 `BUILD_CONTRACTS.md`，§9 改为分层 GATE）、前端栈去 Next.js 回归 TECH 登记的 React 19 + Vite SPA〔ADR-026〕、自治词表对齐 `L0/L1/observe` 并补 (tenant,agent,skill) 粒度〔ADR-025〕、`Tool` 接口升级为 ToolSpec v2 最小字段面〔ADR-024〕、`global_forbidden` 人工把关清单入 Policy Kernel、装配 token 预算与「主对象关键字段被裁即拒跑」入 Context Kernel、`provenance` 枚举错误修正、§3.2 `serving` 归属与本文自身口径统一、存量数据迁移入 I0-M 轨道〔ADR-022〕） |
| 日期 | 2026-11-18 |
| 定位 | **施工图**：回答“v1 怎么装、模块怎么分、表怎么建、AI 怎么写、怎么保证以后能长成参考架构”。**契约与数值口径见 `BUILD_CONTRACTS.md`，本文不重复数值。** |
| 关系 | `docs/design/**`（PRD / AI_DESIGN / TECH / OPS / 五专项 / SECURITY / REVIEW）是**需求与参考架构**；本文是**开发顺序与最小实现**。需求冲突以参考文档为准，实现简化以本文为准。 |
| 目标 | 不缩小业务范围；所有参考文档中的能力最终实现，但按迭代分批启用；v1 先形成可运行、可验证、可演示的最小闭环。**存量数据迁移属一期范围**（TECH §10 有完整策略，v0.4 之前无落点，现入 I0-M）。 |
| 非目标 | 不在 v1 的最小形态里实现微服务拆分、27 个常驻服务、9 个独立 Agent 运行时、完整企业合规/多租户/集团能力；这些按迭代启用。**注意：治理原语不再是"非目标"**——第十八轮把 AI 写操作的前置门槛分层前移（见 §9 与 `BUILD_CONTRACTS.md` §2），因为它们在设计侧是**前置条件**而非排期偏好。 |

---

## 1. 权威与阅读顺序

1. **功能范围**：`PRD.md`（功能全集、验收承诺、波次）。
2. **AI 行为与治理语义**：`AI_DESIGN.md` + 五份 AI 专项 + `AI_SECURITY_DESIGN.md`。
3. **数据模型与部署**：`TECH_DESIGN.md` / `OPS_DESIGN.md`。
4. **施工顺序与简化**：本文 + `BUILD_ITERATIONS.md` + `BUILD_TRACEABILITY.md` + `BUILD_DECISIONS.md`。
5. **契约、前置门槛与全部数值口径**：`BUILD_CONTRACTS.md`（第十八轮新建）。**开工前必读 §1 契约冻结与 §2 GATE；验收时逐条引用 §3 数值与 §4 门禁增项。** 本文与其它 build 文档不复述数值，避免多处漂移。

开发时只把 `docs/build/**` 作为主上下文；需要细节时按 `BUILD_TRACEABILITY.md` 检索参考文档的具体章节，不把 11 份文档整体塞给 AI。

---

## 2. 设计原则（施工层）

1. **一个单体优先**：模块化单体 + 一个 worker；只有出现独立运行时需求（GPU OCR/ASR、评测沙箱、外部网关）才加服务。
2. **三个内核**：Policy、Context、Evidence。任何权限、装配、审计逻辑只能落在这三个内核，不允许在业务模块里另写一套。
3. **四个内容段**：SYSTEM / TRUSTED / BUSINESS / UNTRUSTED。用逐条元数据表达差异，不用 11 个物理分区。
4. **三个标签**：`sensitivity` / `provenance` / `action_risk`。Effect（READ / AUTO_WRITE / CONFIRM_WRITE / FORBIDDEN）由权限四源交集取最小、再经标签闸门**只向下压**（PRD §3.4 两闸语义）；不维护独立组合矩阵。三标签与原文五套词表的粗分/回填映射见 §5.2.1。
5. **AI 只提案，确定性代码执行**：所有 AI 写操作先落 `ai_action`，人确认后由代码执行；v1 默认全部需要确认，后续只对白名单低风险动作开放自动执行。
6. **证据默认**：每次 AI run 记录模型、成本、证据、建议、确认人、执行结果；没有证据的 AI 结论不得进入对外产物。
7. **前向兼容**：从 I0 起所有业务表带 `tenant_id` / 审计五件套（TECH §2 列名）；从 I0 起有 `ai_action` / `sys_audit_log`；后续加 RLS、Plan、记忆、MCP 不需要重建表。
8. **功能开关**：每个能力一个 `sys_feature_flag`；默认关闭，按迭代开启；“全量实现”= 所有 flag 最终为 on。
9. **复杂度预算**：每个能力最多 2 张表、一个状态机最多 4 个状态、一个运行时只加一个服务；超出必须写 ADR。
10. **小步闭环**：一个迭代一个可演示业务闭环；AI 写一小片，人跑验收，再写下一片。
11. **契约先行、门槛开闸**：I0 冻结 `BUILD_CONTRACTS.md` §1 的 8 项契约（**用 YAML/代码注册表承载即可，不要求建表**——冻结的是字段名与语义，载体可后置）；AI 的每一档写权限只在对应 GATE 全绿后开启（§9）。理由：契约不冻结则 I5/I8 要重写全部调用点，门槛不分级则"先上 AI 再补地基"会在治理缺位下真实写客户数据——第十八轮评审认定的最高风险项。

---

## 3. 运行时架构

### 3.1 v1 核心拓扑

```text
PC Web（apps/web：React 19 + Vite + TS + shadcn/ui + TanStack Query，SPA）
APP（apps/mobile：React Native，功能主场，与 PC 双端 1:1，与 web 共享 TS 逻辑层）
        │                              │ HTTPS
        └──────────────┬───────────────┘
        nginx（生产入口；TECH §1.2 / OPS §1.2 登记载体）
        │
   api（FastAPI 单体，/api/v1 + /ws）
     ├─ modules/        CRM 业务：lead/customer/opportunity/activity/task/visit/...
     ├─ rules/          确定性规则：公海/到期/预警/SLA（禁止 import ai/）
     ├─ ai/             Policy / Context / Evidence / Copilot / Tools
     ├─ ws/             事件扇出（Valkey pub/sub + Stream 补发）
     └─ admin/          平台运营与租户治理页面 API
        │
   worker（Taskiq，一个进程；后续按 interactive/standard/batch 拆）
   scheduler（APScheduler，单实例）
        │
   PostgreSQL 16 + pgvector（+ pg_jieba 中文分词）
   Valkey（缓存/队列/配额/限流）
   SeaweedFS（附件/大结果）
   自研 LLM Gateway（应用内 `infra/llm_gateway`；ADR-048 移除 LiteLLM）
        │
   云 LLM API / 本地 vLLM / 开发档 llama-server（按迭代）
```

> **第十八轮更正（ADR-026）**：v0.4 的拓扑把前端画成「`PC Web（React 19）` + 独立的 `Next.js / React` 一层」。**Next.js 未在 TECH §1.1/§1.2 与 OPS §1.2 登记**，PRD §6 客户端形态定案是「PC Web = React 19 SPA」，TECH §9 的载体是 `apps/web`（React 19 + Vite + TS）。按本文自己对 Caddy 使用的同一条原则（**未登记即不可引入**，TECH 原则 10 + `check_manifest.py` 差集断言），SSR 框架不能出现在施工图里；已删。同时补 `ws/` 与 `pg_jieba` 两项 design 已登记的载体（v0.4 的 I3 写了"关键词混合"却没写分词器，中文不分词时关键词路基本失效，TECH〔T63〕）。

**客户端不占常驻服务**：APP 与 PC Web 是同一套 REST + WS 的两个客户端，服务端不为移动端另建后端；APP 的打包/签名/推送通道属于发布链，不改变 §3.2 的服务分层。移动端迭代落点见 `BUILD_ITERATIONS.md` §1.1 与附录 B-1；**APP 离线写范围与 `SYNC.CONFLICT` 契约见 `BUILD_CONTRACTS.md` §3.10**。

### 3.2 服务分层

| 层 | v1 核心 | 后续按需 |
|---|---|---|
| 入口 | nginx、api | — |
| 执行 | worker、scheduler | worker 按三档拆分 |
| 数据 | postgres、valkey、seaweedfs | postgres 热备、ClickHouse |
| 模型 | 自研 LLM Gateway（应用内 `infra/llm_gateway`；ADR-048 移除 LiteLLM）、云 LLM API | vllm、tei、doc-parse、doc-convert、asr |
| 安全 | **egress-proxy（出站默认拒绝，I0 起——第十八轮从 I8 前移，GATE-0 第 1 条）**、应用内认证/限流/审计 | openbao、clamav、file-worker |
| 观测/评测 | 应用日志 + `agent_runs`/`ai_eval_gate` | otel、prometheus/alertmanager、grafana/loki、langfuse、ai-eval-sandbox |
| 决策器 | 轻量 LLM 档 + 规则 | vllm（structured，默认）/ sglang（仅 vLLM 不支持的权重架构）；kev.serve 作为生产 runner **降为备选**；`decision-serve` 仅作**服务名**保留（runner = vLLM structured / SGLang 按需）〔T111/E54/AI87〕。**查表字段按本文施工口径 = `ai_model_endpoint.serving`（以 T111 文字为准，TRACEABILITY §9-1）**；TECH §6 DDL 把 `serving` 定义在 `decision_model_registry` 且枚举含 `kev-serve(备选)`，该归属冲突属设计侧待澄清项，本表不再混用两处字段名 |
| 开发机（非部署层） | — | **llama.cpp `llama-server`（仅开发机 profile，不入 compose 文件、不进 CI）**：开发档生成/判定/嵌入/重排的唯一载体，预算与参数见 `TECH §1.2quater`〔T114〕 |

> **第十五轮同步说明（v0.2）**：本表的「决策器」行此前写 `decision-serve / sglang`，是第十二轮"kev 只能用自带 `kev.serve`"的残留——第十四轮一手核验后已更正为 **vLLM 默认 + SGLang 按需**（`ai_model_endpoint.serving` 查表决定），故此处同步改掉，避免施工图把已废止的服务名又装回去。同时新增「开发机」一行并**明确它不属于部署层**：开发档载体（llama.cpp，RTX 5090 24GB）只存在于开发者机器与个人 dev profile，若把它写进 compose 或 CI，就会出现"生产请求打到个人笔记本"的越界路径——该路径由 OPS 〔O72〕在发布前静态扫描拦截，主机基线见 `AI_SECURITY 〔SG23〕`。
>
> **第十六轮同步说明（v0.3）**：①上一轮登记的 `docs/design/**` 指针缺口已关闭——11 份设计文档已归位 `docs/design/`（用户 2026-11-18 拍板，ADR-015），§1 的权威清单自此有效；②`BUILD_TRACEABILITY.md` / `BUILD_DECISIONS.md` 已补建，上一轮登记的文件缺口同步关闭；③「决策器」行措辞由「kev.serve 已废止」回调为「**降为备选**」：TECH 原文是「不再需要 kev.serve」且 serving 枚举仍保留 `kev-serve(备选)`，「废止」超出原文；④**新登记一处设计文档自身矛盾**：T111 文字写「由 `ai_model_endpoint.serving` 字段决定」，但 TECH §6 DDL（自称表结构唯一事实源）把 `serving` 定义在 `decision_model_registry` 上——施工**以 T111 文字口径为准**（N178：T90 新增 `ai_model_endpoint` 即为取代第十二轮写在 `decision_model_registry.serving` 的旧枚举），矛盾已登记 `BUILD_TRACEABILITY.md` §9 待设计侧下轮澄清；另 OPS §1.2 decision-serve 行（〔O52〕）仍残留第十二轮「kev→自带 kev.serve」旧口径未随 〔O64〕 更新，引用时以 O64/T111/AI87 为准。

**v1 常驻服务目标：6–8 个**：nginx、api、worker、postgres、valkey、seaweedfs、**egress-proxy（I0 起，出站默认拒绝的实现载体〔O13/O24〕）**。（自研 LLM Gateway 是应用内组件，不占常驻服务；ADR-048 已移除 LiteLLM。Caddy 未在 TECH §1.2 / OPS §1.2 登记，按「未登记即不可引入」原则不入部署清单，仅可作开发机本地反代。egress-proxy 从"后续"提到 I0 会让 I0 服务数到 7，仍在 §11 的 ≤8 预算内，**不新写 ADR 例外**。）

---

## 4. 模块边界

```text
modules/   业务模块；只依赖 infra 与自身领域服务
rules/     确定性规则；只调 modules 服务方法，禁止 import ai/
ai/        AI 内核；只经 Tool 接口调 modules
infra/     db/cache/storage/llm/otel/queue
ws/        事件扇出；只消费 domain_events，不写业务规则
api/       路由与 DTO；不写业务规则
```

| 规则 | 说明 | 机检 |
|---|---|---|
| `rules/` 不依赖 `ai/` | AI 关闭时规则照常运行（PRD 原则 12），规则写库记 `actor_type=rule` | `check_architecture.py`（AST） |
| `modules/` 不直接调 LLM | 所有 AI 能力经 `ai/` + Tool；业务代码不直连 `litellm`/`langfuse` SDK | 同上 |
| `ai/` 不直接写业务表 | 只经 Tool → modules 服务方法 | 同上 |
| `api/` 不写判定 | 权限、状态、幂等都在领域服务/内核 | 同上 |

> 这四条在 v0.4 是**约定**，没有载体。TECH §1.2ter〔T105〕与 OPS §6.3〔O66〕定案用 `scripts/check_architecture.py`（AST 断言）+ `scripts/check_manifest.py`（lock/镜像包清单差集 = 0，含权重禁裸名）在 CI 强制，且是 **W1 判据**（PRD §9 出口判据明列两条脚本通过）。第十八轮把它们列为 I0 交付物（GATE-0 第 2 条，`BUILD_CONTRACTS.md` §1 C-09）——**没有断言的"唯一事实源"会退化成建议清单**（TECH〔T98〕原话），而 v0.4 的拓扑正是在这种情况下把未登记的 Next.js 写了进来。

---

## 5. 三个内核

### 5.1 Policy Kernel

**唯一入口**：

```python
def authorize(principal: Principal, action: Action, resource: Resource,
              ctx: RunContext) -> Decision:
    # Decision: allow | deny | allow_with_mask | allow_with_effect_cap
```

输入：

- `principal`：user、roles、dept、data_scope、tenant、**`caller_tokens`（主体令牌闭包，服务端计算、客户端不可传入；空集 = 拒绝）**；
- `action`：tool/动作、参数、`action_risk`、**ToolSpec 的 `effect` / `max_effect_cap` / `protected_fields`**；
- `resource`：对象类型、负责人、协作者、字段投影、**`obj_principals`（仅预过滤加速，不是判定依据）**；
- `ctx`：`provenance`、`sensitivity`、**`data_class` / `taint` / `field_taint` / `call_data_class`**、autonomy（**(tenant, agent, skill)** 三键，租户只可下调不可上调）、skill allow/deny、**`strength`（explicit/inferred/not_admitted）**、`global_forbidden`。

输出：

- `allow` / `deny`；
- 字段掩码/隐藏/仅聚合；
- Effect 上限（**`READ / AUTO_WRITE / CONFIRM_WRITE / FORBIDDEN`**，与 TOOLS §3.2 权威枚举一致；不引入 `SUGGEST` 等自造档位）。

**不可配置突破清单 `global_forbidden`（I0 落地，先于任何工具注册；GATE-0 第 3 条）**：报价审定、标书审定、撞单仲裁、中标/失标分析报告确认、删除、改权限、改套餐、绕过审批链、导出决定、角色与组织管理。出处：PRD〔R16〕〔R71〕§3.4 第 2 条（治理等级两档拆分：FORBIDDEN **永不授予** vs CONFIRM_WRITE 可起草 Plan）+ TOOLS §7 `global_forbidden` + AI_DESIGN §5 FORBIDDEN 映射。

> 第十八轮补这一条的原因：v0.4 的 §5.1 输入里出现了「全局禁列」四个字，但**没有任何一处定义它包含什么**，而 I5 排了 P18 审批中心、I6 排了 P30 报价审定、I7 排了 P60 撞单仲裁——恰好全是 design 列为"人工把关点位、不可被配置放宽"的对象。缺清单的后果不是漏功能，是实施方把这些做成 `CONFIRM_WRITE`，租户调高自治等级即可让 AI 出报价审定结论，直接违反 PRD 原则 3.4 与〔R16〕。落法：`ai/config/global_forbidden.yaml` + 判定链第 2 步取最小 + 红线用例（对上述任一 op 声明 AUTO_WRITE/CONFIRM_WRITE 必须被拒且**配置项不可覆盖**）。

v1 简化：

- 角色：**内置 5 角色** `tenant_admin / sales_manager / sales_rep / bid_head / bid_staff`（投标两角色仅在订阅行业包的租户显示与生效，PRD §3.1/§3.2），支持「复制内置角色后裁剪」的自定义角色（`sys_role.builtin=0`）；集团三角色（集团管理员/管理人员/审批人）I7 启用；
- 数据范围：本人 / 本部门（含子树）/ 全租户（集团视图后续加）；
- 字段策略做 **`visible / masked / hidden / aggregate_only` 四态**（PRD §6、TECH `ai_field_policy.projection`），不做三态；
- 多租户先做应用层过滤，I7 再加 RLS（RLS 的硬口径——`FORCE ROW LEVEL SECURITY`、应用角色 `novacrm_app` 非 owner 且无 `BYPASSRLS`、**只允许事务内 `SET LOCAL app.tenant_id`**、上下文缺失即查不到任何行——见 `BUILD_CONTRACTS.md` §3.10，TECH〔T3〕）；
- 所有判定失败一律 deny；**判定过程异常等价拒绝并记 P1，不回退服务账号身份**（AI_DESIGN §3.4 步骤 8 fail-closed）。

### 5.2 Context Kernel

**四个内容段**：

| 段 | 内容 | 指令性 |
|---|---|---|
| `SYSTEM` | 平台安全基线、系统提示、Agent profile | **是** |
| `TRUSTED` | 平台 Skill 正文、已评审 references | **是**（受限） |
| `BUSINESS` | 业务数据、已审 KB、记忆（逐条带来源） | 否 |
| `UNTRUSTED` | 外部原文、成员输入、未审 KB、工具结果 | 否 |

逐条元数据（第十八轮补齐：v0.4 缺 `data_class`/`taint`，而 §5.4 第 4 步「密级污点闸」正是消费这两项——元数据里没有，闸门只能靠猜）：

```json
{"ref":"...", "source":"business|kb_reviewed|kb_unreviewed|external|user",
 "provenance":"platform|business|reviewed|user|external",
 "sensitivity":"public|internal|restricted|pii",
 "data_class":"L0|L1|L2|L3|L4", "taint":"0|1|2|3",
 "hash":"...", "tokens":123, "citation":"...",
 "instructional":false, "suspect_injection":false}
```

v1 规则：

- 只有 `SYSTEM`/`TRUSTED` 可包含指令；
- `BUSINESS` 与 `UNTRUSTED` 不改变工具权限、不提升 Effect；
- `UNTRUSTED` 含指令句式 → 打 `[SUSPECT-INJECTION]` 标记，且该 run 的 Effect 上限压到 **`READ` + 建议卡**（用 §5.1 的 Effect 枚举表达，**不使用"仅建议"这种非枚举措辞**；AI_DESIGN §3.4 降级规则 d 污点压缩）；
- `pii`(L4) 入模前确定性脱敏；无法脱敏则**拒绝该段**；
- 每条内容带来源，便于引用与事故归因。

**装配预算与裁剪（第十八轮补，v0.4 只有分区没有预算 → 装配超限会退化成运行期随机截断）**：

- 段占比：interactive/快决策 **指令 ≤30% / 数据 ≤60% / 输出 ≥10%**；长文档与 batch（A4/A5/doc.long）**20 / 70 / 10**（AI_DESIGN §3.6、§13-11）。
- 基数 = **生效端点 `ctx_window` × 60%**；**端点切换必须按新窗口重算并重放裁剪**；`SYSTEM`/`TRUSTED` 放不下 → **拒跑 + 建议卡**（AI_DESIGN〔AI80〕）。
- 裁剪顺序与「主对象关键字段被裁 → 拒跑」见 §5.2.1。
- 上下文压缩四层防线（裁剪 → microcompact → 全量压缩 9 节模板 → 硬阈值报错）、压缩子任务不再触发压缩、压缩摘要继承 run 的 taint：见 `BUILD_CONTRACTS.md` §3.2（AI_DESIGN §6.3）。**PRD 双重定位把"上下文压缩"列为必须验证的 AI 能力，v0.4 全文无落点。**

#### 5.2.1 与 CAC 11 区的映射（防简化丢语义）

四段是 11 分区的 v1 粗分，**分区语义不因粗分而消失**；对应关系与必须保留的原文硬规则如下（原文：AI_DESIGN §3.6 / AI_SKILLS §5.2）：

| 原文分区 | v1 落位 | 备注 |
|---|---|---|
| Z0 平台安全基线 / Z1 系统提示 | `SYSTEM` | 指令性 |
| Z2 Skill 正文 / Z2R 平台评审附件 | `TRUSTED` | 指令性（受限） |
| **Z2D 租户 context_vars** | `BUSINESS`（逐条带 `provenance=user` → 映射 TOOLS `source_trust=tenant_authored`） | **不是** TRUSTED：租户配置内容无指令性。**第十八轮修正**：v0.4 此处写 `provenance=tenant`，但 §5.2 的 `provenance` 枚举只有 `platform/business/reviewed/user/external` 五值，`tenant` 是**未定义值**——照抄会造出第 6 个枚举，与 §5.2.2 自己的映射（`user→tenant_authored`）冲突 |
| Z3 工具清单 | `SYSTEM` 尾部（运行期注入） | 非指令，仅声明可用面 |
| Z4 业务数据 / Z5 知识库 / Z6 记忆 | `BUSINESS` | 逐条元数据 |
| Z7 成员输入 / Z8 外部原文 | `UNTRUSTED` | 注入防线 |

保留的原文硬规则（**四条都要保留，v0.4 只登记了三条**）：

1. **随机 nonce 分隔符**（边界不可被内容伪造）；
2. **固定裁剪顺序**：原文 `Z8 → Z5 → Z6 → Z4`，在四段模型下的等价序为 **`UNTRUSTED 外部原文 → 未审 KB → 记忆 → 业务数据 →（仍不足时）截断成员输入`**；`SYSTEM`/`TRUSTED`（对应 Z0–Z3）**永不裁剪**；
3. **每条内容 `hash` / `tokens` 计量**，run 级记 `call_data_class` 与裁剪记录，使装配清单可回放（AI_DESIGN §3.6 硬规则 4）；
4. **主对象关键字段被裁剪 → 直接拒跑并出建议卡**，不允许"缺关键字段照样生成"（AI_DESIGN §3.6 硬规则 3；v0.4 漏此条，等于允许在信息不全时对外产出）。

`ai_run_context(+_item)` 落库在 v1 简化为 `agent_runs.context` JSONB，独立表随 I8 治理注册表批次落；`call_data_class` 计算（TOOLS〔D43〕）在 I5 字段级策略时按 TOOLS §6.1 五级词表实现。**分区号语义以 AI_DESIGN §3.6 分区表为唯一口径**（Z4=业务数据 READ 结果、Z5=知识库片段、Z8=外部原文）；AI_DESIGN §8.4.1 曾把 Z4/Z5 写成"检索结果/外部内容"，属笔误，第十八轮已在设计侧更正（TRACEABILITY §9-1 注记）。

#### 5.2.2 标签词表与原文词表的映射

| v1 标签（粗分） | 原文词表（权威） | 回填计划 |
|---|---|---|
| `sensitivity`：public/internal/restricted/pii（4 值） | TOOLS §6.1 `data_class` L0–L4（5 级） | 固定映射：`public→L0`、`internal→L1`、**`restricted→L3`（L2/L3 合并取高，避免把报价/成本当受限内部档放行）**、`pii→L4`；I5 字段级策略切回五级原词表 |
| `provenance`：platform/business/reviewed/user/external | TOOLS §3.2 ToolSpec 字段 `trust_class`，词表定义在 §6.3〔D19〕（原文键名 `source_trust`）：platform_curated/business_record/auto_derived/tenant_authored/external | 固定映射：`platform→platform_curated`、`business→business_record`、**`reviewed→auto_derived`（仅展示层加“已复核”标记，不改 `source_trust` 值，另存 `review_state`）**、`user→tenant_authored`、`external→external`；注意与 TOOLS〔D19〕 `result_provenance`（single/mixed）**同名不同义**，代码内禁混用。**⚠ 第十八轮风险提示**：KB §6.1 的融合权重按 `source_trust` 取值（platform_curated/business_record **1.0** / tenant_authored 0.8 / auto_derived **0.6** / external 0.35），把"已审 KB 文档"标成 `auto_derived` 会让它在排序里被系统性降权 40%，与 KB「审核生效」的语义相反。**I3 开工前必须按 KB §4/§5.1 与 REVIEW〔N92/N118〕核对已审文档的权威取值**，若权威口径是 `platform_curated`（平台已审）或独立档，则本行映射改为该值并回写 `source_trust` 真列，不能只在展示层加标记 |
| `action_risk`：read/write/irreversible（工具静态风险） | Effect：READ/AUTO_WRITE/CONFIRM_WRITE/FORBIDDEN（运行期判定，多源取最小） | 静态标签用于注册；运行期 Effect 由 §2 原则 4 的推导产生，`AUTO_WRITE` 白名单 I5 起生效 |

### 5.3 Evidence Kernel

**一个动作账本** `ai_action`：

```text
ai_action(id, tenant_id, run_id, kind, target_type, target_id,
          diff jsonb, evidence jsonb, status, proposed_by, confirmed_by,
          base_field_versions jsonb, executed_at, undo_payload jsonb, error)
```

`base_field_versions` 从 I0 起预留：TECH 〔T21〕/AI_DESIGN 〔R29〕要求 Plan 按**字段级版本**判 stale，缺这一列时 I5 只能做成对象级 stale（活跃商机几乎必然误判）。

`kind`：

- `capture`：从消息/语音抽取字段；
- `plan`：高风险写操作提案；
- `draft`：生成话术/邮件/报告草稿；
- `task`：创建任务/提醒；
- `query`：问答/检索（只读）。

**与 TECH 权威表的关系（ADR-019）**：

| v1 `ai_action` | TECH 权威表 | 迁移口径 |
|---|---|---|
| `kind=plan` | `plan`（状态机 pending/accepted/…/executed） | I5 建 `ai_plan`（TECH 结构 + 状态机）后，把 `kind=plan` 行一次性迁入并切换读写；**不双写**，迁移后 `ai_action` 不再承接 plan |
| `kind=draft/task/capture` | `card`（待决卡片）+ `tool_call_log` | I5 起草稿/建议落 `card`；I8 起工具执行明细落 `tool_call_log` |
| `kind=query` | `agent_runs`/`tool_call_log` | 只读问答以 `agent_runs` 记账，I8 起补 `tool_call_log` 明细 |

状态映射（v1 → TECH）：`proposed→pending`、`confirmed→accepted`、`rejected→rejected`、`expired→expired`、`executed→executed`、`failed→execution_failed`。**`ai_plan` 在 I5 落 8 态**（pending/accepted/modified/rejected/expired/stale/executed/execution_failed），`blocked`/`superseded` 随 I8 治理台补齐（与 `BUILD_ITERATIONS.md` I5 小节同口径；v0.4 本节曾写"I5 随 Plan 完整状态机补齐全部 10 态"，与迭代计划不一致，第十八轮统一）。v1 `ai_action` 账本本身不新增 `modified/stale/superseded/blocked`（ADR-014 要求映射可回溯）。卡片状态：`proposed→pending`、`confirmed→accepted`（纯建议/草稿）或 `auto_applied`（低风险自动执行）、`rejected→dismissed`、`expired→expired`、`undone→undone`。

生命周期：

```text
输入 → Context 装配 → LLM/Tool → ai_action(proposed)
  → 人确认/拒绝 → 代码执行 → sys_audit_log → 可撤销窗口（AUTO_WRITE 72h，可配 24h–7d）
```

v1 默认所有写操作 `proposed`；I5 起对白名单低风险动作支持 `auto_applied + undo`，**且必须先满足 `BUILD_CONTRACTS.md` §2 GATE-2（含 `observe` 影子窗口跑满）**。

> **第十八轮口径统一**：①v1 `ai_action` 的状态集为 `proposed / confirmed / rejected / expired / executed / failed` 六值，**超出 §2 原则 9「状态机 ≤4」**，例外由 ADR-006 承载（账本状态即审计事实，不可合并）；I5 的 `ai_plan` 才按 TECH 全 10 态实现（v1 落 8，`blocked`/`superseded` 随 I8 治理台）。②Plan 的 op 清单以 **AI_DESIGN §3.5 的 16 项**为准（TOOLS §7 记 14 项，差额已登记 TRACEABILITY §9-11），I5 开工前逐项对表，**不得按较少的一份实现**。③`base_field_versions`（字段级 stale）与 Plan 过期 `expires_at=24h` 为硬契约，见 §6 前向兼容与 CONTRACTS §3.1。

### 5.4 工具判定链：13 步 → v1 6 步对照

原文判定链为 13 步（0–12）+ Plan 执行前重判第 3–9 步（TOOLS §4）。v1 压缩为 6 步，**压缩只做合并、不做删减语义**；对照与补齐计划如下：

| v1 步骤 | 覆盖原文步骤 | 说明 |
|---|---|---|
| 1 身份与注册校验 | 0 身份会话 + 1 注册与版本 | kill_switch 全局开关从 I1 起以 `sys_feature_flag`（全局键）实现最小止血；I8 升级为 `ai_kill_switch_state` 五态（agent/skill/connector/memory_key/tool 五 scope） |
| 2 白名单与 Effect 定级 | 2 Skill 白名单 + 3 Effect 定级 + 4 功能权限四源交集 | 含 overlay deny 并集；四源在 v1 粗化为角色+数据范围一次判定 |
| 3 对象/行/状态前置 | 5 对象与行权限 + 6 状态与前置 | 主体令牌数据范围 + 状态机校验 |
| 4 密级污点闸与配额 | 7 密级与污点 + 8 配额预算 | 只向下压；LLM 成本日上限 I1 起 |
| 5 执行 | 9 幂等并发 + 10 执行 | 幂等键必带 |
| 6 记账与后置 | 11 记账 + 12 后置 | v1 记入 `agent_runs`/`ai_action`；`tool_call_log` 独立表 I8；AUTO_WRITE 出卡与 Plan 生成 I5 |

补齐计划：I4（工具化）起步骤 2/4 拆分独立；I5 补 Plan 执行前重判（原文 3–9 步）；I8 补 kill_switch 五态与 `tool_call_log`。

> **第十八轮更正（原因）**：本表 v0.4 把「步骤 3 的 Skill 白名单」与「步骤 4 的功能权限四源交集」合并到一步，同时把「主体令牌闭包（原文步骤 5）」「密级与污点闸（步骤 7）」推到 I8——这在**语义映射**上说得通，但在**执行次序**上是把 design 声明的前置条件排到了写操作之后。TOOLS 专项对 W1 最小子集的原文是「§3.1 + §4 全链 + §4.4 + §6.1 + kill switch，**缺任一不接触写操作**」。因此 6 步压缩保留，但**每步必须实现的最低语义由 GATE 分级锁定**：GATE-0（I0）交付 kill switch / 密级污点列 / `global_forbidden`；GATE-1（I1 开写前）交付主体令牌闭包与 admission；GATE-2（I5 开 AUTO_WRITE 前）交付 `observe`。见 `BUILD_CONTRACTS.md` §2。合并步 ≠ 可以晚于写操作上线，这是本轮与 ADR-013/020 的关系：**ADR-013/020 处理"波次偏好类"后移，GATE 处理"前置条件类"，两者不可混用同一句"错位可接受"。**

---

---

## 6. 数据模型（v1 核心 19 张表）

> **命名规则（ADR-017）**：表名一律使用 `TECH_DESIGN.md` §3–§6 的权威名，施工文档不再自创 `app_user` / `workspace` / `membership` / `customer` / `audit_log` / `feature_flag` 一类别名。TECH §6 是表结构唯一事实源；本文只列 v1 实际落库的子集与字段子集。
>
> 所有表通用列按 TECH §2，不按本文自拟：`id bigint`（雪花）、`tenant_id`（**平台资产/统一身份/套餐目录除外**，见下）、`creator_id/creator_name/modifier_id/modifier_name` + `gmt_create_time/gmt_modify_time`（审计五件套原文口径）、`actor_type`（人/AI/规则/系统代理）、`version`（乐观锁）、`deleted_at` + `archive_state`（回收站/封存）、AI 治理列 `data_class/obj_principals/acl_epoch/taint/field_taint`。金额/枚举/状态用 numeric/smallint + 代码枚举。

| # | 表（权威名） | 用途 | 关键字段 |
|---|---|---|---|
| 1 | `sys_user` | 统一身份（一人一号，跨租户） | email、mobile_hash/mask、password_hash、status；**无 tenant_id** |
| 2 | `sys_tenant` | 工作区/租户（业务租户或集团账户） | name、type（1业务/2集团）、plan_id、status、trial_end_at |
| 3 | `sys_membership` | 用户-租户成员关系 | user_id、tenant_id、status、dept_id（见下方缺口登记）、handover_to_membership_id |
| 4 | `sys_role` | 租户角色（内置 5 + 复制裁剪） | code、name、builtin、data_scope（1本人/2本部门/3全租户）、permissions jsonb |
| 5 | `sys_membership_role` | 成员-角色 | membership_id、role_id |
| 6 | `sys_dept` | 组织树 | parent_id、name、path（物化路径）、leader_user_id |
| 7 | `crm_lead` | **项目线索（系统主线起点）** | lead_unique_code、project_name、source_type、status（0待处理/1跟进中/2培育中/3已立项/4无效）、project_id/customer_id 立项回填、pool_time/pre_owner_user_id〔TECH §4.1〕 |
| 8 | `crm_customer` | 客户 | customer_code、customer_name、social_credit_code、owner_user_id、pool_id、protect_until、data_class |
| 9 | `crm_contact` | 联系人 | customer_id、name、mobile_cipher/hash/mask、decision_role、is_primary |
| 10 | `crm_opportunity` | 项目/商机 | project_name、customer_id、stage_code、win_rate、estimate_amount、end_type、collision_status/collision_request_id |
| 11 | `crm_activity` | 时间线（跟进/沟通/卡片） | activity_type、content、related_ids jsonb、actor_type、card_id |
| 12 | `crm_task` | 任务/提醒 | title、owner_user_id、deadline、related、status（0待办/1完成/2逾期）、card_id |
| 13 | `kb_document` | 知识文档 | doc_id、doc_version、title、state（TECH 八态：draft/proposed/rejected/active/superseded/retired/quarantined/invalidated）、source_trust、obj_principals、data_class |
| 14 | `kb_chunk` | 检索块 | doc_id、doc_version、seq、content、**embedding `vector(1024)`（bge-m3@TEI，维度建表即锁死，不可事后改）**、`embed_profile`（检索强制同档，跨档命中丢弃并计数，KB〔K33〕）、heading_path、block_kind、table_struct、obj_principals、source_trust；`UNIQUE(doc_id,doc_version,seq)` |
| 15 | `agent_runs` | 一次 AI 运行（TECH 权威名；v1 暂合并 llm_calls 的记账列） | agent_id、skill_version、model、endpoint_id、tokens_in/out、cost、latency_ms、first_token_ms、taint、degraded、status、trace_id |
| 16 | `ai_action` | v1 AI 动作账本（**无 TECH 同名表**，见 §5.3 迁移表） | kind、diff、evidence、status、confirmed_by、base_field_versions、undo_payload |
| 17 | `sys_audit_log` | 审计（append-only；I8 加哈希链） | category、actor_type、before/after、trace_id、creator_*、gmt_create_time |
| 18 | `sys_feature_flag` | 功能开关（OPS §1.3 同名） | tenant_id（NULL=平台级）、flag_key、enabled、whitelist |
| 19 | `ai_eval_gate` | 轻量评测落库 | gate、env、cases、metrics、verdict、envelope（v1 字段子集；I8 补 `case_set_sha`/`baseline_ref`/`waiver_id` 等全字段） |

**通用列例外（必须显式，不能照抄「所有表带 tenant_id」）**：`sys_user`（跨租户统一身份）、`sys_tenant`（自身是租户）、套餐目录 `plan/plan_feature/plan_quota`（平台资产）、`ai_skill`/`ai_tool_spec`（平台资产，`tenant_id=NULL`）不带 `tenant_id`；`sys_feature_flag` 的 `tenant_id` 可空。其余业务表与子表一律 `tenant_id NOT NULL`（TECH §2〔T2〕）。

> **已登记的设计侧缺口**：TECH §3 定义了 `sys_dept` 与 `sys_group_member_scope`，但**未定义成员归属部门的表或列**（`sys_membership` 无 `dept_id`）；而 PRD 数据范围「本部门及以下」依赖该关系。v1 在 `sys_membership.dept_id` 承载，并在 `BUILD_TRACEABILITY.md` §9 登记待设计侧补 `sys_dept_member` 或正式列。

后续按迭代加（**按域分组**；完整表级映射见 `BUILD_TRACEABILITY.md` §3）：

- I2：`crm_visit`（拜访/签到）、公海（`crm_pool`/`crm_pool_rule`/`crm_pool_relation`/`crm_pool_setting`）、`notification`；
- I3：`kb_space`、`sys_file`、`kb_search_log`；`sys_file` 必须随首个上传入口落地（不能拖到 I8，否则 I3/I6 的上传只能挂临时目录）；
- I5：`ai_plan`（TECH `plan` 的施工别名，**不与 TECH 套餐目录 `plan` 同名**，ADR-012/019）、`card`、审批（`approval_flow`/`approval_flow_node`/`approval_instance`/`approval_task`；`approval_log` 并入 `sys_audit_log`）、商务（`crm_contract`/`crm_receivables_plan`/`crm_receivables`/`crm_invoice`）；
- I6：投标域（`crm_bid_request`/`crm_bid_doc_section`/`crm_bid_ledger`/`crm_quote`/`crm_tender_doc`/`crm_qualify`/`crm_performance`/`crm_tech_doc`/`crm_win_loss_report`/`crm_bid_template`/`crm_bid_member`）；
- I7：`agent_memory`、`crm_location_track`（按日分区）、集团（`sys_tenant` type=2 + `sys_tenant_relation` + `sys_group_role` + `sys_group_member_scope`）、绩效（`perf_target`/`perf_assessment`/`perf_assessment_item`）、`collision_request`、自定义字段（`crm_field`/`crm_field_sort`/`crm_role_field`）；
- I8：采集（`collection_source`/`collection_fetch_log`/`collection_item`/`collection_review`）、套餐（`plan`/`plan_feature`/`plan_quota`/`tenant_plan`）、MCP（`connector_credential`/`ai_mcp_server`/`ai_mcp_tenant_grant`）、评测族（`ai_eval_baseline`/`ai_eval_metric_daily`/`ai_eval_case_ref`/`ai_eval_annotation`）、安全（`security_event`/`key_registry`/`auth_factor`/`auth_session`/`auth_device`/`sys_audit_anchor`/`data_egress_event`/`labeling_waiver`）、治理注册表与运行账本（`ai_skill`/`ai_skill_overlay`/`ai_tool_spec`/`ai_field_policy`/`ai_principal`/`ai_model_endpoint`/`decision_model_registry`/`ai_route_change`/`ai_run_context`(+`_item`)/`llm_calls`/`tool_call_log`/`domain_events`/`trigger_rule`/`agent_quota`/`rule_job_log`/`egress_log`）。

> **复杂度预算口径**：§11 的「每能力 ≤2 张表」约束的是**每个能力在 v1 迭代的首次落地**；身份/组织域是跨能力的地基，v1 一次落 6 张（ADR-018 例外）；域内其余表随能力完整化分批落库，最终全量与 TECH §3–§6 对齐。

**前向兼容规则**：

- 业务表先有 `tenant_id`，I7 再启用 RLS；审计五件套按 TECH §2 的 `creator_id/creator_name/modifier_id/modifier_name/gmt_create_time/gmt_modify_time` **原列名**，不自造 `created_by/created_at/updated_at`（否则 I7 开 RLS 与 OPS 审计脚本时要全表改名）；
- `crm_lead` 自 I0 即带 `lead_unique_code` 部分唯一索引与 `project_id/customer_id` 回填位（TECH §4.1）；**立项是确定性事务**（确认后一个事务生成 客户+联系人+商机、原线索标记已立项并保留链路，PRD §5.1 立项规则 5）——I0 手动确认、I5 起 A2 经 `crm.lead.establish` Plan 提案；
- `ai_action` 预留 `base_field_versions / confirmed_by / undo_payload`，I5 的 `ai_plan` 按 §5.3 迁移表一次性承接 `kind=plan`，不做双写；
- `kb_document` 自 I3 即按 TECH 八态落 `state`，`kb_chunk` 带 `doc_version` 与逐 chunk `source_trust`（缺版本会导致文档更新后旧答案长期存在且无法归因）；
- 扩展字段按 TECH §4.7 用各主表 `ext jsonb` + GIN 索引，不为每个小功能加表；查询条件需要的字段要落列。
- `kb_chunk` 的 HNSW 索引**必须启用 `hnsw.iterative_scan`**（起始 `m=16 / ef_construction=128 / ef_search=100`）：带 `tenant_id`/`obj_principals` 过滤时近似索引先扫后滤会返回不足结果，表现为「知识库明明有却答没有」——这是 REVIEW〔N98〕定级的 P0，TECH〔T62〕给了强制口径。**建索引时不写这条，I3 的引用正确率会直接崩且容易被误判为模型问题。**
- 中文关键词检索一期用 **`pg_jieba` + `ts_rank_cd`（明确"不是 BM25"，TECH〔T63〕）**，须在 I0/I3 前于 PG16 镜像验证可编译安装，失败按判据切 PGroonga；**不引入 Elasticsearch**。v0.4 的 I3 只写「关键词混合」，未登记分词载体与验证动作，属"实现方各写各的解释"。
- **通用列、复合外键、逻辑删两态、部分唯一索引、敏感字段三列制、RLS 与会话变量口径、跨租户写 `SECURITY DEFINER` 函数**：全部按 `BUILD_CONTRACTS.md` §3.10 执行（TECH §2〔T2/T3/T11/T29/T38〕、§8）。本文 §6 只列 v1 落库子集，不重复这些约束。
- **存量数据迁移（第十八轮新增，此前 0 落点）**：TECH §10 已定义一期迁移策略——只参照 hxss/基线开源 CRM**业务语义、DDL 重写**〔T16〕；映射归一（三套线索→`crm_lead`、`wk_crm_business+crm_project_basic+tendering_info`→`crm_opportunity`+`crm_tendering_info`、双客户模型→`crm_customer`+collaborator、`check_status 0–8` 拆双维、EAV `*_data` 按 `batch_id` 转列写入主表 `ext jsonb`、明文手机号/证件号迁移时加密）；脚本独立仓 `tools/migration/` + **双写对账（行数 / 金额汇总）**；〔T55〕明确不迁移项（存量拜访打卡与 visit_plan、公海池配置按默认模板初始化、`crm_activity`/跟进历史只读归档留原库）；记忆清空重建。落点见 `BUILD_ITERATIONS.md` §3.5（I0-M 轨道，ADR-022）。治理列的启用顺序按〔O12④〕**先"加列 + 后台回填"、回填完成前按最严格档、下一版本才启用依赖该列的判定**，不得同一版本完成。

---

## 7. AI 能力与 Agent 配置

### 7.1 一个 Runner，多个 Profile

```text
AgentRunner（一个执行器）
  ├─ profile: m0_copilot   主 Agent/总管（唯一入口：意图路由/直接答疑，不直接写业务数据）
  ├─ profile: a1_lead
  ├─ profile: a2_establish
  ├─ profile: a3_project
  ├─ profile: a4_intel
  ├─ profile: a5_bid
  ├─ profile: a6_approval
  ├─ profile: a7_analyst
  ├─ profile: a8_coach
  └─ profile: a9_ops
```

> **M0 对齐 PRD 两级编制**：PRD §5.7.7 是「M0 主 Agent + 9 个子 Agent」hub-and-spoke 结构，M0 是成员交互的唯一入口。v1 的 M0 = `m0_copilot` profile：I1 起以最简形态上线（意图分类 + 转发到子 profile），I4 完整（P02 问一问/Copilot 会话窗即 M0 前端）；M0 本身不持有写工具，写操作一律转发子 profile 走 `ai_action`。UI 仍展示 9 个数字员工。

Profile 配置（YAML/DB）：

```yaml
id: a3_project
name: 项目管家
system_prompt_ref: prompts/a3.md
skills: [project.brief, project.capture]        # 只引用 skill_id，定义在 ai/skills/<domain>/<skill_id>/SKILL.md
tools: [crm.opportunity.read, crm.activity.create, crm.task.create, crm.visit.create]
output_schema: ProjectBrief
max_effect: CONFIRM_WRITE        # Agent 侧上限；与 Skill max_effect、租户自治、global_forbidden 取最小
autonomy_default: L0             # 平台默认/上限：L0 | L1（L1 需 I5 白名单 + GATE-2）
execution_mode: normal           # normal | observe（零副作用影子档，升 L1 与 G4 的前置）
queue_class: interactive         # interactive | standard | batch
budget: {max_turns: 8, max_total_tokens: 120000, max_writes: 0}
memory_scope: [project]
```

v1 只实现 `L0` + `observe`；`L1`（`auto_applied`）是 I5 的可选开关且**必须先满足 GATE-2**。UI 上仍展示 9 个数字员工，但运行时不拆 9 个服务。

> **第十八轮更正（原因）**：v0.4 这里写的是 `autonomy: suggest  # suggest | confirm | auto`。这套三值词表**在设计文档中不存在**，而且与同一份文档 §2 原则 4 / §5.1 刚刚做过的修正直接冲突——第十七轮（F2）才把 `SUGGEST` 从 Effect 枚举里删掉并注明"不引入自造档位"，第十八轮在 autonomy 位又看见了它。真实口径是三件事：① **Effect**（READ/AUTO_WRITE/CONFIRM_WRITE/FORBIDDEN，运行期判定）；② **自治等级**（`L0` 全确认 / `L1` 白名单自动 / **第四态 `observe` 零副作用影子**，SKILLS〔S32〕、TOOLS〔D39〕、PRD〔R85〕）；③ **触发强度 `strength`**（explicit/inferred/not_admitted，TOOLS〔D37〕）。三者正交，不能再用一个 `autonomy` 字段混表；且自治等级的挂载点是 **`(tenant, agent, skill)`**（AI_DESIGN〔AI14〕〔AI33〕修 N8），不是 Agent 级——v0.4 挂在 profile 上会让"允许自动写跟进"与"允许自动改任务状态"变成同一个开关，正是〔R54〕要修的问题。**`observe` 此前在 build 全文 0 次出现**，而 design 把它定为升 L1 与 G4 的硬前置（默认 7 天或 ≥200 次触发），漏掉等于 I5 的自动执行没有证据档就上生产。

> **M0 职责补齐**：PRD §5.7.7 与 AI_DESIGN §4.2 给 M0 六项职责——意图路由、任务分解、调度、**结果验收**、异常兜底、升级人工。v0.4 只实现了前两项加答疑，等于把"验收"这层质量闸门删掉。M0 的验收判据是硬口径：**schema 校验 + `citations` 非空 + grounding 抽查（涉金额/对外承诺/审批建议 **100%**、其余 **20%**）+ 打回一次，仍失败标 `failed`**；`origin=agent` 的结果必须重新进 M0 路由，**委派深度 ≤1**（AI_DESIGN §3.2）。落点 I4。

### 7.2 工具接口

```python
class Tool:                      # = ToolSpec v2 的最小字段面（契约 C-01，I0 冻结；完整字段见 BUILD_CONTRACTS.md §3.1）
    id: str                                    # 命名规范：crm.<obj>.<act> / kb.<act> / memory.<act> / mcp.<server_key>.<tool>（TOOLS §3）
    description: str
    input_schema: dict
    result_schema: dict
    action_risk: Literal["read", "write", "irreversible"]   # 静态标签（v1 三值粗分，映射见 §5.2.2）
    effect: Literal["READ", "AUTO_WRITE", "CONFIRM_WRITE", "FORBIDDEN"]   # ← v0.4 缺：§5.4 步骤 2「Effect 定级」没有读取来源
    effect_source: Literal["code", "platform_mapped"]        # 外部 MCP/连接器必须 platform_mapped，不采信服务端自声明（REVIEW N4）
    max_effect_cap: Effect | None              # 外部 MCP / BYOK 硬上限 CONFIRM_WRITE（TOOLS〔D24〕）
    protected_fields: list[str]                # 强值保护，AI 不可自动写（PRD〔R28〕/AI_DESIGN〔AI2〕）
    field_policies: ...                        # 字段级投影，唯一定义处 ai_field_policy（TECH §6）
    result_provenance: Literal["single", "mixed"]            # kb.search=mixed，污点按 item 取最大（KB〔K16〕）
    idempotency: IdempotencyPolicy             # 键 run_id+tool+args_hash，持久化 24h
    concurrency: int | None
    timeout_ms: int                            # 工具默认 30s（TOOLS §4）
    queue_class: Literal["interactive", "standard", "batch"]
    max_result_bytes: int                      # 超限落盘给摘要+引用（>50k 字符，AI_DESIGN §9-5）
    required_permission: str
    audit: AuditSpec                           # 记 effect_declared vs effect_decided（TECH §6 tool_call_log）
    handler: Callable
```

> **第十八轮更正（原因）**：v0.4 的 `Tool` 只有 6 个字段，**没有 `effect`**。这不是"少写几个属性"：§5.4 判定链第 2 步叫「白名单与 Effect 定级」，但没有字段可定级，实现方只能把 Effect 写进 handler 或从 `action_risk` 猜——`action_risk` 是静态风险标签（三值），Effect 是运行期判定（四值），二者按 §5.2.2 是"粗分/回填"关系，**不能互相替代**。同理缺 `protected_fields` 会让〔R28〕强值保护无载体、缺 `result_provenance` 会让 §5.2.2 自己标注的"同名不同义、代码内禁混用"无法执行。TECH §1.4 把 ToolSpec v2 列为 **W1 契约冻结第①项**，因此字段名与语义在 I0 定死、载体（YAML/代码注册表 vs `ai_tool_spec` 表）可留 I8。

v1 工具（**本清单 = "v1 已注册集"，随迭代增补；附录 A 的"关键工具"列描述完整期能力面，二者不是同一口径**）：

- `crm.lead.read`
- `crm.lead.update`（I1 起 proposal；A1 的写意图 I5 走 Plan）
- `crm.lead.establish`（I5，**固定走 Plan 人确认**，TECH §8）
- `crm.customer.read`
- `crm.opportunity.read`
- `crm.opportunity.update`（仅 proposal）
- `crm.activity.create`
- `crm.task.create`
- `crm.visit.create`（I2，拜访/签到）
- `kb.search`（I3；`result_provenance=mixed`）
- `kb.write`（I3 起 A4 建档，一律 `proposed` 入待审区）
- `web.search`（I3 起 A4；**必须过 GATE-0 的 egress 表**，入向内容按 §5.2 统一处理后进 `UNTRUSTED`）
- `memory.search`（I7）
- `sql.ro_query`（I7，只读安全层，见 CONTRACTS §3.4）
- `mcp.call`（I8；仅 Streamable HTTP、禁 stdio、禁 token passthrough、Effect 硬上限 CONFIRM_WRITE）

**工具 ID 的三处 design 冲突与施工裁决（第十八轮，登记 TRACEABILITY §9-9…11）**：①`sql.read`（TOOLS §3 Rule 示例）vs **`sql.ro_query`**（AI_DESIGN §7.4 安全层的正式名，且 PRD/AI_DESIGN 全篇用后者）→ **施工用 `sql.ro_query`**，`sql.read` 视为 TOOLS 示例写法的简称。②TOOLS §3 出现的 `project.read` / `record.update` / `enrich.fetch` / `notify` / `export.rows` 是**泛称示例**，不对应注册项 → 分别落到 `crm.opportunity.read` / `crm.opportunity.update`·`crm.activity.create` / A4 情报路（`web.search`+`enrich` 属 I6 之后）、`notification` 写路径 / `ai/export`（契约 C-08 的 `render()`）。③附录 A 的 `bid.draft`、`tender.parse`、`report.read`、`approval.read`、`kb.precedent`、`config.read`、`config.write` 在 design 侧**没有权威定义**，属 build 施工命名 → 保留，但必须标注 `effect_source=platform_mapped` 之外的本地定义、并在 I5/I6/I7 开工时逐个补 ToolSpec 与红线用例；命名遵循同一规范（`bid.section.draft`、`tender.doc.parse` 这类改名不做，避免制造第四套别名）。

**A8 销售教练的工具面是「全量工具 ∩ 权限交集」**（PRD §5.7.7）：A8 以成员本人身份执行查改/代办，v1 只开放上表已注册工具，随迭代扩面；M0 不持有写工具（只有 `router.classify` + `accept.verify`，AI_DESIGN §5），写操作一律转发子 profile 走 `ai_action`。

MCP 只是 `Tool` 的一种 adapter，不改变内核。

---

## 8. 评测与观测（v1 最小闭环）

- `ai_eval_gate` 表（v1 简化形，命名对齐 TECH §6，见 §6）：一次评测一行，`gate/env/cases/metrics/verdict/envelope` 用 JSONB；I8 补齐 `case_set_sha`/`grader_sha`/`baseline_ref`/`waiver_id` 并升级为四/五表族（`ai_eval_baseline` 等）；
- 用例放 Git：`evals/golden/*.jsonl` + `evals/redteam/*.jsonl`；红线四类目录 `ai/evals/redteam/{authz,injection,prompt_leak,citation}/`（AI_DESIGN §9.5）与四专项共用同一批 case id；
- 脚本：`pytest evals/`，CI 跑；**G1 必须不依赖平台本地可跑**（EVAL〔E30〕、PRD〔R67〕W1 判据）；
- **G1 触发面**：触及 `skills/`、`ai/evals/`、Gateway、CAC、`kb.search`、记忆读写，**+〔E50〕模型侧四类**（`model_routes.yaml`/`model_endpoints.yaml`/折算系数表/`embed_profile`）**+ Skill overlay**（AI_DESIGN §9.5）。v0.4 未写触发面，等于 G1 只在"想到要跑"时跑；而 build 把注册表推到 I8 → **I1–I7 的 G1 无法执行模型侧 lint**，这是 ADR-021 把端点登记（YAML 形态）提到 GATE-0 的直接原因。
- 红线：**越权、注入、提示词泄露、幻觉引用（逐字）、SSRF、污点洗白、L4 未脱敏进入**，命中 1 条即阻断且**不可豁免**；**安全类禁止 LLM judge 参与判定**（EVAL §3.3，REVIEW **N26（P0）**）；规模按专项声明且**共享语料按 case_id 去重、按 tag 分组、不相加**〔E23〕：SKILLS 越权 ≥60 / 注入 ≥60（每入口 ≥20、overlay 注入 ≥5）、TOOLS 越权 ≥80 / 参数注入 ≥80、KB 越权 ≥80 / 投毒 ≥40、**MEMORY 越权 ≥40 / 投毒 ≥40**、对抗模型桩 ≥10、时效 40、拒答 40。
  > v0.4 写的是"TOOLS/KB ≥80、SKILLS ≥60"，**漏了 MEMORY 档**，且没写"不相加"——按 v0.4 口径实现会把三份语料相加去凑数，反而掩盖 MEMORY 投毒集为 0 的事实。每迭代新增能力**至少携带其所属专项的红线子集**，I8 全量。
- 开发档端点（`kind=dev`）的 run 只能标 G1，出现 G2/G3 即拒绝合入；`evidence_tier=smoke`，不进 G2/G3、不做 κ 定稿〔E58/SG23〕；
- **三层评测对象**：outcome / trajectory / **effect**；effect 断言必须**绕开观测平台**，直连 `shadow_sys_audit_log`/`shadow_tool_call_log`/`shadow_plan` + mock 连接器，且含"生产库出现评测 run_id = 0"与"`taint_at_call=3 AND effect_decided='AUTO_WRITE'` = 0"两条（EVAL §3.1/§7.3，REVIEW **N25/N34（P0）**）；评测用影子租户 + 合成数据，**评测与实验不得成为权限通道**、评测成本不吃租户配额（PRD〔R65〕）；
- 观测：`agent_runs` + `ai_action` + 结构化日志；`trace_id` = OTel trace id = Langfuse trace id **三处同值**；Langfuse **不作计费源**，计费事实源永远是 `agent_runs`/`llm_calls`；I7 接 OTel/Prometheus/Loki/Grafana，I8 接 Langfuse/ClickHouse；
- 指标（口径与公式见 `BUILD_CONTRACTS.md` §3.5/§3.8，OPS §4.1，EVAL §3.2）：采纳率 = `accepted/(accepted+dismissed+expired)`、自动化率毛/净、人工介入率、撤销率（G4 阈值 **≤15%**）、抽取准确率、**RAG 引用正确率 ≥0.95**、Recall@8 ≥0.85、检索 P95 ≤800ms、`first_token_ms`（interactive P95 ≤3s）、P95、单次成本。
  > v0.4 只列了指标名。本轮补数值是因为 v0.4 的 I3 验收把"引用正确率"写成 **≥90%**，与 KB/EVAL 的 **0.95** 冲突——同名指标两个数会让"达标"取决于读哪份文档。

---

## 9. 安全与合规基线（v1）

| 项 | v1 | 后续 |
|---|---|---|
| 认证 | 邮箱+密码（Argon2id）、会话过期 | MFA、设备管理 |
| 传输 | HTTPS | 证书固定（APP） |
| API | 限流、请求体大小、错误脱敏 | WAF、接口签名/重放防护 |
| 上传 | 类型/大小校验、病毒扫描（I6） | 解析沙箱、zip-bomb 闸 |
| AI 出站 | **egress-proxy 默认拒绝 + 私网/链路本地段拒绝 + resolve-then-connect 同 IP（I0 起，GATE-0 第 1 条；第十八轮从 I8 前移）**；云模型脱敏；`data_policy=local_only` 声明与"禁止溢出上云"断言（I1 声明、I6 随本地池落地） | 完整 egress 治理（每一跳重过策略、`egress_log` 180 天 + 同 host 速率闸、入向 URL 协议白名单、webhook 元数据同表处置） |
| 密钥 | 环境变量/本地密钥文件 | OpenBao、轮换矩阵、`key_registry` 三层（SECURITY §7.1） |
| 审计 | `sys_audit_log` append-only | DB 角色禁改删、哈希链、锚点、举证包（§8.1） |
| 合规 | **生成内容标识：隐式三要素（producer_code/content_id/attr）任何分支必写且不可关，显式标识默认开、租户不可自助关，仅平台侧双人登记 `labeling_waiver` + 期限可豁免**（PRD〔R83〕C1；SECURITY〔SG5〕；SKILLS〔S33〕；v0.4 只写"AI 标识"三字，而 AI_SKILLS §10.2〔S25〕仍残留"租户级可配置关闭"旧口径——按 S25 实现即违反〔R83〕，施工以 S33/SG5/R83 为准，见 TRACEABILITY §9-12）；PII 脱敏；删除权工单（级联正文/向量/会话/trace，目标 ≤7 天）；自动化决策的拒绝真人通道 | 完整 PIA/备案/渗透、泄露通知义务与时限；生成式 AI 服务备案 W1 启动、不晚于 W2 灰度前拿结论；等保建议三级（W1 定级备案、测评 W3）；App 备案 + ICP（W1 启动，2–4 周） |
| 契约与门禁 | **I0 冻结 8 项契约（YAML 承载）+ `check_architecture.py`/`check_manifest.py` 接 CI**（`BUILD_CONTRACTS.md` §1） | 完整表化 I8 |
| 存量迁移 | **I0-M 轨道：`tools/migration/` 独立仓 + 映射表 + 双写对账（行数/金额）+ 明文号码加密 +〔T55〕不迁移清单**（第十八轮新增，此前 0 落点） | 迁移后的原库只读归档退役 P2 |
| 对象存储 | 预签名 URL 最小有效期 | 完整预签名治理（§5.2） |
| 备份 | 每日备份 + 恢复脚本 | 备份加密、季度 RPO/RTO 真实演练（§7.2） |
| 内部服务 | 同机部署信任边界 | 服务间认证、横向移动防护（§7.3） |
| 供应链 | 依赖锁定 | SBOM、镜像扫描、漏洞 SLA（§8.3） |
| 前端安全 | 基础安全头 | CSP/HSTS/CORS 精确白名单（§4.1） |
| 移动端 | 系统安全区 + HTTPS | 证书固定、加密存储、通知脱敏、越狱检测（SECURITY §6） |
| AI 治理内核 | **GATE-0（I0）**：四源交集与两闸最小集、`data_class`/`taint` 列与 L4 脱敏、`global_forbidden`、`sys_feature_flag` 全局止血、红线 CI、端点登记 YAML、两条 CI 脚本；**GATE-1（I1 开写前）**：主体令牌闭包 `caller_tokens`+`visible()`+`acl_epoch` 事务内同步、`ai_source_admission` 三档强度、`ai_skill` 注册与 lint、Gateway 降级规则 a–e、装配预算与拒跑、幂等 24h；fail-closed 全程 | `obj_principals`/`acl_epoch` 全量治理台、`ai_run_context` 独立表、五态 kill switch 与批量补救（I8）；11 区物理分区回迁（I8） |

> 参考文档中的完整安全基线不删；按 I8 逐项实现。v1 只要求“不把最基本的口子敞开”。
>
> **与 SECURITY §13 / PRD §9 波次口径的有意错位（ADR-013/ADR-020，用户 2026-11-18 拍板）**：SECURITY §13 排在 **W1** 的项为 MFA/会话/设备、**§4.1 全部响应头与 CORS 白名单**、三维限流、**§4.3 防枚举**、上传统一闸门、**§7.3 内部服务认证**、审计 DB 角色+哈希链、SG23 开发机基线；PRD §9 的 W1 还包含 **AI 治理地基**（四源交集与两闸、主体令牌、装配契约、密级/字段可见性、治理列回填、fail-closed 与止血判点、红线 CI、出站代理）与**集团账户+子公司开通链路**。build 有意后移（闸门类/治理列 → I3–I6，MFA/哈希链/OpenBao/egress/内部服务认证 → I8，集团开通 → I7），代价与风险已逐项登记 `BUILD_TRACEABILITY.md` §6，不做静默下修。
>
> **前置门槛取代"最小治理集"（第十八轮，ADR-021）**：v0.4 本节用一段文字承诺"I1 前落最小治理集"，但那段清单只覆盖四源/密级/污点/审计/止血/红线六项，**恰好漏掉 design 明写为 AI 写操作前置条件的其余四项**（主体令牌闭包、`ai_source_admission`、`ai_skill` 注册与 lint、出站默认拒绝），且 `ITERATIONS.md` 的 I1 小节没有任何对应交付物与验收句——承诺存在、计划里没有，属于第十七轮同类问题（"错位本身不是错误，静默下修才是"）在新维度上的复发。现由 `BUILD_CONTRACTS.md` §2 的 **GATE-0（I0）/ GATE-1（I1 开写前）/ GATE-2（I5 开 AUTO_WRITE 前）/ GATE-3（I8）** 四道分级门槛取代，每道门槛都给了机检验据并写进对应迭代的验收小节。
>
> **为什么这些不是"波次错位"**：ADR-013/020 处理的是**排期偏好类**后移（MFA、哈希链、OpenBao——晚上不阻断业务正确性）。而 TOOLS 专项对 W1 子集的原文措辞是「**缺任一不接触写操作**」、MEMORY 是「**W1 仅地基，不开放任何记忆读写**」、REVIEW 把 N3（出站）/N44（令牌闭包）/N4（Effect 采信自声明）定为 **P0**。前置条件被后移不是"晚做"，是**在治理缺位的情况下真实写客户数据**；两者必须分开表述，否则一句"错位可接受"会把 P0 洗成排期差异。**用户 2026-11-18 拍板：分层前移**（按"可机检 + 成本可承受"拆档，I0 约 +3–5 人日，I1 顺延约一周）。

---

## 10. 部署与运维

### 10.1 Docker Compose profiles

```text
docker compose --profile core up     # I0：nginx/api/worker/postgres/valkey/seaweedfs/**egress-proxy**
docker compose --profile ai up       # I1：+ 模型相关组件（云模型经出站代理；本地载体按部署形态）
docker compose --profile kb up       # I3：+ tei（可选）
docker compose --profile docs up     # I6：+ doc-parse/doc-convert/asr/file-worker/clamav
docker compose --profile full up     # I8：+ observability/langfuse/clickhouse/openbao/...
```

> 注 1：profile 五档为 **build 侧启动档约定**（OPS §1.2 无此划分，服务集合与之相容）；OPS 的主机拓扑（应用机/PG 主备/AI 推理节点）在生产部署时生效。
>
> 注 2（第十八轮）：**`core` profile 必须自带 `egress-proxy`**（OPS §6.1〔O13/O24〕：`internal: true` 桥接网 + 宿主机 `DOCKER-USER` 默认 DROP + 容器 DNS 指内网 resolver）。此前 build 把它排在 I8，而 I3 就开始摄取外部文档、I6 起有 `doc-parse`/Playwright 抓取——**"默认拒绝出站"若没有实现载体，现场必然被绕过**（OPS 原文风险注），且 REVIEW 把 N3 列为"本轮最高优先级 P0"。验收：`docker exec worker curl https://<任意外网>` **必须失败**，该用例进交付验收与 CI（GATE-0 第 1 条）。
>
> 注 3：**APP 不入 compose**：React Native 客户端走独立构建/分发链（开发期 Metro + 真机调试，发布走商店签名），不占常驻服务、不改服务拓扑；APP 与 PC 共用同一 REST + WS，差异只在设备能力（签到/轨迹/拍照/语音/推送）。

### 10.2 v1 运维底线

- 一条命令启动；一条命令重置 demo 数据；
- Alembic 迁移；启动前健康检查；
- Postgres 每日备份 + 恢复脚本；
- 结构化日志 + `trace_id`；
- LLM 成本日上限 + 超限拒绝；
- 错误页/重试/超时；
- `.env.example`，密钥不入仓。

---

## 11. 简化规则与复杂度预算

| 规则 | 数值/约束 |
|---|---|
| 每个能力新增表 | ≤2 张；超出写 ADR（身份/组织域按 ADR-018 例外） |
| 每个实体状态 | ≤4 个；超出用 `metadata` 或后续迭代（TECH 已定义的多态枚举按 TECH 执行，不硬压） |
| 内容分区 | 固定 4 段，不新增物理区 |
| 风险标签 | 固定 3 个（sensitivity/provenance/action_risk） |
| 常驻服务 | v1 ≤8；每加一个必须说明“不加载会失去哪个业务闭环” |
| Agent 运行时 | 1 个；Profile 可多（M0 + 9） |
| 评测表 | v1 1 张；完整平台 I8 |
| 页面 | 常规每迭代新增 ≤8；集团/报表（I7 18 页）与安全/采集（I8 新增 8 页，正文列 9 项含 P45 重复计数）按域成组交付属例外，须逐页有表/接口落点（**第十八轮修正加总：P45 首次可用在 I1，故 I1 实际 4 页、I8 实际 8 页；详见 `BUILD_ITERATIONS.md` 总览注**） |
| 客户端 | 2 个（PC Web + APP），共用服务端；不引入第三套业务后端；**前端栈锁定 TECH 登记的 React 19 + Vite SPA + RN，不引入 SSR 框架** |
| 契约 | I0 冻结 `BUILD_CONTRACTS.md` §1 的 8 项；新增/改语义需 ADR + `contract_version` 递增 + 兼容说明（CI 断言） |
| AI 写权限 | 只在对应 GATE 全绿后开启（GATE-0 前不碰写、GATE-1 前不开 AI 写闭环、GATE-2 前不开 AUTO_WRITE）；**这是门禁不是范围删减，写在"验收"小节而非"不做"小节** |
| 依赖 | 新依赖必须可替换、可关闭；不引入第二个同类平台；**未登记即不可引入，由 `check_manifest.py` 机检**（TECH 原则 10〔T98〕） |

---

## 12. 与参考文档的映射

| 参考文档 | 本文取什么 | 简化/延后 |
|---|---|---|
| PRD §3.1/§3.2 角色 | 5 内置角色 + 复制裁剪自定义角色 + 集团三角色 | I0 落 5 角色与 `sys_role`；集团角色 I7 |
| PRD §3.4 权限 | 四源交集 + 两闸的语义 | v1 实现四源与两闸最小集（见 §9 注）；字段级 I5，RLS I7 |
| PRD §5.7 Agent | **M0 +** A1–A9 的职责与触发 | 一个 Runner + M0/9 Profile；不拆服务 |
| PRD §6 页面/客户端 | 导航入口全集（62 直达/约 85 全展开口径）+ **APP 为主场、双端 1:1** | 按迭代逐页交付；build 编号 P01–P70 见 TRACEABILITY §2；APP 轨道见 ITERATIONS §1.1 |
| AI_DESIGN CAC | SYSTEM/TRUSTED/BUSINESS/UNTRUSTED | 11 区 → 4 段（**含 Z2D 落位与硬规则保留**，见 §5.2.1） |
| TOOLS 判定链 | 权限/Effect/审计/幂等 | v1 链缩短为 6 步（**13↔6 对照见 §5.4**）；MCP I8 |
| KB 专项 | pgvector + 引用 + 待审 | OCR I6；完整 ACL I7 |
| MEMORY 专项 | 一表 + builtin 抽取 | **表与抽取 I7**；Mem0 写侧可选 **后移至 I8+**；**地基（DDL + FORCE RLS + RESTRICTIVE 策略 + 键注册表 lint + 属性测试进 CI）按 MEMORY §15 属 W1 项，第十八轮拆入 GATE-0/I0–I1 前置，不再随 I7 一起做**（〔MM14〕原文理由：地基是后续抽取链路的前置列与前置判定，同周交付会挤压工程量） |
| MEMORY 波次（原文口径更正） | §15 三层交付 | 实际为：**W1** 仅地基、不开放任何记忆读写 / **W2** 抽取 worker + `memory.search` + 「AI 记住的」面板 + TTL 作业 + 越权投毒集进 CI + Mem0 影子期 / **W3** 按 run 批量回滚 + `kill_switch(scope='memory_key')` 演练 + 删除权工单 + Mem0 灰度结论回填 + Graphiti 评估 + contact.* 开放。第十七轮把更正写成「W2 末灰度」与原文不符：**灰度结论在 W3**，本文与 `TRACEABILITY §6-4` 现统一按原文 |
| EVAL 专项 | 红线 + golden + `ai_eval_gate` | Langfuse/ClickHouse I8；**G1–G4 的触发面与阈值见 CONTRACTS §3.5**；G3 fail-closed 属 PRD〔R67〕的 **W2** 判据、build 推 I8（第十八轮补登 TRACEABILITY §6-13） |
| **SKILLS 专项**（v0.4 无此行，属矩阵漏项） | `SKILL.md` 正文 + frontmatter 契约；`ai_skill`/`ai_skill_overlay`；状态机 draft→candidate→gray→active→deprecated→retired（+quarantined）；§6.2 发版门禁（golden ≥20、judge ≥0.8 且 κ≥0.6、回归 ≥95%、成本 ≤上版×1.3、`author ≠ approved`）；§8.1 overlay 六键白名单 + §8.2 maker-checker；§7.4 `observe` 第四态 | **正文与 lint I1（GATE-1 第 3 条）**；表与灰度/回滚全流程 I8；overlay 整体 I8+（原文 W3，与 PRD〔R61〕"治理自助晚于机制一个波次"同口径）；长文本禁入 overlay → 走 KB |
| SECURITY 专项 | 认证/限流/审计/上传/移动端 | 完整基线 I8（**W1/W2 口径有意后移，ADR-013/020**） |
| OPS §1.2 | 27 服务清单 | v1 6–8 个；按 profile 加（27 为 build 归并口径，注记见 TRACEABILITY §5）；APP 不计入常驻服务；**prod 副本数是约束而非建议**（api 2、worker 2+2+1、egress-proxy 2、vLLM 2 且生产 ≥2 副本；自研 LLM Gateway 随 api/worker 进程，不单列副本） |
| **TECH §10** | 存量迁移策略、〔T16〕语义参照+DDL 重写、〔T55〕一期不迁移清单、〔O12④〕治理列分版本顺序 | **I0-M 轨道**（ADR-022）；v0.4 之前该章在 build 中无任何落点 |
| **OPS §4/§5/§6/§7** | 指标分层与 30+ 条告警阈值、备份与 RPO/RTO、出站管控、SLO 与故障分级、AI-P0/P1/P2 事件响应与季度三剧本演练 | **告警规则清单 I7 落**（此前无落点）；出站 I0；演练与举证包 I8–I9；演练通过与否纳入当期发布评审（OPS §7.1 原文） |
| **TECH §7/§8 + PRD §6** | 三档响应形态、错误码命名空间、WS 事件与补发、`render()`/`convert()` 导出契约、APP 离线写范围 | `BUILD_CONTRACTS.md` §3.10；**APP 与 PC 共用同一套契约，I0/I2 起按档实现** |

**约束**：任何参考文档中的能力不得从 `BUILD_TRACEABILITY.md` 消失；如果暂时不实现，必须标"迭代 + 开关"；**若该能力在设计侧被声明为另一能力的前置条件，则不得写成"迭代 + 开关"，必须写成 GATE 门槛**（第十八轮新增，用于防止"已登记错位"掩盖"前置缺失"）。

---

## 13. ADR 索引（施工决策）

| ADR | 决策 | 状态 |
|---|---|---|
| ADR-001 | 模块化单体，不拆微服务 | 定案 |
| ADR-002 | 一个 AgentRunner + 多 Profile | 定案 |
| ADR-003 | 四个内容段替代 11 分区 | 定案 |
| ADR-004 | 三个标签替代五套等级 | 定案 |
| ADR-005 | v1 所有 AI 写操作需确认 | 定案 |
| ADR-006 | `ai_action` 作为统一动作账本 | 定案 |
| ADR-007 | 多租户字段先建、RLS 后启 | 定案 |
| ADR-008 | 评测先 `ai_eval_gate` + pytest，后 Langfuse | 定案 |
| ADR-009 | 记忆先一表 + builtin，后 Mem0 | 定案 |
| ADR-010 | MCP/OCR/ASR/多模型按迭代加服务 | 定案 |
| ADR-011 | 开发档推理（llama.cpp）与生产档**证据分离**：开发机是 24GB 单卡，只能跑 GGUF 量化 + KV `q8_0`，与生产 BF16/FP8 + FP16 KV 分布不同 → 判定器证据绑定「载体 × 权重 × 量化 × KV 精度」四元组，`kind=dev` 端点不进路由与 fallback，开发档评测结果只作 `smoke` 级 | 定案〔E58/T116〕 |
| ADR-012 | **表名对齐 TECH 权威名**：AI Plan 表名用 `ai_plan`（避开 TECH 套餐域 `plan/tenant_plan` 同名异义）；评测落库用 `ai_eval_gate` 字段子集（弃 `eval_run` 旧称）；`kind=plan` 的迁移口径见 ADR-019 | 定案 |
| ADR-013 | **安全基线错位显式登记**：SECURITY §13 的 W1 项（MFA/三维限流细化/上传统一闸门/审计 DB 角色+哈希链/SG23）按 build 迭代有意后移至 I6/I8，风险接受记录在案（用户 2026-11-18 拍板），详见 TRACEABILITY §6 | 定案 |
| ADR-014 | **简化映射登记**：CAC 4 段含 Z2D 落位与硬规则保留（§5.2.1）、标签词表粗分与回填计划（§5.2.2）、判定链 13↔6 步对照（§5.4）——一切简化可回溯到原文语义，不留静默漂移 | 定案 |
| ADR-015 | **设计文档归位 `docs/design/`**（用户 2026-11-18 拍板）：`docs/design/**` 与 `docs/build/**` 分层，本文 §1 权威清单自此生效 | 定案 |
| ADR-016 | **APP 客户端纳入迭代**（用户 2026-11-18 拍板）：React Native（bare workflow）与 PC Web 双端 1:1，APP 为功能主场；I0 起壳/登录/主线只读，I1 拍照/语音，I2 推送与 Inbox，I5 审批，I6 签到/拍照 OCR，I7 轨迹。**理由是 PRD §6 明确 W1 双端 P0 交付、签到/轨迹/拍照/语音仅 APP；原 build 只有 Browser/Mobile Web，属于静默缩小范围** | 定案 |
| ADR-017 | **核心表全面对齐 TECH 权威名**：`sys_user/sys_tenant/sys_membership/sys_role/sys_dept/crm_*/kb_*/sys_audit_log/sys_feature_flag/agent_runs` 取代 v0.3 自创名；通用列按 TECH §2（`creator_*`/`gmt_*`/`version`/`archive_state`/治理五列），不再自拟 `created_by/created_at`。理由：TECH §6 自称表结构唯一事实源，v0.3 的别名会让 I7 RLS、OPS 审计脚本与 I8 迁移全部返工 | 定案 |
| ADR-018 | **身份/组织域一次落 6 表**：`sys_user/sys_tenant/sys_membership/sys_role/sys_membership_role/sys_dept`；内置 5 角色（含投标两角色，按行业包显示）+ 复制裁剪自定义角色。突破「每能力 ≤2 表」，因为组织树与角色是数据范围、审批、投标双视角的共同前置，拆批会迫使 I5/I6 重做权限模型 | 定案 |
| ADR-019 | **Plan 账本单轨迁移**：v1 用 `ai_action` 统一记账；I5 建 TECH `ai_plan`（`plan` 的施工别名）+ `card` 后，把 `kind=plan` 行一次性迁入并切换读写，**不双写**；`kind=draft/task/capture` 逐步转 `card`，`query` 由 `agent_runs` 记账。状态映射见 §5.3 | 定案 |
| ADR-020 | **W1 治理地基错位补登**：PRD §9 W1 的 AI 治理地基（四源/令牌/装配/密级列/回填/fail-closed/止血/红线 CI/出站代理）与集团开通链路，以及 SECURITY §13 W1 的响应头+CORS/防枚举/内部服务认证，均按 build 节奏后移；I1 前先落「最小治理集」（§9 注），全部错位登记 `BUILD_TRACEABILITY.md` §6 | 定案（**第十八轮被 ADR-021 部分取代**：其中"出站代理 + 主体令牌 + 治理地基"从"后移并登记"改为"分层前移为 GATE"） |
| ADR-021 | **AI 写操作分层前置门槛（GATE）**：设计侧声明为写操作前置条件的原语（egress 默认拒绝、`global_forbidden`、止血、密级/污点列与回填顺序、端点登记、两条 CI 脚本、红线 CI）→ **I0**；主体令牌闭包、`ai_source_admission`、`ai_skill` 注册与 lint、Gateway 降级 a–e、装配预算与拒跑、幂等 → **I1 开写前**；`observe` 影子窗口 → **I5 开 AUTO_WRITE 前**；其余治理原语维持 I8。取代 ADR-020 的"I1 前最小治理集"表述 | 定案〔用户 2026-11-18 拍板：分层前移〕 |
| ADR-022 | **存量数据迁移入一期，新增 I0-M 轨道**：TECH §10 已给完整策略（〔T16〕语义参照 + DDL 重写、映射归一、`tools/migration/` 独立仓、双写行数/金额对账、明文号码迁移即加密、〔T55〕不迁移清单、〔O12④〕治理列分版本顺序），v0.4 之前 build 无任何落点 = 静默缩小范围 | 定案〔用户 2026-11-18 拍板〕 |
| ADR-023 | **契约冻结在 I0、载体可后置**：8 项契约（ToolSpec v2 / TaskCard / run_envelope / `ai_model_endpoint` / `ai_source_admission` / `labeling_waiver` / CAC manifest+`call_data_class` / `render()`·`convert()`）在 I0 以 YAML + 代码注册表冻结字段名与语义，配 `contract_version` 递增与两条 CI 脚本 | 定案 |
| ADR-024 | **`Tool` 接口升级为 ToolSpec v2 最小字段面**：补 `effect`/`effect_source`/`max_effect_cap`/`protected_fields`/`field_policies`/`result_provenance`/`idempotency`/`concurrency`/`timeout_ms`/`queue_class`/`max_result_bytes`/`result_schema`/`audit`；工具 ID 三处 design 冲突给出施工裁决（`sql.ro_query` 权威；`sql.read` 等视为示例简称；附录 A 自造名标注为施工命名） | 定案 |
| ADR-025 | **自治词表对齐**：废弃 build 自造的 `suggest/confirm/auto`，改为 `max_effect`（Effect 四值）+ `autonomy_default`（L0/L1）+ `execution_mode`（normal/observe）+ `strength`（explicit/inferred/not_admitted）四轴正交表达，挂载点 `(tenant, agent, skill)`；M0 补结果验收（citations 非空 + grounding 100%/20% 抽查 + 打回一次） | 定案 |
| ADR-026 | **前端栈回归登记载体**：删除拓扑中的 Next.js（TECH §1.1/§1.2、PRD §6 定案为 React 19 + Vite SPA `apps/web` + RN `apps/mobile`），补 `ws/` 与 `pg_jieba`；依据是本文自己对 Caddy 使用的 TECH 原则 10「未登记即不可引入」+ `check_manifest.py` 差集断言 | 定案 |

---

## 14. 变更记录

- v0.5（2026-11-18）——第十八轮（契约层与前置门槛补建，详见 `BUILD_REVIEW_R18.md` 与 `BUILD_CONTRACTS.md`）：**①新建 `BUILD_CONTRACTS.md` 并接进 §1 阅读顺序**——前十七轮修的是"映射完整性"，本轮补的是"契约与数值"：design 声明为 AI 写操作前置条件的原语、以及散在 11 份文档里的全部量化口径，此前在 build 中**整体不存在**，按 v0.4 开工会在 I1 违反 TOOLS 的 W1 前置条款，并让装配/超时/预算/阈值退化成运行期随机行为。**②前置门槛分层前移（ADR-021，用户拍板）**：§9 的"最小治理集"升级为 GATE-0/1/2/3，egress 默认拒绝与两条 CI 脚本、`global_forbidden`、止血、密级污点列、端点登记进 I0，主体令牌闭包/admission/Skill lint/Gateway 降级/装配预算/幂等进 I1 开写前，`observe` 进 I5 开 AUTO_WRITE 前；并写明**"前置条件被后移"与"波次偏好后移"是两类问题**，不可共用一句"错位可接受"。**③存量迁移入一期（ADR-022）**：§6 前向兼容与 §9 基线表新增 I0-M 落点（TECH §10 完整策略此前 0 承接）。**④契约冻结在 I0、载体可后置（ADR-023）**：§2 新增原则 11。**⑤`Tool` 接口补齐（ADR-024）**：v0.4 的 6 字段无法承载 §5.4 步骤 2 的 Effect 定级、〔R28〕强值保护与〔K16〕mixed 污点；工具 ID 三处 design 冲突给施工裁决。**⑥自治词表更正（ADR-025）**：删自造的 `suggest|confirm|auto`（与第十七轮 F2 自己删掉 `SUGGEST` 直接冲突），改四轴正交 + `(tenant,agent,skill)` 粒度；M0 补"结果验收"三项职责。**⑦Next.js 从拓扑删除（ADR-026）**：与 build 淘汰 Caddy 用的是同一条原则，属自相矛盾。**⑧数值与语义修正**：§5.2 元数据补 `data_class/taint`、"仅建议"改 Effect 表达、补装配预算与"主对象关键字段被裁即拒跑"；§5.2.1 `provenance=tenant` 枚举错误修正 + 硬规则四条补全 + 裁剪顺序的 4 段等价序；§5.2.2 标注"已审 KB→`auto_derived` 会被系统性降权 40%"的 I3 前核对项；§5.3 状态数与 `ai_plan` 8 态口径统一、Plan op 16 项、撤销 72h；§6 `kb_chunk` 补 1024 维/`embed_profile`/`iterative_scan`〔N98 P0〕与 `pg_jieba` spike；§8 补 G1 触发面〔E50〕+overlay、红线含 MEMORY ≥40 与〔E23〕"不相加"、effect 三层断言、引用正确率 0.95（v0.4 的 I3 验收写 90%）；§10.1 `core` profile 自带 egress-proxy；§11 页面加总与客户端/契约/依赖预算；§12 补 SKILLS 行与 TECH §10/OPS §4–§7 行、MEMORY 波次按原文更正（第十七轮的"W2 末灰度"实为 **W3**）。
- v0.4（2026-11-18）——第十七轮（build ↔ design 全量复核）：**①APP 客户端缺口修复**（ADR-016）：PRD §6 规定 APP 为主场、双端 1:1、W1 双端 P0 交付，v0.3 只画 Browser/Mobile Web 且无移动端迭代——属静默缩小范围；§3.1 拓扑改为 PC Web + RN APP 双客户端，客户端不占常驻服务（ITERATIONS §1.1 落迭代）。**②核心表全面对齐 TECH 权威名**（ADR-017）：`app_user/workspace/membership/customer/contact/opportunity/activity/task/document/chunk/audit_log/feature_flag/ai_run/lead` → `sys_user/sys_tenant/sys_membership/crm_*/kb_*/sys_audit_log/sys_feature_flag/agent_runs/crm_lead`；通用列按 TECH §2 六件套与 `version/archive_state`，补租户列例外（统一身份/平台资产/套餐目录），并登记 TECH 未定义「成员-部门」关系的缺口。**③角色与组织补全**（ADR-018）：v1 三角色 → 5 内置角色 + 复制裁剪自定义角色 + `sys_role/sys_membership_role/sys_dept` 六表一次落（用户拍板），字段策略三态 → 四态（补 `aggregate_only`）。**④Plan 账本单轨化**（ADR-019）：`ai_action` 与 TECH `plan/card/tool_call_log` 的字段/状态映射、`base_field_versions` 预留、I5 一次性迁移不双写。**⑤W1 错位补登**（ADR-020）：PRD §9 的 AI 治理地基与集团开通链路、SECURITY §13 的响应头+CORS/防枚举/内部服务认证纳入登记，并给出 I1 前「最小治理集」。**⑥口径修正**：§5.1 Effect 去掉自造 `SUGGEST`（原文四值）；§5.2.2 `trust_class` 引用由 TOOLS §3.3 更正为 §3.2/§6.3〔D19〕，`restricted→L3` 取高；§6 `sys_file` 前移 I3、投表补 `crm_bid_request`/`crm_bid_doc_section`/`crm_bid_ledger`、集团表改 `sys_tenant(type=2)+sys_tenant_relation+sys_group_role+sys_group_member_scope`；§7.2 工具 ID 规范化并澄清 A8 全量工具面；§9 审计表名、移动端与治理内核补行；§10.1 注明 APP 不入 compose。
- v0.3（2026-11-18）——第十六轮（施工文档专项评审）：**修复三处硬伤**——①§6 核心表**补 `lead` 表族**（PRD/TECH 定义线索为独立实体与系统主线起点，有独立状态机/公海规则/`lead.establish` 立项事务；v0.2 排了 P03–P05 线索页却无承载表），前向兼容补立项事务规则（I0 手动、I5 走 Plan）；②§7.1 **补 M0 主 Agent**（PRD §5.7.7 为「M0+9 子」两级编制、M0 唯一入口；I4 的 Copilot 即 M0 但 v0.2 未对齐概念）；③§6 迭代表清单**补全**（v0.2 漏公海/通知/商务 4 表/绩效/撞单/自定义字段/采集/套餐/治理注册表族，页面进迭代而表无落点）。**命名对齐**（ADR-012）：`plan`→`ai_plan`（避开 TECH 套餐域同名）、`eval_run`→`ai_eval_gate` 字段子集。**简化映射登记**（ADR-014）：新增 §5.2.1 CAC 11 区→4 段映射（补 Z2D 落位与 nonce/裁剪顺序/`ai_run_context` 硬规则保留）、§5.2.2 标签词表映射、§5.4 判定链 13↔6 步对照与补齐计划。**安全错位显式化**（ADR-013）：§9 表补 8 行 SECURITY 完整基线差距并登记 W1 口径有意后移（用户拍板）。**指针与措辞修正**：§3.2「kev.serve 已废止」回调为「降为备选」（TECH 原文口径）；登记 TECH T111 文字与 §6 DDL 的 `serving` 字段归属矛盾、OPS O52 残留（以 T111/O64/AI87 为准， TRACEABILITY §9）；常驻服务清单去 Caddy（未登记载体不引入）；§10.1 注明 profile 为 build 侧约定。**目录归位**（ADR-015）：11 份设计文档移入 `docs/design/`，§1 指针缺口关闭；`BUILD_TRACEABILITY.md` / `BUILD_DECISIONS.md` 补建。
- v0.2（2026-11-18）——第十五轮同步：①**§3.2「决策器」行改掉第十二轮残留的服务名 `decision-serve`**，更正为 vLLM structured 默认 + SGLang 按需（查表由 `ai_model_endpoint.serving` 决定，〔T111〕）——施工图若仍写废止服务名，实施方就会真去装一个无人维护的第二运行时；②**新增「开发机（非部署层）」一行**，登记 llama.cpp 开发档载体的边界（不入 compose/CI、默认回环 + `--api-key`、`kind=dev` 禁入生产路由与 fallback，越界由 OPS 〔O72〕发布前扫描拦截），并新增 **ADR-011：开发档与生产档证据分离**（判定证据绑定「载体 × 权重 × 量化 × KV 精度」四元组，开发档结果只作 `smoke` 级，〔E58/T116〕）；③诚实登记一处未执行的指针问题：本文与 `BUILD_ITERATIONS.md` 写 `docs/design/**`，而设计文档实际在仓库根目录——目录归位属结构调整，本轮不擅自移动文件；④§12 映射引用的 `BUILD_TRACEABILITY.md` / `BUILD_DECISIONS.md` 尚未落地，本文不虚构其内容，只登记缺口。
- v0.1（2026-11-18）：首版。确立“一个单体 + 三个内核 + 四个内容段 + 三个标签 + 12+3 张表 + 一个 Runner + 9 Profile”的实施架构；服务与页面按迭代启用，不缩小业务范围。
