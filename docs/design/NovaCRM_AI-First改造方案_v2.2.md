# NovaCRM AI-First 改造方案 v2.2

> 版本：v2.2（2026-11-25）｜**对 v2.1.1 的评审修订版**，取代 v2.1；v2.0 / v2.1 原件保留
> 代码基线：本地仓库 `novacrm` HEAD **`0e78651`**（2026-11-25 20:31；I7 主体 `911dda1` + I7 收尾 `0e78651`），工作区干净。v2.1 所称 `novacrm1124/novacrm` 实测停在 I6 提交 `b232749`
> 关联文档：`docs/build/NovaCRM_AI-First实施路线与I7-I9衔接方案_v1.2.md`（实施文档，与本版逐条对齐，不一致对照见附录 J）
> 依据基线：`docs/design/**`（PRD v0.35 · AI_DESIGN v0.20 · AI_KB/MEMORY/TOOLS_MCP/SKILLS/SECURITY/EVAL · TECH_DESIGN v0.18 · OPS_DESIGN v0.17 · REVIEW_FINDINGS v1.15）+ `docs/build/**`
> 核查方式：代码断言按当前工作树逐条重核（§1）；技术时效为**搜索摘要级**核查，逐项标注证据等级；本轮没取到的数字在附录 I 末行单列，全文没有拿它们当依据（§2、附录 I）
>
> **v2.2 的定位**：v2.1 证明了「AI-first 早已是定位、缺的是落码」，但它自己停在「把已设计的落下来」。对照目标——**现有功能尽可能 AI 化、必须规则的才用规则、只用最新社区实践**——v2.2 补三件事：一条可逐条套用的 **AI 化判定准则**（§5.0）、一张按**现有功能**重排的 **AI 化覆盖矩阵**（§5）、一套让 AI 能力不再排在治理之后的**双轨排期**（§7）；并替换技术基线里的过时项（§2）。

---

## 0. 一页结论

### 0.1 评审结论：v2.1 是否最优？——不是

v2.1 的方向与事实核对是扎实的：对 v2.0 的 5 处纠偏、P0-1…P0-12 问题清单、指标对齐已定案值，**本版全部保留**。但对照上述目标，存在五类问题：

| # | 问题 | 证据 | 后果 | v2.2 处置 |
|---|---|---|---|---|
| **A** | **目标偏移**：它是「治理落地计划」，不是「AI 化计划」 | §5 能力表与 v2.0 **逐行相同**，AI 覆盖面相对原设计零扩张；线索评分、去重、简报、异常、预警的实现方式全是「规则算、LLM 解释」 | 治理做完，AI 仍只停在 8 个 LLM 调用点，且一半只负责「解释」 | 新增 §5.0 判定准则与深度阶梯（A1 解释 → A4 自主）；§5 按现有功能重排，新增 12 项 AI 化候选、清点 27 个待注册工具 |
| **B** | **排期单轨**：AI 能力排在治理之后串行 | 前置块 F-0…F-6 → I8a → I8b → I9；A1/A2/A4/A6/A9 被放到 I9；**PRD 的 8 个 P0 触发器没有一个是独立任务**；「主动式 Agent」被降为 P2-3 | 最快也要两个大迭代之后，才有新的 AI 能力到用户手里 | 改**双轨**：R 轨（只读/派生层 AI）不等写路径加固，与 W 轨（写路径）并行（§7）；触发器引擎升为 P0 组件（§6.14） |
| **C** | **冷启动死锁没解** | 自动执行需 observe 窗口 7 天或 ≥200 次（G2-1）← 需真实使用 ← 需开 flag ← 需 GATE-1 机检 ← 需 CI（缺）。v2.1 只修了首环 | `plan_service.py:48` 的 4 个 `AUTO_APPLY_OPS` **永远开不了** | 试点租户 + 影子回放计入窗口 + 高频低风险先开（§9.1；后两项涉及 GATE 语义，**需拍板**） |
| **D** | **两份文档 22 处不一致、基线过时** | 附录 J；`备份/novacrm1124` 实测停在 I6 提交；v2.1 写「I7 进行中 / 观测 0 接入 / 集团页面未闭环」，而 `0e78651` 之后 RLS 地基、集团页、记忆读写已实现、告警已接入 16 条 | 施工方会按比设计更旧或更激进的口径干活（把 AST 白名单写回黑名单、把自造参与度重新设为出口标准），或重复做已交付的东西 | 实施 v1.2 逐条同步；§0.2 / §1 按 HEAD `0e78651` 重核 |
| **E** | **技术基线含过时/被替代项，且设计与代码脱节** | §2：Promtail 已 EOL、Qwen2.5-VL 已被取代、ASR 选型代码与设计相反、LiteLLM 文档有而代码无 | 直接违反「淘汰技术不能用」 | §2 逐项替换，附原因与证据等级 |

**一句话**：v2.1 把「AI-first 为什么现在不成立」讲对了，但没有回答「怎么让它尽可能成立」。v2.2 的答案是——先定判定准则，把判断交给 AI、把不变式留给规则；让 AI 在**派生层**（评分/摘要/建议/草稿）先全面干活，业务写入按 GATE 分级跟上；只读能力与写路径加固并行推进。

### 0.2 现状与目标（2026-11-25 工作树重核）

| 维度 | 现状（本轮重核） | 本方案目标 |
|---|---|---|
| 已落地 LLM 调用点 | **8 个**（`ai/copilot.py:116`、`ai/capture.py:122`、`bid/draft.py:69/98/130`、`bid/extract.py:133`、`crm/voice_notes.py:227`、`crm/win_loss_draft.py:132`、`memory/extract.py:55`、`nl2sql/service.py:59`），端点全部硬编码 `ep_qwen3_8b_local_dev` | 生产代码只引用路由键；`grep ENDPOINT_ID server/` = 0 |
| Skill | `ai/skills/` 下**只有 1 个** `SKILL.md`（`crm/project.capture`）；`router.classify` 的提示词在代码里 | 每个 AI 化功能 1 个受治理的 Skill（§6.15 生产线） |
| 工具面 | 注册 **5 个**（`crm.task.create` / `crm.activity.create` / `crm.opportunity.update` 均 CW；`sql.ro_query` / `memory.search` READ）；业务路由（线索/客户/商机/合同/回款/发票/审批/投标/目标/考核…）**未工具化** | ≈30 个（§5.10），READ 优先 |
| AI 写操作 | 全部 CONFIRM_WRITE；`AUTO_APPLY_OPS` 4 个 op 写死在 `plan_service.py:48`，`ai/config/auto_write.yaml` **不存在**；GATE-2 从未满足 | 按 GATE-2 逐 `(tenant,agent,skill)` 开 L1（§9.1 冷启动） |
| Plan 引擎 | 16 op 声明（`plan_service.py:40–46`）；`modified` / `stale` / `superseded` / `blocked` 在 `plan_service.py` 与路由层**无任何赋值** | 逐 op 补确定性 handler 与状态迁移 |
| 授权内核 | `kernel.py:69` `decisions` 仍为单元素列表；`skill_max_effect` 只有测试赋值；`rbac.py:23` 仍用 `startswith`；`taint` / `data_class` 在 kernel/gateway/registry **0 命中** | 四源交集 + 两闸（F-5，不变） |
| Agent | 代码实际使用 5 个 profile（`m0_copilot` `a3_project` `a5_bid` `a7_analyst` `a8_coach`）；名册 `crm_routes.py:881–891` 仅 `a3_project` active，`a1/a2/a4/a6/a9` 只在名册里出现 | `agents.yaml` 单一事实源，名册由它生成 |
| 触发器 | `scheduler/main.py` 7 个作业全部是规则与维护类；路由层没有「事件 → Agent×Skill」的分发入口。**PRD §5.7.5 的 8 个 P0 触发器无一落地** | 触发器引擎 + 18 行逐项对表（§6.14） |
| 观测 | **已随 `0e78651` 提交**：Prometheus / Alertmanager / Grafana / Loki / **Promtail（已 EOL，见 §2-16）** / alert-sink 与 `deploy/observability/`；告警 16 条已接入（10 条在真实栈触发、8 条 promtool 单测覆盖，`docs/build/ALERT_DRILL_RECORD.md`），未接入的逐条列在 `rules-pending/README.yml`；`llm_gateway.py:188/196` 已埋首字指标，但 `:326` 仍是 `first_token_ms = latency_ms  # 非流式`。**仍缺** OTel 埋点 / otel-collector / Langfuse / ClickHouse；镜像未钉 digest；staging 上的触发与生产通知通道未验证 | 三层观测贯通；未接入告警随数据源逐条落地；镜像钉 minor + digest |
| CI | **仍无**（无 `.github` / `.gitlab-ci.yml` / `Makefile` / `pre-commit` / `pytest.ini`）；五个机检脚本（`0e78651` 新增 `check_undefined_names.py`）均无 CI 调用方；单测 193 / E2E 436 全绿靠人工触发（ADR-041） | CI 载体先行（P0-1，不变） |
| 开关 | `flags.py` 20 个 `ff_*`，无 seed | GATE 全绿后按预设开启（P0-12，不变） |
| 评测资产 | golden **1 个**（`project.capture` 20 例，与 Skill 目录下副本 md5 相同）；红队 5 个测试文件 | 每skill golden ≥20 + 红线子集（§6.15 流水线） |
| 代码量 | 口径沿用 v2.1（`.py` 显式 AI 清单约 7,312 / 17,996 ≈ 40.6%，**本轮未重测**） | 不追占比指标 |

> 与 v2.1 §0.2 的差异：观测行（v2.1 写「0 接入 / compose 12 服务」已过时）、端点字符串次数（实测 **21 次 / 10 文件**，v2.1 记 17 / 13）、首字行号（306 → 326）；MM45 关写作业已在 `scheduler/main.py:329` 注册（v2.1 记「仅观测」，是否真关写待验证）。其余行沿用 v2.1 结论，本轮未逐条重测的在 §1 标注。I7 的实际完成度见下段。

---

**I7 的实际完成度**（`docs/build/BUILD_TRACEABILITY.md`「I7 核销」与 ADR-041，随 `0e78651` 提交）：**已实现**——RLS 地基（82/82 表 FORCE RLS、跨租户读写 = 0、启动断言、应用角色无 `BYPASSRLS`）、集团域与 P55–P64、客户合并 / 撞单申请 / 目标树 / 达成看板 / 考核表 / 报表 / 问数页、记忆读写（W2）。**部分实现**——APP 轨迹（仅前台采集，后台定位技术验证与真机验证未做）、观测（无 OTel 埋点与 collector）、告警（16 条已接入，其余数据源在 v1 不存在）、备份（PITR 演练通过、开发库 RTO 7 秒；异地同步 / KMS 包裹 / 主备切换演练 / `archive_timeout` 未做）。v2.1 写的「I7 进行中、观测 0 接入、集团页面未闭环」已过时；**阶段 A 只承接上列残余与本方案的前置项**。

### 0.3 五条不可动摇的原则（第五条为 v2.2 新增）

1. **AI 做认知，规则做裁决**——延续 PRD 原则 12〔R3〕与 ADR-030/031：`rules/` 6 条规则、阶段闸门、公海回收、资质到期、配额提醒不经 LLM、不耗配额、AI 关停照常运行；`check_architecture.py` 以 AST 断言 `rules/` 禁 import `ai/`。
2. **证据闭合，且证据分级**——每个 AI 结论回指原文/字段/SQL/工具结果；同时遵守 ADR-011：**`kind=dev` 端点不进路由与 fallback，开发档证据 ≠ 生产证据**（`evidence_tier=smoke`），PRD〔R106〕。
3. **默认 AI、降级确定**——AI 不可用/配额耗尽/降级时退回「规则 + 建议卡」，且降级**显式标记**，遵循「契约允许超时降级，但不允许静默降级」（ADR-033 对 rerank 的处置即此口径的样板）。
4. **新增走注册表，不新增依赖族**——TECH 原则 10〔T98〕「未登记即不可引入」+ `check_manifest.py` 对 `requirements.txt`/compose 镜像做差集断言；任何新组件先过 TECH §1.2 登记 + 许可评审 + OPS §1.2 服务清单，**不得以「任选」绕过**。
5. **规则守不变式，AI 做判断，人做不可逆决定**（v2.2 新增）——逐个功能的判法见 §5.0：需要读懂内容才能得出的结论必须由模型给；能用确定性规则表达、且 AI 不可用时也必须成立的动作必须由规则做。AI 的判断结果落**派生层**，默认全自动（§6.13）。

---

### 0.4 AI-first 的度量口径（对齐 AI_DESIGN §10.2，废止自造公式）

```
自动化率(毛) = AUTO_WRITE 执行数 / (AUTO_WRITE 执行数 + CONFIRM_WRITE Plan 数)
自动化率(净) = (AUTO_WRITE 执行数 − 撤销数) / (AUTO_WRITE 执行数 + CONFIRM_WRITE Plan 数)
人工介入率   = (Plan modified + rejected + 撤销数 + 人工接管的 failed 任务数) / AI 写意图总数
卡片采纳率   = accepted / (accepted + dismissed + expired)
```

- **以净值为准**：〔AI9〕/〔R28〕已裁定「不扣撤销会奖励激进自动执行、再由人撤销」。
- **分母来源**：`AI 写意图总数` 取 `agent_runs` + `ai_plan` + `ai_action` 三表按 `(tenant, agent, skill, 周期)` 聚合，无需新表。
- **覆盖率**作为辅助描述量（不是门禁）：`有 LLM 调用的业务动作数 / AI_DESIGN §5 与 PRD §5.7.5 已列明的 18 类触发动作数`。当前分子 8、分母 18。
- **门禁归属**：AI_EVAL §3.2 规定这四项属「业务价值」组，**周报 + 告警，不作发版门禁**；阻断发版的是红线（=0）与 G1/G3。本方案不得把它们写成发布门槛。

---

## 1. 现状复核（实测）

> **v2.2 重核说明**：本章为 v2.1 的实测结果，其中下列各项已按 HEAD `0e78651` 重核并**确认成立**——8 个 LLM 调用点、`ENDPOINT_ID` 8 处模块常量、工具注册 5 个（3 CW + 2 READ）、Plan 16 op、`decisions` 单源、`skill_max_effect` 仅测试赋值、RBAC `startswith`、判定链内 `taint` / `data_class` 0 命中、仅 1 个 `SKILL.md`、golden 1 份且重复、无 CI 载体、`iterative_scan` 无设置点、`ix_kb_chunk_vec` 无 `WITH`、rerank 占位、非流式首字、名册仅 `a3_project` active、6 条规则与 7 个调度作业。**已过时的三处**在正文用「v2.2 注」标出。**本轮未逐条重测**（沿用 v2.1）：代码行数、capture 字段回指范围、`valid_from` 未写入、撤销窗口传 `None`、NL2SQL guard 细节、`Ask.tsx` 渲染、简报五类信号。本章及附录 A–G 中出现的 bge-m3 / bge-reranker-v2-m3 / Qwen2.5-VL / faster-whisper / LiteLLM，均已被 §2 的结论取代。

### 1.1 已落地的 AI 能力

**8 个 LLM 调用点**（均带 `ENDPOINT_ID` 模块常量，走 `infra/llm_gateway`，均记 `llm_calls`）：

| # | 能力 | 代码落点 | 实测细节 |
|---|---|---|---|
| 1 | 智能录入 | `server/ai/capture.py` | 仅产 `crm_lead` 提案（`AiAction kind=capture target_type=crm_lead`），10 字段；**只有 `project_name`/`customer_name` 两字段做逐字回指校验**，`intent_amount`/`tender_code`/`risk` 等 8 字段未校验；幂等键 `sha256(tenant,user,text)[:32]`，Valkey TTL 24h；`declared CONFIRM_WRITE`；**未挂任何 flag**，只判 kill switch |
| 2 | Copilot 工具助手 | `server/ai/copilot.py` | `m0_copilot`；LLM JSON 分类→关键词兜底→无上下文 `clarify`；3 个写工具恒 CONFIRM_WRITE；结果验收（citations 逐字 + grounding 金额 100%/其余 20% + 打回一次仍败标 failed）；**`router.classify` 无 SKILL.md，提示词在代码内**（ADR-034 遗留） |
| 3 | 招标文件抽取 | `server/modules/bid/extract.py` | 5 字段（project_name/deadline/qualifications≤8/score_points≤10/earnest_money）；窗口 `text[:8000] + 中部截断 + text[-4000:]`，`state_truncated` 留痕；`low = missing>=2`；xlsx 限 2 sheet/200 行/12 列 |
| 4 | 标书三分册起草 | `server/modules/bid/draft.py` | `_DRAFTERS{1商务,2资信,3技术}`，**每分册单轮一次 `chat_completion`**（temp 0.3，2500/1500 token）；**citations 由喂入行拼装而非模型产出**；不落库，人经 `POST /sections` 保存 |
| 5 | 赢输单报告起草 | `server/modules/crm/win_loss_draft.py` | 5 维；硬截断（报价 5/分册 300 字/活动 10×80）并诚实记 `state_cut`；产出 `status=0` + `ai_citations{citations[:30],endpoint,degraded,usage}` |
| 6 | 语音纪要 | `server/modules/crm/voice_notes.py` | 远程 `NOVA_ASR_URL` 或本地 `faster-whisper base@int8 CPU`；≤1800 秒；**`"".join(seg.text)` 无说话人分离**；ASR 不可用则挂 `pending` 由调度重试 ≤5 次 |
| 7 | 记忆抽取 | `server/modules/memory/extract.py` | `a8_coach`；候选键按 `keys.yaml.writers` 过滤；worker `memory_extract` 队列，路由返 202 |
| 8 | AI 问数 | `server/modules/nl2sql/` | 模型直出 `{"sql","note","tables"}`，temp 0，≤900 token，重试 1 次；连败 ≥2 转 `suggest_reports` |

**7 项非 LLM 的 AI 支撑能力（v2.0 未列，是它低估现状的主因）**：

| 能力 | 落点 | 状态 |
|---|---|---|
| 知识检索 | `modules/kb/service.py`（713 行） | 三路召回（关键词 `ts_rank_cd` / 向量余弦 / 元数据精确）→ RRF k=60 → 融合 `0.45·rerank+0.25·sim+0.10·新近+0.10·trust+0.10·采纳` → 召回后二次鉴权计 `dropped_unauth`；τ=0.35；缓存键含主体令牌指纹、TTL 300s；60s 窗 ≤6 次 |
| 结构感知切分 | `modules/kb/chunker.py` | 300–800 字、标题栈出 `heading_path`、条款号保护、**表格原子化 `block_kind=2`**、<30 字碎片丢弃、尾 60 字重叠受 15% 约束 |
| 治理内核 | `ai/policy/`、`ai/plan_service.py`、`ai/ledger.py`、`ai/contracts.py` | Effect 四值格；`global_forbidden` **10 条**不可配置红线；admission 三档；端点登记拒未登记调用；`llm_calls` 记账（含 `call_data_class`/`state_truncated`）；kill switch 双判点；overlay 六键只降不升 + maker-checker；observe 影子记录 |
| CAC 上下文装配 | `ai/evals/redteam/prompt_leak/` + `SKILL.md` | 指令/数据/外部分区 + 每次 run 随机 nonce 边界（AI_DESIGN §3.6 / SKILLS §5）；红线用例已入仓 |
| 上传统一闸门 | `infra/upload_gate.py`（555 行） | 16 类型×用途白名单、OOXML 主部件、反魔数、真 deflate 测压缩比、PDF 对象图遍历、ClamAV `zINSTREAM` 协议校验 |
| 记忆门与生命周期 | `modules/memory/service.py`（625 行） | `gate = trust≥min ∧ review=auto ∧ taint<3 ∧ ¬injection ∧ ¬blocked ∧ ¬mm45`；supersede 追加不删；TTL/墓碑 30 天；近重复合并 ≥0.92；user scope 有 RESTRICTIVE RLS |
| 跨租户确定性安全 | migrations `f1a7c3d9e2b4`/`b3d7f2a9c5e`/`f2a8d6c4b9e1` | 全表 FORCE RLS + 启动断言；NL2SQL 视图 owner/security_barrier/列级授权；集团 `fn_group_dedup` SECURITY DEFINER 且返回脱敏名 |

### 1.2 缺口清单：区分「已设计未实现」与「设计未覆盖」

**A. 已设计、未落码（占绝大多数，属排期问题）**

| 项 | 设计出处 | 代码现状 |
|---|---|---|
| rerank 交叉编码 | AI_KB §4.5〔K25〕：`bge-reranker-v2-m3@TEI`、≤40 条、300ms 超时降级、检索 P95≤800ms | `_rerank()` 占位；`tei` 服务未起 |
| 答案合成层 | AI_DESIGN §7.3 步⑤ + PRD §5.12（P0/W2） | `kb/service.py` 无任何 LLM 调用；前端 `Ask.tsx:42` 只渲染 `hits` |
| 三层观测 + Eval 平台 | AI_DESIGN §10、TECH §1.2、OPS §1.2、AI_EVAL 全文；排期 I7(otel)/I8(langfuse) | **v2.2 注：`0e78651` 已接入基础设施层**（Prometheus / Alertmanager / Grafana / Loki + `/metrics`，告警 16 条）；**工程观测层与评测平台仍 0 接入**（无 OTel 埋点与 collector、无 Langfuse / ClickHouse） |
| 模型路由表 + 能力注册表 | AI_DESIGN §8.1（13 键）/§8.4〔AI78〕（7 约束 + `first_token_p95_ms`/`data_class_max`/`byok`/`tier`） | `model_endpoints.yaml` 生产文件 `endpoints: []`，仅 dev 档 1 条；`capabilities` 无消费者 |
| 语义层三表 | AI_KB §10〔K12〕`semantic_metric/semantic_dim/semantic_term`，`formula_sql` 人配、AI 只读、双签变更 | 未建；`catalog.py` 的 9 视图口径是它的前身 |
| 四源交集 + 两闸 | PRD §3.4 条款 1、TOOLS §4 判定链 13 步 | `kernel.declare_effect` 是**单元素列表**（其自身 docstring：「I0 单源；I1 GATE-1 起四源交集」，**至今未做**）；密级/污点在 `kernel/gateway/registry` 三文件内 0 命中 |
| 配额硬上限 | PRD〔R42〕Valkey 实时计数；§4.2 配额规则 | **无任何预算实现**；`agent_runs.cost` 有列无写入方 → `v_group_ai_usage` 汇总空列 |
| 审计哈希链 | AI_SECURITY §8.1（`prev_hash`/`row_hash`/按日分段/签名锚点异地） | `SysAuditLog` 无这三列，docstring 自标「I8 加」 |
| A1/A2/A4/A6/A9 能力点 | AI_DESIGN §5 + ITERATIONS 附录 A | 无 LLM 调用；A1 评分/去重建议、A2 立项管道、A4 画像、A6 预审、A9 向导均缺 |

**B. 已登记在册的偏差（v2.0 完全没提，但会直接吃掉 AI 效果）**

| 编号 | 偏差 | 影响 |
|---|---|---|
| **N98（P0）** | `hnsw.iterative_scan` 三处文档要求，代码注释称「DB 级已开」，**仓库内无 `ALTER SYSTEM/DATABASE`、无 compose `command:`、无 `SET LOCAL`**；定性前必须先 `SHOW hnsw.iterative_scan` 验证部署参数（可能在外部参数组开启） | 若确未开启：带 `tenant_id`/`obj_principals` 过滤时先扫后滤，表现为「库里有却答没有」，极易被误判成模型问题 |
| 〔K33〕 | `embed_profile` 只在入库写一次（`service.py:155`），**检索 `guards`（561-565）不含该谓词**，无跨档丢弃计数器 | **当前只有单一 `dev_qwen3_emb_0.6b_1024`，暂无混检风险**；这是多 profile 上线前的 P0 前置，不是当前正确性 bug。换 embedding 后若仍不判，则新旧向量混检且不可观测 |
| ADR-034 遗留 | `router.classify` 无 SKILL.md | GATE-1 的 skill lint 载体缺口，而 GATE-1 已被声称全绿 |
| 索引参数 | `ix_kb_chunk_vec` 建索引**无 `WITH` 子句**（默认 ef_construction=64），而 `ix_mem_vec` 有 `WITH (m=16, ef_construction=128)` | 属**调优/契约一致性（P2）**，不是当前检索正确性 bug；默认参数可用，但未按 CONTRACTS §3.4/〔K25〕调优 |
| 未登记冲突 ×2 | AI_DESIGN §4.1「12 类触发器」vs PRD §5.7.5 **18 行**；AI_DESIGN §7.2「512–1024 tok」vs AI_KB §4.4「300–800 字」（代码按后者实现） | 需在 TRACEABILITY §9 补登记 |
| 代码注释错误 | `kb/service.py:51` 把 τ=0.35 出处写成「KB §6.1」；权威在 **AI_DESIGN §7.3 步⑥ / CONTRACTS §3.4**。KB §6.1 里另有一个 0.35（`external` 来源权重） | 同名同值不同义，是后续改阈值时的定时炸弹 |

**C. 社区核查后确认为真新增（设计文档 0 次出现）**

Contextual Retrieval、Late Chunking、Agentic RAG（分层检索接口）、NL2SQL 的 SMQ 中间表示 + 确定性编译 + EXPLAIN dry-run、MCP 2026-07-28 的 **Extensions 生态与 Tasks 扩展**（注意：Tasks 已**移出核心协议**，v2.0 把它写成核心特性）。

### 1.3 代码量分布（区分 `.py` 与全文件，命令可复现）

| 口径 | 行数 | 说明 |
|---|---|---|
| `server/**/*.py` 全量 | **23,015** | 171 个文件 |
| `server/**/*.py` 去 `tests/` 1,415 与 `migrations/` 3,604 | **17,996** | 与 v2.0 的 17,996 完全一致 |
| `server/` 全文件（含 SQL/YAML/JSON/MD） | **27,160** | 只有把非代码文件计入，才是 27,160 |
| 全文件去 tests/migrations | **21,390** | 41.5% 的分母；**不是 `.py` 口径** |
| AI 相关 `.py`（显式清单） | **约 7,312** | ai 2,112 + kb 1,099 + nl2sql 277 + memory 638 + bid 1,000 + crm AI 383 + infra 827 + routes 976 |
| AI 相关广义（含 YAML/通用 infra/全部路由） | **8,883** | 仅用于横向参考，不宜作为「AI 代码」唯一口径 |
| `apps/web/src` | **8,759** | 其中 AI 相关页 3,010 → 34.4% |
| `apps/mobile/src` | **3,274** | 双端 1:1（ADR-016） |
| `tools/e2e` | 12 个文件 | 含 `gate_e2e_test.py`（GATE 机检） |

结论：

- 按 `.py` + 显式 AI 清单：**7,312 / 17,996 ≈ 40.6%**；
- 按全文件 + 广义 AI：8,883 / 21,390 ≈ 41.5%；
- 合理区间 **35%–41%**，取决于「什么算 AI 代码」。
- v2.0 的 17,996 **不是旧基线**，而是当前 `.py` 口径；v2.0 的 6,277 是更窄的文件集。**「数字过时」不成立，应改为「口径不一致」**。
- 对外引用必须附：扩展名、包含目录、排除目录、统计命令。

---

## 2. 2026-11 技术基线：逐项核查与替换

> **核查方式**：搜索摘要级（检索命中官方文档、官方仓库、论文页），逐项标【已核实】，来源见附录 I。v2.1 的「采用 / 不采用」凡核查通过的保持不变（末行汇总），本表只列**有变化、需要钉版本、或设计与代码不一致**的行。凡本轮确实没取到的数字都明写，不拿来当依据。

| # | 能力域 | 现状（设计 ↔ 代码） | 核查结论 | v2.2 处置与原因 | 证据 |
|---|---|---|---|---|---|
| 1 | Agent 框架 | Pydantic AI v2 + pydantic-graph（`requirements.txt` 尚无） | 【已核实】Pydantic AI V2 于 2026-06-23 转稳定（10 月已到约 v2.68）；pydantic-graph 是独立包，**官方明确不在图库内做持久化**（issue #3790），持久化交给 Harness 或 durable execution（Temporal/DBOS/Prefect/Restate 等 9 种引擎）；另有 MIT 许可的 Pydantic AI Harness 承担 run 持久化与会话 | **保持选型，纠正一处认知**：「pydantic-graph 断点续跑」不是框架能力——续跑靠每段产物落 `kb_pipeline_run` / `agent_runs`（v2.1 §6.1 本来就是这么做的，写清楚即可）。引入时按 v2 的 capability 原语组织工具与钩子；Harness 列为「会话 / run 持久化」评估位；**仍不引入 Temporal / DBOS** | pydantic.dev/articles/pydantic-ai-v2；pydantic.dev/docs/ai/capabilities/durable_execution |
| 2 | MCP | 协议基线 2026-07-28 | 【已核实】该版本核心改为**无状态**（取消 initialize 握手与会话 ID），引入 Extensions；Tasks 是扩展 `io.modelcontextprotocol/tasks`（SEP-2663），**官方 Python SDK v2 未实现**（`ext-tasks` 仓库只有 TS 类型与 JSON Schema；adk-python #6826 佐证） | **不变**：客户端随 I8，服务端 P2，长任务走 taskiq，依赖 Tasks 的功能不排期（v2.1 的纠正成立） | blog.modelcontextprotocol.io/posts/2026-07-28；modelcontextprotocol.io/extensions/tasks/overview |
| 3 | 异步队列 | taskiq `>=0.11` | 【已核实】**仍在维护**：0.13.0（2026-09-26）；0.13 起不再支持 Pydantic v1，有破坏性变更；上游有多队列设计讨论 | **保留并升级**：钉到 0.13.x（项目已是 Pydantic v2，无阻碍），升级后跑全量回归。没有理由换队列框架 | github.com/taskiq-python/taskiq |
| 4 | 定时 | APScheduler 3.x | 【已核实】4.0 仍是 alpha（4.0.0a6，2025-04），稳定线为 3.11.x | **保留 3.x**，钉 `>=3.11,<4`；不升 4.0 | PyPI agronholm/apscheduler |
| 5 | 向量 | pgvector 0.8+ | 【已核实】最新 0.8.7；**`hnsw.iterative_scan` 默认是 `off`**，必须显式开启；0.9.0 计划含 iterative scan 改进 | **不变，且坐实〔N98〕**：不显式配置就是没开。镜像钉 0.8.x，0.9.0 发布后再评估 | pgvector issue #1042；DBI Services / Crunchy Data |
| 6 | 中文分词 | pg_jieba | 项目已在 `novacrm-postgres:pg16-jieba` 镜像中编译使用；**上游维护状态没能从检索确认** | **不变**；TECH §1.4 的切换判据（中文召回 F1 < 0.85 或 P95 > 400ms → PGroonga）保留 | github.com/jaiminpan/pg_jieba |
| 7 | Embedding | 设计写 bge-m3@TEI；**代码用的是 Qwen3-Embedding-0.6B（1024 维）** | 【已核实】Qwen3-Embedding（2025-06，0.6B/4B/8B）仍是文本检索的现行版本；维度 0.6B=1024、4B=2560、8B=4096，全系支持 MRL 自定义维度（4B 可输出 1024）；2026-01 另有 Qwen3-VL-Embedding（多模态） | **统一为 Qwen3-Embedding**：登记档改为 Qwen3-Embedding-0.6B（与代码一致，零迁移）；生产质量升级走〔O57〕换 profile 流程换 4B（MRL 截到 1024，列类型不变）。**改掉 TECH / KB 里的 bge-m3**：那是 2024 年的模型，且从未落地，文档与代码不能各说各话 | HF `Qwen/Qwen3-Embedding-*`；github.com/QwenLM/Qwen3-Embedding |
| 8 | 重排 | bge-reranker-v2-m3@TEI（代码里是占位） | 【已核实】Qwen3-Reranker（2025-06，0.6B/4B/8B）是 Qwen3-Embedding 的同族重排模型；bge-reranker-v2-m3 是 2024 年的模型。**两者中文横评的具体数字本轮没取到** | **改为 Qwen3-Reranker-0.6B**，用 KB §8.2 的 200 问集与 bge-reranker-v2-m3 做 A/B 后定案（同族、同载体，默认取新）。TEI 载体不变（2026 年仍在广泛使用；最新版本号没取到） | 同上；superlinked.com 2026-07 对比文 |
| 9 | 多模态 / VLM | Qwen2.5-VL-7B-Instruct | 【已核实】**Qwen3-VL（2025-11，2B/4B/8B/32B 稠密 + 30B/235B MoE）已取代 Qwen2.5-VL**；另有 Qwen3-VL-Flash API | **替换为 Qwen3-VL-8B-Instruct**（名片 / 图片字段抽取、扫描件兜底），与 Qwen3.5 生成档同代、vLLM 承载；TECH §1.2、PRD §5.7.6-9 同步改 | arXiv 2511.21631；github.com/qwenlm/qwen3-vl |
| 10 | 文档解析 | PP-StructureV3（主）+ Docling（备）；代码只有 RapidOCR | 【已核实】PaddleOCR 已到 3.7.0（2026-06-11）；**PaddleOCR-VL-1.6**（0.9B，2026-06）的解析精度高于 PP-StructureV3 默认流水线，被 2026 年多份选型文章列为开源综合最佳；Docling v2.111（MIT）；MinerU 为「Apache-2.0 基 + 附加条款」的非 OSI 许可 | **升级而非更换**：`doc-parse` 落 PaddleOCR 3.7 线——版面走 PP-StructureV3 流水线、识别模型用 PaddleOCR-VL-1.6，以 KB 的 60 例表格与切分集 A/B 定案；Docling 仍为备选；MinerU 仍不装（许可，TECH〔T108〕成立） | HF `PaddlePaddle/PaddleOCR-VL-1.6`；arXiv 2601.21957 |
| 11 | 语音 | 设计写 FunASR（默认）/ faster-whisper（备用）；**代码只装了 faster-whisper base@int8** | 【已核实】中文场景下 faster-whisper / Whisper 明显落后于 FunASR / SenseVoice（有 2026 年评测称 CER 落后最优开源方案 5–10 倍）；SenseVoice-Small 速度与准确平衡最好（须用 32 位量化）；FunASR 自带 VAD / 标点 / 说话人分离 / 流式；pyannote.audio 4.0 代码 MIT、权重 CC-BY-4.0，可商用 | **按设计走、改代码**：ASR 换 FunASR（SenseVoice-Small + 内置说话人分离，单一工具链、MIT），faster-whisper 退出默认路径；pyannote 4.0 作说话人分离备选。理由：现有实现恰好是中文最弱的一档，且与 TECH §1.5 的定案相反 | funasr.com 基准；Tencent Cloud 2026-03 选型文；pyannote.ai |
| 12 | LLM 网关 | OPS / TECH 登记了 `litellm` 服务；**代码是自研 httpx 网关，没有 litellm** | 【已核实】LiteLLM 的 PyPI 包在 2026-03-24 / 27 被投毒（1.82.7 / 1.82.8，恶意 `.pth` 自动执行，窃取凭据与 K8s 横向移动）；官方 Proxy 镜像未受影响 | **从设计里移除 LiteLLM**：自研网关已经承担端点登记、能力门、记账、降级；多一个代理 = 多一跳、多一个供应链面、多一个策略执行点。OPS §1.2、TECH §1.2、AI_DESIGN §8.2 同步删除（补 ADR） | Datadog Security Labs；docs.litellm.ai 2026-03 安全公告 |
| 13 | 判定器（System One） | TECH 11d：AnyJev / kev / clef | 【已核实】生态属实：llama.cpp 于 2026-10-02 原生支持 `/v1/systemone`；AnyJev（Nokia Applied Research，2026-09-30 技术报告）可把任意指令模型当判定器 | **不进主路径**：线索评分默认用 LLM 快档 rubric；判定器只作降本替换位，过了 PRD〔R91〕的阈值（分流命中 +15% 且成本 ≤ 业务日均 3%）才替换。理由：生态只有一个多月的历史，证据不足以押注 | HF ggml-org 博客；github.com/nokia-applied-research/AnyJev |
| 14 | LLM 观测 | Langfuse 自托管 + ClickHouse | 【已核实】v3 自托管**必需** Web + Postgres + Redis/Valkey + **ClickHouse** + 对象存储 | **不变**，并纠正实施 v1.1：Langfuse 与 ClickHouse **同批**，不存在「数据量上来再上」 | langfuse.com/self-hosting |
| 15 | OTel GenAI | 快照钉扎 | 【已核实】`gen_ai.*` 仍为 Development；2026-06 迁到独立仓 `open-telemetry/semantic-conventions-genai` | **不变**（v2.1 的快照钉扎与解析容错要求成立） | github.com/open-telemetry/semantic-conventions-genai |
| 16 | 观测栈镜像（`0e78651` 已提交） | promtail 3.3.2 / prometheus v2.53.4 / alertmanager v0.27.0 / loki 3.3.2 / grafana 11.4.0，均未钉 digest | 【已核实】**Promtail 已于 2026-03-02 EOL**，官方替代为 Grafana Alloy（`alloy convert --source-format=promtail` 可迁移）；最新稳定版：Prometheus 3.16.0、Alertmanager 0.35.x、Loki 3.7.x（4.0 仍是 RC）；**Grafana 最新版本号没取到** | **替换并升级**：Promtail → Grafana Alloy；其余升到当前稳定线并按 TECH 原则 4 钉 digest。`0e78651` 提交的这部分不能原样进生产 | grafana.com/docs/loki/latest/send-data/promtail；prometheus.io/download |
| 17 | 安全基准 | OWASP Agentic Top 10 2026 | 【已核实】2025-12-09 发布；ASI01 Agent Goal Hijack、ASI02 Tool Misuse and Exploitation、ASI03 Agent Identity and Privilege Abuse、ASI04 Agentic Supply Chain Vulnerabilities、ASI05 Unexpected RCE and Code Attacks；ASI06–ASI10 的条目名没逐条取到 | **不变**：条目级映射仍是 I8 待办（N138） | genai.owasp.org |
| 18 | 合规标识 | 《人工智能生成合成内容标识办法》+ 强制性国标 | 【已核实】办法与 **GB 45438-2025** 均自 **2025-09-01** 施行 / 实施；任何组织和个人不得恶意删除、篡改、伪造、隐匿标识 | **不变**（§6.9、〔R83〕口径成立） | openstd.samr.gov.cn；cac.gov.cn |
| 19 | 记忆框架 | 不引入图库；Mem0 仅写侧候选 | 【已核实】多家 2026 年对比文章称 Zep 社区版已停止维护、Graphiti 需外接图数据库；Mem0 的图能力在付费层（来源多为厂商博客，需以各仓库 LICENSE 为准） | **不变**，且反过来支持 ADR-009「不作记忆服务」；Mem0 写侧候选默认关闭的结论不变 | mem0.ai 迁移指南；cognee.ai |
| 20 | RAG 增强与问数论文 | Contextual Retrieval / Late Chunking / A-RAG / SMQ | 【已核实】A-RAG（arXiv 2602.03442，2026-02）属实——把分层检索接口直接交给模型调用；SMQ 论文（arXiv 2606.31041，2026-06）属实——模型只产语义层中间表示、再确定性编译，在 Spider2-snow 547 例上评测；**94.15% 这个数字没在摘要里复核到** | **不变**：SMQ 方案保留（有论文依据），但 94.15% 不作本项目目标依据；RAG 三项增强仍是实验位 | arxiv.org/abs/2602.03442；arxiv.org/abs/2606.31041 |
| 21 | 前端流式 | WS `ai.stream.delta`（〔T12 已定案〕） | 【已核实】AG-UI 是开放的「Agent ↔ 前端」事件协议（CopilotKit 发起并维护，2026-10 仍有集成更新） | **传输不变、事件语义对齐**：仍走 WS（RN bare + Valkey Stream 24h 回放是现成能力，〔T12〕）；WS 帧的事件类型向 AG-UI 靠（文本增量 / 工具调用开始与结束 / 状态更新），以便日后直接复用其前端组件；不为此引入新依赖 | docs.ag-ui.com；github.com/ag-ui-protocol/ag-ui |
| 22 | 其余 | vLLM（生产）/ llama.cpp（开发档）、Valkey、SeaweedFS、sqlglot、Smokescreen、Forgejo + Woodpecker、Trivy | 本轮没发现需要更换的依据 | **不变**；v2.1「不引入 Temporal / DBOS / pgtask / LangGraph / 图数据库」全部维持 | — |

---

## 3. 问题清单与修改方案

> 〔v2.2 注：本章沿用 v2.1 原文，其中出现的 bge-m3 / bge-reranker-v2-m3 / Qwen2.5-VL / faster-whisper / LiteLLM /「compose 12 服务」等表述，均已被 **§2** 的核查结论与 §0.2 的现状取代，以 §2、§0.2 为准〕

> v2.1 的 P0-1…P0-12、P1-1…P1-10、P2-1…P2-5 **全部保留**（见下），v2.2 新增 P0-13…P0-16、P1-11…P1-13，并更新了受工作树变化影响的证据。

---

### 3.1 P0：挡住「AI-first 成立」的问题

| # | 问题 | 证据 | 影响 | 修改方案（含前置条件） |
|---|---|---|---|---|
| P0-1 | **GATE 有判据、无载体**：四道 GATE 的机器证据缺位，导致 flag 永远只能手开手关 | 无 CI 配置（`.github`/`.gitlab-ci.yml`/`Makefile`/`.pre-commit-config.yaml`/`pytest.ini` 全缺）；`check_architecture.py`/`check_contracts.py`/`check_manifest.py`/`governance_baseline.py` 四个脚本 self-describe「红 = 阻断合并」但**无调用方**；`tools/e2e/gate_e2e_test.py` 需人跑 | GATE-1 被声称已绿却存在未登记偏差（`router.classify` 无 SKILL.md）；「默认关闭」失去可核查的开闸依据 | 先建**最小 CI 载体**（一条流水线或一个 `make gate` 入口，串起四脚本 + pytest + golden），再谈开哪面 flag。此项**不需要新设计**，是 ADR-008/CONTRACTS §1 C-09 的落地 |
| P0-2 | 检索正确性三处硬缺口，**任何 AI 增强都会盖在坏地基上** | 〔N98〕`iterative_scan` 无配置点；〔K33〕`embed_profile` 不做检索谓词、无丢弃计数；`ix_kb_chunk_vec` 无 `WITH (m=16,ef_construction=128)` | 表现为「库里有却答没有」，且换 embedding 后静默混检；召回不足会被误读成「模型不行」，从而错误地去加大模型而非修索引 | 三条一起补：DB 级或会话级显式 `SET hnsw.iterative_scan=relaxed_order` + `hnsw.max_scan_tuples`（含压测调参，〔K29〕P95≤800ms）；检索 `guards` 加 `c.embed_profile = :profile` 并在 `kb_search_log` 加 `dropped_cross_profile` 计数；重建索引带 `WITH`。**先于 rerank 与 Contextual Retrieval** |
| P0-3 | 无答案层 | `kb/service.py` 无 LLM 调用；payload 键仅 `refused/hits/…`；`Ask.tsx:42` 渲染 `hits` | 用户预期是问答，实际是检索列表——**这是 AI 占比上不去的单点最大原因** | 落答案层（AI_DESIGN §7.3 步⑤）。**前置：P0-4 流式传输**。沿用 τ，但需知 τ 现很弱：仅当「向量路 top1 < 0.35 **且**关键词路与元数据路皆空」才拒答，任一路有命中即绕过；`vector_enabled=False` 时 τ 完全旁路 → 建议答案层加**独立充分性判定**而非复用 τ |
| P0-4 | 无流式通路，首字 SLA 无法兑现 | `llm_gateway.py:326` `first_token_ms = latency_ms  # 非流式`；全仓无 `StreamingResponse`/`text/event-stream` | 「P95 首字 ≤ X」当前不可测；interactive 档的 SLA〔D13〕形同虚设 | 网关加流式 + SSE（或复用现有 WS 通道按 `run_id` 推 token）；`first_token_ms` 改真值；端点登记 `first_token_p95_ms` 由「声明」变「校验」；SLA 用已定案 **≤3s** |
| P0-5 | 端点硬编码，路由表未落 | 模块级 `ENDPOINT_ID` **8 处**（capture / copilot / bid.draft / bid.extract / voice / win_loss / memory.extract / nl2sql.catalog）；字符串全仓 **21 次 / 10 文件**（含 `crm_routes.py:883` 名册、dev yaml、4 处单测、2 处 e2e） | 无法按子任务选档、无成本归因、无降级；且 v2.0「8 处」会让改造漏掉名册与测试断言 | 按 AI_DESIGN §8.1 落 13 条路由键，**生产代码只引用路由键**；同步改名册与 `test_model_mapping.py` 断言；`kind=dev` 不进 fallback（〔AI78〕约束 1，OPS〔O72〕发布前扫 dev 引用） |
| P0-6 | 预算与配额完全未实现 | 无 per-tenant/per-agent 配额；`agent_runs.cost` 有列无写入方；`llm_calls` 无 cost 列；`ratelimit.py` 单维（注「I8 换三维令牌桶」） | AI-first 的成本不可控、不可归因；PRD〔R42〕硬上限与 §4.2 配额规则空转 | 落 `llm_calls → 折算系数（OPS §3.2：0.2/1.0/3.0/5.0/0.05）→ Valkey 实时计数 → 超限排队/拒新`；`agent_runs.cost` 补写入方，否则集团视图 `v_group_ai_usage` 一直为空 |
| P0-7 | 授权内核是单源，「四源交集 + 两闸」未落 | `kernel.declare_effect` 的 `decisions` 长度 = 1；`ctx.skill_max_effect` 生产侧 4 处构造**全未赋值**（仅测试赋值）→ SKILL 的 `max_effect` 惰性；overlay 的 `max_effect` 存了但从不进 `decide()`；`load_admission` 唯一消费者是红名单测；`kernel/gateway/registry` 内 `taint\|data_class` **0 命中** | 「AI 以用户身份、按用户权限执行」这一 PRD 原则 2 目前**只有 RBAC 一源真正生效**；AI 占比一旦上台阶，就是把写权限交给未闭合的判定链 | 先补判定链再做能力铺量：四源交集入 `declare_effect`、`call_data_class` 与 taint 两闸入 kernel、admission 接运行期。附带修 RBAC 前缀匹配 `action.startswith(a)`（`crm:["wri"]` 可通过 `crm.write` 检查） |
| P0-8 | Plan 覆盖不足且状态机不完整 | 16 op 声明、**仅 4 可达**（`task.create`/`record.create`/`comment.create`/`record.update`）；`stage.advance`/`config.write` 映射为 `None`，执行分支 fail-closed 标 `execution_failed`（占位分支禁止假执行，做法正确）；`modified`/`stale` 全仓无赋值，accept 路由提交后**状态仍为 pending** | 「Plan 八态」对外表述失真；A2 立项、A5 提交、A6 审批类写意图无处落地 | 按 ITERATIONS I5/I6 逐项补确定性 handler；补 `modified`/`stale` 的赋值路径与 UI；`base_field_versions` 字段级 stale 需真比对 |
| P0-9 | 工具面与设计差一个数量级 | 注册 **5** 个工具（3 CW + 2 READ，**0 AUTO_WRITE、0 FORBIDDEN**）vs 设计散见约 20 个；`tool_registry.yaml:158-165` 注释列出 10 个待声明；**`crm.lead.create` 被 `SKILL.md tools_allow` 与名册引用，但注册表里没有** | AI 无工具可用；且引用未注册工具意味着 skill 白名单形同虚设（SKILLS §7.2「未注册即发版失败」未机检） | 先补 `crm.lead.create` 注册或改 skill 引用（不一致必须机检）；按迭代逐个补 ToolSpec + 红线用例（ADR-024 已裁决 9 个施工命名工具的处置） |
| P0-10 | 观测栈只接了基础设施层 | `server/` 内无 OTel SDK / Langfuse 依赖与埋点（`requirements.txt` 无对应包）；**`0e78651` 已提交 prometheus/alertmanager/grafana/loki/alert-sink 与 promtail（后者已 EOL，§2-16）**；仍无 langfuse/clickhouse/otel-collector，应用侧无 OTel 埋点；**worker 只有 `worker-interactive` 一档**（`worker-standard`/`worker-batch` 未起，〔D10〕三档与 ≥40% 预留实际单档） | 失败发生在中间步骤时不可归因；G2/G4 无数据 | 按 OPS §1.2 起服务（Langfuse 自托管 + ClickHouse + otel-collector + Prometheus/Loki/Grafana）并补 worker 两档；**注意 TECH〔T108–T110〕已定案不装 Tempo**，若为跨服务链路查询需要它，走 §1.4 触发条件重开而非直接加 |
| P0-11 | Eval 资产近乎为空 | `ai/evals/golden/` 只有 1 个 `project.capture/cases.jsonl`（20 例），**与 `skills/crm/project.capture/eval/cases.jsonl` 是 md5 相同的重复副本**；红队共 **22 例**（authz 14 / citation 4 / injection 4 / prompt_leak 4）vs CONTRACTS〔E23〕要求 SKILLS 越权≥60/注入≥60、TOOLS≥80/≥80、KB≥80/投毒≥40、MEMORY≥40/≥40；`eval_capture.py` 依赖活的本地模型、不可离线跑 | 声称「红线 = 0」缺乏样本量支撑；G2 的「每 skill ≥20 例」除 capture 外全部为空 | 按〔E23〕「按专项 tag 分组、case_id 去重、**不相加**」补各专项集；把两份重复 golden 归一（Git 为权威、平台为镜像〔E28〕§5.5）；给 `eval_capture.py` 加可离线桩模式 |
| P0-12 | 「AI 就绪预设」若照 v2.0 实施会造成越权 | 新租户默认开 AI = 绕过 GATE 分级与 `sys_feature_flag(tenant_id,flag,enabled)` 灰度白名单；PRD §9〔R61〕W1 **不开放任何 AI 读写**、〔R76〕W1 不引入生成式调用 | 直接复刻 REVIEW N8/〔AI14〕/〔R54〕修过的缺陷 | 改为**租户级预设 + 环境内 GATE 全绿为硬前置**：预设 = 一次性写入该租户 6 个 `AI_FLAGS`（与 `f2a8d6c4b9e1` 的 `AI_FLAGS` 对齐），仅当该环境 GATE-1（只读类）/GATE-2（AUTO_WRITE）机检通过才允许应用；平台级 flag 仍归平台运营后台（I8） |
| P0-13 | **冷启动死锁：L1 永远开不了** | `plan_service.py:48` `AUTO_APPLY_OPS` 4 个 op；G2-1 要求 observe 7 天或 ≥200 次；`flags.py` 20 个开关无一开启、无 seed；无 CI → GATE-1 出不了机检证据 | AI 写永远停在「人点确认」，自动化率的分子恒为 0 | §9.1：CI 先行 → 试点租户 → 影子回放计入（需拍板）→ 高频低风险先开（需拍板） |
| P0-14 | **现有功能没有工具化，AI 无从「代做」** | 注册 5 个工具；线索 / 客户 / 商机 / 合同 / 回款 / 发票 / 审批 / 投标 / 目标 / 考核等业务路由均未暴露为工具；`crm.lead.create` 被 `SKILL.md` 引用却未注册 | 「用 AI 实现现有业务功能」缺最基本的通道——用户说一句话，AI 什么都做不了 | **功能工具化清点**（§5.10）：READ 工具一次补齐，CW 工具随 Plan handler 补；差集由 CI 机检 |
| P0-15 | **触发器引擎缺席：Agent 只能被动应答** | `scheduler/main.py` 7 个作业全是规则与维护类；路由层没有「事件 → Agent×Skill」的分发入口；PRD §5.7.5 标 P0 的 8 行触发器无一落地；v2.1 把「主动式」放在 P2-3 | 数字员工不会主动干活，PRD 的 P0 范围被静默降级 | 触发器引擎升为 **P0 平台组件**（§6.14）；P0 触发器 8 行进 R 轨首批 |
| P0-16 | **技术基线含过时 / 被替代项** | §2：Promtail 已 EOL 却在 `0e78651` 提交的 compose 里；Qwen2.5-VL 已被取代；ASR 实现与设计相反且选了中文最弱的一档；bge-m3 的登记与代码不一致；LiteLLM 文档有、代码无 | 违反「淘汰技术不能用」；按文档施工会把过时项做进去 | §2 逐项处置，并入阶段 A（A-02、A-09）与 I8b（C-R04） |

### 3.2 P1：影响 AI 质量与体验

| # | 问题 | 修改方案 | 性质 |
|---|---|---|---|
| P1-1 | rerank 占位 | 起 `tei` 载 `bge-reranker-v2-m3`，≤40 候选、300ms 超时、保留 `rerank_degraded` 显式标记 | 已设计未落码（〔K25〕） |
| P1-2 | 语义层未建表 | 落〔K12〕三表；`formula_sql` 由人配置、**AI 只读**、变更 maker-checker、口径冲突返回「口径冲突」交人裁 | 已设计未落码 |
| P1-3 | NL2SQL 缺 SMQ/编译/EXPLAIN | 模型只出 SMQ → 确定性编译器出方言 SQL → `EXPLAIN` dry-run 作第四关（现三关已是 AST/只读角色/超时+LIMIT）；每次审计原始 SMQ + 编译 SQL | **真新增**（需与〔D29〕AST 白名单先例显式对齐） |
| P1-4 | 记忆非真双时态 | `valid_from` 列已在（`d5f9b3c7a1e2:51`）但 `service.py:337-352` 的 INSERT **未列入该字段** → 恒 NULL；补写路径即可，**不需要新表** | 半实现 |
| P1-5 | 无 diarization/行动项 | faster-whisper 侧接 diarization（或 FunASR `SenseVoice+CAM++`），LLM 抽行动项/承诺 → `task.create` 提案 | diarization **真新增** |
| P1-6 | 无版面/表格解析 | 落 `doc-parse`（PP-StructureV3/Docling）+ Qwen2.5-VL 兜底；**表格转结构化块以复用现有 `block_kind=2` 与 `table_struct`** | 已选型未落码（I6 部分交付） |
| P1-7 | 标书单轮、无合规检查 | 改 pydantic-graph 管道（起草→要求逐条对齐→废标风险清单→打回一次），citations 由模型产出而非行拼装 | 已设计（§5 A5 `bid.checklist`）未落码 |
| P1-8 | 前端 AI 交互分散 | 全局 ⌘K（=P02，已排 I3）、行内建议、来源面板、可撤销卡、降级提示组件化；双端 1:1（ADR-016） | 已设计未落码 |
| P1-9 | 撤销窗口不可配 | `undo_window_hours` 支持 24h–7d，但唯一生产调用传 `None` → 恒 72h（`ai_gov.py:330`）；接租户配置 | 半实现 |
| P1-10 | observe 影子记录不受 flag 控制 | `record_observed` 无条件调用，`ff_observe_shadow` **0 消费者**且其注释「默认开」无法生效；GATE-2 的 G2-1（7 天或 ≥200 次）依赖这份数据，须先让它可按租户关 | 半实现 |
| P1-11 | AI 化深度停在「解释」 | §5 中线索评分、去重、简报、异常、预警均为「规则算、LLM 解释」 | 判断仍由规则做，等于没 AI 化 | 按 §5.0 阶梯，判断交给模型，规则只留硬约束（§5 表已改） |
| P1-12 | 评测资产撑不起铺量 | golden 只有 1 个 skill（20 例）；红线规模要求 SKILLS ≥60/60、TOOLS ≥80/80、KB ≥80/40、MEMORY ≥40/40；每新增一个 AI 功能需 golden ≥20 | R 轨每加一个能力都要手写用例，铺量不可行 | 评测资产生产线（§6.15）：合成用例 + 人工复核 + 线上反馈回流；安全类仍只做确定性判定 |
| P1-13 | 派生层没有定义 | AI 产出只有「卡片」与「提案」两种落点；评分 / 摘要 / 标签 / 建议没有结构化落点与 Effect 语义 | 每条记录上看不到 AI 的工作成果；想全自动又怕碰业务字段 | 定义「AI 派生层」：独立表、可重算、免 GATE-2（§6.13，补 ADR） |
| P1-14 | 「pydantic-graph 断点续跑」是误解 | pydantic-graph 官方明确不在图库内做持久化（issue #3790） | 以为框架自带续跑，实际会丢中间状态 | §2-1：续跑依赖每段产物落库，写进 §6.1 |

### 3.3 P2：平台化与前瞻

| # | 内容 | 说明 |
|---|---|---|
| P2-1 | 多 Agent 协作 | **维持 hub-and-spoke：子 Agent 不互调，一律 M0 编排**（PRD §5.7.7），委派深度 ≤1（`TaskCard`），`origin=agent` 重进 M0（I4 已定）。v2.0「Pydantic AI delegation」仅用于 A6 先例会诊且为 **P2 预留**（§11 行 5） |
| P2-2 | 实体画像投影 | **PG 视图/物化视图**，非图库（撞 ADR-009 + I7 不做） |
| P2-3 | 主动式 Agent | 复用 APScheduler 7 作业与 `rules/` 6 条既有信号，产建议卡；触发器按 PRD §5.7.5 的 **18 行**逐项对表（增量巡检 #2/#3、信号扫描 #7、预警 #9–#11、周报月报 #17/#18 已在表内，v2.0 说的「补充」中仅**合同条款初筛无触发行**） |
| P2-4 | 外部 MCP 客户端 | 随 I8，见 §6.11 |
| P2-5 | AI 质量承诺页 | = P46（已排 I8）；口径来自 PRD §5.7.4，**对租户只输出脱敏聚合**（采纳率/撤销率/可用性），**不暴露 judge 分、用例内容、trace**（AI_EVAL §7.8） |

---

## 4. 目标架构

```mermaid
flowchart TB
  subgraph Experience[体验层（双端 1:1）]
    C1[全局 Copilot ⌘K · P02]
    C2[AI 预填表单 · P41/P42]
    C3[建议卡/Plan 卡/可撤销卡 · P43/P44]
    C4[问一问带答案 · P02]
    C5[问数 P36 / 报表 P35]
    C6[起草与合规工作台 · P26–P34]
  end

  subgraph Runtime[Agent 运行时（一个 AgentRunner + 多 Profile，ADR-002）]
    M0[M0 m0_copilot<br/>意图/委派/结果验收]
    A1[A1 线索]
    A2[A2 立项]
    A3[A3 项目管家]
    A4[A4 情报]
    A5[A5 投标]
    A6[A6 审批秘书]
    A7[A7 数据分析]
    A8[A8 销售教练]
    A9[A9 运营]
    RUN[agent_runs 状态机<br/>HITL 中断/恢复/取消]
    Q[taskiq 三档队列<br/>interactive / standard / batch]
    OBX[domain_events 事务性 outbox]
  end

  subgraph Cognition[认知层]
    ROUTER[路由表 13 键 + 能力注册表<br/>AI_DESIGN §8.1/§8.4]
    SKILL[Skill 注册表 ai_skill<br/>Git 权威 / 镜像发布]
    CAC[上下文装配 CAC<br/>分区 + nonce 边界 + 预算]
    RAG[检索：三路 + RRF + TEI rerank<br/>+ 答案层 + Agentic 实验位]
    SQL[语义层 K12 + SMQ + 编译器]
    MEM[agent_memory 双时态<br/>PG 列表达]
    MCPC[MCP 客户端 I8]
  end

  subgraph Data[数据层]
    PG[(PostgreSQL 16 + pgvector HNSW<br/>+ pg_jieba tsvector + FORCE RLS)]
    OBJ[(SeaweedFS 对象存储)]
    VIEW[(画像投影 = PG 视图，非图库)]
    DC[doc-convert LibreOffice<br/>doc-parse PP-StructureV3 待落]
  end

  subgraph Gov[治理层（先判定、后装配）]
    POLICY[policy.kernel 四源交集 + 两闸<br/>Effect 四值格]
    PLAN[ai_plan + observe + overlay 六键<br/>GATE-2 机检]
    GF[global_forbidden 10 条<br/>不可配置突破]
    BUD[配额/预算 Valkey 实时计数 R42]
    AUD[sys_audit_log + 哈希链 I8]
    OBS[记账事实源 llm_calls/agent_runs<br/>→ OTel → Langfuse/Prometheus]
    EVAL[G1–G4 + 校准 judge]
    KILL[kill switch 双判点 + 隔离]
  end

  subgraph Deterministic[确定性层（AI 关停照常运行）]
    RULES[rules/ 6 条 + 阶段闸门 ADR-030/031]
    CRUD[业务状态机 / RBAC / RLS]
  end

  Experience --> M0
  M0 --> A1 & A2 & A3 & A4 & A5 & A6 & A7 & A8 & A9
  A1 & A3 & A5 & A7 --> ROUTER
  ROUTER --> SKILL --> CAC
  CAC --> RAG & SQL & MEM & MCPC
  RAG & SQL & MEM --> PG
  A5 --> DC --> OBJ
  A3 & A4 --> VIEW
  M0 --> RUN --> Q
  RUN --> OBX
  GF --> POLICY
  POLICY --> CAC
  BUD --> ROUTER
  M0 --> PLAN --> POLICY
  PLAN --> CRUD
  RULES --> CRUD
  Runtime --> OBS --> EVAL
  Gov --> KILL
```

### 4.1 八个关键设计决策（第 8 条为 v2.2 新增）

1. **双平面**：认知平面（LLM/检索/记忆）与执行平面（规则/CRUD/权限）严格分离，AI 只能经 Tool Registry 与 Plan 触达执行平面。由 `check_architecture.py` 以 AST 机检三条方向禁令（`rules→ai` 禁、`modules→ai` 禁、`ai→modules` 禁），**且业务代码禁直连 litellm/langfuse SDK**。
2. **默认 AI、门禁开闸**：页面先出 AI 结果再做确定性校验；但「默认」指**交互默认**，权限默认仍由 GATE-0/1/2/3 分档放开（ADR-021：「前置条件被后移」与「波次偏好后移」是两类问题，不能混为一谈）。
3. **单一事实源，且事实源必须可机检**：Agent/Skill/端点/工具全部注册表化（`agents.yaml` + `ai_skill` + `ai_model_endpoint` + `tool_registry`）。ADR-023 的裁定值得引用：**「没有差集断言的『唯一事实源』只是建议清单」**——所以注册表化必须配 `check_manifest.py`/`check_contracts.py` 的差集断言一起交付。
4. **证据闭合 + 证据分级**：答案带 chunk 引用、抽取带原文片段、问数带 SMQ+SQL+视图、写操作带 diff+撤销；同时 `evidence_tier` 区分开发档（`smoke`）与生产档，**开发档证据不得用于对外质量承诺**（ADR-011、PRD〔R106〕）。
5. **可恢复执行 = 现有基础设施加档**，不是新框架：`agent_runs` 状态机 + taskiq `queue_class` 分档超时（interactive 首字 ≤3s 不设整卡超时 / standard 300s / batch 600s）+ outbox + 按 `run_id` 续跑不重跑 + `POST /ai/runs/{id}/cancel`。
6. **治理前置**：Effect、admission、密级、污点、预算在上下文装配**之前**判定；L4 无条件脱敏、禁入任何 prompt 与导出模板（SECURITY §5.3）；提示词不是安全边界。
7. **不先建 AI 中台**：TECH §1.6〔T113〕已定案三步（契约冻结 → 真实业务烧边界 → 满足 ≥2 条触发判据才外抽）。本方案所有改造落在现有模块化单体内（ADR-001）。
8. **判断归 AI、不变式归规则、派生层全自动**（v2.2 新增）——判定准则见 §5.0；AI 的判断结果写派生层（§6.13），业务写入按 Effect 分级；只读与派生层能力不排在写路径加固之后。

---

## 5. AI 化全覆盖矩阵（按业务域；v2.2 重排）

> 〔v2.2 注：本章沿用 v2.1 原文，其中出现的 bge-m3 / bge-reranker-v2-m3 / Qwen2.5-VL / faster-whisper / LiteLLM /「compose 12 服务」等表述，均已被 **§2** 的核查结论与 §0.2 的现状取代，以 §2、§0.2 为准〕

> 等级：**L1** = AUTO_WRITE 自动 + 可撤销；**CW** = 必须人确认（Plan）；**R** = 只读建议；**F** = 永不授予 AI（`global_forbidden` 10 条）。
> 「首次可用」列 = `BUILD_ITERATIONS` 附录 A 的 Profile 首发迭代，是**原计划**；本方案的实际排期一律以 §7 为准（原计划里排在 I5–I7 的多项能力至今未落，不能再按原计划读）。「设计出处」= 已在设计文档中的落点，✓ 表示**本方案不新增设计，只需落码**。

### 5.0 AI 化判定准则与深度阶梯（v2.2 新增，先定「谁能做什么」，再排能力）

> **为什么加这一节**：v2.1（以及被它取代的 v2.0）直接给了一张能力表，但没有回答一个前置问题——**面对一个现有功能，凭什么判定它该用 AI、规则还是人？** 没有这条准则，「能 AI 的都 AI」在施工时会退化成「想到哪个做哪个」；PRD 原则 12〔R3〕「确定性规则不依赖 AI」也容易被误读成「现在是规则的就别动」。实际结果就是：v2.0 与 v2.1 的 §5 能力表逐行相同，**AI 覆盖面相对原设计没有任何扩张**；而表里一半的「AI 能力」实现方式写的是「规则 + LLM 解释」——判断本身仍是规则在做。

**一句话准则：规则守不变式，AI 做判断，人做不可逆决定。**

对每个现有功能按顺序问四个问题：

1. **AI 挂了，它也必须照常成立吗？**（鉴权/租户隔离/审计/配额、金额与账龄计算、状态机与闸门、回收/到期/SLA 计时）→ 是则**规则/代码**。理由不是「AI 做不到」，而是这类动作一旦依赖模型就不可复现、配额耗尽即停摆，违反 PRD 原则 1/4/12。
2. **它的结论不可逆、或代表公司对外承诺吗？**（审批决定、报价/标书审定、撞单仲裁、报告确认、删除、导出、改权限/套餐）→ 是则**人工（F）**，AI 只能起草与预审（`global_forbidden` 10 条，§10.1）。
3. **它的输出需要「读懂内容」才能得出吗？**（从文本/文档/图片/语音里抽取、判断归属与轻重、检索并作答、起草、归纳、解释、给下一步）→ 是则**必须 AI**。这类功能用规则实现，等于用枚举硬编码语义：规则越写越多，覆盖率越来越低。
4. **以上都不是**（普通 CRUD、列表排序筛选、配置读写）→ 保持表单；但一律**工具化**并接入 AI 入口，使 AI 能代人执行（§5.10、P0-14）。

| 功能性质 | 归属 | 例子 |
|---|---|---|
| 安全 / 合规不变式 | 规则/代码，**禁 LLM** | 四源交集、RLS、Effect 判定、配额硬上限、审计、kill switch |
| 精确算术与状态机 | 规则/代码 | 金额/账龄/绩效/目标 Σ、阶段联动与闸门、公海回收、冷却、超窗检测 |
| 不可逆或对外决定 | 人工（F） | `global_forbidden` 10 条 |
| 需要读懂内容的判断与生成 | **AI** | 评估、评分、是否重复、抽取、纪要、问答、问数、起草、归因、预审 |
| 「何时做」（触发） | 规则出信号 | 逾期/到期/新建/巡检/提交 → 触发 AI |
| 「说什么」（表达） | AI | 催办话术、预警解读、周报、评语 |
| 普通 CRUD | 保持，但工具化 | 分配/领取/改字段/建记录 → AI 经 Tool Registry 代做 |

**「混合」是常态**：绝大多数功能会落成「规则出事实 → AI 做判断与表达 → 代码执行并留痕」。关键是**判断由谁下**——v2.1 把线索评分、去重、简报、异常、预警一律写成「规则算、LLM 解释」，本方案把其中属于「判断」的部分明确交给模型，规则只负责硬约束（必填缺失、黑名单、资质不符、金额阈值）与兜底。

**AI 化深度阶梯**（下文矩阵的「目标层级」列取值；目标是在安全前提下让每个功能站到尽可能高的一级）：

| 层级 | 名称 | AI 的角色 | 人的角色 | 例 |
|---|---|---|---|---|
| A0 | 规则 | 无 | 操作 | CRUD、状态机、统计 |
| A1 | 解释 | 对规则结论给原因/话术 | 看懂后自己操作 | 逾期提醒 + 催办话术 |
| A2 | 判断 | 给结论 + 证据（评分/分类/是否重复/有无风险） | 采信或否决 | 线索评估、去重判断、审批预审 |
| A3 | 代做 | 产出可直接生效的记录/草稿/任务 | 验收，或事后撤销 | 智能建档、纪要转任务、标书草稿 |
| A4 | 自主 | 事件触发 → 多步工具循环 → 交付 | 只在审定点出现 | 立项办理管道、招标文件 → 清单 → 三分册 |

> **A1 不算 AI 化**。v2.1 的现状表把「LLM 调用点 8 个」当作 AI 覆盖的度量，但其中简报、评分建议、去重建议这类能力在 v2.1 的方案里停留在 A1/A2 之间（判断仍是规则）。真正的「AI 实现业务功能」至少是 A2，目标是 A3/A4。

**三个安全阀**（决定 AI 能「自己做」到什么程度）：

| 阀 | 含义 | 是否需要 GATE-2 |
|---|---|---|
| **派生层全自动** | AI 写的是**自己的派生数据**（评分、摘要、标签、风险标记、建议、草稿、待审候选），不触碰人工录入字段，可随时重算、无需撤销 | **不需要**。依据 = PRD §5.7.4 自治矩阵「卡片生成/信号扫描/NL 问答 = 自动（L1）」与 §5.1「评估不修改任何字段，只产卡片」 |
| **业务写入分级** | AI 改的是业务记录：弱值字段/跟进/任务 → L1；立项/阶段/金额/对外发送 → CW；10 条 → F | 需要，逐 `(tenant,agent,skill)` 过 GATE-2 |
| **降级确定** | AI 不可用时退回规则结果与表单，不阻断主线 | — |

**派生层是「让 AI 真正干活」最大且最安全的面**：每条线索自带评分与下一步、每个客户自带摘要与风险、每张单据自带预审、每份报表自带解读——全部不需要人点确认，也不产生需要撤销的业务副作用。落地约束见 §6.13（需补一条 ADR：派生层写入的 Effect 语义与落点）。

**阶梯怎么套到下面的表上**：v2.1 的表按「等级」（R / CW / L1 / F）分类，回答的是「AI 能不能自己写」；本版再加一层语义——**目标层级**（§5.0 的 A1–A4），回答的是「判断由谁下」。规则：① 表中所有 R 类能力目标层级至少 A2（模型给结论 + 证据）；② 其中「评估 / 评分 / 摘要 / 建议 / 预审 / 解读」类直接落**派生层**（A3，§6.13），不等人点确认；③ 管道类（立项办理、招标文件 → 清单 → 三分册、纪要 → 行动项 → 任务）目标 A4；④ v2.1 写成「规则算、LLM 解释」的四处（线索评分、去重判断、商机健康度、异常归因）已在本表改为**判断归模型**。5.8 列出 v2.1 漏掉的现有功能，5.9 列出**明确不做 AI 化**的功能及理由，5.10 是让 AI 能「代做」的工具化清单。
### 5.1 线索与客户（A1 / A2）

| 能力 | 现状 | 目标 | 技术方案 | 等级 | 指标 | 首次可用 | 设计出处 |
|---|---|---|---|---|---|---|---|
| 线索评分/优先级 | 无（唯一 `score` 列是 `CrmVisit.score` 人工评分） | 评分 + 理由 + 下一步 | **LLM 快档 rubric 评分与判定**（判断归模型，结果落派生层）+ 规则硬约束（必填缺失 / 黑名单 / 资质不符）；判定器仅作降本替换位（§2-13） | R | 校准误差、采纳率 | I1→I5 | ✓ AI_DESIGN §5 A1 `lead.evaluate` |
| 线索去重建议 | **已有三套确定性去重**：导入向导（`crm_routes.py:963-985` tender_code 精确 + 前 12 字模糊）、集团跨子公司 `fn_group_dedup`（SECURITY DEFINER，返回脱敏名）、客户合并 `merge.py` | 相似召回 + 合并建议 | 相似召回（规则 + embedding）→ **LLM 判定是否同一项目 / 客户并给合并建议**；**沿用既有口径，不造第四套** | R | 重复率、误合并率 | I1 | ✓ A1 `lead.dedupe_suggest` |
| 多对象智能建档 | 仅建 `crm_lead`（10 字段，2 字段逐字回指） | 客户/联系人/商机草案 | 结构化抽取 + **10 字段全量证据回指** + `lead.establish` Plan | CW | 字段准确率、确认率 | I5 | ✓ A2 管道（〔R27〕A2 不直接写，产 Plan） |
| 客户富化 | 无，且**架构上当前不可行**：egress `allowed_domains: []` | 企业信息补全建议 | MCP 客户端 + 污点降级 + **前置：egress ACL 变更走 GATE-3** | R | 补全率、外部来源标记率 | I8 | ✓ A2/A4 `enrich.fetch`（TOOLS §7.5 七步） |
| 客户 360 画像 | `Customer360.tsx` 静态聚合 | 关系脉络/决策链/风险摘要 | 记忆 + PG 视图投影 + 摘要 + 引用 | R | 摘要采纳率 | I7 | ✓ |
| 客户合并 | 人工选两条（`merge.py` preview/merge，tenant_admin only） | 候选发现 + 冲突字段建议 | 相似召回 + 规则；**最终执行不授予 AI** | R→F(执行) | 候选命中率 | I7 | ✓〔R2〕 |

### 5.2 商机与跟进（A3 / A8）

| 能力 | 现状 | 目标 | 技术方案 | 等级 | 指标 | 首次可用 | 设计出处 |
|---|---|---|---|---|---|---|---|
| 每日简报解读 | `brief.py` 确定性 5 类信号（LEAD_DUE_DAYS=3、CUSTOMER_STALE_DAYS=30、MAX_ITEMS=10），docstring 明写「LLM 摘要层不在本模块」 | 每条「为什么 + 下一步」 | LLM 基于确定性事实解读 | R | 打开率、行动转化率 | I1 | ✓ A3 `project.daily_brief`、触发 #3 |
| 跟进建议 | 无 | 下一步动作/话术 | 时间线 + 记忆 + KB | R | 采纳率 | I5 | ✓ A3 `task.prepare` |
| 商机健康度/赢率 | 静态字段，**无任何预测代码** | 预测 + 解释 + 风险因子 | **LLM 快档 rubric 评估**（动作 / 阶段建议 + 风险因子 + 缺失联系人）→ 派生层；用历史输赢数据做校准监控 | R | Brier/校准曲线 | I5 | ✓ A3 `project.stage_suggest`（注意阶段**联动**属 rules，建议属 AI） |
| 会议纪要 | 转写 + 纪要，无说话人 | diarization + 行动项 + 承诺 | 流式 ASR + 分离 + 抽取 | L1（写提案） | 行动项召回率 | I6 | ✓ A3 `task.debrief`；diarization **真新增** |
| 任务自动生成 | Copilot 单条（`crm.task.create` CW） | 从纪要/承诺批量生成 + 去重 | 工具调用 + 幂等 `run_id+tool+args_hash` 24h | L1（GATE-2 后） | 任务完成率 | I5 | ✓ 由 `auto_write.yaml` 授权；registry 仍为 CW，Plan 运行时升级 |
| 回款催收 | 人工 | 催收话术草稿 | 账龄 + 沟通史 + 模板 | CW | 回款转化率 | I5 | ✓ A3 `payment.remind` |
| 邮件/消息起草 | 无 | 草稿 + 语气适配 | Skill + 记忆偏好 + 引用 | CW（发送对外一律 CW，〔R50〕标识） | 采纳率、修改率 | I5 | ✓ `mail.draft` op 已在 16 op 内但**不可达** |

### 5.3 审批、合同与报价（A6）

| 能力 | 现状 | 目标 | 技术方案 | 等级 | 指标 | 首次可用 | 设计出处 |
|---|---|---|---|---|---|---|---|
| 审批预审 | 无 AI（`approval/service.py` 454 行纯工作流 + 在批字段锁） | 材料完整性/先例/风险 | 文档解析 + 先例 RAG（`kb.precedent`）+ 清单 | R | 预审命中率、审批时长 | I5 | ✓ A6 `approval.pre_review`/`material_check`，触发 #4 |
| 合同条款初筛 | 无 | 风险条款标注 + 引用 | RAG + 条款分类 | R | 风险召回率、误报率 | I6 | **触发器矩阵缺此行，需补 PRD §5.7.5** |
| 报价辅助 | 商务标草稿 | 区间建议 + 理由 | 历史报价 + 成本 + 信号 | CW | 审定采纳率 | I6 | ✓ A5 `bid.quote_hint`；报价仅经 `v_crm_quote_visible` 可见 |
| 审批决定 / 报价审定 / 标书审定 / 撞单仲裁 / 报告确认 / 删除 / 改权限 / 改套餐 / 导出决定 / 组织角色 | 人工 | **F** | `global_forbidden.yaml` 10 条，`config_overridable: false`，`check_contracts.py` 断言恰为 10 条 | F | — | 已落地 | ✓〔GATE-0 第 3 条〕 |

### 5.4 知识中心（A9 / 全体）

| 能力 | 现状 | 目标 | 技术方案 | 等级 | 指标 | 设计出处 |
|---|---|---|---|---|---|---|
| 问答带答案 | 检索列表 | 答案 + 引用 + 拒答 | 三路+RRF+TEI rerank → 答案层；Agentic 作实验位 | R | **引用正确率 ≥0.95**、拒答集 40 例正确率 **≥0.90**、200 问 Recall@8 ≥0.85（CONTRACTS §3.5，**不用 v2.0 自造的 98%/95%**） | ✓ AI_DESIGN §7.3、KB §8.1/§8.2 |
| 知识入库 | 人工上传（competitor 空间入库即 proposed） | 自动切分/去重/时效建议 | 解析 + 语义切分 + 待审区 maker-checker（已落：审核≠创建、驳回带理由、SLA 3 工作日） | L1（待审） | 入库去重率 | ✓ KB §3.3〔K19〕八态（v1 落 4 态） |
| 知识时效 | `valid_from/valid_to` + supersede 已落 | 过期检测 + 替代建议 | 时间抽取 + 冲突检测 | R | 过期发现率 | ✓ KB §8.1「矛盾→展示冲突交人判」 |
| 跨库检索 | 5 空间（`corp_manual/bid_lib/tech_lib/competitor/manual_upload`） | 多空间路由 | 查询分解 + 空间选择；**集团身份 `p:g` 硬性排除**〔K22〕 | R | 命中率 | ✓ |

### 5.5 投标中心（A5）

| 能力 | 现状 | 目标 | 技术方案 | 等级 | 指标 | 设计出处 |
|---|---|---|---|---|---|---|
| 招标解析 | 文本层（pypdf ≤500 页，docx 走 zipfile+正则**不还原表格/样式**）+ RapidOCR ≤30 页 150DPI | 版面/表格/扫描件结构化 | `doc-parse`（PP-StructureV3/Docling）+ VLM 兜底 + evidence 逐字 | L1（待审） | 字段完整率（现 `low=missing>=2` 已有口径） | ✓ TECH〔T68〕、I6 |
| 分册起草 | 单轮、citations 非模型产出 | 多轮 + 素材对齐 | pydantic-graph 管道 + KB + 模板；**写限草稿区**〔R16〕 | L1（草稿） | 人工修改率 | ✓ A5 `bid.draft_section` |
| 合规/废标检查 | 无 | 要求逐条比对 + 风险清单 | 要求抽取 → 分册比对 → 引用 | R | 漏检率 | ✓ A5 `bid.checklist` |
| 版本差异 | 文本 diff | 语义差异 + 影响提示 | 结构化 diff + LLM 归纳 | R | 差异召回率 | ✓ |
| 竞对情报 | 待审区已落（maker-checker） | 采集 + 摘要 + 来源 | 采集管道（I8 `ai_intel_*` 四表）+ 污点降级 | R | 来源可溯率 | ✓ A4 `intel.competitor`，触发 #7/#8 |
| 标书定稿 | 人工 | **F** | `bid_doc.approve` 在 `global_forbidden` | F | — | ✓ |

### 5.6 数据与分析（A7）

| 能力 | 现状 | 目标 | 技术方案 | 等级 | 指标 | 设计出处 |
|---|---|---|---|---|---|---|
| AI 问数 | 安全层完整、模型直出 SQL | 语义层 + SMQ + 编译 + EXPLAIN | 见 §6.4 | R | golden 准确率（**基线未测，目标先定 ≥80% 起步、达 85% 收口**，与 G2「业务回归 ≥95%」区分开） | ✓〔K12〕+ §7.4 |
| 报表解读 | 无 | 变化原因 + 异常点 | 确定性指标 + LLM 归因 | R | 解读采纳率 | ✓ A7 `report.weekly` |
| 目标预警 | 规则已判定（perf/目标树 Σ下级≥上级） | 预警解读 + 建议 | 规则信号 + LLM | R | 预警命中率 | ✓ A7 `target.alert`，触发 #9–#11 |
| 异常扫描 | 无 | anomaly 扫描产卡 | 统计出异常点 → **LLM 归因与处置建议**（派生层） | R | — | ✓ A7 `anomaly.scan` |
| 数据导出 | 人工 | **F**（`export.decide`）+ DLP：单会话 >50 对象或 >5000 行需第二人 | — | F | — | ✓ SECURITY §5.3 |
| 集团层 NL 问数 | 只有 `v_group_ai_usage`/`v_group_ai_flag` 聚合视图（30 天窗、不下钻、不读记忆） | **一期不做跨租户 NL 问数** | — | F | — | ✓ PRD §10〔R61〕 |

### 5.7 运营与生态（A9）

| 能力 | 现状 | 目标 | 技术方案 | 等级 | 设计出处 |
|---|---|---|---|---|---|
| 配置审计 | 无 | 配置风险提示 | 快照 + 规则 + LLM | R | ✓ A9 `ops.config_audit` |
| 操作手册问答 | KB 已有 | 手册问答 | RAG + 截图引用 | R | ✓ A9 `kb.manual_qa` |
| 新人引导 | 无 | 任务式引导 | W1 静态规则向导（〔R4〕不调 LLM），W2 起 AI 向导 | R | ✓ A9 `ops.onboard_guide` |
| 配额提醒 | 规则引擎（〔R3〕） | **不 AI 化** | — | F | ✓ PRD 原则 12 |
| 组织/角色/套餐 | 人工 | **F**（`org.manage`/`permission.write`/`plan.write`） | — | F | ✓ `global_forbidden` |

---


### 5.8 现有功能 → AI 化补全清单（v2.2 新增）

> v2.1 的表是从「Agent 技能」出发列的，没有回到**现有功能**逐个问「这个能不能 AI 化」。下表按当前代码里的业务路由与页面补齐（落点为本轮盘点所见的页面 / 路由）。

| 现有功能 | 代码落点 | 现实现 | AI 做法 | 目标层级 | 等级 | 排期 |
|---|---|---|---|---|---|---|
| 线索导入（Excel） | `LeadImport.tsx`、导入向导 | 固定模板列 + 查重规则 | 列映射建议；非模板文件直接抽字段；失败行原因解释 | A2→A3 | R→CW | I8b（C-R05） |
| 合同录入与回款计划 | `Contracts.tsx` / `Receivables.tsx` | 手工填金额、期次 | 合同附件解析 → 合同字段 + 回款计划**草案**；金额与期次合计由代码校验 | A3 | CW | I8b（C-R05） |
| 发票台账 | `Invoices.tsx` | 手工登记 | 票面 OCR → 结构化（代码校验金额 / 税额） | A3 | CW | I8b（C-R05） |
| 资质库 / 业绩库录入 | `BidLibrary.tsx` | 手工 + 附件 | 证书 / 业绩证明 OCR → 类型 / 等级 / 发证机关 / 有效期抽取，低置信进待审 | A3 | CW（待审） | I8b（C-R05） |
| 审批流配置 | `ApprovalFlows.tsx`、`PUT /approvals/flows/{biz_type}` | 表单配置 | 自然语言 → 审批流草案（节点 / 条件路由）；生效前过校验与双人确认 | A3 | CW（`config.write`） | I9（D-05） |
| 考核评语 | `Assessments.tsx` | 经理手写 | 按指标完成数据生成评语草稿（PRD §5.12，P2） | A3 | CW | I9（D-05） |
| 待办与消息 | `Inbox.tsx`、`/todos`、`/messages` | 列表 | 「今日该处理什么、为什么」摘要，受打扰预算约束（EVAL〔E45〕） | A2 | 派生层 | I8a（B-R06） |
| 全局找记录 | `Ask.tsx`（⌘K） | 关键词 / 检索列表 | 自然语言找线索 / 客户 / 项目 / 文档（语义检索 + 问数通道） | A2 | R | I8a（B-R09） |
| 客户分群 / 流失预警 | 未实现（PRD §5.12，P2） | — | 表格数据用常规统计模型评分，LLM 负责解释与建议——**不让 LLM 直接给分数** | A2 | R | I9（D-05） |
| 标书版本对比 | `Bid.tsx` | 文本 diff | 结构化 diff + 影响归纳（v2.1 已列，补排期） | A2 | R | I8b（C-R07） |
| 中标 / 失标归因聚合 | 报表 | 单份报告 | 同类项目聚合归因（PRD §5.3，P2 报表） | A2 | R | I9（D-05） |
| 集团审批 / 撞单的材料准备 | `Collisions.tsx`、集团审批 | 人工 | 给审批人 / 仲裁人的**只读摘要卡**（决定仍是人，F 不变） | A2 | R | I9（D-05） |

### 5.9 保持规则 / 人工的功能及理由

> 「必须规则的才用规则」的另一半是「这些确实必须」。逐项写明理由，避免以后被反复拿出来讨论，也避免被误读成「还没 AI 化」。

| 功能 | 代码落点 | 归属 | 为什么不能用 AI |
|---|---|---|---|
| 任务逾期标红 | `rules_builtin.py` `task_overdue` | 规则 | 时间比较，无需理解内容；AI 不可用时也必须成立（PRD 原则 12） |
| 线索停滞标记、公海回收、冷却期、领取上限 | `lead_stale_mark` / `pool_recall`、`/pool/*` | 规则 | 回收是资源分配动作，必须可复现、可解释；AI 只在其上做催办与复评（A1 / A2） |
| 投标窗口检测 | `bid_window_check` | 规则出信号 | 「是否超窗」是日期算术；**处置建议归 AI**（触发器 #16） |
| 招标节点提醒 | `tendering_reminder` | 规则 | 同上 |
| 资质到期预警 | `qualify_expiry_warn` | 规则出信号 | 到期是日期算术；**续证材料清单归 AI**（触发器 #11） |
| 阶段联动、阶段准入闸门、终态闸 | ADR-030 / 031 | 规则 | 状态机不变式；AI 只给阶段建议 |
| 跨租户撞单检测 | `/collisions/check`、`fn_group_dedup` | 规则 | 他租户数据不得进入模型上下文；**仲裁决定永不授予 AI** |
| 审批流解析引擎 | `modules/approval/service.py` | 规则 | 「谁必须审批」是治理不变式；AI 只做预审与配置草案 |
| 目标 Σ 约束、达成统计、绩效计算 | `modules/perf` | 规则 | 精确算术；解读与评语归 AI |
| 金额、账龄、合同 / 回款状态 | `modules/crm` 商务 | 规则 | 精确算术 |
| 鉴权、数据范围、RLS、字段密级、配额计量 | `modules/identity`、`ai/policy` | 规则 | 安全边界不能交给概率模型 |
| 到访判定 | `/track/*` | 规则 | 行踪轨迹属敏感个人信息，送模型风险高、收益低 |
| 10 条永不授予项 | `global_forbidden.yaml` | 人工 | 不可逆或对外承诺 |
| 客户合并的最终执行 | `POST /customers/merge` | 人工 | 不可逆的数据合并；候选发现与冲突字段建议归 AI |

### 5.10 功能工具化清单（让 AI 能「代做」现有功能）

> **这是「用 AI 实现现有业务功能」最直接的杠杆**：功能不必重写，只要把服务层操作登记成 ToolSpec，M0 / A8 就能按用户一句话去执行，风险由 Effect 分级兜住。当前注册 5 个，下表为清点结果（名称以 TECH §6 / TOOLS §3 权威名为准，施工命名随所属迭代补 ToolSpec）。

| 批次 | 工具 | Effect | 用途 | 排期 |
|---|---|---|---|---|
| 已注册 | `crm.task.create`、`crm.activity.create`、`crm.opportunity.update` | CW | Copilot 三写工具 | — |
| 已注册 | `sql.ro_query`、`memory.search` | READ | 问数、记忆 | — |
| **第一批（READ 全量）** | `crm.lead.read`、`crm.customer.read`、`crm.contact.read`、`crm.opportunity.read`、`crm.activity.read`、`crm.task.read`、`crm.contract.read`、`crm.receivable.read`、`crm.invoice.read`（脱敏）、`approval.read`（按审批人投影）、`bid.read`、`report.read`、`config.read`、`kb.search`（已有检索服务的工具化入口） | READ | 问一问、A8 教练、M0 编排、触发器上下文装配 | I8a（B-W02） |
| **第一批（CW，补齐 16 op）** | `crm.lead.create`（**已被 `SKILL.md` 引用却未注册，必须先补**）、`crm.lead.establish`、`crm.lead.update`、`crm.opportunity.stage`（`stage.advance`）、`approval.submit` / `approval.withdraw`、`collision.apply`、`bid_request.submit`、`report.submit`、`config.write`、`mail.draft`、`task.recordOutcome` | CW | Plan 16 op 全部可达 | I8a（B-W02 / B-W03） |
| 第二批 | 拜访、目标、考核、知识文档评审、客户合并预览 | READ / CW | 随 I8b / I9 能力补 | I8b–I9 |
| L1 候选 | `record.create`、`record.update`、`comment.create`、`task.create`、`task.recordOutcome` | CW → L1 | 过 GATE-2 后逐 skill 升级 | I8b 起 |

- 机检：`check_contracts.py` 增加「`SKILL.md` 的 `tools.allow` ⊆ 注册表」与「`PLAN_OPS` 的每个 op 都有 handler 映射或显式标 `None` 并留痕」两条差集断言（SKILLS §7.2「未注册即发版失败」至今没有机检）。
- READ 工具同样过 Gateway 判定链（主体令牌 + 数据范围 + 字段密级），不因为「只读」而免检。

---

## 6. 关键技术改造详设

> 〔v2.2 注：本章沿用 v2.1 原文，其中出现的 bge-m3 / bge-reranker-v2-m3 / Qwen2.5-VL / faster-whisper / LiteLLM /「compose 12 服务」等表述，均已被 **§2** 的核查结论与 §0.2 的现状取代，以 §2、§0.2 为准〕

### 6.1 Agent 运行时：落码既有选型，不换框架

**现状**：`m0_copilot` 是手写分类 + 提案拼装；Agent 只是散落在 9 处的字符串常量（`capture.py:132/153`、`copilot.py:33`、`nl2sql/catalog.py:9`、`memory/extract.py:15`、`voice_notes.py:228`、`memory.py:74`、`llm_gateway.py:126` 默认参、`AiGovernance.tsx:40`）；`llm_gateway.py:21` import 了 `get_endpoint` 却从未调用，`chat_completion` 在 `:151-153` 自行重复实现查找。

**改造**：

1. 按 AI_DESIGN §11 行 1/2 落 **Pydantic AI v2 + pydantic-graph**：单步结构化决策用前者，采集/立项/标书分册三处管道用后者（每段一个 node，产物落 `kb_pipeline_run`，可单段重跑，MIT 许可已登记〔K25〕）。**v2.2 注**：pydantic-graph 官方不在图内做持久化，断点续跑依赖「每段产物落库」，不是框架能力（§2-1）。
2. **不引入 Temporal/DBOS/pgtask/LangGraph 主链**；持久化由 `agent_runs`（含 `trace_id`/`tool_calls` 双记 `effect_declared`/`effect_decided`，已可回放）+ taskiq + outbox 承载。
3. 队列**补档**：compose 现只有 `worker-interactive` 与 `file-worker`，需起 `worker-standard`(300s)/`worker-batch`(600s) 同镜像不同 `TASKIQ_QUEUE`〔O10/O31〕，并落实 `interactive` 预留 ≥40%〔D10〕。
4. `agents.yaml` 单一注册表：`id / name / skills / tools / route_keys / queue_class / status / max_effect / first_avail_iteration`。名册由它生成并与 `BUILD_ITERATIONS` 附录 A 对表；`m0_copilot` 必须进名册（现在不在 9 个之内，是名册与代码不同源的症状）。
5. 表化随 I8（`ai_skill`/`ai_model_endpoint`/`tool_call_log`，ADR-023「契约冻结在 I0、载体可后置」）；但**运行期不得有第二个来源**。

**验收**：名册 100% 由注册表生成；`grep ENDPOINT_ID server/` = 0；`agent_runs` 任一 run 可回放至工具与 LLM 层；standard/batch 两档 worker 起且 SLA 生效。

### 6.2 RAG 改造：先修正确定性，再上增强

顺序**不可颠倒**——地基三项不修，任何检索增强都会被「召回不足」噪声掩盖。

**第一层：修既有契约未落项（P0-2，1 周内可验）**

| 项 | 做法 | 判据 |
|---|---|---|
| `hnsw.iterative_scan` | 数据库级 `ALTER DATABASE ... SET hnsw.iterative_scan = relaxed_order` + `hnsw.max_scan_tuples`，并在检索会话内 `SET LOCAL` 兜底；500 条金标 query 压测调参 | 带 `tenant_id`/`obj_principals` 过滤时召回条数 = 期望 top-k；〔K29〕检索 P95 ≤800ms |
| `embed_profile` | 检索 `guards` 加同 profile 谓词；`kb_search_log` 增 `dropped_cross_profile` 计数 | 跨 profile 命中被丢弃并计数（CONTRACTS §3.4 验收原句） |
| 索引参数 | 重建 `ix_kb_chunk_vec` 带 `WITH (m=16, ef_construction=128)`，并配 `ef_search=100` | 与〔K25〕/MEMORY〔MM28〕一致 |
| 注释出处 | `service.py:51` 的「KB §6.1」改 **AI_DESIGN §7.3 步⑥ / CONTRACTS §3.4**；建议常量改名 `REFUSE_COSINE_TAU` 以免与 KB §6.1 的 `external=0.35` 权重同值混淆 | 消除歧义源 |

**第二层：落已设计项**

- **rerank**：起 `tei` 载 `bge-reranker-v2-m3`（Apache-2.0），仅对候选（默认 40，`min(200,5k)` 上限）而非全库；300ms 超时 → 降级「向量分 + source_trust」启发式并记 `rerank_degraded=true`。保留 ADR-033 的「不静默降级」口径（缓存命中时从落库 payload 读回标记，而非硬编码）。
- **答案层**：命中 chunk → 生成带引用答案；引用沿用 `get_chunk_text` 逐字回原文（已实现，含 `[已过期 vN，现行 vM]` 标注）；沿用〔AI4〕打回一次机制；**引用正确率断言 ≥0.95 而非 98%**。拒答不依赖现有弱 τ（任一路有命中即绕过、向量路不可用时完全旁路），改由答案层做**独立充分性判定**。
- **流式**：见 §6.10。

**第三层：真新增（作实验位，不进生产默认路径）**

| 技术 | 收益（一手核查） | 与本项目的具体冲突，必须先论证 |
|---|---|---|
| **Contextual Retrieval**（Anthropic 2024-09） | 检索失败率 5.7%→3.7%（−35%）；+Contextual BM25 →2.9%（−49%）；+rerank →1.9%（−67%）；Prompt Cache 下约 **$1/百万文档 token** 离线成本 | ① 它会**改写 chunk 文本边界**，直接冲击 KB §4.4〔K6〕「条款编号与内容不得分离、编号做进 tsv 权重」与表格原子化——LLM 生成的上下文头若进入 `tsv`，会让 `第X条` 强命中变形；② chunk 文本变化破坏 `content_sha` 幂等〔K-4.2〕与 `UNIQUE(doc_id,doc_version,seq)`；③ 每条 chunk 多一次 LLM 调用 = 新成本项，须进 OPS §3.2 折算系数表，且按 PRD〔R96〕**模型侧变更是发布事件**。**做法**：上下文头只拼进 **embedding 输入**，不写入 `chunk.text` 与 `tsv`，另存 `context_header` 列供答案层引用 |
| **Late Chunking**（Jina 2024-09） | 近零额外成本（只改切分时序），改善跨段指代 | ① 需长上下文嵌入模型——现用 `dev_qwen3_emb_0.6b_1024`（Qwen3-Embedding-0.6B，32k 窗口，CPU sentence-transformers）技术上可行；② **只改善 dense 路，对关键词路无帮助**，而本项目是三路混合，收益会被稀释；③ 换嵌入即触发〔K33〕profile 切换与〔O57〕影子列双写→影子索引→同批评测→切读→旧 profile 留 30 天的整套发布流程。**做法**：只在纯向量对照实验里评估，不进首轮 |
| **Agentic RAG**（A-RAG，arXiv 2602.03442） | 把 keyword search / semantic search / chunk read 三个**分层检索接口**直接暴露给模型，让模型自主决定检索粒度，在多跳任务上优于单轮拼接，且随模型规模与 test-time compute 扩展 | 与既有约束冲突明确：**单 run 检索 ≤6 次**（KB §5.3，现以 `user×tenant` 60s 窗等价实现，ADR-033）、`TaskCard.max_turns=8`、interactive 首字 ≤3s。**做法**：本项目三个工具**已天然齐备**——关键词路、向量路、`get_chunk_text` 即 A-RAG 的三接口，无需新建检索原语；限定「最多 2 轮分解、每轮 ≤3 次检索、总预算计入 max_turns」，超预算即降级为单轮 + 显式 `agentic_truncated` 标记 |

**验收**：200 问 Recall@8 ≥0.85、引用正确率 ≥0.95、拒答集 40 例 ≥0.90、检索 P95 ≤800ms、`dropped_cross_profile` 与 `rerank_degraded` 可观测。

### 6.3 记忆改造：补齐而非重建

AI_MEMORY_DESIGN 已把 v2.0 提的「记忆 2.0」逐条定案（MM4/MM5/MM6/MM10/MM11/MM12/MM17/MM21/MM28/MM30/MM39），**本方案不重设计，只列落码缺口**：

| 缺口 | 现状 | 动作 |
|---|---|---|
| `valid_from` 恒 NULL | 列存在（`d5f9b3c7a1e2:51`），INSERT（`service.py:337-352`）未含该字段 | 补写入 + 回填；使双时态成立（**这不是「引入双时态」**） |
| 消费面窄 | `memory.search` 已注册（READ），但仅 copilot 一条路径消费 | 简报解读、跟进建议、起草语气适配接入；**〔MM10〕记忆不参与授权 = 0 例外**（响应已带 `notice` 声明） |
| 集团侧 | 已实现剥离 `p:g:` 令牌 | 保持「集团助手不读任何记忆」 |
| MM45 状态截断 | 已有 `llm_calls.state_truncated` 列 + 比例查询 + 告警冷却 20h | 落实「>10% 即关该租户自动写入」的**执行动作**（v2.2 注：`scheduler/main.py:329` 已注册关写作业，v2.1 记「仅观测」已过时；待验证其真的关写并留痕） |
| 时序旁路 | 未做 | 按 ADR-009：**Graphiti 仅 W3 可选旁路，不作记忆服务**；本方案改为 PG 视图投影 |

### 6.4 NL2SQL：分层补齐（已有 / 待建 划清）

**已落地（勿重复计工）**：9 个 `security_barrier` 视图 + 列级中文口径、`ALLOWED_VIEWS` 闭集、sqlglot AST 白名单（顶层四类、多语句拒、db/catalog 限定拒、约 60 函数白名单、30 禁用节点、≤4000 字符）、`SET TRANSACTION READ ONLY` + `SET LOCAL ROLE novacrm_nl2sql_ro` + `app.tenant_id`/`app.nl_owner` + 5s 超时 + `work_mem 16MB` + 强制 `LIMIT 1000` + 事务回滚、列级 `GRANT`（敏感列根本不授权）、`REVOKE TEMP ON DATABASE`、路由与 handler **双重校验**、审计同存 `sql_original` 与 `sql_rewritten`、`ff_nl2sql` + kill switch。

**待建**：

1. **语义层三表**〔K12〕：`semantic_metric / semantic_dim / semantic_term`。硬约束沿用设计：AI 只读、不进向量库、`formula_sql` **不接受模型生成**、变更走 maker-checker、口径冲突时返回「口径冲突」要求人工裁决。
2. **SMQ 中间表示**（真新增）：模型只输出 `{metrics[], dims[], filters[], time_range, grain, limit}`，不再产 SQL。
3. **确定性编译器**：SMQ → 方言 SQL，复用现有视图与列授权；与〔D29〕的 AST 策略显式对齐（编译器输出仍过一遍 `guard.validate_and_rewrite`，形成「编译 + 校验」双保险而非替代）。
4. **第四关 EXPLAIN dry-run**：在只读事务内 `EXPLAIN (FORMAT JSON)`，超阈值（估算行数/成本）即拒执行并转「请用报表」。
5. **schema linking**：现 `catalog.py` 把 9 视图**全量静态塞进 prompt**（`schema_text()`），9 张表规模下可接受；语义层三表建成后改为按问题检索指标/维度，**为将来扩表预留**。
6. **失败修复**：保留现有「重试 1 次 + 连败 ≥2 转 `suggest_reports`」，把错误信息回喂时**只给结构化错误**，不回喂原始堆栈（防信息泄露）。

**验收**：golden 准确率 ≥80%（起步）/≥85%（收口）；SQL 注入与越权 = 0；每次审计 SMQ + 编译 SQL + guard 结果三件齐。

### 6.5 模型路由：落 AI_DESIGN §8 的设计

- `model_endpoints.yaml` 生产文件当前 `endpoints: []`（**这是 GATE-0 第 6 条的空壳风险**：dev 档有 1 条能跑，prod 档一条没有）。补齐字段按 §8.4〔AI78〕：`kind(chat|embed|rerank|asr|vlm|decision|ocr) / ctx_window / out_max / streaming / tool_calling / structured_json / max_concurrency / first_token_p95_ms / data_class_max / serving / tier(local|cloud-masked|cloud) / byok / base_license / license_evidence / weight_revision / sha256 / coef_version / status`。
- **13 条路由键**照 §8.1 落：`router.classify / *.evaluate / *.prepare / chat.assistant / qa.nl2sql / doc.long / extract.batch / embed / decision.admit / decision.classify / decision.judge / rerank / asr / vision / local.only`（注：文档计数口径为 13 条路由键族）。缺省规则与红线照原文：**未列技能一律命中快档；运行期禁止临场发明路由键**。
- CI 断言：`requires ⊆ capabilities`；`kind=dev` 不进路由与 fallback 候选池；发布前静态扫 dev 端点引用（OPS〔O72〕）。
- **修死配置**：`capabilities` 目前声明 + lint 但**零消费者**；`context_budget_tokens` 被 lint 强制但两处硬编码 32768；`ctx_window` 只在契约校验里出现。改造后这三者必须真正参与装配与预算重算（〔AI78〕约束 2/3）。
- 缓存感知：切换端点前评估 prompt cache 重建成本（附录 B-17），并触发〔AI78〕约束 3 的「换端点即重算预算」。
- 降级：**非对等双向**。`local_only` 是下界——只排队或拒新，禁止临时上云（〔D44〕/〔AI83〕/〔R95〕，`llm_gateway._required_serving` 已按 ADR-040 修为「租户级压过一切显式参数」）；反向须平台双人 `route.override(scope=platform, ttl≤24h, approver≠requester)`。**任何云端候选先决条件是 egress ACL**：当前 `allowed_domains: []` + 内网段全拒 + 屏蔽 169.254.169.254，即**没有云通路**。
- BYOK：§8.4.2 已定案，不得绕过 `local_only`（代码已如此）。

**验收**：单位任务成本按 OPS §3.2 系数可归因（「四刀归因」）且 ≤ 上版 ×1.3；`capability_mismatch` = 0；降级显式标记且质量分按 `model` 分层出数（**禁止混算**，〔AI25〕/§8 行 622 的理由写得很清楚：混算会把「本地模型撑不住」洗成「整体波动」）。

### 6.6 观测与 Eval：接入而非新建

**观测**（AI_DESIGN §10.1 三层已定案，全部照做）：

1. 记账层 `agent_runs` + `llm_calls` = **计费/配额/审计事实源，Langfuse 成本数据不参与对账**；补 `cost_pool(tenant/platform)` 的实际使用、`agent_runs.cost` 写入方。
2. 工程观测层：Langfuse 自托管（MIT 核心，锁定当前稳定 minor，**`/ee` 不用**），`PydanticAIInstrumentor().instrument()` + BatchSpanProcessor over OTLP；**`TaskCard.trace_id = agent_runs.trace_id = OTel trace id = Langfuse trace id` 三处同值透传，不各自生成**（这条 v2.0 说对了，但它其实是既有定案）。管理员「Agent 运行记录」页提供 run → trace 深链。
3. 基础设施层：OTel Collector → Prometheus/Loki/Grafana；**不装 Tempo**（TECH〔T108–T110〕），触发条件为「需要跨服务链路采样查询与 P99 归因」。
4. ⚠️ 工程要求（社区核查新增）：`gen_ai.*` 属性**整体仍处 Development**、已从 SemConv 主仓（v1.43.0 不含 gen-ai）迁至独立仓且**未打 tag** → **无法 pin 语义版本**。落码时必须（a）pin commit 快照，（b）在埋点元数据里记录所对照的快照标识，（c）为字段改名预留解析容错。同时规范**没有 `gen_ai.usage.cost`**，成本一律回记账层算。

**Eval**（AI_EVAL_DESIGN 整份已定案，v2.0 §6.6 是它的摘要）：

- 三层对象 §3.1：**Outcome / Trajectory / Effect**；**Effect 层必须绕开观测平台**，直连 `shadow_sys_audit_log`/`shadow_tool_call_log`/`shadow_plan`/mock 连接器，且「生产库出现评测 run_id」必须 = 0（§7.3 ⑦）。
- 四道门禁 §5.2：G1 PR（红线=0、lint=0、对抗桩副作用=0，**安全类禁 LLM judge**，不可豁免）；G2 nightly（全集真模型，业务回归 ≥95%，每 skill ≥20 例，judge 跌破基线 >5% 建缺陷卡，连续 2 夜不过阻断 G3）；G3 发布（对 approved baseline 无新增失败 + 红线 0，唯一豁免 `waiver_id` 需第二人签署 + 失效期 + 周报计数，**红线类不可豁免**）；G4 灰度（前置 = 跑满 observe，撤销率 ≤15% + 三档相对偏离）。
- 判据触发面〔E50〕：`model_routes.yaml`/`model_endpoints.yaml`/折算系数表/`embed_profile` **四类模型侧变更进 G1**。
- judge 校准 §7.5：上线前 50 例人工对照、κ≥0.6 且系统性偏差 <10% 才可用于 G2/G4；κ<0.4 只出「提示复核」；〔E32〕κ∈[0.4,0.6) 仅可用于 Annotation Queue 辅助排序、不产趋势、不进 G2/G4；每月 20 例复检，κ 降 >0.1 或绝对值 <0.6 标 `uncalibrated`；**judge 模型 ≠ 被测模型族**；Annotation 结论不得覆盖确定性断言；judge 调用记 `llm_calls(kind='eval', cost_pool='platform', tenant_id=0)`；〔E42〕judge 不进 G1/G3 阻断。
- 红线规模〔E23〕：按专项 tag 分组、case_id 去重、**不相加**。
- 时序按 ADR-008：G1 自 I1 起为 pytest 形态；**G2 的「CI 跑 golden 全集」在 I1–I7 只有设计、没有载体**（仓库无 `.github`/Makefile/pre-commit，四个 `check_*.py` 无调用方），因此当前必须表述为「G2 未落地」，不能声称已执行；G3/G4 完整语义随 I8。
- 评测成本 ≤ 业务日均 **8%**（§9.2）；平台不可用一律 **fail-closed**（〔E18〕）；红线执行环境 = 影子租户 + 合成数据 + mock 连接器（〔E11〕）。
- **本方案唯一新增动作**：把上述接进一个真实可执行的 runner（P0-1）。

### 6.7 安全：把「已对齐」和「未映射」分清

- 对齐 **OWASP Top 10 for Agentic Applications (2026, ASI01–ASI10)** 与 LLM Top 10。现状：ASI02/ASI06 已作为 TOOLS/SKILLS/KB/MEMORY §2 的红线集依据；**条目级举证映射表被用户明确「本轮不展开」并登记为 N138 待办** → 本方案把它列为 I8 交付项，而**非既成事实**。
- 既有控制保持并强化：CAC 分区 + 每次 run 随机 nonce 边界 + 入区统一处理（剥隐形字符 → 注入扫描打 `[SUSPECT-INJECTION]` → L4 无条件脱敏 → L3 按模型档×密级矩阵掩码 → 来源元数据前缀）；固定裁剪序 Z8→Z5→Z6→Z4，Z0–Z3 永不裁剪。
- 外部内容 Effect 硬上限 = **CONFIRM_WRITE，永不 AUTO_WRITE**〔D24〕；服务端注解 `readOnlyHint/destructiveHint` **仅记录不参与判定**〔D2〕。
- 已落地且不可回退的机制：全表 FORCE RLS + `assert_rls_ready()` 拒 prod 启动 + 4 个 `NOBYPASSRLS` 角色 + `SET LOCAL` 唯一（禁 `set_config(...,false)` 防连接池串租户）+ 上下文缺失 fail-closed；egress 默认拒绝；上传七步闸门；`global_forbidden` 10 条。**其中 RLS 的完成度以 I7 双租户 fail-closed 夹具为准（当前待验证）；机制不可回退，不等于 I7 已验收。**
- I8 待落：审计哈希链（`prev_hash`/`row_hash`/按日分段/每日签名锚点写独立存储 + 异地/`clock_source` + 单调 `seq`/一键举证包）、DLP `data_egress_event` 集合化、MFA、`labeling_waiver`、判定器与评测执行体沙箱〔SG16〕。
- 注入用例通过率：红线判定**不用 LLM judge**（§7.5），因此「100%」是确定性断言而非模型打分。

### 6.8 成本与延迟

| 手段 | 现状 | 动作 | 口径出处 |
|---|---|---|---|
| 子任务路由 | 无 | 13 路由键落码 | §8.1 |
| Prompt Cache | 无 | 稳定前缀（Z0–Z3 永不裁剪正好是缓存友好前缀，**二者需一起设计**，否则裁剪序打散缓存） | 附录 B-17 |
| 批量/异步 | taskiq 有 2 档 | 补 standard/batch；记忆抽取归 batch〔MM12〕 | TOOLS §8.2 |
| 结果缓存 | KB 300s + 幂等 24h 已有 | 保持 |〔K13〕 |
| 流式输出 | **完全没有** | §6.10 |〔D13〕 |
| 上下文压缩 | 设计已定（token 预算制 + 摘要） | 落码并接 `ai_run_context` | §6.3、SKILLS §5 |
| 预算硬上限 | **完全没有** | P0-6 | PRD〔R42〕 |
| 折算系数 | 有表无实现 | 接 `llm_calls` → 系数 | OPS §3.2（0.2/1.0/3.0/5.0/0.05，快档≈6k、标书章节≈120k） |

### 6.9 前端 AI-first 交互规范

全局 ⌘K（P02，随 I3 RAG 上线）｜行内建议卡带「为什么」｜**AI 标识**：对外交付物按《人工智能生成合成内容标识办法》加显式标识 + 元数据隐式三要素，**产品不得提供删除/篡改标识的能力**〔R50〕；口径经〔R83〕收紧为「隐式强制不可关；显式默认开且**租户不可自助关闭**，仅平台侧双人登记 `labeling_waiver` 在生效期内可免」〔S33〕〔SG5〕——v2.0 只写「延续 R50」不够，必须带上这次收紧｜来源面板回原文、问数展示 SMQ+SQL+视图｜可撤销卡（**72h，可配 24h–7d，需真接线**）｜降级提示说明原因并展示规则结果｜双端 1:1（ADR-016）。

### 6.10 流式传输层（v2.0 缺失，答案层的硬前置）

- 网关 `chat_completion` 增加 `stream=True` 分支（SSE `text/event-stream` 或复用现有 `/ws` 按 `run_id` 推 token 帧，**优先复用 WS**：已有断线重连前主动续期 token、Valkey Stream 24h 回放、`ws:chan` pubsub，且双端已接）。
- `first_token_ms` 改真值上报；interactive 档「首字 ≤3s 不设整卡超时」〔AI54/AI69〕才成立。
- 首字前必须完成：四源判定 + 密级/污点 + 预算装配（治理前置不可被流式绕过）；流式中断计入 `interrupted_rate ≤0.5%`（I9 验收项）。
- 断线按 `run_id` 续不重跑 + `POST /ai/runs/{id}/cancel`（设计已给）。

### 6.11 MCP：客户端随 I8，服务端是 P2

- **撤回 v2.0「先做只读 MCP Server」**：PRD §10〔R61〕把「对外 CRM MCP Server」与「租户自助申请外部连接器」明确列为**一期不做**；〔R75〕定案一期仅平台预审清单；TOOLS §12 的对外服务端完整规格（OAuth 2.1、token 绑 `tenant+membership+client_id`、scope `crm.read.basic/crm.write/crm.approve`、写侧只产 Plan + `input_required` 双通道、不返回 L3/L4、禁任意 SQL、deprecation ≥2 季度）已存在，属 P2。
- **一期做客户端**（W2–W3 / I8）：两段式启用 = 平台预审登记 `ai_mcp_server` + 租户授权 `ai_mcp_tenant_grant`，**租户不能自助填 endpoint**；仅 Streamable-HTTP、禁 stdio〔D33〕、禁 token passthrough、不引入第三方聚合网关〔D32〕；`SHA-256(canonicalize(name,description,inputSchema,outputSchema))` 指纹基线钉扎，漂移自动 `quarantined` 且复审期 effect 强制升 CONFIRM_WRITE；行为金丝雀 `ai_mcp_server.behavior_canary_ref`〔D24〕；出站走 Smokescreen 七步〔§7.5〕。
- 前置：**egress ACL 从空列表改为白名单是安全评审事项**，不是开发任务。

### 6.12 主动式与触发器

按 PRD §5.7.5 的 **18 行**逐项对表（v2.0 说「补充主动巡检/信号扫描/预警解读触发」——这三项已在表内 #2/#3/#7/#9/#10/#17/#18，只有**合同条款初筛**需要新增触发行）。落地时注意：`rules/` 已跑 6 条规则（30min 轮次、`actor_type=3`、kill switch 下照常运行），主动式 Agent 应是**消费规则信号再产建议卡**，而不是把规则搬进 LLM。


### 6.13 AI 派生层（v2.2 新增，需补 ADR）

**是什么**：AI 对业务对象的**判断结果**——评分、判定、理由、下一步、摘要、标签、风险标记、建议——落成结构化数据，与人工录入字段物理隔离。

**为什么要它**：v2.1 里 AI 的产出只有「卡片」和「提案」两种落点，都是一次性的事件，不是对象上的属性。结果是每条线索、每个客户、每张单据本身不带 AI 的工作成果，用户感知不到「AI 在干活」；而想让 AI 自动写业务字段，又必须过 GATE-2。派生层是中间那条路：**AI 写自己的结论，不需要撤销，也不触碰人工数据**。

| 项 | 规定 |
|---|---|
| 载体 | 独立表（建议名 `ai_derived`：`tenant_id, obj_type, obj_id, kind, value jsonb, evidence, confidence, skill_id@version, run_id, model, taint, created_at`）；表结构以 TECH §6 为唯一事实源，需补登记。不新建业务列 |
| Effect | 工具 `ai.derived.write` 声明为 AUTO_WRITE，但**豁免 GATE-2**。依据：PRD §5.7.4 自治矩阵「卡片生成 / 信号扫描 / NL 问答 = 自动（L1）」与 §5.1「评估不修改任何字段，只产卡片」——派生层只是把「卡片上的结论」存到对象上，风险面相同 |
| 硬约束 | ① 只写派生表，不触发业务状态迁移、不触发规则引擎；② `source_trust = auto_derived`（排序权重 0.6），**不得作为任何授权判定依据**，进入其他 AI 的上下文时按此信任度对待；③ 可随时重算覆盖，历史版本留 `run_id` 可回放；④ 页面每处显示都带「AI 生成」标识、证据链接与反馈入口（§6.9 的标识义务同样适用）；⑤ 通知走卡片与打扰预算，不另起通知通道 |
| 写入方 | 触发器引擎（§6.14）、问一问 / Copilot 的只读技能、后台巡检 |
| 消费方 | 列表行内（评分 / 标签）、详情页（摘要 / 风险 / 下一步）、审批页（预审）、报表页（解读）、Inbox 摘要 |
| 降级 | 模型不可用时不写，页面显示「上次 AI 评估于 X，当前不可用」，不显示陈旧结论冒充新结论 |

### 6.14 触发器引擎（升为 P0 平台组件）

**现状**：PRD §5.7.5 定义了 18 行「事件 → Agent → 产出」，其中 8 行标 P0；代码里规则引擎能出信号、outbox 能发事件，但**没有任何组件把事件接到 Agent×Skill 上**。Agent 只能等用户开口。

**设计**（AI_DESIGN §4.1 / §4.2-2a 已有文字，这里补成可施工的组件）：

1. **登记**：`ai/config/trigger_rules.yaml`，每行 `{event_type, agent_id, skill_id, filter, queue_class, strength, daily_cap}`；与 PRD §5.7.5 的 18 行一一对应，CI 断言行数与状态。
2. **事件源**：`domain_events` outbox（业务动作）、`rules/` 6 条规则的信号（逾期 / 到期 / 超窗 / 回收）、scheduler 的**增量**游标（〔R31〕只处理上次之后有变更或到期待复评的对象）。
3. **路由**：事件入口是**确定性路由**——按 `trigger_rules` 直接下发 TaskCard，不过 LLM（〔AI1〕）；只有自由文本入口才走意图分类。
4. **触发强度**：规则与定时产生的任务 `strength = inferred`，只允许 READ、派生层写入与建议卡，**永不自动写业务数据**（G1-2）；用户动作（提交审批、上传招标文件、确认立项）产生的任务视为 explicit。
5. **产出**：派生层 + Inbox 卡片；一条业务对象同一时间最多一张待决卡片（PRD §5.1）。
6. **预算**：巡检类归 `platform_scheduled` 成本池、不计租户配额（OPS §3.3）；每租户每日上限；`batch` 队列，不抢 `interactive`。

**对表**：P0 的 8 行（#1 线索新建、#2 线索巡检、#3 商机开启 / 巡检 / 任务完成 / 审批后、#4 提交审批、#8 新建客户 / 立项确认、#13 立项确认、#14 投标受理 / 招标文件上传、#16 超窗）进 **I8a 首批**；P1 的 10 行进 I9；PRD §5.7.5 需新增「合同附件上传 → 条款初筛」一行（v2.1 已指出）。

**验收**：18 行逐项可演示；每行对应 skill 有 golden ≥20；`inferred` 任务产生业务写的用例 = 0；增量巡检的扫描量与对象变更量成正比。

### 6.15 AI 化生产线（Skill 工厂与评测资产）

**问题**：按 §5 新增 20 多项 AI 能力，每项都要 SKILL.md、结果 schema、验收规则、golden ≥20、红线子集、flag、卡片类型——手工做不可能，而且评测资产本来就只有 1 个 skill 的 20 例（P0-11）。

**标准路径**（每个新 AI 功能都走同一条线，差别只在 SKILL.md 与 result schema）：

```
信号（规则事件 / 用户输入 / 定时）
 → 事实包（确定性查询，带对象引用与权限过滤）
 → Skill（SKILL.md：rubric + tools.allow + acceptance）
 → 结构化输出（Pydantic result_type，Pydantic AI 校验与重试）
 → 代码侧校验（needs_human 代码化、证据逐字回指）
 → 落点（派生层 / 卡片 / Plan）
 → 灰度（flag + 租户白名单）
```

| 项 | 做法 |
|---|---|
| 脚手架 | `scripts/new_skill.py`：给定 skill_id 与 result schema，生成 SKILL.md 骨架、golden 模板、flag 登记与卡片类型 |
| golden 生成 | 用强模型按「事实包样例 + rubric」**合成候选用例，人工复核后入库**；线上 `ai_feedback` 的采纳 / 推翻样本按周回流 |
| 红线用例 | 可合成生成（越权 / 注入 / 投毒变体），但**判定仍只走确定性断言**，安全类继续禁 LLM judge（〔E26〕） |
| 每个功能的 DoD | SKILL.md + result_type + acceptance + golden ≥20 + 本域红线子集 + flag + 卡片类型 + 派生层落点（如适用）+ **降级路径**（AI 不可用时用户看到什么） |
| 与 GATE 的关系 | 生产线只负责「把资产备齐」，开闸仍按 GATE-0/1/2/3；R 轨功能因不写业务数据，只依赖 GATE-0/1 |

---

## 7. 实施路线：双轨并行，并入既有迭代序列

> v2.1 把一切排在治理之后（前置块 → I8a → I8b → I9），实施 v1.1 又另起一套 W0–W3。v2.2 只保留一套排期（I 序列 + 三条轨道），任务编号与实施文档 v1.2 一致。

### 7.1 三条轨道与四个阶段

| 轨道 | 做什么 | 前置 |
|---|---|---|
| **R 轨（认知铺量）** | 只读与派生层 AI：评估、摘要、建议、问答、预审、解读。不写业务数据 | 只依赖 CI、注册表、路由、流式与**只读授权闭合**，不等写路径加固 |
| **W 轨（写路径）** | 四源 + 两闸、工具化、Plan、预算、observe、L1 开闸 | 按 GATE-1 / GATE-2 顺序 |
| **平台轨** | 观测、评测平台、MCP 客户端、审计哈希、技术基线对齐 | 各自依赖 |

| 阶段 | 迭代 | R 轨 | W 轨 | 平台轨 | 出口 |
|---|---|---|---|---|---|
| **A** | 地基与 I7 残余（I7 主体与收尾已提交） | —（A-05 流式是 R 轨的前置） | A-07 RLS 双租户用例纳入 CI 常驻；A-08 开关、试点租户、`auto_write.yaml`、`ff_observe_shadow` 消费者 | A-01 CI 载体；A-02 观测补完（OTel 埋点与 collector、**Promtail→Alloy**、镜像钉版、未接入告警随数据源落地）；A-03 `agents.yaml` + 名册；A-04 路由表 13 键 + 端点登记；A-05 WS 流式 + 首字真值；A-06 检索三修 + rerank 载体；A-09 依赖对齐（taskiq 0.13、ASR 定案、LiteLLM 移除）；A-10 I7 残余（APP 轨迹后台定位与真机、备份异地 / KMS / 主备切换） | CI 红灯能阻断；`grep ENDPOINT_ID server/` = 0；rerank 非降级；已接入告警的触发证据随版本回归；名册与代码一致 |
| **B** | I8a | B-R01 答案层；B-R02 触发器引擎 + P0 触发器 8 行；B-R03 线索评估；B-R04 商机评估 / 简报解读 / 跟进建议；B-R05 审批预审；B-R06 报表解读 / 周报 / 预警解读 / Inbox 摘要；B-R07 语义层三表；B-R08 生产线；B-R09 全局找记录 | B-W01 四源 + 两闸；B-W02 功能工具化第一批；B-W03 Plan 状态机与 handler；B-W04 worker 三档 + 预算硬上限 + 成本折算；B-W05 observe 接线、试点租户开 CW；B-W06 `valid_from`、撤销窗口配置、MM45 关写验证 | B-G01 MCP 客户端底座；B-G02 审计哈希链；B-G03 Langfuse + ClickHouse；B-G04 `ai_run_context` / `tool_call_log` 落表；B-G05 评测平台（G2 nightly、judge 校准） | 触发动作覆盖 ≥12/18；引用正确率 ≥0.95、拒答 ≥0.90；四源为列表且单源断言失败；试点租户 observe 开始累计 |
| **C** | I8b | C-R01 多对象智能建档；C-R02 纪要（说话人分离 + 行动项 → 任务）；C-R03 标书多轮起草 + 合规检查；C-R04 版面解析 + VLM；C-R05 导入 / 合同 / 发票 / 资质抽取；C-R06 SMQ + 编译 + EXPLAIN；C-R07 客户 360 画像 + 版本语义 diff；C-R08 话术 / 邮件起草；C-R09 采集管道 + 竞对情报 + 合同条款初筛；C-R10 前端 AI 组件 | C-W01 **GATE-2 首批 L1 开闸**（试点租户）；C-W02 MCP 客户端试点 | C-G01 RAG 实验轨道（Contextual Retrieval / Agentic 的离线对照） | 首个 L1 skill 在试点租户开启且撤销率 ≤15%；触发动作覆盖 ≥15/18 |
| **D** | I9 | D-01 A2 立项管道（A4 自主）；D-02 A4 情报 + A9 运营；D-03 P1 触发器 10 行；D-05 审批流自然语言配置、考核评语、分群 / 流失、归因聚合 | D-04 L1 逐 skill 扩面；D-06 多 Agent 委派 | D-07 质量承诺页 + 平台运营视图；D-08 全量验收 | 10/10 profile；触发动作覆盖 ≥16/18；§12 DoD 全绿 |

**四条规则**

1. **R 轨不等 W 轨**：B-R01…B-R09 只依赖阶段 A 与只读授权闭合，阶段 B 一开始就能开工。这是相对 v2.1 最大的排期变化——理由：这九项都不写业务数据，把它们排在四源 + 两闸之后没有任何安全收益，只是推迟交付。
2. **W 轨内部有顺序**：B-W01 → B-W02 → B-W03 → B-W05 → C-W01。任何 L1 开启都必须有该 `(tenant,agent,skill)` 的 GATE-2 证据。
3. **范围只搬不增**：所有任务都来自 PRD / ITERATIONS / v2.1；§5.8 的新增项与 §6.13–6.15 的新增组件各补一条 ADR 后才算入范围。
4. **实验不占主线**：Contextual Retrieval、Late Chunking、Agentic RAG、判定器、Pydantic AI Harness 都在 C-G01 或独立 spike 里以离线对照结论决定去留，不进前置块（纠正实施 v1.1 的 J1）。

### 7.2 I8 仍拆为 I8a / I8b

沿用 v2.1 的判断：I8 既有范围已超载。v2.2 的划法——**I8a = 第一批 AI 化 + 写路径加固 + 平台底座**（R 轨九项与 W 轨六项并行）；**I8b = 代做与多模态**（要写业务数据或依赖文档 / 语音解析的能力）。GATE-3 判据不变。

### 7.3 I9：自主与全量

A2 / A4 / A9 三个 profile 在 I9 补齐到完整，P1 触发器全量，L1 逐 skill 扩面，随后总验收。**不做一次性全开 flag**（v2.1 的结论不变）。

### 7.4 是否需要 I10

默认不新开。阶段 B–D 的任务若装不下，按 §7.1 的阶段边界顺延，范围**显式搬移并登记**，不得凭空新增（否则页面 / 服务 / 门禁的加总校验会再次失真）。

### 7.5 迁移、回滚与成本口径

- **Contextual Retrieval**：上下文头只进 embedding 输入，不改 `text` / `tsv` / `content_sha`；旧索引并行保留，`kb.rag.v2` 开关可回滚。
- **SMQ / 编译器**：语义层三表只增不改；编译器输出与原 SQL 双跑对比，`nl2sql.smq` 开关可回滚。
- **模型路由**：保留旧端点映射，`model_routes.yaml` 版本化，一键切回；切换前评估 prompt cache 重建成本。
- **换 embedding / 重排模型**（§2-7、§2-8）：走〔O57〕影子列双写 → 影子索引 → 同批评测 → 切读 → 旧 profile 保留 30 天；A/B 未达 KB §8.2 基线就不切。
- **换 VLM**（§2-9）：抽取类能力以字段准确率 A/B 为准，旧端点保留一个迭代。
- **换 ASR**（§2-11）：`ff_asr` 下按租户灰度；faster-whisper 保留为回退路径一个迭代后移除；已有转写不受影响。
- **移除 LiteLLM**（§2-12）：代码本就没有，无需迁移；只改设计登记与 OPS 服务清单。
- **Promtail → Alloy、观测镜像升级**（§2-16）：只动观测栈，不影响业务；Alloy 配置由官方转换器生成并人工复核。
- **派生层**（§6.13）：新增表只增不改；关闭对应 skill 即停止写入，已有派生数据保留可查。
- **成本**：不设「降 30%」口号；每租户 / 每 Agent 月度硬预算 + 单位动作成本，先测 baseline 再定目标。**R 轨铺量会抬高调用量**——因此 B-W04 的预算硬上限必须在 B-R02 触发器引擎全量开之前完成。
- **反馈闭环**：卡片采纳 / 推翻 / 撤销与派生层反馈写入 `ai_feedback`，按周回流 golden 集与 prompt 版本；未采纳样本进入 Annotation Queue。

---

## 8. 量化目标（凡与已定案值不同处，一律以已定案值为准）

| 指标 | 现状（实测） | 目标 | 口径出处 / 与 v2.0 的差异 |
|---|---|---|---|
| 自动化率（净） | 分母为 0（无 AUTO_WRITE 执行） | GATE-2 全绿后按季度阶梯出数，**不作发版门禁** | AI_DESIGN §10.2；v2.0 的「≥70% AI 参与度」自造公式废止 |
| 有 LLM 调用的触发动作覆盖 | 8 / 18 | I8 末 ≥12/18，I9 末 ≥16/18 | 辅助描述量；分母 = PRD §5.7.5 实际行数（**是 18 行，不是 v2.0 引用的 12 类**） |
| 活跃 Agent Profile | 名册 9 个仅 `a3_project` active；代码实际 **5/10** 有实现：`m0_copilot`、`a3_project`、`a5_bid`、`a7_analyst`、`a8_coach`（`a5_bid` 见 `bid/extract.py:134`、`bid/draft.py:70/99/131`、`crm/win_loss_draft.py:133`） | I9 末 10/10（含 M0）；A5 不是从零开始 | ITERATIONS 附录 A；v2.0 说「9 个」漏了 M0；v2.1 初稿说「4 个」漏了 a5，v2.1.1 已改为 5/10 |
| 引用正确率 | 无答案层，未测 | **≥0.95** | CONTRACTS §3.5 / KB §8.2（I3 验收曾误写 90%，第十八轮已更正）。**v2.0 的 98% 无依据** |
| 拒答正确率 | 无答案层，未测 | **≥0.90**（40 例拒答集） | KB §8.2。**v2.0 的 95% 无依据** |
| Recall@8 | 未测 | ≥0.85（200 问） | KB §8.2 |
| NL2SQL golden 准确率 | 未测 | 起步 ≥0.80，收口 ≥0.85 | 本方案自定，需入 `baselines/*.json` 后才可门禁 |
| 检索 P95（不含 LLM） | 未测 | ≤800ms |〔K29〕 |
| 交互首字 P95 | **不可测**（非流式） | **≤3s** | PRD §7-4〔R55〕/〔D13〕/CONTRACTS §3.8 跨文档一致值。**v2.0 的 1.5s 与〔AI78〕`first_token_p95_ms ≤3000` 冲突** |
| 撤销率 | 已计算但**仅展示**（`ai_gov.py:388` 注「I8 治理台自动处置」） | 门禁阈值 **≤15%**（G4），5% 作内部改进目标 | AI_EVAL §5.2 / GATE-2 G2-5。**v2.0 把门禁改成 <5% 属 baseline 变更 = 发布事件〔R96〕，须显式拍板** |
| 转人工率 / 权限拒绝率 / 污点降级率 | 未出数 | 相对 G3 基线偏离 ≤ +30% / +50% / +100%（或绝对值 >5%） |〔E27〕；注意「污点降级率长期为 0 就说明模型没接上」〔AI27〕 |
| 单位 AI 任务成本 | `llm_calls` 有 token 无 cost | ≤ 上版 ×1.3；评测成本 ≤ 业务日均 8% | EVAL §3.2 / §9.2 / OPS §3.2。**v2.0 的「下降 ≥30%」无基线，改为相对上版约束** |
| Eval 红线 | 22 例，规模远不足 | G1 红线 = 0 且各类达〔E23〕规模 | CONTRACTS §3.5 |
| 越权 / 注入 / `local_only` 溢出 | 现有断言全绿（含 i6 e2e 的 `local_only` 溢出 SQL 断言） | **保持 = 0** |〔D44〕/ADR-040 |
| `interrupted_rate` / `truncated_state_count` | 未接 | ≤0.5% / ≤10%（超即关该租户自动写入） | I9 验收 /〔MM45〕 |
| 站上 A2 及以上的业务功能数（辅助描述量） | §5 盘点：有模型给出判断的业务功能仅 8 个调用点所覆盖的范围 | I8a 末 ≥15，I8b 末 ≥25，I9 末 §5 表内全部达到「目标层级」 | v2.2 自定的**描述量，不作门禁**；用来回答「AI 化推进到哪了」，替代一切百分比参与度 |
| 派生层覆盖（辅助描述量） | 0 | I8a 末：线索 / 客户 / 商机 / 待审批单据四类对象 100% 带 AI 评估结果 | 同上；口径 = 带派生层记录的对象数 / 对象总数，不进发版门禁 |
| P0 触发器落地 | 0 / 8 | I8a 末 8 / 8；I9 末 18 / 18 | PRD §5.7.5 |

---

## 9. 「默认 AI」交互落地清单

> 标题从 v2.0 的「默认反转」改为「默认 AI」——**「反转」意味着现状相反且需要改变定位，而 PRD 原则 10/11 早已确立 AI-first，需要改变的是实现进度**。每条都带前置条件，不得无门禁开闸。

| 界面 | 现状 | 目标默认行为 | 开启前置 |
|---|---|---|---|
| 新建线索/客户 | 手工填表；`run_capture` **未挂 flag** | 粘贴/拍照/语音 → AI 预填 → 人确认 | GATE-1 绿 + `ff_ai_capture` 落码 |
| 每日工作台 | 确定性 5 类信号 | AI 逐条解读原因与下一步 | `ff_daily_brief` + 答案层可用 |
| 商机详情 | 静态字段 | 健康度/风险/下一步/相似案例 | GATE-1 |
| 跟进记录 | 手写；语音有转写无分离 | 语音 → 纪要 + 承诺 + 任务提案 | `ff_asr`；写走 CW，L1 需 GATE-2 |
| 审批 | 人看材料 | 预审清单 + 先例 + 风险 | R 级，GATE-1 |
| 标书 | 单轮起草、不落库 | 多轮起草 + 合规清单 + 引用 | `ff_bid`；写限草稿区〔R16〕 |
| 报表 | 固定图表 | 解读 + 异常归因 | `ff_nl2sql` |
| 问数 | 直出 SQL | 自然语言 → SMQ → 表格 + 口径 | 语义层三表建成 |
| 知识查询 | 搜索列表 | 带引用答案 + 拒答 + 流式 | §6.10 流式先落 |
| 任何 L1 自动动作 | 无 | 自动执行 + 72h 可撤销卡 | **GATE-2 全 5 条**（observe 7 天或 ≥200 次为硬前置） |


### 9.1 冷启动：让 L1 真的能开（v2.2 新增）

**死锁在哪**：自动执行要求 observe 窗口 7 天或 ≥200 次（G2-1）→ observe 数据只能来自真实使用 → 使用要求 flag 开启 → 开 flag 要求 GATE-1 机检证据 → 机检要求 CI 载体（至今没有）。链条上每一环都依赖前一环，所以 `plan_service.py:48` 的 4 个 `AUTO_APPLY_OPS` 一直是死代码。

**四步解法**

| 步 | 做法 | 是否需拍板 |
|---|---|---|
| 1 | **CI 先行**（A-01）：四个 `check_*.py` + pytest + golden 接成一条可执行门禁 | 否 |
| 2 | **试点租户**：GATE-1 绿后，对白名单内的内部 / 试点租户开启只读类与 CW 类 flag（P0-12 的预设），从第一天起累计 observe | 否（ADR-021 已允许按租户白名单灰度） |
| 3 | **影子回放计入窗口**：在 staging 用真模型重放历史事件与 golden 集里的写意图，产出 `ai_observed_action`，与人工历史操作对比；要求真实流量占比不低于约定下限 | **是**——改变 G2-1 的计数口径 |
| 4 | **高频低风险先开**：`task.create` / `comment.create` 最先满足 200 次；低频 skill 允许按「同 skill 家族跨试点租户聚合」计数 | **是**——同样改变计数口径 |

**不拍板 3、4 也成立的路径**：只做 1 + 2，L1 开启时间取决于试点租户的真实使用量，会慢，但不会再是「永远开不了」。

### 9.2 试点租户的收口条件

试点期结束 = 该环境 GATE-2 全绿，且以下都有实测值：撤销率、转人工率、权限拒绝率、污点降级率相对 G3 基线的偏离（〔E27〕）、`interrupted_rate`、`truncated_state_count`。未出数之前不对非试点租户开任何 L1。

---

## 10. 不做清单与风险控制

### 10.1 永不授予 AI（= `global_forbidden.yaml` 的 10 条，机检 `check_contracts.py` 断言恰为 10）

`quote.approve` 报价审定 ｜ `bid_doc.approve` 标书审定 ｜ `collision.arbitrate` 撞单仲裁 ｜ `report.confirm` 报告确认 ｜ `object.delete` 删除 ｜ `permission.write` 改权限 ｜ `plan.write` 改套餐 ｜ `approval.bypass` 绕审批 ｜ `export.decide` 导出决定 ｜ `org.manage` 组织与角色。
`forbid_effects: [AUTO_WRITE, CONFIRM_WRITE]`，`config_overridable: false` —— **overlay 与租户配置不可突破**。

### 10.2 保持确定性 / 人工

阶段联动、公海回收、逾期标红、资质到期、配额提醒、冷却与领取上限、超窗检测 → `rules/`（PRD 原则 12〔R3〕）；阶段准入闸门 → `STAGE_GATES` 代码内置（ADR-030，422 `STAGE.GATE_NOT_PASSED`）；终态闸（中标/失标须报告已归档、失标必填原因）→ ADR-031；权限判定、数据范围、强值保护字段；客户合并的最终执行。

> v2.2：逐项清单、代码落点与「为什么不能用 AI」见 §5.9。

### 10.3 一期不做（PRD §10〔R61〕，v2.0 未列）

对外 CRM MCP Server ｜ 租户自助申请外部连接器 ｜ 私有化部署 ｜ 多语言（一期仅简体中文，ADR-027）｜ 微信小程序 ｜ 实时协同 ｜ 报表拖拽设计器 ｜ 集团层 NL 问数 ｜ Mem0/Graphiti 正式引入（I7 不做）。

### 10.4 主要风险与对策

| 风险 | 对策 | 出处 |
|---|---|---|
| **在坏地基上做增强**（最高） | F-2 检索三修先于任何 RAG 新技术 |〔N98〕〔K33〕 |
| 铺能力前先放大判定链缺口 | F-5 四源+两闸先落；`SKILL.md` 的 `max_effect` 当前惰性必须先生效再扩面 | PRD §3.4-1 |
| GATE 被「默认开」绕过 | 预设 = 环境内 GATE 全绿才可应用；灰度走 `sys_feature_flag` 租户白名单 | ADR-021 |
| 引入未登记依赖 | 一律先过 TECH §1.2 登记 + 许可 + OPS §1.2 服务清单 + `check_manifest.py` |〔T98〕/ADR-026 |
| Contextual Retrieval 破坏中文标书切分口径 | 上下文头只进 embedding 输入、不进 `chunk.text`/`tsv`；先离线对照实验 | §6.2 |
| 记忆写入放大与污染 | 〔MM30〕单 run ≤1 次抽取、候选 ≤5、consolidate 日 1 次、≥0.92 合并；〔MM11/MM17〕taint 显式赋值、`taint=3` 强制 proposed | AI_MEMORY |
| 成本失控 | 预算硬上限（当前 0 实现）+ 折算系数 + 相对上版 ≤1.3 |〔R42〕/OPS §3.2 |
| 质量不可证 | 先建 CI 载体，再谈门禁；judge 按 §7.5 校准且**安全类不用 judge** | F-1 / AI_EVAL |
| 云通路假设失效 | 任何云端候选先置 egress ACL 变更 + 双人 `route.override` |〔D44〕/`smokescreen.acl.yaml` |
| 指标口径漂移 | 全部指向已定案值；偏离项显式声明为 baseline 变更 |〔R96〕 |

---

## 11. 对现有文档的修订清单（文件名已核准）

> 〔v2.2 注：本章沿用 v2.1 原文，其中出现的 bge-m3 / bge-reranker-v2-m3 / Qwen2.5-VL / faster-whisper / LiteLLM /「compose 12 服务」等表述，均已被 **§2** 的核查结论与 §0.2 的现状取代，以 §2、§0.2 为准〕

| 文档（真实文件名） | 章节 | 修订内容 |
|---|---|---|
| `docs/design/PRD.md` | §5.7.4 AI 能力全景（验证矩阵） | 更新能力矩阵现状列；补 Agentic RAG / SMQ 问数 / 预审 / 双时态落码状态 |
| `docs/design/PRD.md` | §5.7.5 后台 Agent 触发器矩阵（**18 行**） | **只需新增 1 行**（合同条款初筛）；其余 v2.0 拟补项已在表内。同时修正 `AI_DESIGN §4.1` 引用的「12 类」旧数 |
| `docs/design/AI_DESIGN.md` | §5 子 Agent 规格 | 保持 A1–A9 规格，补「当前落码状态」列；不改框架选型 |
| `docs/design/AI_DESIGN.md` | §7 RAG / §7.3 | 保留三路+RRF+rerank+τ；**新增**答案层充分性判定与 Agentic 实验位；修 §7.2「512–1024 tok」与 KB §4.4「300–800 字」的未登记冲突 |
| `docs/design/AI_DESIGN.md` | §8 网关 | 落码清单化：13 路由键、`capabilities` 消费者、预算重算；**不新增注册表设计** |
| `docs/design/AI_DESIGN.md` | §10 / §11 | 补 OTel GenAI **快照钉扎**工程要求（规范未打 tag、无 `usage.cost`）；§11 行 2 补注「LangGraph 仅 runner 备选，非主链」 |
| `docs/design/AI_KB_DESIGN.md` | §4.4 / §4.5 | 新增 Contextual Retrieval 的边界约束（不入 `text`/`tsv`）；`embed_profile` 检索侧谓词升为契约条款 |
| `docs/design/AI_TOOLS_MCP_DESIGN.md` | §2 / §7.2 | **更正事实**：Tasks 属扩展 `io.modelcontextprotocol/tasks`（非核心），SDK v2 尚未实现；补「与 taskiq 三档队列的关系」 |
| `docs/design/AI_SECURITY_DESIGN.md` | §1-5 / §11 待办 #1 | 若要声称 OWASP 条目级映射已交付，需**重新拍板**并补 N138，不能默认完成 |
| `docs/design/TECH_DESIGN.md`（**v2.0 误写 `TECH.md`**） | §1.2 / §6 | 登记 rerank/tei、doc-parse、worker 两档；**明确不新增 Temporal/DBOS/pgtask**；`ai_run_context`/`tool_call_log` 建表随 I8 |
| `docs/design/OPS_DESIGN.md` | §1.2 / §3.2 / §4.2 | 服务清单补 worker-standard/batch；折算系数接实现；告警规则以配置文件形态交付（「能配但没响过」不算交付） |
| `docs/build/BUILD_ITERATIONS.md` | §11 I8 / §12 I9 | 把本方案 §7 的追加项并入两迭代范围与验收；**不新增 I10**，除非显式搬移 |
| `docs/build/BUILD_CONTRACTS.md` | §3 | 补 Contextual Retrieval / SMQ / EXPLAIN 三节数值契约；**Eval 三层与 judge 门槛 §3.5 已存在，v2.0「增加」不成立** |
| `docs/build/BUILD_DECISIONS.md` | 新增 ADR-043…（**v2.2 注：ADR-042 已被阶段 A「CI 载体与 RLS 用例常驻」实施记录实际占用（2026-11-25），本节提议编号顺延为 043 起**） | ADR-043 默认 AI 的租户预设与环境内 GATE 绑定（**若确需修订 ADR-005 部分条款，必须显式 supersede 并附理由**）；ADR-044 检索正确性三修；ADR-045 RAG 增强实验位与边界；ADR-046 流式通路 |
| `docs/build/BUILD_TRACEABILITY.md` | §9 冲突登记 | 新增两条未登记冲突（触发器 12 vs 18、切分 512–1024 vs 300–800）；**N98 状态由「已实现」改回「未实现」**（TRACEABILITY:168 与代码冲突） |
| `docs/design/TECH_DESIGN.md` | §1 拓扑 / §1.2 / §1.5 / §6 | **模型登记更正**：bge-m3 → Qwen3-Embedding-0.6B、bge-reranker-v2-m3 → Qwen3-Reranker-0.6B（A/B 后定）、Qwen2.5-VL-7B → Qwen3-VL-8B-Instruct、PaddleOCR 3.7 + PaddleOCR-VL-1.6；**删除 LiteLLM 行与拓扑中的 litellm**；ASR 定案（FunASR）与代码对齐；taskiq 版本基线 0.13；§6 补登记 `ai_derived` 与 `trigger_rules` |
| `docs/design/OPS_DESIGN.md` | §1.2 | **删除 `litellm` 服务**；Promtail → Grafana Alloy；观测镜像升到当前稳定线并钉 digest（与 v2.1 的 worker 两档、折算系数、告警规则一并修订） |
| `docs/design/AI_KB_DESIGN.md` | §4.5 / §8.2 | embedding / 重排模型与 TECH 同步；200 问集同时作为换模型的 A/B 基线 |
| `docs/design/PRD.md` | §5.7.6 | 能力需求 9 的 Qwen2.5-VL 改为 Qwen3-VL-8B |
| `docs/design/AI_DESIGN.md` | §8.2 / §4.1 | 网关职责删除「LiteLLM 前置薄封装」；§4.1 补 `trigger_rules.yaml` 的登记形态与增量游标 |
| `docs/build/BUILD_DECISIONS.md` | ADR-047… | ADR-047 AI 派生层的 Effect 语义与免 GATE-2 依据；ADR-048 移除 LiteLLM；ADR-049 模型登记更正；ADR-050 Promtail → Alloy 与镜像钉版；ADR-051 触发器引擎为 P0 组件；ADR-052 observe 计数口径（**仅当 §9.1 第 3、4 步拍板后**）。**ADR-041 已被 I7 实施记录占用、ADR-042 已被阶段 A CI 载体实施记录占用，本节提议编号自 043 起（2026-11-25 按 ADR-042 实际占用顺延）** |

---

## 12. 验收 DoD

- [ ] CI 载体可用，四个 `check_*.py` + pytest + golden + gate e2e 在红灯时真能阻断（F-1）。
- [ ] `hnsw.iterative_scan`、`embed_profile` 检索谓词 + `dropped_cross_profile` 计数、`ix_kb_chunk_vec` 的 `WITH` 三项各有断言（F-2 /〔N98〕〔K33〕）。
- [ ] `agents.yaml` 为唯一事实源；名册含 M0 共 10 个 profile；`grep ENDPOINT_ID server/` = 0；`model_endpoints.yaml` 生产文件非空且 `capabilities` 有消费者。
- [ ] `declare_effect` 为四源交集列表且单源断言失败；密级/污点两闸进 kernel；admission 有运行期消费者；RBAC 前缀匹配修正。
- [ ] rerank 走 `tei`，不可用时 `rerank_degraded=true` **且不得伪造为 false**；`modified`/`stale` 有赋值路径与 UI。
- [ ] 问一问输出带引用答案（引用正确率 ≥0.95）、拒答 ≥0.90、流式首字 P95 ≤3s、`first_token_ms` 为真值。
- [ ] 语义层三表落库；问数走 SMQ + 编译 + EXPLAIN，SMQ/SQL/guard 结果三件齐审；越权与注入 = 0。
- [ ] `valid_from` 有写入与回填；记忆消费面 ≥3 处；MM45 超限关写动作生效。
- [ ] 记账层 `llm_calls`+`agent_runs.cost` 可对账；Langfuse trace 与 `trace_id` 三处同值可深链；OTel 快照标识可查。
- [ ] 预算硬上限生效（按租户/Agent），超限排队或拒新且留痕。
- [ ] MCP 客户端两段式（平台预审 + 租户授权）+ 指纹钉扎 + 漂移隔离落地；**无对外 MCP Server 代码**。
- [ ] AI 写路径的 L1 开启前，该 `(tenant,agent,skill)` 的 observe 窗口（7 天或 ≥200 次）已跑满并出对比报告。
- [ ] 全部 AI 生成内容带显式标识（不可自助关闭）+ 元数据隐式三要素；`labeling_waiver` 走平台双人登记。
- [ ] 红线/越权/注入 = 0；`local_only` 溢出 = 0；TRACEABILITY 全部能力项状态与代码一致（含把 N98 由「已实现」改回）。
- [ ] 触发器引擎可用：PRD §5.7.5 的 8 行 P0 触发器逐项可演示，`inferred` 任务产生业务写的用例 = 0（B-R02）。
- [ ] 派生层落地：线索 / 客户 / 商机 / 待审批单据带 AI 评估结果，带「AI 生成」标识与证据链接、可重算，未触碰任何人工字段（B-R03…B-R06）。
- [ ] 功能工具化第一批完成：READ 14 个 + CW 13 个注册；`SKILL.md` 引用未注册工具 = 0；`PLAN_OPS` 16 个 op 全部可达或显式留痕（B-W02 / B-W03）。
- [ ] 冷启动闭环：试点租户至少 1 个 skill 的 observe 窗口跑满并出对比报告（B-W05）。
- [ ] 技术基线对齐：compose 中无 EOL 组件（Promtail 已换 Alloy），镜像钉 minor + digest，`requirements.txt` 无 litellm、faster-whisper 不在默认路径，TECH §1.2 与代码登记一致（A-02 / A-09）。

---

## 附录 A：过时做法替换对照

> 〔v2.2 注：本章沿用 v2.1 原文，其中出现的 bge-m3 / bge-reranker-v2-m3 / Qwen2.5-VL / faster-whisper / LiteLLM /「compose 12 服务」等表述，均已被 **§2** 的核查结论与 §0.2 的现状取代，以 §2、§0.2 为准〕

> v2.0 这张表的方向正确，但**多数「旧做法」本项目从未采用**，写成"替换"会让施工方去找不存在的东西。v2.1 增加「本项目实际」列，把稻草人挑出来。

| 旧做法 | 为什么过时 | 替换为 | 本项目实际 |
|---|---|---|---|
| LangChain LCEL / `AgentExecutor` | 链式抽象难调试、难类型化、难恢复 | Pydantic AI v2 + pydantic-graph | **未使用**（`requirements.txt` 无 langchain）；仅"防回归"意义 |
| 手写 ReAct while-loop | 无持久化、无预算、无验收 | 类型化 Agent + `agent_runs` 状态机 | **部分成立**：`copilot.py` 是意图分类 + 单轮工具调用，非自由循环；无 max_turns 强制 |
| 正则抠 JSON 作主解析 | 失败率高 | 原生结构化输出 + Pydantic 校验 | `infra/llm_json.py` 已存在，需核查其是否已降为兜底 |
| 固定窗口切分 + 纯向量 top-k | 丢上下文 | 结构感知 + 混合召回 | **未使用**：`chunker.py` 已结构感知（300–800 字、表格原子化、条款号保护） |
| 无 rerank | 精度天花板 | 交叉编码 rerank | **成立**：`_rerank()` 是 RRF 名次归一占位（唯一真正的"旧做法"） |
| 单轮 RAG | 多跳失败 | Agentic RAG | **成立**，且答案层也缺 |
| 全量 schema 塞 prompt 的 NL2SQL | 幻觉高、口径不一 | 语义层 + SMQ + 编译器 | **部分成立**：9 视图全量静态塞 prompt 在当前规模可接受，扩表后需 schema linking |
| 字符串黑名单防 SQL 注入 | 可绕过 | AST 白名单 + 只读角色 | **不成立**：`guard.py` 早是 sqlglot AST 白名单 + 函数白名单 + 只读角色 |
| 仅离线单测 | 线上漂移不可见 | OTel + Langfuse + 在线评测 | **成立且更严重**：连离线门禁的 CI 载体都没有 |
| 未校准 LLM-as-judge | 评分不可信 | κ≥0.6 / 50 例 / 月检 20 例 | 设计已定案，未落码 |
| 单模型硬编码 | 无降级与成本优化 | 路由表 + 能力注册表 | **成立**（8 处模块常量，全仓 17 次） |
| 旧 MCP / stdio / token 透传 | 扩展性与安全不足 | 2026-07-28 无状态核心 + 仅 Streamable-HTTP | 设计已定案；**代码 0 行 MCP**（`tool_registry.yaml` 3 行注释） |
| 纯 OCR 文本层 | 表格/版式丢失 | 版面感知解析 + VLM | **成立**：RapidOCR `_finish()` 纯换行拼接，docx 解析不还原表格 |
| 无限拼接历史 | 成本高、注意力稀释 | 预算制 + 压缩摘要 | 设计已定案；**未落码**（`context_budget_tokens` 无消费者） |
| 无来源记忆 | 污染不可追 | provenance + 置信度 + 时序失效 | **不成立**：`evidence`/`source_taint`/`confidence`/`superseded_by` 全有；只缺 `valid_from` 写入 |

---

## 附录 B：参考来源（2026-11-25 逐条核实）

> 〔v2.2 注：本章沿用 v2.1 原文，其中出现的 bge-m3 / bge-reranker-v2-m3 / Qwen2.5-VL / faster-whisper / LiteLLM /「compose 12 服务」等表述，均已被 **§2** 的核查结论与 §0.2 的现状取代，以 §2、§0.2 为准〕

**核实方法**：v2.0 附录 B 的 18 条来源，本次对**关键 6 条做了原文核查**（含 2 篇 arXiv 摘要页直取、MCP 规范修订、OTel GenAI 状态、OWASP Agentic 榜单、Anthropic/Jina 原始数据）；其余为二手社区来源，标注后使用。**v2.0 未出现"引用不实"，但存在 3 处对来源结论的过度概括**。

1. MCP — **The 2026-07-28 Specification**。核实结论：核心改为**完全无状态**（取消 `initialize`/`initialized` 握手、移除 `Mcp-Session-Id`，每请求自带版本与能力），正式引入**版本化 Extensions 框架**（Apps / Tasks / authorization / Skills），强化 OAuth 2.0 授权。⚠️ **Tasks 已被移出核心**，成为扩展 `io.modelcontextprotocol/tasks`（SEP-2663，2026-04-27 立项，状态 Final，改 `tasks/get` + `tasks/update` 轮询），且**官方 Python SDK v2 明确「does not implement yet」**。→ https://modelcontextprotocol.io/specification/2026-07-28/ ；https://blog.modelcontextprotocol.io/posts/2026-07-28/
2. OpenTelemetry — **GenAI semantic conventions 状态**。核实结论：`gen_ai.*` 与 `mcp.*` 全部处于 **Development** 级；v1.42.0（2026-06-12）把它们从主仓迁出到 `open-telemetry/semantic-conventions-genai`，主线 v1.43.0（2026-07-03）不含 gen-ai；**该专门仓截至 2026-10-29 未打过 tag → 无法 pin 语义版本，只能 pin commit 或快照**；**规范没有 `gen_ai.usage.cost`**，成本须由 token × 自维护价格表下游计算。→ https://opentelemetry.io/blog/2026/agent-harness-genai-instrumentation/
3. OWASP — **Top 10 for Agentic Applications (2026)**（2025-12 发布，ASI01–ASI10）：ASI01 Agent Goal Hijack / ASI02 Tool Misuse & Exploitation / ASI03 Identity & Authorization Abuse / ASI04 Agentic Supply Chain / ASI05 Unexpected Code Execution / **ASI06 Memory & Context Poisoning** …。ASI01 与 ASI06 的区别是时间尺度（当场被带偏 vs 跨会话持久污染），本项目红线的 `injection/` 与 `memory` 投毒集分别对应。→ https://owasp.org/www-project-top-10-for-agentic-applications/ 、https://docs.modulos.ai/frameworks/owasp-top-10-agentic
4. **Anthropic — Contextual Retrieval（2024-09）**。原始实验数据（多领域知识库、Recall@20、检索失败率）：基线 5.7% → contextual embeddings 3.7%（**−35%**）→ +contextual BM25 2.9%（**−49%**）→ +rerank 1.9%（**−67%**）；配 Prompt Cache 约 **$1 / 百万文档 token** 离线成本；**同时改善 dense 与 BM25 两路**，且上下文前缀人可读、便于排障。
5. **Jina AI — Late Chunking（2024-09）**：先整篇长上下文编码、后按 chunk 边界对 token embedding 池化；**近零额外成本**，但需长上下文嵌入模型，**只改善 dense、不改善 lexical**，且隐式不可解释。→ 与 4 对照的社区结论一致：多数团队**优先 Contextual Retrieval**。
6. **A-RAG: Scaling Agentic Retrieval-Augmented Generation via Hierarchical Retrieval Interfaces**，arXiv:2602.03442（2026-02-03，已核实存在）。核心：把 **keyword search / semantic search / chunk read 三个分层检索接口**直接交给模型自主调用，取代「单轮检索 + 拼接」与「预定义工作流逐步 prompt」两种范式；在多跳基准上以相当或更少的检索 token 胜出，并随模型规模与 test-time compute 扩展。→ 本项目的三路召回 + `get_chunk_text` **恰好就是这三个接口**，改造成本低（见 §6.2）。
7. **A Semantic-Layer-Mediated Agent for NL2SQL over Heterogeneous Enterprise Databases**，arXiv:2606.31041（2026-06-30，已核实存在）。核心：语义意图与物理执行解耦，模型只产 **SMQ** 中间表示，**确定性编译器**翻译为方言 SQL，约束化 think-act 循环，支持 SQLite/BigQuery/Snowflake；Spider2-snow（547 任务）执行准确率 **94.15%**，显著优于纯 schema 方案；同时讨论了语义层质量与"接地性提升 vs 过拟合"的权衡。→ 这为 §6.4 提供了 SMQ 的可验证依据，**替代 v2.0 无出处的「消除约 60% 幻觉」**。
8. LiteLLM — Subtask-Specific Routing（同质量下降本）与 Auto Router 改进。**使用注意**：其降本比例是特定工作流实测，**不可直接搬作本项目 KPI**；本项目收益需自建基线后用 OPS §3.2 系数验证。→ https://docs.litellm.ai/blog/subtask-type-routing
9. Langfuse — Agent 观测与评测文档（自托管 MIT 核心 + `/ee` 边界）；已在 AI_DESIGN §10 / AI_EVAL §4 采用，**非新增主张**。
10. Pydantic AI — 2026 Python agent framework / harness 评述。用于佐证 §11 既有选型的时效性，**不用于改选型**。
11. 记忆层社区综述（Graphiti/Zep 双时态、Mem0 图记忆、Letta 不选理由）——本项目处置见 ADR-009 与 §2「记忆」行：借双时间轴**思路**、用 **PG 列**表达、不引图库。
12. 其他沿用 v2.0 的 4 条二手来源（enterprise RAG、memory 方案对比、text-to-SQL 生产指南、LLM 观测）——**已标注为二手**，不作为门禁判据。

---

## 附录 C：代码落点索引（已按实际路径核准）

| 改造项 | 真实路径 |
|---|---|
| Agent 名册（展示层） | `server/api/routes/crm_routes.py:877-892` |
| 运行时骨架 / 记账 / 契约 / skill | `server/ai/gateway.py`、`ledger.py`、`contracts.py`、`skill_loader.py`（**v2.0 全漏**） |
| 策略内核 | `server/ai/policy/kernel.py`、`rbac.py` |
| Plan / observe / overlay / 撤销 | `server/ai/plan_service.py` |
| 工具注册与 handler | `server/ai/config/tool_registry.yaml`、`server/ai/tools/registry.py`、`server/api/tool_handlers.py` |
| 红线 / 准入 / 端点登记 | `server/ai/config/global_forbidden.yaml`、`admission.yaml`、`contracts.yaml`、`model_endpoints.yaml`（生产为空）、`model_endpoints.dev.yaml` |
| Copilot / 录入 | `server/ai/copilot.py`、`server/ai/capture.py` |
| RAG | `server/modules/kb/service.py`、`chunker.py`、`parser.py`、`ocr.py`、`file_review.py`、`server/api/routes/kb.py` |
| 嵌入 | `server/infra/embedding.py`（`dev_qwen3_emb_0.6b_1024`，**非设计文档的 bge-m3@TEI**） |
| 问数 | `server/modules/nl2sql/service.py`、`catalog.py`、`guard.py`、`server/api/routes/nl2sql.py`、迁移 `b3d7f2a9c5e` |
| 记忆 | `server/modules/memory/service.py`、`extract.py`、`server/ai/memory/keys.yaml`、`lint.py`（实际实现转发自 `server/infra/memory_registry.py`）、迁移 `d5f9b3c7a1e2` |
| 投标 | `server/modules/bid/draft.py`、`extract.py`、`service.py`、`server/api/routes/bid.py` |
| 赢输单 / 语音 | `server/modules/crm/win_loss_draft.py`、`voice_notes.py` |
| 网关 | `server/infra/llm_gateway.py`（**非 `ai/gateway.py`**，后者是 kill switch 判点） |
| 开关 | `server/api/routes/flags.py:26-47`（20 个 id，**无 seed**） |
| 简报 | `server/api/routes/brief.py` |
| 确定性底座 | `server/rules/rules_builtin.py`（6 条）、`server/scheduler/main.py`（7 作业）、`server/infra/outbox.py`、`server/infra/ratelimit.py` |
| 多租户 / 集团 / RLS | `server/modules/group/service.py`、迁移 `f1a7c3d9e2b4`/`a2c4e6f8b0d1`/`f2a8d6c4b9e1`、`server/infra/db.py`（`assert_rls_ready`） |
| 部署与安全 | `deploy/docker-compose.yml`（12 服务）、`deploy/egress/smokescreen.acl.yaml`、`deploy/doc-convert/main.py`、`deploy/postgres/*` |
| 机检脚本 | `server/scripts/check_architecture.py`、`check_contracts.py`、`check_manifest.py`、`governance_baseline.py`、`eval_capture.py` |
| 前端 AI 页 | `apps/web/src/pages/`：`AiCapture`、`AiConfig`、`AiGovernance`、`AiTeam`、`Ask`、`AskData`、`Bid`、`BidLibrary`、`Copilot`、`Memory`、`MemoryPanel`、`PendingReview`、`Provenance`、`Knowledge`、`group/GroupAiGov`；移动端对应 `apps/mobile/src/screens/*`（**v2.0 漏了 Mobile 全端**） |

---

## 附录 D：事实核对表（v2.0 断言 → 实测 → 处置）

| v2.0 断言 | 实测 | 结论 |
|---|---|---|
| 后端 AI 代码 34.9%（6,277/17,996） | 按 `.py` 显式 AI 清单 7,312/17,996 ≈ 40.6%；按全文件广义 8,883/21,390 ≈ 41.5% | **口径不一致，不是旧基线**；35%–41% 取决于文件集 |
| 前端 35.7% | 3,010/8,759 = 34.4% | 微调 |
| `ai/` 2,112 行、业务 AI 2,814、基础设施 876、路由 475 | 2,933 / 3,251 / 1,274 / 1,425（含 YAML/通用 infra/全部路由的广义口径） | **口径不同**；按显式 `.py` AI 文件约 7,312 行 |
| 治理 : 业务 ≈ 1:1 | 2,140 : 3,251 ≈ 1:1.5 | 修正 |
| 9 个 Agent 仅 `a3_project` active | 名册只有 active/planned 两值，**无 partial**；名册为硬编码展示层无运行期读取；代码有 **5 个** profile 落地：m0/a3/a5/a7/a8（M0 不在名册） | **重写为 §0.1/§1.2** |
| 8 处硬编码端点 | 8 处模块常量成立；全仓 21 次/10 文件（含名册、dev yaml、单测、e2e） | 补充范围 |
| `_rerank()` 占位 | 成立（`degraded=True` 硬编码，缓存命中时改读落库值） | 保留 |
| rerank 属"接入新做法" | `bge-reranker-v2-m3@TEI` + 300ms 降级早已定案〔K25〕并排期 | 改为落码 |
| Copilot 3 个工具 | 成立；但注册表实为 **5 个**（3 CW + 2 READ） | 补充 |
| Plan 八态 | 8 态声明、**6 态可达**；AI_DESIGN §3.5 是 10 态 | 双口径标注 |
| Plan 仅覆盖 3 个工具 | 实为 **16 op 声明、4 可达** | 修正 |
| TAU 拒答阈值沿用 | 成立（0.35，`test_kb_units.py:25` 断言），但注释出处写错且**判据很弱** | §6.2 |
| 无答案合成 | 成立（`kb/service.py` 无任何 LLM 调用） | 保留 |
| 简报只有确定性聚合 | 成立（5 类信号、docstring 明写 LLM 层不在本模块） | 保留 |
| Ask 只渲染 hits | 成立（`Ask.tsx:42`） | 保留 |
| NL2SQL「只读视图 + 模型直出 SQL」 | 直出 SQL 成立；但**安全层完整**（AST 白名单 + 只读角色 + 只读事务 + 5s + LIMIT + 双 SQL 审计 + 双重校验） | 重大修正 |
| 「NL2SQL 无语义层」 | 9 视图带列级中文口径 = 语义层前身；三表〔K12〕已设计未建 | 修正为"已设计未落码" |
| 记忆"无时序与失效" | `valid_from`/`valid_to` 列**已存在**，仅 INSERT 未写 `valid_from`；TTL/supersede/墓碑已实现 | 修正为"补写路径" |
| 「引入双时态事实图（Graphiti/Zep 思路）」 | ADR-009 + I7 不做已判 Graphiti 为 W3 可选旁路、不作记忆服务 | 改为 PG 视图 |
| 治理框架已覆盖 observe/overlay/GATE-2 | 成立（`observe_window_satisfied` 200 次或 7 天、`GATE2.NOT_SATISFIED` 403） | 保留；补 note：observe **不受 flag 控制恒开** |
| 撤销 72h 可撤销卡 | 成立，但 `undo_window_hours` 可配区间**从未被生产调用使用** | §3.2 P1-9 |
| 「MCP 2026-07-28 服务端 + 客户端」 | 客户端 I8、服务端 **P2**（PRD §10〔R61〕一期不做）；Tasks 属扩展非核心；**I8 客户端范围仅 tools/resources/prompts，不含 Tasks**（SDK v2 未实现），长任务走 taskiq | **撤回"先做只读 Server"** |
| 「新增 I10 迭代」 | I9 = 全量打磨已含 9 Profile 全启用 + 全 flag 打开 | 并入 I8/I9 |
| 治理代码占比压到 1/3 以下 | 无出处；PRD 双定位含"AI 能力验证平台" | **删除** |
| 首字 ≤1.5s / 撤销 <5% / grounding ≥98% / 拒答 ≥95% / 成本降 ≥30% | 已定案分别为 3s / ≤15%（门禁）/ 0.95 / 0.90 / ≤上版×1.3 | **全部对齐** |
| 文档名 `TECH.md` | 实为 `docs/design/TECH_DESIGN.md` | 修正 |
| 「BUILD_CONTRACTS 增加 Eval 三层与 judge 门槛」 | §3.5 **已存在**（κ≥0.6/50 例/月检 20 例） | 修订为"落码" |

---

## 附录 E：真新增 vs 已设计未实现（一览）

| 类别 | 条目 |
|---|---|
| **真新增（设计文档 0 次出现，需先补设计再施工）** | Contextual Retrieval；Late Chunking；Agentic RAG 多轮循环；NL2SQL 的 SMQ + 确定性编译 + EXPLAIN dry-run；语音说话人分离（diarization）；MCP Extensions/Tasks 扩展生态的关系界定；OTel GenAI 快照钉扎工程要求；CI 载体的具体形态 |
| **已设计未落码（只需排期）** | rerank@TEI；答案合成层；三层观测 + Langfuse + G1–G4；模型路由表 + 能力注册表落库；语义层三表〔K12〕；四源交集 + 两闸；配额硬上限〔R42〕；审计哈希链；A1/A2/A4/A6/A9 能力点；MCP 客户端；`doc-parse` 版面解析 + VLM；流式与首字；`ai_run_context`/`tool_call_log` 建表；前端组件与双端 1:1 |
| **既有实现需修的正确性缺陷（最高优先级）** | `hnsw.iterative_scan` 未生效〔N98〕；`embed_profile` 检索侧不判〔K33〕；`ix_kb_chunk_vec` 缺 `WITH`；`valid_from` 未写入；`crm.lead.create` 被引用未注册；`router.classify` 无 SKILL.md；`capabilities`/`context_budget_tokens` 无消费者；`agent_runs.cost` 无写入方；RBAC `startswith` 前缀放宽；`ff_observe_shadow` 无消费者；`get_endpoint` 死 import；`modified`/`stale` 无赋值；τ 注释出处错误 |

---

## 附录 F：v2.0 → v2.1 修订说明（改了什么、为什么）

| # | 修订 | 原因 |
|---|---|---|
| 1 | 重新定位全文主张：从"提出 AI-first 改造"改为"落实已定案的 AI-first + 补齐 GATE 与实施缺口" | AI-first 是 PRD 原则 10/11 与 AI_DESIGN §1-1 的**既有定位**；v2.0 把它当新方案，会让人误以为要改产品方向 |
| 2 | 废止自造的「AI 参与度」公式，改用毛/净自动化率 + 人工介入率 + 卡片采纳率 | AI_DESIGN §10.2 行 832–835 已给可计算口径；〔AI9〕明确不扣撤销会**奖励激进自动执行再由人撤销**；且 AI_EVAL §3.2 规定这些**不作发版门禁** |
| 3 | §0.1 现状表全面换成实测/核查值，并区分"设计已定案"与"代码未落" | v2.0 的 17,996 与当前 `.py` 口径一致，不是旧基线；34.9% 是更窄文件集口径；真正的问题是 v2.0 把排期内的未开工写成设计缺口 |
| 4 | 撤回「Temporal/DBOS/pgtask 任选」与「复杂状态机用 LangGraph」 | 撞 TECH 原则 10〔T98〕「未登记即不可引入」+ `check_manifest.py` 差集断言 + ADR-026（未登记 Next.js 被删）+ §11 行 2/4 已定 pydantic-graph 与自研状态机 |
| 5 | 撤回「先做只读 MCP Server」 | PRD §10〔R61〕一期不做、〔R75〕一期仅平台预审清单、TOOLS §12 已给 P2 完整规格 |
| 6 | 修正 MCP 事实：Tasks 属扩展、已移出核心、SDK 未实现 | 2026-07-28 修订把 Tasks 从实验性核心降级为 `io.modelcontextprotocol/tasks` 扩展，官方 Python SDK v2 尚未实现 |
| 7 | 「默认反转」→「默认 AI」，且 flag 开启绑定环境内 GATE 全绿 | 默认关闭是 ADR-005 + DoD 第 8 条 + GATE 语义的**有意门禁**；无条件默认开 = 绕过分级与灰度，会复刻 N8/〔AI14〕/〔R54〕修过的缺陷 |
| 8 | 删除「治理代码压到 1/3」 | 无出处，且与 PRD §5.7.4「本项目同时是 AI 能力验证平台」的双重定位相悖 |
| 9 | 新增 P0 四项：CI 载体、检索正确性三修、流式通路、预算配额 | 这四项是 v2.0 完全没提、但**决定其余所有增强能否被验证**的前置；其中 `iterative_scan` 是在册 P0（N98） |
| 10 | 把答案层、rerank、观测、路由、语义层从"技术主张"改写为"落码清单"并标出处 | 它们全部已定案（§7.3、〔K25〕、§10、§8.1/§8.4、〔K12〕）；写成新增会引发重复设计与文档冲突 |
| 11 | 记忆章节从"引入双时态"改为"补写 `valid_from`" | 列已在迁移里建好，只是 INSERT 未含该字段——按 v2.0 施工会重复建表 |
| 12 | 量化目标全部对齐已定案值；偏离项显式标注需走 baseline 变更 | 1.5s/5%/98%/95%/30% 五处与 PRD〔R55〕、GATE-2 G2-5、CONTRACTS §3.5、EVAL §3.2 冲突；擅改即〔R96〕发布事件 |
| 13 | 新增 §10.3「一期不做」与 §10.1 精确对齐 `global_forbidden` 十条 | v2.0 的"不做清单"是意译；照 YAML 与 PRD §10 原文列才可被 `check_contracts.py` 对表 |
| 14 | 修正文档引用：`TECH.md` → `TECH_DESIGN.md`；触发器 12 → 18 行；补 AI_KB/MEMORY/TOOLS_MCP/EVAL/SKILLS/SECURITY/TRACEABILITY 修订项 | 引用不准会让修订落空；PRD §5.7.5 实为 18 行，v2.0 拟"补充"的三项已在表内 |
| 15 | 新增附录 D 事实核对表与附录 E 三类分层 | 让下一轮评审可复核，而不是又一轮观点对撞；这也是项目自身的 REVIEW_FINDINGS 方法（第十四轮教训：「证据不穷尽就下结论」） |
| 16 | 波次并入 I8/I9，取消 Wave 编号 | 已有 PRD W1–W3 与 build I0–I9 两套词汇；再叠第三套会让"页面/服务/门禁加总校验"这类既有防线失效（第十八轮已有先例） |
| 17 | 附录 B 逐条核实并标注一手/二手、补 3 条事实纠正 | 项目自身原则：「许可与引用必须可验证」；v2.0 来源真实但对结论有过度概括（如 Tasks 属核心、60% 幻觉） |
| 18 | 补 §6.10 流式、§6.11 MCP 落码边界、§6.12 触发器对表；架构图改为现有基础设施并加确定性层 | v2.0 缺流式这一硬前置、缺 MCP 的一期/二期边界、图上画了不存在的 Temporal 与"实体图库" |

---

> **一句话总结 v2.1 的立场**：这套设计文档已经把 AI-first 该怎么落地写得很足，**真正的瓶颈是三件事——没有可执行的门禁载体、有四个会静默吃掉 AI 效果的正确性缺陷（iterative_scan / embed_profile / 流式 / 预算）、以及授权内核还停在单源**。把这三件事做掉，I8/I9 里已排期的答案层、rerank、路由表、语义层、MCP 客户端落地后，AI 参与度自然上来；反之，先铺能力只会把缺口藏在更大的攻击面后面。

---

## 附录 G：v2.1.1 修订记录（本轮评审后）

| # | 修订 | 原因 |
|---|---|---|
| R1 | 基线改为「I0–I6 主干交付，I7 进行中」，并把 I7 收口纳入前置块 F-0 | I7 自身范围含 observability 与 18 页；当前 compose 缺 otel/prometheus/alertmanager/grafana/loki，集团页面未闭环，不能称「I7 已交付」 |
| R2 | Profile 计数由 4/10 改为 **5/10**，补入 `a5_bid` | `a5_bid` 已在 `bid/extract.py`、`bid/draft.py`、`crm/win_loss_draft.py` 共 5 处调用；A5 属部分实现而非从零开始 |
| R3 | 数字口径改为「**35%–41%**」，并给出 `.py` 与全文件两套可复现口径 | 21,390 是全文件去 tests/migrations 的数，不是 `.py`；17,996 与 v2.0 一致，不能称旧基线 |
| R4 | G2 改为「设计存在、执行未落地」 | 仓库无 CI 载体，不能声称 I1–I7 已跑 CI golden |
| R5 | 明确 AUTO_WRITE 白名单载体为 `ai/config/auto_write.yaml`，registry 一律 CW | 消除「registry 不得出现 AUTO_WRITE」与「4 个 op 自动」之间的机制矛盾 |
| R6 | `ix_kb_chunk_vec` 降为 P2 调优；`embed_profile` 标注为多 profile 前的 P0 前置；`iterative_scan` 先 `SHOW` 验证 | 避免把调优项/条件风险写成当前正确性 bug |
| R7 | MCP 客户端范围明确不含 Tasks；补 `pydantic-ai` 依赖前置 | SDK v2 未实现 Tasks；requirements 当前无 pydantic-ai |
| R8 | I8 允许拆 I8a/I8b；I9 改为逐能力 GATE 后开 flag | I8 范围已超载；一次性全开与 GATE/灰度冲突 |
| R9 | 新增 §7.5 迁移/回滚/成本/反馈闭环 | 补齐施工缺口 |

---

## 附录 H：v2.1 → v2.2 修订记录（改了什么、为什么）

| # | 修订 | 原因 |
|---|---|---|
| R10 | 基线改为本地仓库 HEAD `0e78651`（I7 主体与收尾均已提交），§0.2 / §1 / §3 的证据按该提交重核 | v2.1 所称 `novacrm1124` 实为 I6 提交；观测栈、首字行号、端点字符串次数、MM45 关写作业的描述都已过时；`0e78651` 之后 RLS 地基、集团页、记忆读写已实现、告警已接入 16 条 |
| R11 | 新增 §5.0「AI 化判定准则与深度阶梯」 | v2.1 直接给能力表，没有回答「一个现有功能凭什么判给 AI / 规则 / 人」；没有这条，「能 AI 的都 AI」无法施工，「A1 解释」也会被当成 AI 化 |
| R12 | §5 重排为「全覆盖矩阵」，新增 5.8 补全清单、5.9 保持规则清单、5.10 工具化清单 | v2.1 的表从 Agent 技能出发，没有回到现有功能逐个过一遍；12 项可 AI 化的现有功能（合同 / 发票 / 资质录入、导入、审批流配置、考核评语、Inbox 摘要、找记录…）不在表内 |
| R13 | 线索评分、去重判断、商机健康度、异常归因四处由「规则算、LLM 解释」改为**判断归模型** | PRD 原则 11「Agent 为执行主体」与自治矩阵「评估类 = L1」；判断仍由规则做，AI 只是话术生成器 |
| R14 | 排期改为**三轨四阶段**（R 轨 / W 轨 / 平台轨；阶段 A–D） | v2.1 把 AI 能力排在治理之后串行；只读与派生层能力不写业务数据，没有理由等四源 + 两闸 |
| R15 | 触发器引擎升为 P0 平台组件（§6.14） | PRD §5.7.5 的 8 行 P0 触发器无一落地，且在 v2.1 里没有对应任务，「主动式」被降为 P2 |
| R16 | 新增 §6.13「AI 派生层」 | AI 产出只有卡片与提案，对象上没有 AI 的判断结果；派生层让 AI 在不碰业务字段、不需撤销的前提下真正干活，且依据 PRD 自治矩阵可免 GATE-2 |
| R17 | 新增 §6.15「AI 化生产线」 | 评测资产只有 1 个 skill；要铺 20 多项能力，没有用例生产线不可能 |
| R18 | 新增 §9.1 冷启动与 §9.2 试点租户收口 | L1 的 observe 窗口依赖真实使用、真实使用依赖 flag、flag 依赖 GATE-1 机检、机检依赖 CI——v2.1 只修了首环 |
| R19 | 技术替换（§2）：bge-m3 → Qwen3-Embedding；bge-reranker-v2-m3 → Qwen3-Reranker（A/B 定案）；Qwen2.5-VL → Qwen3-VL-8B；PP-StructureV3 识别模型 → PaddleOCR-VL-1.6；faster-whisper → FunASR；Promtail → Grafana Alloy；移除 LiteLLM；taskiq 钉 0.13；WS 帧事件类型向 AG-UI 对齐 | 每项的核查结论与原因见 §2；核心原则是「已 EOL / 已被取代的不能用」与「文档与代码不能各说各话」 |
| R20 | 纠正 v2.1 对 pydantic-graph 的表述 | 官方明确不在图库内做持久化；「断点续跑」靠落每段产物，不是框架能力 |
| R21 | 判定器（AnyJev 等）不进主路径 | v2.1 把「AnyJev 零新权重档」写进线索评分的实现，而实施 v1.1 又写「不排期」，两边矛盾；生态只有一个多月历史，按 PRD〔R91〕过阈值才替换 |
| R22 | 新增附录 J，实施文档升到 v1.2 逐条同步 | 两份文档 22 处不一致，其中 6 处会让施工按比设计更旧或更激进的口径干活 |
| R23 | 新增 P0-13…P0-16、P1-11…P1-14 | v2.1 的问题清单没有覆盖冷启动、工具化、触发器、技术过时、派生层 |
| R24 | §8 新增两个辅助描述量：「站上 A2 及以上的业务功能数」「派生层覆盖」；取消一切百分比参与度 / 成本降幅目标 | v2.1 已废止自造参与度公式，但实施 v1.1 又写回「≥50%」「降 20%」；AI 化进度需要可数的描述量，但不作门禁 |
| R25 | v2.1 的 P0-1…P0-12、P1-1…P1-10、P2-1…P2-5、四条原则、度量口径、§6.2–§6.12、§10–§12、附录 A–G **全部保留** | 这些内容经本轮核对仍然成立 |
| R26 | I7 完成度按 `BUILD_TRACEABILITY.md`「I7 核销」与 ADR-041 重述；阶段 A 由「I7 收口」改为「地基与 I7 残余」，A-07 降为 CI 常驻用例、A-10 改为 I7 残余 | 写文档期间仓库提交了 I7 收尾（观测栈、备份 / PITR、ADR-041）；再按「I7 进行中」排期会让施工方重复做已交付的东西 |
| R27 | 本方案提议的 ADR 编号自 **042** 起（v2.1 的四条顺延为 042–045，本版新增的为 046–051） | ADR-041 已被 I7 实施记录占用 |

## 附录 I：本轮核查证据表

> 证据等级：**代码** = 本轮按工作树直接核对（附路径行号）；**官方** = 检索命中官方文档 / 官方仓库 / 论文页 / 标准全文公开系统；**二手** = 仅命中第三方文章（厂商博客、社区评测）。所有联网结论均为**搜索摘要级**，落码前涉及版本号的以官方发布页为准。

| 项 | 结论 | 等级 | 来源 |
|---|---|---|---|
| 工具注册 5 个（3 CW + 2 READ） | 代码 | `server/ai/config/tool_registry.yaml:11–133` |
| `AUTO_APPLY_OPS` 4 个、`PLAN_OPS` 16 个 | 代码 | `server/ai/plan_service.py:40–48` |
| `decisions` 单元素 | 代码 | `server/ai/policy/kernel.py:69` |
| `skill_max_effect` 仅测试赋值 | 代码 | `server/ai/tools/registry.py:105/173`，`server/tests/test_tool_units.py:95–120` |
| RBAC 前缀匹配 | 代码 | `server/ai/policy/rbac.py:23` |
| `taint` / `data_class` 在判定链 0 命中 | 代码 | `kernel.py`、`gateway.py`、`tools/registry.py` |
| 只有 1 个 `SKILL.md` | 代码 | `server/ai/skills/crm/project.capture/SKILL.md` |
| golden 1 份 20 例且与 Skill 目录副本 md5 相同 | 代码 | `ai/evals/golden/project.capture/cases.jsonl` 与 `ai/skills/crm/project.capture/eval/cases.jsonl`（`d3ad0e74d33c`） |
| 无 CI 载体 | 代码 | 仓库根与 `server/` 均无 `.github` / `.gitlab-ci.yml` / `Makefile` / `pre-commit` / `pytest.ini` |
| 非流式首字 | 代码 | `server/infra/llm_gateway.py:326` |
| `iterative_scan` 无设置点、`ix_kb_chunk_vec` 无 `WITH` | 代码 | `migrations/versions/f2b93cd90124_i3_kb_tables.py:122`；`d5f9b3c7a1e2_i7_memory.py:76` 仅注释 |
| rerank 占位 | 代码 | `server/modules/kb/service.py:504` |
| 8 个 LLM 调用点、端点常量 8 处（21 次 / 10 文件） | 代码 | 见 §0.2 |
| 名册仅 `a3_project` active | 代码 | `server/api/routes/crm_routes.py:881–891` |
| 观测：16 条告警已接入（10 条真实栈触发、8 条 promtool 单测）、Promtail 在用 | 代码（仓库记录） | `deploy/observability/prometheus/rules/nova.yml`；`deploy/docker-compose.yml`（`observability` profile）；`docs/build/ALERT_DRILL_RECORD.md` |
| I7 完成度：RLS 地基（82/82 表）、集团域与 P55–P64、记忆读写已实现；APP 轨迹 / 观测 / 告警 / 备份部分实现 | 代码（仓库记录） | `docs/build/BUILD_TRACEABILITY.md`「I7 核销」；`docs/build/BUILD_DECISIONS.md` ADR-041 |
| Pydantic AI V2 稳定（2026-06-23）；pydantic-graph 不做持久化；Harness | 官方 | pydantic.dev/articles/pydantic-ai-v2；pydantic.dev/docs/ai/capabilities/durable_execution；issue #3790 |
| MCP 2026-07-28 无状态核心 | 官方 | blog.modelcontextprotocol.io/posts/2026-07-28 |
| Tasks 为扩展、官方 Python SDK v2 未实现 | 官方 + 二手 | modelcontextprotocol.io/extensions/tasks/overview；github.com/google/adk-python/issues/6826 |
| taskiq 0.13.0（2026-09-26） | 官方 + 二手 | github.com/taskiq-python/taskiq；PyPI |
| APScheduler 4.0 仍 alpha | 官方 | PyPI agronholm/apscheduler |
| pgvector 0.8.7；`iterative_scan` 默认 off | 二手 | github.com/pgvector/pgvector issue #1042；DBI Services；Crunchy Data |
| Qwen3-Embedding / Qwen3-Reranker 现行；MRL 维度 | 官方 | HF `Qwen/Qwen3-Embedding-*`；github.com/QwenLM/Qwen3-Embedding |
| Qwen3-VL 取代 Qwen2.5-VL | 官方 | arXiv 2511.21631；github.com/qwenlm/qwen3-vl |
| PaddleOCR 3.7.0、PaddleOCR-VL-1.6 | 官方 + 二手 | HF `PaddlePaddle/PaddleOCR-VL-1.6`；arXiv 2601.21957 |
| Docling v2.111（MIT）；MinerU 许可为 Apache-2.0 基 + 附加条款 | 二手 | 对比文章；仓库 LICENSE（落码前复核） |
| FunASR / SenseVoice 中文优于 faster-whisper | 二手 | funasr.com 基准；Tencent Cloud 2026-03 选型文 |
| pyannote.audio 4.0：代码 MIT、权重 CC-BY-4.0 | 二手 | pyannote.ai |
| LiteLLM PyPI 投毒（2026-03-24 / 27） | 官方 + 二手 | docs.litellm.ai 2026-03 安全公告；Datadog Security Labs |
| 判定器生态：llama.cpp `/v1/systemone`（2026-10-02）、AnyJev（2026-09-30） | 官方 + 二手 | HF ggml-org 博客；github.com/nokia-applied-research/AnyJev |
| Langfuse v3 自托管必需 ClickHouse | 官方 | langfuse.com/self-hosting |
| OTel GenAI：Development；已迁独立仓 | 官方 | github.com/open-telemetry/semantic-conventions-genai |
| Promtail 2026-03-02 EOL；Prometheus 3.16.0、Alertmanager 0.35.x、Loki 3.7.x | 官方 | grafana.com/docs/loki/latest/send-data/promtail；prometheus.io/download；github.com/grafana/loki/releases |
| OWASP Agentic Top 10 2026（2025-12-09，ASI01–ASI05） | 官方 | genai.owasp.org |
| 《标识办法》与 GB 45438-2025 自 2025-09-01 施行 | 官方 | openstd.samr.gov.cn；cac.gov.cn |
| Zep 社区版停维护；Mem0 图能力在付费层 | 二手（厂商博客，需以 LICENSE 为准） | mem0.ai；cognee.ai |
| A-RAG（arXiv 2602.03442）；SMQ 论文（arXiv 2606.31041） | 官方 | arxiv.org |
| AG-UI：开放事件协议，CopilotKit 维护，2026-10 仍更新 | 官方 + 二手 | docs.ag-ui.com；github.com/ag-ui-protocol/ag-ui |
| **本轮没取到的**：Grafana 最新版本号；TEI 最新版本号；bge-reranker 与 Qwen3-Reranker 的中文横评数字；pg_jieba 上游维护状态；NL2SQL 论文的 94.15% 原文数字；ASI06–ASI10 条目名 | — | 落码涉及这些点之前补核；本文没有用它们当依据 |

---

## 附录 J：设计 v2.1 ↔ 实施 v1.1 不一致对照（v2.2 新增；实施文档 v1.2 已逐条同步）

> **为什么要这张表**：实施文档 v1.1 自称「与设计文档 v2.1.1 对齐」，实际核对出 22 处不一致。其中 6 处会让施工方按**比设计更旧或更激进**的口径干活（把实验技术当前置必做、把 AST 白名单写回函数黑名单、把已废止的自造指标重新设为出口标准）。两份文档各自「看起来都对」但合起来会打架，是本轮评审发现的最直接的一类问题。「处置」列即 v1.2 的改法。

| # | 主题 | 设计 v2.1 | 实施 v1.1 | 以谁为准 | 处置（实施 v1.2） |
|---|---|---|---|---|---|
| J1 | RAG 增强技术的定位 | Contextual Retrieval / Late Chunking / Agentic RAG 为**实验位，不进生产默认路径**；Late Chunking「不进首轮」（`design:156/424/429`） | W0-03 把「chunk 上下文头 → Late Chunking」列为**前置块必做**；W0-06 把 Agentic RAG 列为前置任务并设「多跳 golden 提升 ≥15%」（`impl:214/217`） | 设计 | 前置块只做 rerank + 答案层；三项增强技术移到 **RAG 实验轨道**，以离线对照实验结论决定是否转正（§6.2） |
| J2 | rerank 的依赖 | rerank「已选型、已排期，纯落码」（`design:552`） | W0-04 依赖 W0-03（RAG 入库 2.0）（`impl:215`） | 设计 | rerank 只依赖 `tei` 载体，**去掉对入库改造的依赖**，可提前 |
| J3 | NL2SQL 中间表示的排期 | SMQ + 编译器 + EXPLAIN 放 **I9**（`design:569`） | W0-12 在前置块做「SMQ schema + 编译器雏形」，W1-08 在 I8 做到 golden ≥85%（`impl:223/263`） | 设计（但排期偏晚，v2.2 调整为 I8b） | 语义层三表进 I8b；SMQ/编译/EXPLAIN 进 I8b–I9，不在前置块 |
| J4 | 「AI 参与度」指标 | 已废止自造参与度公式；业务价值指标**不作发版门禁**（`design:21/47–59`） | §6 目标与出口标准写「AI 参与业务动作从约 20% 提升到 ≥50%」（`impl:250/270`）；W3-06「L1 占比 ≥50%」（`impl:302`） | 设计 | 删除百分比参与度；改用设计 §0.4 的四项口径（毛/净自动化率、人工介入率、卡片采纳率），只作周报 |
| J5 | 成本目标 | 「不设降 30% 口号」；约束 = ≤ 上版 ×1.3（`design:580/600`） | baseline-10% / baseline-20%（`impl:324`）；「单位成本对 baseline 下降 ≥20%」（`impl:421`） | 设计 | 删除降幅目标；保留「先测 baseline，约束 ≤ 上版 ×1.3」 |
| J6 | 人工推翻率 | 无此指标 | <15% / <12% / <10%（`impl:325`） | 设计 | 改名「卡片修改率」并入卡片采纳率口径，不设阶段阈值 |
| J7 | Recall@8 | ≥0.85（200 问，KB §8.2）（`design:594`） | 「baseline+，不设固定数字」（`impl:320`） | 设计（已定案值） | 恢复 ≥0.85 |
| J8 | 引用/拒答正确率出处 | CONTRACTS §3.5 / KB §8.2（`design:592`） | 写成「EVAL §3.2」（`impl:318–319`） | 设计 | 改回 CONTRACTS §3.5 / KB §8.2 |
| J9 | 抽取准确率 | 无数值出处（v2.0 的 98%/95% 已判无依据删除） | W1-03「字段准确率 ≥90%」、W2-01「字段完整率 ≥95%」（`impl:258/283`） | 均无定案值 | 标注「**本方案自定，需入 `baselines/*.json` 后才可门禁**」，与 NL2SQL 目标同处理 |
| J10 | NL2SQL 安全描述 | sqlglot **AST 白名单**（`design:159`，专门纠正过 v2.0 的同类错误） | I7-04 写「函数**黑名单**」（`impl:124`） | 设计（代码事实） | 改为「AST 白名单 + 禁用节点清单」 |
| J11 | 拒答机制 | 拒答**不依赖**弱 τ，答案层做独立充分性判定（`design:421`） | W0-05「TAU 拒答」（`impl:216`） | 设计 | 改为「答案层独立充分性判定；τ 仅保留在检索层」 |
| J12 | Agentic 轮数 | 最多 2 轮分解、每轮 ≤3 次检索（`design:430`） | 「迭代检索（≤3 轮）」（`impl:217`） | 设计（且需计入 `max_turns=8`） | 按 `max_turns` 预算表述，不另设轮数 |
| J13 | 文档解析选型 | PP-StructureV3 + Docling；MinerU 许可不装（TECH〔T97/T108〕）（`design:157/359`） | W2-01「Docling/MinerU **类**」（`impl:283`） | TECH §1.2 | 写明确切选型，不写「类」 |
| J14 | ClickHouse | I8 既定范围含 Langfuse + ClickHouse（`design:560`）；OPS §1.2 明确「仅 ClickHouse 为新增存储」 | 「Langfuse 吸收 / ClickHouse 延后，数据量上来再上」（`impl:166`） | OPS / 设计 | Langfuse 与 ClickHouse **同批**，不可拆 |
| J15 | A1 线索评分的排期 | §5.1 首次可用 I1→I5；§7.3 把 A1 能力点放 I9（`design:318/569`） | I7-08（I7 的 P1）就要做 `a1_lead` 评分建议（`impl:134`） | v2.2 重排 | 统一为一张排期表（§7），A1 评分进 **R 轨首批** |
| J16 | 判定器（System One） | §5.1 把「AnyJev 零新权重档」写进线索评分的实现方式（`design:318`） | 「decision-serve / sglang 延后，I9 之后按需，不排期」（`impl:176`） | **二者都不对** | 判定器不进主路径；评分默认用 LLM 快档 rubric，判定器仅作降本替换位（§6.1、§2） |
| J17 | `ai_eval_gate` 的地位 | ADR-008：先 `ai_eval_gate` 字段子集 + pytest，后 Langfuse；**门禁结论在 PG**（`design:485–489`） | §4.3 把「旧 `ai_eval_gate` 单表形态」列为**不实现、被替代**（`impl:197`） | 设计 / AI_EVAL §4〔E40〕 | 改为「`ai_eval_gate` 族**升级**为结论事实源；Langfuse 只留明细」 |
| J18 | 「记忆 2.0」 | 已废止该说法，改为「补 `valid_from` 写入」（`design:434–444`） | 仍写「新方案记忆 2.0 无底座」「无时序事实」（`impl:60/75`） | 设计 | 按设计口径改写 |
| J19 | 三步重基线图 | I8 拆 I8a/I8b | 图中「Step 3 = I8 → I8b/I9 → I9」，I8a 不出现、I9 出现两次（`impl:96–97`） | — | 重画（v1.2 §2） |
| J20 | 代码基线标识 | `novacrm1124/novacrm` | 同（`impl:5`） | **均过时** | 实测：`备份/novacrm1124` 停在 I6 提交 `b232749`；I7 提交 `911dda1`、`0e78651` 只在本地仓库。基线改为「本地仓库 HEAD `0e78651`」 |
| J21 | W0 ↔ F 块映射 | F-0…F-6 共 7 项 | 自称「W0 = 设计的 F-0…F-6」，实际 12 项，混入设计放在 I8b/I9 的答案层、MCP 客户端、审计哈希链、语义层骨架（`impl:212–223`） | 设计 | 取消 W 编号，任务一律挂 I 序列并标注对应的设计条目 |
| J22 | 设计有、实施无的任务 | P0-7 授权内核（F-5）、P0-8 Plan 状态机、P0-9 工具面、worker 三档、`valid_from`、MM45 关写、撤销窗口配置、observe 受 flag 控制 | 均无任务行（「授权内核」只在 §4 标题出现一次） | 设计 | v1.2 逐项补任务 |
