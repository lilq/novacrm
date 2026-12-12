# NovaCRM 自进化机制迁移实施方案（self-evolving-agent-harness 对标）

| | |
|---|---|
| 文档版本 | v1.0 |
| 日期 | 2026-12-12 |
| 定位 | 把对标项目 self-evolving-agent-harness 中与 NovaCRM 互补的机制（Skill 演化闭环、paired replay 评测、请求级灰度守卫、记忆修订/交接协议、改进证据链、逐笔授权、lease 续跑）逐项落到 NovaCRM，覆盖功能实现 / 技术架构 / 设计思想 / 工程化 / 业务流程适配 |
| 对标来源 | `~/dev/Github/self-evolving-agent-harness`（"动手学习自进化智能体"教学项目：23 个独立实验 + On-call 综合实战；核心 = 任务执行 → 记忆维护 → Skill 演化 → 评测 → 发布 → 采用 → 回退 的完整自进化闭环） |
| 关系 | 目标态仍以 `docs/design/**` 与 `docs/build/**` 为准；本文只给「机制移植」的落地方案，不推翻任何既有决策；与《NovaCRM_Agent内核机制迁移实施方案_prodagent对标_20261212.md》（下称 prodagent 方案，M1–M10/S0–S5）**互补不重叠**——那边解决「一次 run 怎么可信地执行与重放」，本文解决「运行结果怎么回流成更好的 Skill 与记忆」；波次衔接 `BUILD_ITERATIONS.md` W2 判定器试点、W3 记忆批量回滚 |
| 约束 | 未登记即不可引入（`check_manifest.py`）；`ai/` 与 `modules/` 分层红线（`check_architecture.py`）；契约变更需 `contract_version` 递增；fail-closed 默认；一切改变执行语义的新能力有 feature flag 且默认关闭（BUILD_ITERATIONS DoD 第 8/10 条）；验收逐条对接 `make gate` / `make gate-full` |

> **命名说明**：本文机制项编号 `EV1–EV9`（evolution）、实施阶段编号 `P0–P3` 是**本方案专用编号**，与 BUILD_ITERATIONS 的 `I0–I9`、波次 `W1/W2/W3`、prodagent 方案的 `M1–M10/S0–S5`、`NovaCRM_全局改进实施方案_20261209.md` 的工作包 `W0.x/W1.x/W2.x` **均不是同一套**，勿混用。

---

## 0. 结论摘要

1. **迁移 9 项机制（EV1–EV9），全部有落点、有验收、有回滚；明确不迁移 5 项（§7）**。
2. 核心增量只有一件：**打通「运行证据 → 候选修订 → 独立评测 → 灰度发布 → 采用/回退」的自进化闭环（EV7，其余项是它的前置或消费方）**。NovaCRM 当前 AI 治理（权限四源交集、G1–G4 门禁、审计哈希链）已完整，唯一结构性缺口是：observe 影子与 eval 失败数据只在积累（`ai_observed_action` / `ai_eval_gate`），**不回流**——Skill 是纯人工维护的静态资产，改进全靠人工重写 `SKILL.md` 再走 CI，反馈环以天/周计。
3. harness 的哲学（模型提议、确定性代码决定、哈希证据留痕、fail-closed）与 NovaCRM 现行原则完全同构，因此**全部机制都以「增强现有链路」而非「新起并行体系」的方式落地**：候选评测挂进 `ai_eval_gate`，候选发布走 `skill_registry` 既有状态机，灰度挂 `gray_tenants` 语义之上，证据挂 `sys_audit_log` 哈希链。
4. 实施分 4 阶段（P0–P3，合计约 14–17 人日）：P0 地基加固（2 人日）→ P1 评测升级（3 人日）→ P2 灰度与证据（4 人日）→ P3 闭环打通（5 人日）。改变执行语义的部分（EV1/EV5/EV7）走 `off/shadow/on` 三态 flag（复用 `ff_runner_pydantic` 已验证的灰度法，`server/ai/runners/dispatch.py:27-67`）。
5. 设计思想层面迁移 3 条（不改代码或只改文档/工具描述）：**「记忆只供对照、现状以实测为准」（EV4）**、**「候选与基线隔离重放才算可比」（EV1）**、**「改进本身也是被审计的一等业务对象」（EV6）**。

---

## 1. 对标背景与互补性判断

### 1.1 self-evolving-agent-harness 机制一览（对标证据）

| 机制 | harness 实现 | 关键代码 |
|---|---|---|
| Skill 演化（SkillClaw） | 基线 Skill 快照到 `versions/<sha256>` → 双实例会话归档入队（强制校验归档内 skill_view 回执哈希 == 基线 sha）→ 演化引擎产出候选到 staging 组 → 三层验证 → release | `workshop/capstone/patrol/skillclaw_evolve.py:53-97,145-277` |
| 发布哈希一致 | release 前校验「待发布字节哈希 == 批准哈希」；实例 pull 后逐字节核对 | `skillclaw_evolve.py:280-309` |
| 回退 | 用 previous=(prior_path, prior_sha) 再次 release；learning 失败先恢复再决定是否继续 | `patrol/oncall_runtime.py:169-208` |
| Paired replay 评测 | 3 个冻结用例，baseline 与 candidate 各在**全新环境**重放；valid_trace 校验；通过标准 4 条 | `patrol/fleet_eval.py:49-53,122-134,148-152,155-203` |
| 灰度守卫 | 按 `sha256(trial:unit)%10000` 分桶，初始 2500bps；守卫：加载/trace 不符→stopped、探测预算超支→stopped、样本不足/分布偏移>0.25→paused、全部通过→expanded | `patrol/rollout_controller.py:21-23,131-180`、`rollout.py:135-252,209-214` |
| 记忆交接 | 新会话先查历史事故再查现场，**明确禁止用历史记忆判断当前健康**；交接产物带 fact_id/source_session_id 并逐条核对落库回执 | `patrol/fact_handoff.py:128-189` |
| 记忆修订 | 原生 review 产生 scoped replace：校验 `memory_before_sha256`、单次 replace 动作、全程哈希留痕、新会话采用验证 | `patrol/fleet.py:639-709`（`:683-689`） |
| 复盘沉淀 | 巡检结束后隔离 worker 复盘事实写入 `shared_facts` | `patrol/fleet.py:519` |
| 证据链 | 每轮闭环一个 `report.json`：active_sha256、评测/演化证据路径、来源会话 ID，全链 sha256 | `self_improvement_agent.py:79-91` |
| 逐笔授权 | issue（绑定事故 challenge）→ 终端 confirm(code) → 一次性 consume；SQLite 存储、过期、防重放 | `recovery_cli.py:41-121` |
| 进程接续 | 每轮写 checkpoint 表；跨进程 SQLite lease + fence，不确定派发绝不重发 | `patrol/patrol.py:226-255`、`recovery_resume.py:1-9` |
| 人工纠正 | 纠正必须绑定 incident 且与原生回执一致 | `conversation_feedback.py:108` |

### 1.2 NovaCRM 现状与缺口（代码证据）

| # | 现状 | 缺口 | 证据 |
|---|---|---|---|
| a | Skill 有完整状态机与灰度（draft/candidate/gray/active/…、gray_tenants、overlay maker-checker） | **候选永不从运行中产生**——`sync_registry` 只把 Git 里人工写的正文入库；无「从运行证据生成候选修订」的通道 | `server/ai/skill_registry.py:188-223,468-537` |
| b | `body_hash` 已落库（sha256） | **发布与装配均不校验它**——`set_skill_status` 与 `resolve_skill` 都没比对 DB 行哈希与镜像正文是否一致，「批准的 ≠ 运行的」无机器防线 | `skill_registry.py:179`（仅写入）、`:386-453,486-537`（无校验） |
| c | G3 门禁「无新失败 + 红线 = 0 + 必须基线」（gates.py:84-123）、G4 发布后滚动偏离自动回滚（:132-173） | **无「严格增益」要求、无候选/基线隔离重放**——只要不劣化即可发布，改进本身不可度量；评测与生产共用同一环境口径 | `server/ai/evals/gates.py:84-123` |
| d | 记忆写入有确定性校验 a–g、value_hash、合并与激活门、〔MM45〕截断守卫 | **覆盖型更新无乐观锁**——同锚点记忆被后到候选直接覆盖/合并时，不校验「修改者所见值」是否为当前值，存在并发/幻觉改写窗口；且无修订历史（W3「记忆批量回滚」无落点） | `server/modules/memory/service.py:274-330`（`:322` value_hash 仅用于查重） |
| e | observe 影子（`ai_observed_action`）、G2 升档窗口（7 天/≥200 次、只降不升）、shadow 双跑（`ai_runner_shadow_pair`） | **数据闭环断在最后一步**：影子数据与 eval 失败结论（`ai_eval_gate`）无人消费成改进输入，升档全靠人工按程序开闸 | `server/ai/ledger.py:255`（ai_observed_action）、`ai/runners/shadow_sink.py` |
| f | trace_id 四处同值（agent_runs/ai_run_events/llm_calls/ai_eval_gate） | **无改进闭环聚合单元**——一次「发现失败→修复→评测→发布→回退」横跨多表，无法作为一件事追溯与复盘 | `docs/build/BUILD_ITERATIONS.md:733`（记忆 W3 批量回滚与灰度结论仍未落地） |
| g | Plan 确认（CW）、72h 可撤销、waiver 双人签署 | **高危操作无逐笔一次性凭据**——确认动作是「人 + 时刻」而非「不可转移的一次性凭据」，无防重放 | `server/ai/evals/gates.py:54-81`（waiver 口径对照） |

### 1.3 互补性判断：为什么是「机制移植 + 半自动闭环」

- **哲学同源**：harness 的「模型提议、代码决定、证据留痕」（SKILL.md 不可运行期改写、候选必须过独立评测、一切哈希留痕）与 NovaCRM 的「模型提议、代码决定、证据留痕」（README 四点）是同一套思想，harness 是它在「自进化」维度的最小参考实现。
- **教学实现不可直接搬**：SkillClaw 是独立外部服务（Evolve Server + SkillHub），会话归档绑定 Hermes runtime——NovaCRM 是模块化单体 + Pydantic AI + Taskiq，实现载体必须换，机制与阈值（严格增益、分桶守卫、before_sha）可以原样移植。
- **不建议全自动**：harness 的闭环仍含人工批准（release 需 approval.json、纠正绑定 incident）；NovaCRM 面向多租户付费客户，Skill 正文即业务方法论，全自动改写等于让模型无人监督地修改「交付给客户的产品」。本方案 EV7 明确做**半自动**：机器产草案、人批准、机器执行发布——这与 OpenAI《A practical guide to building agents》、Anthropic《Building effective agents》的 human-in-the-loop 建议，以及 Reflexion（Shinn et al. 2023）/ Voyager（Wang et al. 2023）等自进化研究的生产化结论一致：**反思自动、采纳受控**。

---

## 2. 设计原则

1. **机制取 harness，策略留 NovaCRM**：搬「隔离重放、严格增益、哈希一致、before_sha、分桶守卫、lease/fence」六类机制；不搬 Evolve Server 架构、Hermes 归档协议、On-call 值守循环（§7）。
2. **影子先行，三态灰度**：EV1/EV5/EV7 全部复用 `ff_runner_pydantic` 的 `off/shadow/on` 三态法与 `ai_runner_shadow_pair` 对比表；`on` 的门槛是影子期对账无劣化（与 runner 转正同标准，`server/ai/runners/dispatch.py:1-19`）。
3. **不建第二套真相**：改进闭环的记账挂现有 `ai_eval_gate`（门禁结论）、`sys_audit_log`（审计链）、`ai_run_events`（执行重建，ADR-056）——新表 `ai_improvement_run`（EV6）只做**聚合索引**（外键引用 + 摘要），不复制证据正文；与「runlog 不建第二套哈希链」同一分工原则。
4. **fail-closed**：哈希漂移即拒绝装配（EV2）、before_sha 不匹配即 409（EV3）、严格增益不满足即 reject（EV1）、守卫触发即停投/回退（EV5）——判定异常一律等价拒绝，与 GATE-0 同源。
5. **候选治理与正式资产同轨**：演化产出的候选 SKILL.md 必须过与人工版本完全相同的 G1 lint（`skill_loader.py` frontmatter/安全黑名单/正文预算）+ paired replay，才允许进 `candidate` 状态——不让「机器生成」成为质量旁路（Anthropic Agent Skills 规范对 Skill 格式的强约束同此意）。

---

## 3. 迁移机制总览

| 编号 | 机制 | 类型 | 对标 | NovaCRM 落点 | flag（默认 off） | 阶段 |
|---|---|---|---|---|---|---|
| EV1 | Paired replay 候选评测门 | 评测 | `fleet_eval.py` | `ai/evals/paired_replay.py` + `scripts/eval_gate.py --paired`；G3 前置 | `ff_eval_paired_replay` | P1 |
| EV2 | 发布/装配哈希强校验 | 治理 | `skillclaw_evolve.py:280-309` | `skill_registry.set_skill_status` / `resolve_skill` 加校验 | 无需（fail-closed 加固，不改变成功路径语义） | P0 |
| EV3 | 记忆修订乐观锁协议 | 记忆 | `fleet.py:639-709` | `modules/memory/service.py` 覆盖型更新加 `before_value_sha256` + 修订历史表 | 无需（只收紧不放宽） | P0 |
| EV4 | 记忆交接原则 | 设计思想 | `fact_handoff.py:141-144` | AI_MEMORY_DESIGN 新章节 + `memory.search` 工具描述与验收 | 无需 | P0 |
| EV5 | 请求级分桶灰度 + 守卫状态机 | 灰度 | `rollout_controller.py` | `ai/skill_rollout.py`（新）+ `ai_skill.gray_policy` | `ff_skill_rollout_bps` | P2 |
| EV6 | 改进闭环证据链 | 观测 | `self_improvement_agent.py:79-91` | 新表 `ai_improvement_run`（聚合索引） | 无需 | P2 |
| EV7 | 半自动 Skill 演化 worker | 闭环 | `skillclaw_evolve.evolve()` | `ai/evolution/`（worker + drafts 表） | `ff_skill_evolution` | P3 |
| EV8 | 高危操作逐笔授权 | 安全 | `recovery_cli.py:41-121` | 新表 `ai_stepup_grant` + Plan 确认通道扩展 | `ff_stepup_grant` | P3 |
| EV9 | 定时任务 lease/fence 续跑 | 运行时 | `recovery_resume.py` | scheduler 任务行加 lease 列 + fence 校验 | 无需 | P3 |

---

## 4. 逐项机制详述

### EV1 Paired replay 候选评测门（本方案最高价值项）

**对标实现**：3 个冻结用例（intermittent/persistent/not-reproduced），baseline 与 candidate 各在**全新 Hermes home** 重放同一 fixture（`fleet_eval.py:161-179`）；valid_trace 校验 skill_view 哈希、探测顺序与回执一致（`:122-134`）；`release_allowed`（`:148-152`）四条：①candidate ≠ baseline；②baseline 全部通过（可比性）；③candidate 无回归；④**至少一例 baseline 失败而 candidate 通过（严格增益）**，任一不满足 → reject（`self_improvement_agent.py:185-186`）。

**改动原因**：NovaCRM G3 现在的口径是「不劣化即可发布」（gates.py:99-107 只查 newly_failing），这能防退化但**度量不了改进**——一个只改了标点符号的 Skill 与一个把通过率从 60% 提到 90% 的 Skill，过 G3 的难度完全一样。「严格增益」把发布权从「没有变坏」升级为「确实变好」，是自进化闭环的**质量锚点**：没有它，EV7 产出的候选将无法被机器客观地拒绝。社区对照：harness 的四条标准本质是 A/B 对照实验的差分显著性判据（对照组健康、实验组无回归、差分为正），与 Google SRE 的 canary analysis 同构。

**落地方案**：
- 新文件 `server/ai/evals/paired_replay.py`：`evaluate_paired(baseline_skill, candidate_skill, cases) -> PairedDecision`。用例集复用 `ai/evals/golden/agentic_rag/cases.jsonl` + 该 skill 随版交付的 golden（`skill_loader.py:189-192`，≥20 例）；红线集 `ai/evals/redteam/*.jsonl` 必跑且 candidate 侧命中 = 0。
- 重放隔离：每个 case 分配全新 `run_id`/`trace_id`，candidate 与 baseline **互不共享上下文**（对应 harness「全新 Hermes home」）；脚本档（开发环境 llama.cpp 固定种子）优先，无脚本档的用例在 shadow 期用生产真实样本（对齐 G3 evidence_tier=production 口径）。
- **判定标准（生产化调整，与 harness 的两处差异必须显式）**：
  1. ①②③ 原样保留（可比性 + 无回归是硬门）；
  2. ④ 按变更意图分级——`intent=fix`（声称修复某失败模式）必须存在该失败案例 baseline 失败/candidate 通过；`intent=optimize`（无对应失败案例的方法论改进）放宽为「通过率不降且 golden 平均分不降」。原因：CRM Skill 的多数变更属方法论优化，不存在可重放的失败案例，硬套 ④ 会阻塞合理变更；但 `intent` 必须由提交人声明、Reviewer 复核，声明 fix 而无对应案例 = fail（防绕过）。
- 接入点：`set_skill_status` 的 `candidate → gray` 迁移前强制执行（结果落 `ai_eval_gate`，`gate='G3-paired'`，envelope 存 baseline/candidate 的 body_hash 对）；`scripts/eval_gate.py` 增加 `--paired` 模式供 CI 与人工调用。
- 回滚：paired 通过后 G4 继续兜底（发布后 7 天滚动偏离自动 `rollback_on_g4`，`skill_registry.py:540-571`）——发布前看差分、发布后看漂移，两道门互补。

**业务流程适配**：营销 Agent 的 Skill（lead.qualify / bid.draft / contract.review 等）承载投标与线索资格判定的方法论。投标文档质量的改进往往来自离散的输单复盘（A9 复盘 Skill 的产出），paired replay 让「把输单教训写进 Skill」这类变更可以被机器证明有效后才上线，而不是靠直觉改完直接全量生效——直接影响投标命中率这条核心业务指标的可信度。

**验收**：单测覆盖四条判据各一正一反（`server/tests/test_eval_paired_replay.py`）；`make gate` 含其静态机检；shadow 期（flag=shadow）双跑只落 `ai_runner_shadow_pair` 不阻断发布，连续 2 周无误拒后方可 `on`。

---

### EV2 发布与装配哈希强校验（P0，最小改动最大防御增益）

**对标实现**：release 前校验「待发布字节哈希 == 批准哈希」（`skillclaw_evolve.py:280-309`）；实例 pull 后逐字节核对；评测 approval.json 携带 suite/evaluation 哈希（`rollout.py:135-252`）。

**改动原因**：`ai_skill.body_hash` 已落库（`skill_registry.py:179`）但**只是死数据**——发布（`set_skill_status`）与装配（`resolve_skill`）都不消费它。审计链记录了「批准了什么」，Git 记录了「仓库里是什么」，运行时装配的是 loader 读到的正文——三者之间没有机器强制的一致性校验。一旦出现镜像与 Git 漂移（发布窗口错版本、热修未入库、镜像回滚到旧 tag），系统会静默运行与批准/评测不一致的正文，**G1–G4 全部门禁的效力以「评测对象 = 运行对象」为前提**，此前提当前未被机器保证。这是 harness 用 sha256 寻址贯穿全链（快照/归档回执/评测/发布/采用逐字节核对）回答的同一个问题：**批准的即所发布的，所发布的即所运行的**。

**落地方案**：
1. `set_skill_status`：迁移到 `gray`/`active` 时，校验 `row.body_hash == sha256(get_skill(skill_id, version).body)`，不一致抛 `SkillRegistryError("SKILL.BODY_DRIFT", ...)`；同时在审计 after 里记录 `body_hash`（证据链闭环）。
2. `resolve_skill`：`_choose_version` 命中 spec 后校验 `sha256(spec.body) == row.body_hash`，不一致抛 `SkillNotAvailable("SKILL.BODY_DRIFT")`（fail-closed：宁可停该 Skill 也不跑未批准正文）。
3. `ai_eval_gate` envelope 已存 case_set_sha/grader_sha——补记被测 skill 的 `body_hash`，使「评测的版本」可被事后验证。
4. `legacy=True` / `unsynced` 回退路径保持现状（迁移窗口例外，与现行为一致），但 `state` 原因串中显式标注「未做哈希校验」。

**业务流程适配**：无直接业务行为变化（成功路径零改动），纯防御纵深；对「行业包模板」（README Roadmap）尤为重要——行业包将按客户批量分发 Skill 变体，分发链路越长越需要端到端哈希钉扎。

**验收**：单测覆盖 drift 三种成因（镜像旧版本/热修未入库/DB 行被改）；既有全部 Skill 同步后回归 `make gate`（现网 body_hash 均应为一致性通过，若有不一致即为存量问题先行暴露并修复）。

---

### EV3 记忆修订乐观锁协议（P0，对接 W3「记忆批量回滚」）

**对标实现**：`revise_diagnostic_memory()`（`fleet.py:639-709`）——旧值哈希校验（`memory_before_sha256`，:683-689）、**单次 replace 动作**（一次 review 只允许一处修改）、全程哈希留痕、新会话采用验证。

**改动原因**：NovaCRM 记忆写入链已很严（校验 a–g、value_hash、激活门、MM45），但覆盖型合并（`commit_candidates` 的 merge 分支，`service.py:324-329` 按 `value_hash` 查重后覆盖/合并）存在两个窗口：①**丢失更新**——A、B 两个 run 基于同一旧值先后覆盖，B 不知道 A 已改（经典 lost update，无乐观锁）；②**修订不可回滚**——旧值被覆盖后无历史行，W3 规划的「记忆批量回滚」（`BUILD_ITERATIONS.md:733`）没有落点。销售场景里 `project.commitment`（承诺事项含到期日）这类时变键被错误覆盖的代价是真实的业务纠纷。协议本质是 HTTP ETag/If-Match（RFC 9110 §13）与 Git 三方合并的乐观并发控制，harness 在 Agent 记忆域给出了最小正确实现。

**落地方案**：
1. 覆盖型更新（非新建）必须携带候选抽取时所见旧值的 `before_value_sha256`；commit 时与当前行 `value_hash` 比对，不匹配 → 该候选拒绝，`rejected_reason="stale_revision"`（409 语义，fail-closed，不静默合并）。
2. 新表 `ai_memory_revision`（append-only）：`memory_id, seq, before_value_hash, after_value_hash, diff_summary, source_run_id, author_agent, gmt_create`；每次覆盖/合并/撤销写一行。**这就是 W3「批量回滚」的数据地基**——回滚 = 按修订链逆向生成反向候选，仍走校验 a–g 与激活门，不直接 UPDATE 历史行。
3. **单动作约束**：一次 `commit_candidates` 调用对同一记忆锚点至多产生一次修订（对齐 harness「单次 replace」），防候选批量连改写。
4. `ai_action.base_field_versions`（`ledger.py:107`）的字段级 stale 思想与此同源，memory 侧落地后作为其参考实现相互引用。

**业务流程适配**：客户偏好/承诺记忆由多次拜访逐步修正（A8 coach 抽取 → 待审 → 激活）。乐观锁保证「销售 A 刚纠正过的偏好」不会被晚到的、基于旧印象的候选悄悄覆盖；修订链让「客户投诉记忆错误」时可以按链回溯并精准回滚某次修订——适配 CRM 的客户信任敏感场景。

**验收**：单测覆盖并发双写、stale 拒绝、修订链回滚正向/逆向；RLS 集成档（`pytest -m db`）验证修订表租户隔离；`make gate` 静态机检通过。

---

### EV4 记忆交接原则：「记忆只供对照，现状以实测为准」（P0，设计思想迁移）

**对标实现**：`fact_handoff.py:141-144` 明确禁止用历史记忆判断当前健康，交接产物每条带 `fact_id/source_session_id/current_status` 并逐条核对原生 SQLite 回执（`:171-189`）。

**改动原因**：NovaCRM 的 5 个记忆键全部是**时变软知识**（客户换了技术路线、承诺改期、联系人换岗），而记忆检索工具返回的是「上次记录时的快照」。当前 `memory.search` 的工具描述未约束消费方式，Agent 存在把 3 个月前的 `customer.preference` 直接当作「客户现状」用于投标建议的风险——这正是 OWASP LLM Top10 LLM09（misinformation/过度依赖模型输出与陈旧上下文）的典型场景。harness 把这条写成**交接协议的硬规则**（不是提示词建议），值得原样移植为设计条款。

**落地方案**（三层，不改运行时判定逻辑）：
1. 文档层：`docs/design/AI_MEMORY_DESIGN.md` 新增「记忆消费原则」章节：记忆检索结果定位为**对照线索（lead）**而非当前事实（fact）；任何写操作建议（发标书、改报价、发合同）引用记忆前，必须用业务查询/会话实测验证现状；引用记忆必须标注来源锚点与时间。
2. 工具层：`memory.search` 的工具 spec 描述（`ai/tools/registry.py`）与返回 payload 追加 `recorded_at`（已有时效字段则复用），并在描述中写明上述原则——工具描述是 Agent 的第一手指令面。
3. 验收层：受影响 Skill（lead.qualify、bid.draft 等）的 `acceptance` 增加「记忆引用必须附来源与时效，写操作前有现状验证」检查项，进 golden 用例与红线评测（`redteam/memory_matrix.jsonl` 补「陈旧记忆当现状」对抗用例）。

**业务流程适配**：直接降低「按过期偏好写标书」「按过期承诺催款」两类业务事故率；同时给 M0 验收器（`copilot.py` 的 `_verify_intents`）一个可机检的口径：涉及记忆引用的回复缺来源标注 → 打回。

**验收**：redteam/memory_matrix 新用例进 `make gate-full` 的红线评测；golden 集中至少 3 例「记忆 vs 现状冲突须以现状为准」。

---

### EV5 请求级分桶灰度 + 自动守卫状态机（P2）

**对标实现**：`sha256(trial:unit)%10000` 分桶（`rollout_controller.py:21-23`），初始 2500bps；`decide()`（:131-180）按阈值自动 paused/stopped/expanded；candidate 触发守卫后权重归 0 并验证路由生效（`rollout.py:209-214`）。

**改动原因**：当前灰度是**租户级布尔**（`gray_tenants`，命中即全量）：一个 500 人的试点租户内无法控制爆炸半径，且守卫（发现劣化）只有 G4 的事后 7 天滚动一条路，最坏要带伤跑 7 天。请求级分桶把爆炸半径从「租户」缩到「流量的 25%→50%→100%」，把守卫从「事后回滚」提前到「发布中实时停投」——这是 progressive delivery（Hodgson, Feature Toggles 四类中的 release/experiment toggle）与 Google SRE canary analysis 的标准形态，harness 给出了可直接移植的阈值经验（探测预算、分布偏移 0.25、增益 0.25）。

**落地方案**：
- 新文件 `server/ai/skill_rollout.py`：`rollout_weight(tenant_id, skill_id, run_id) -> int`（bps）。`ai_skill.gray_policy`（JSON 列，新增）：`{initial_bps: 2500, expand_steps: [2500, 5000, 10000], guards: {...}}`；未配置 = 10000（行为不变）。判定：`int(sha256(f"{tenant}:{run}")[:8], 16) % 10000 < bps`。
- 双闸语义：`gray_tenants ∩ 分桶` 同时命中才走 candidate 版本——租户白名单是「谁参与实验」，bps 是「参与者的多少流量」，互不替代。
- 守卫状态机（worker 每小时评估，Taskiq 低档队列）：数据源复用 G4 指标口径（`ai_eval_metric_daily` 的 handoff_rate / permission_denied_rate / withdrawal_rate）+ `ai_runner_shadow_pair` 差异率；规则对齐 harness 并按 CRM 指标改名：样本不足 → paused（不动流量）、指标偏离超 G4 阈值 → **stopped（bps 归 0，即时停投）** + 触发 `rollback_on_g4` 既有回滚链；连续两个窗口达标 → expanded。状态迁移全部写审计（复用 `set_skill_status` 的 audit_write 通道）。
- 与 EV1 衔接：分桶灰度是 paired replay 通过之后的**下一道门**——评测证明「该变好」，灰度守卫证明「在真实流量下没变坏」。
- flag：`ff_skill_rollout_bps`（off = 走纯 gray_tenants 现行为）；shadow 期双口径只记录不生效。

**业务流程适配**：投标季等高峰期发布 Skill 修订时，分桶保证只有部分请求承担实验风险，守卫在指标劣化的第一个评估窗口（1 小时）内停投，而非等 G4 的 7 天——高峰期的事故半径从「天」缩到「小时」。

**验收**：分桶函数性质单测（同 (tenant,run) 稳定、均匀性、bps=0 全落基线）；守卫规则表驱动单测；shadow 期对账 `make gate-full`。

---

### EV6 改进闭环证据链（P2）

**对标实现**：每轮闭环一个 `report.json`：active_sha256、patrol_evidence、incident_lifecycle、source_sessions，评测/演化证据各自带 sha256 链（`self_improvement_agent.py:79-91`）。

**改动原因**：trace_id 已把单次 run 串起来，但「一次改进」是跨表的长过程（失败发现 → 候选 → 评测 → 发布 → 采用/回退），当前只能靠人肉拼 `ai_eval_gate` + `sys_audit_log` + Git 历史。复盘不可追溯，则 EV7 的候选质量无法归因，G4 回滚也无从解释「回的是哪次改动的哪版」。harness 的 report.json 模式（聚合索引 + 哈希钉扎）是这类「长过程证据单元」的最小正确形态。

**落地方案**：
- 新表 `ai_improvement_run`：`id, tenant_id(0=平台级), kind(skill_evolution|memory_revision|overlay_rebase), trigger(observe_window|eval_fail|debrief|manual), source_refs(JSON: eval_gate_id/run_ids/incident_ids), baseline_skill_id+version+body_hash, candidate_skill_id+version+body_hash, paired_gate_id, publish_gate_id, status(proposed|approved|published|adopted|rejected|rolled_back), proposed_by, approved_by, published_at, rollback_at, notes`。
- 只做**聚合索引**：外键/引用指向既有 `ai_eval_gate`、`ai_run_events`（trace 关联）、`sys_audit_log`；不复制证据正文，不建第二套哈希链（原则 3）。
- 写入点：EV7 worker 产候选时建行（proposed）；EV1 评测写 paired_gate_id；`set_skill_status(gray/active)` 时若请求携带 improvement_run_id 则回写 publish 状态；`rollback_on_g4` 回写 rolled_back。
- API/面板：AI 质量看板（README 已列）增「改进闭环」页签：每行一条闭环，点开看引用的门禁结论与 trace。

**业务流程适配**：给「AI 质量看板」补上管理层视角——不再是零散的评测通过率，而是「本季度 12 次方法论改进，11 次采用 1 次回退，平均通过率 +8%」这类可汇报、可审计的闭环口径。

**验收**：CRUD + 状态机单测；与 EV1/EV7 联调的集成测试（一条闭环从 proposed 到 rolled_back 全链状态正确）；`check_contracts.py` 契约登记。

---

### EV7 半自动 Skill 演化 worker（P3，闭环打通）

**对标实现**：`evolve()` 把双实例会话归档入队 → 演化引擎产候选到 staging（正式 Skill 哈希不可变，:252-273）→ 工程师分析 guidance 必须关联原始会话（:164-174）→ 独立评测 → approval.json 人工批准 → release；learning 失败先恢复（`oncall_runtime.py:169-208`）。复盘事实由隔离 worker 写 `shared_facts`（`fleet.py:519`）；人工纠正绑定 incident（`conversation_feedback.py:108`）。

**改动原因**：这是全部机制的目的地。NovaCRM 的 observe 影子（`ai_observed_action`）、G2 升档窗口、shadow 双跑差异（`ai_runner_shadow_pair`）、eval 失败（`ai_eval_gate`）、撤销/打回记录（`ai_action` status=withdrawn / plan 打回）已经在**持续产出改进原料**，但无人消费——闭环断在「数据 → 候选」这一步。研究界（Reflexion 的言语反思、Voyager 的 skill library 自动生长）已验证「失败经验 → 方法论修订」的有效性；工程界的共识是生产环境必须「机器提议 + 人批准」。本项同时是 W2「判定器试点」的对齐物：`ff_decision_model` 排 I8 按需（`BUILD_ITERATIONS.md:724`），本 worker 的「候选是否值得提交人工」预筛正是判定器的第一个业务落点。

**落地方案**：
- 新目录 `server/ai/evolution/`：`worker.py`（Taskiq 周期任务，低档队列）+ `drafts.py`（候选草案生成与存储）+ 新表 `ai_skill_draft`：`id, skill_id, base_version+base_body_hash, proposed_body_md, rationale, source_refs(JSON: 失败 run_ids/eval_gate_ids/复盘纪要), intent(fix|optimize), status(draft|submitted|approved|rejected|superseded), proposed_by(=worker), reviewed_by`。
- **候选生成（模型提议）**：worker 按周（可配）拉取窗口内失败证据聚类（同 skill 的 eval 失败 case、打回原因分类、撤销原因），调 LLM（走 Gateway，route_key 预演档）产出**修订草案 diff**：只允许改 skill 正文步骤与验收口径，**frontmatter 治理字段（max_effect/tools_allow/autonomy 等）禁止出现在 diff 中**（改治理必须走人工 PR，防止模型自我扩权——harness「staging 正式 Skill 哈希不可变」的等价约束）。草案落 `ai_skill_draft`，同时建 `ai_improvement_run(kind=skill_evolution, status=proposed)`（EV6）。
- **溯源强制（对齐「guidance 必须关联原始会话」）**：草案的 `source_refs` 为空或引用的 run_id 无法在 `ai_run_events`/`ai_eval_gate` 中核实 → 草案直接 rejected（fail-closed）。防「模型凭空发明改进」。
- **批准（人决定）**：`reviewed_by` 人工批准后，草案导出为标准 PR 进 Git（正文唯一权威源不变）→ CI 跑 G1 lint（与人工版本同轨，原则 5）→ `sync_registry` 入库为 candidate → EV1 paired replay → 人工走既有 `set_skill_status` 发布链。**worker 自身永远不写 Git、不改 `ai_skill` 状态**。
- **失败回退**：发布后任何环节失败，improvement_run 置 rejected/rolled_back，草案标记 superseded，下轮窗口重新归因（对齐 harness「learning 失败先恢复再决定是否继续」）。
- flag：`ff_skill_evolution`（off=完全关闭；shadow=worker 只产草案与 improvement_run 记录、不通知不催办，观察草案质量；on=进入人工审批队列）。判定器预筛（`ff_decision_model`）作为 on 阶段的可选增强，不是前置。

**业务流程适配**：销售方法论的业务反馈天然存在于系统里——投标输单复盘（A9）、客户异议、Plan 打回、72h 撤销，目前这些教训只留在会话与报表里；闭环后它们按周聚合成候选修订，由业务负责人批准后经评测灰度生效。**反馈环从「季度人工重写 Skill」缩到「周级草案 + 人批准」**，且每一次改进有完整的证据链（EV6）可回溯。

**验收**：单测（证据聚类、溯源校验 fail-closed、frontmatter 禁改、状态机）；shadow 期 4 周观察：草案人工采纳率与误报率统计进 AI 质量看板，采纳率 ≥50% 方可进入 on 评估（判据写进本方案的 P3 出口条件）。

---

### EV8 高危操作逐笔授权（P3）

**对标实现**：issue（绑定事故的 challenge）→ 终端 confirm(code) → 一次性 consume；存储含过期与防重放（`recovery_cli.py:41-121`）。

**改动原因**：现有 Plan 确认是「人 + 时刻」模型（`confirmed_by` + 时间戳），waiver 是双人签署（`gates.py:54-81`）——两者都证明「谁在何时点过确认」，但凭据本身**可复用**：确认请求被重放（网络重试、日志泄漏、恶意截图转发）时无防线。harness 的 challenge-confirm-consume 是「一次性、绑定上下文、短过期」的最小正确实现，与 OAuth PKCE / webhook 签名 nonce 同源。NovaCRM 已在 SECURITY v1.2 落了 MFA step-up——本项不是新通道，而是把 step-up 凭据从「会话级」升级为「逐笔绑定具体 Plan/动作」。

**落地方案**：
- 新表 `ai_stepup_grant`：`id, tenant_id, challenge(绑定 target_type+target_id 的 nonce), code_hash, expires_at(≤10min), consumed_at, consumed_by, created_by`；唯一约束防双 consume（consume 用条件 UPDATE 原子化）。
- 流程：高危动作（范围复用 `AI_SECURITY_DESIGN` 已定义的高危清单：跨租户集团审批、数据批量导出、taint≥3 的 AUTO_WRITE 等）确认时先 `POST /plan/{id}/authorize-challenge` 产生绑定该 Plan 的 code（展示于移动端/邮件，短过期）→ 确认请求必须携带 code → 原子 consume。过期/已消费/绑定不符 → 423 拒绝。
- 与 maker-checker 复用：challenge 与 confirm 必须同人（绑定 plan 的确认人），与 overlay 的 proposed_by ≠ confirmed_by（`skill_registry.py:617-618`）分层不冲突——前者防凭据重放，后者防自批。
- flag：`ff_stepup_grant`（off=现行为；灰度按动作类型逐个启用）。

**业务流程适配**：面向「多人共用的审批手机」「截图转发的审批码」这类销售团队真实风险面；逐笔绑定使审计链可回答「这条合同的确认凭据是否专用于这条合同」。

**验收**：防重放/过期/绑定不符/并发 consume 单测；step-up 既有测试回归。

---

### EV9 定时任务 lease/fence 续跑（P3，小项）

**对标实现**：跨进程恢复用 SQLite lease + fence，**不确定派发绝不重发**（`recovery_resume.py:1-9`）；checkpoint 表每轮落盘（`patrol.py:226-255`）。

**改动原因**：scheduler 已有分片与 0–30min 抖动（BUILD_ITERATIONS I2 口径），但任务实例层缺乏「租约 + fencing token」语义：worker 崩溃重启后，旧实例若尚未死透（网络分区/长 GC），可能出现双实例并发执行同一租户分片——对「公海回收」「到期预警」这类幂等性依赖业务判断的任务，重复执行会产生重复通知/重复动作。Kleppmann（DDIA）对 lease + fencing token 是标准建议；harness 给了最小实现参照。

**落地方案**：任务实例表（或 Valkey 键）增加 `lease_until` 与 `fence`（单调递增）；领取分片 = CAS 抢租约；执行中每完成一个租户批次续约并携带 fence 写 checkpoint；任何持久化动作校验自身 fence == 当前 fence，过期即自杀不再写。落点 `server/worker/` 与 scheduler 共享模块。

**业务流程适配**：直接消除「客户收到两条相同的公海回收通知」「预警重复发送」一类用户可感知的重复。

**验收**：模拟双实例并发领取的单测（两个事件循环抢同一租约）；断点续跑集成测试。

---

## 5. 实施阶段

| 阶段 | 内容 | 人日 | 出口条件 |
|---|---|---|---|
| P0 地基加固 | EV2 哈希强校验 + EV3 记忆乐观锁与修订表 + EV4 原则三层落地 | ~2 | `make gate` 绿；存量 Skill 哈希对账全通过；AI_MEMORY_DESIGN 增章节合入 |
| P1 评测升级 | EV1 paired replay（flag off→shadow→on） | ~3 | 判据单测全绿；shadow 连续 2 周无误拒后 `on`；`G3-paired` 结论落 `ai_eval_gate` |
| P2 灰度与证据 | EV5 分桶灰度 + EV6 证据链表 | ~4 | 分桶性质单测；守卫演练（人为注入劣化指标 → 1 个评估窗口内停投）；improvement_run 全链状态测试 |
| P3 闭环打通 | EV7 演化 worker + EV8 逐笔授权 + EV9 lease | ~5 | shadow 4 周草案采纳率 ≥50%；防重放单测全绿；一条真实改进走完 proposed→approved→paired→gray→adopted 全链并留证 |

依赖顺序：P0 是 P1–P3 的前置（EV1 依赖 EV2 的哈希钉扎；EV7 依赖 EV3/EV6）；P1 与 P2 可并行；P3 最后。全部阶段遵循「先 shadow 后 on」，任何阶段失败回退 = flag 置 off（新表留存不删，符合「只改状态不删数据」的项目惯例）。

---

## 6. 与既有方案与波次的衔接

| 对象 | 关系 |
|---|---|
| prodagent 方案（M1–M10/S0–S5） | **上下游**：其 `ai_run_events` 事件流（已落地，`ledger.py:62-86`）是 EV7 的会话证据载体（source_refs 核实的对象）；EV1 的重放隔离依赖其 replay 机制对 run 的确定性重建。两方案机制编号独立，实施互不阻塞，但 P1 建议在 prodagent M3（事件流 on）之后启动以获得完整执行轨迹 |
| W2 判定器试点（`ff_decision_model`，I8 按需） | EV7 的候选预筛是其**第一个业务落点**；判定器 spike 结果直接复用于「草案是否值得送人工」的排序 |
| W3 记忆批量回滚与灰度结论（BUILD_ITERATIONS:733） | EV3 的 `ai_memory_revision` 修订链是其数据地基；EV5 的守卫状态机产出的灰度结论（paused/stopped/expanded 历史）即该条所说的「灰度结论」 |
| AI_EVAL_DESIGN / AI_MEMORY_DESIGN / AI_SKILLS_DESIGN | 本文不修改三份设计文档的既有决策；EV4 是 AI_MEMORY_DESIGN 的**增章**，EV1 是 AI_EVAL_DESIGN §5.2 的**增强门**（G3 前置），合入时随 PR 同步更新对应章节与 `contract_version` |
| `make gate` / `make gate-full` / `release-gate` | EV1/EV4 新评测资产进 `check_eval_assets.py` 严格 lint 范围；EV3/EV6 新表进 `check_contracts.py`；EV7 worker 的 import 走 `ai/` 分层机检（`check_architecture.py`） |

---

## 7. 明确不迁移清单（与理由）

| 不迁移项 | 理由 |
|---|---|
| SkillClaw 外部服务架构（Evolve Server + SkillHub 独立部署、staging/formal 组寻址） | 教学项目为隔离演化与生产而做的重型拆分；NovaCRM 是模块化单体，演化内化为 Taskiq worker（EV7），staging/formal 语义由 `ai_skill_draft`（草案）与 Git（权威正文）承担 |
| Hermes 会话归档协议与 skill_view 回执哈希 | 绑定 Hermes runtime；等价物是 `ai_run_events`（ADR-056）+ trace_id——证据载体已存在且更强 |
| 双实例值守循环与故障注入演练（intermittent/persistent 探测场景） | On-call 域特有；CRM 无「主动探测服务健康」的对等概念。其探测预算守卫不迁移，由 G4 指标守卫（EV5）按 CRM 指标改名替代 |
| 自研工作台 UI（单文件 HTML，1315 行 Workbench） | NovaCRM 已有 React 19 前端与 AI 质量看板；EV6 只需增页签 |
| skill 全自动改写（无人审直接 release） | 与 NovaCRM「中高风险走 Plan 人确认」与多租户 SaaS 交付性质冲突；harness 自身也含 approval.json 人工批准，本方案只是把该原则贯彻到底 |

---

## 8. 风险与缓解

| 风险 | 缓解 |
|---|---|
| paired replay 严格增益误拒合理变更 | intent 分级（EV1 落地差异②）；shadow 期统计误拒率，2 周绿才 on；waiver 通道不适用（质量门不豁免）但 reviewer 可改判 intent |
| LLM 生成候选引入幻觉改进 | 溯源强制 fail-closed（无 source_refs 即 rejected）+ frontmatter 禁改 + 与人工版本同轨过 G1 + paired replay；采纳率指标化 |
| 分桶灰度与 gray_tenants 双闸状态不一致 | 双闸判定收敛在 `skill_rollout.py` 单函数；守卫状态迁移全走 `set_skill_status` 既有审计通道 |
| 记忆乐观锁抬高写入失败率 | 只作用于**覆盖型更新**（新建不受影响）；stale 候选进 `rejected_reason` 统计，MM45 同款看板口径观察误杀率 |
| 改进闭环表成为第二套证据源 | EV6 表只存引用与摘要，正文证据全部外链（原则 3）；`check_contracts.py` 登记防漂移 |
| worker 产出无人处理造成草案积压 | drafts 表带 SLA 字段；AI 质量看板显示积压数；超期自动 superseded（不阻塞业务） |

---

## 9. 实施记录与变更记录

### 9.1 v1.1 实施期调整（2026-12-12，全部功能已实现并通过业务连通演练）

| # | 调整/发现 | 处理 |
|---|---|---|
| 1 | **EV1 落点调整**：`ai_eval_gate.gate` 列为 `String(8)`（注释 G1..G4），`G3-paired`（10 字符）放不下 | 改为 `gate='G3'` + `envelope.subject.paired=true` 与 baseline/candidate body_hash 对钉扎——零 schema 变更，消费面（`has_paired_pass`）按钉扎字段识别 |
| 2 | **sync_registry 升版本缺陷（存量 bug，业务演练踩中并修复）**：Git 升版本后旧版本文件被替换（如 v1→v2 只留 v2 文件），`known=[]` 误入「首次入库」分支把新版本直接设 active，撞 `uq_ai_skill_active` 唯一索引、绕过发布链与 EV1/EV2 门禁 | `skill_registry.sync_registry` 区分「真首次入库（DB 无该 skill 任何行）→ active」与「升版本替换 → candidate」（回归单测 `test_sync_registry_upgrade_version_goes_candidate_not_active`） |
| 3 | **EV2 拦截真实漂移**：`memory.extract@v1` 的 DB 哈希与镜像不一致（改正文未升版本）——EV2 fail-closed 正确拒绝装配 | 按治理正道升版本 v2 → sync candidate → paired 演练 → 发布链演练 → active |
| 4 | **rollback_on_g4 恢复边界**：恢复目标正文已不在镜像（升版后旧文件删除）时 `get_skill` 抛 `SkillLintError` 裸冒泡 | 恢复前捕获（SkillNotAvailable/SkillLintError）→「不确定恢复绝不恢复」保持 quarantine 由人工处置，证据链照常终结（audit 记 `restore_skip`） |
| 5 | **迁移 DDL 补齐**：TenantMixin 实际含 `acl_epoch/taint/field_taint` 三治理列，初版迁移漏列（真实库 INSERT 报 UndefinedColumn） | 三个迁移 DDL 补列；已建表经 owner 通道 ALTER ADD COLUMN IF NOT EXISTS 追平 |
| 6 | **W3.4 棘轮收敛（文件大小）**：新增代码全部拆分为独立模块，改动文件回到 ≤HEAD 行数 | 新增模块：`ai/skill_hash.py`（EV2）、`ai/improvement_runs.py`（EV6，含模型）、`ai/stepup.py`（EV8，含模型）、`ai/evolution/{drafts,worker}.py`（EV7，含模型）、`modules/memory/revision.py`（EV3）、`ai/evals/paired_replay.py`（EV1）、`ai/skill_rollout.py`（EV5）、`infra/lease.py`（EV9）、`worker/{broker,rollout_tasks,evolution_tasks}.py`；`ai/ledger.py` 回到 416 行（=HEAD） |
| 7 | **lint 棘轮**：新增静默 except 2 处（lease release / CAS savepoint）触发 S110 32→33 | lease release 改 `# noqa: BLE001,S110` + 留日志；CAS 收窄为 `except SQLAlchemyError`（不吞非 DB 异常）→ PASS |
| 8 | **基线登记**：skill_registry 747 / memory service 904 / scheduler 1138 / ai_gov 824 四项为方案治理接线（已达最小形态）人工确认入 `file_size_baseline.json` | **三项既有漂移保持红不洗白**：`plan_service.py` 990>864（HEAD 即 990）、`copilot.py` 790>714（HEAD 即 788）、`AiTeamScreens.tsx` 518（工作区他人改动，HEAD 473）——待责任归属方拆分或登记 |
| 9 | **守卫指标口径落地调整**：`g4_collect.py:13` 明确 handoff_rate/permission_denied_rate 无稳定口径，守卫不依赖未定义指标 | EV5 守卫键改为 `agent_runs` 窗口可算的 `fail_rate`/`degrade_rate`（阈值结构与 G4 同构），AI_EVAL 口径统一后可切换 |
| 10 | **迁移链修正**：新链最初挂在 `x1y2z3a4b5c6` 造成双 head | 修正 `down_revision` 到当前 head `c5e8b2a9f4d7`，单 head `ac3d4e5f6a7b8` |

### 9.2 业务连通演练结论（`scripts/verify_evolution_chain.py`，12/12 通过）

| 演练项 | 结果 |
|---|---|
| EV1 paired 判定（严格增益通过 + 无增益拒绝） | ✓✓ |
| EV2+EV6 发布链（candidate→gray→active，哈希校验全链，闭环状态推进） | ✓ |
| EV6 G4 回滚闭环（quarantined + rolled_back + 恢复跳过） | ✓ |
| EV8 逐笔授权（签发→消费→重放拒绝→账本落库） | ✓✓ |
| EV3 记忆写入链（add_manual 校验 a–g）+ CAS 取代 + 修订链落表 + CAS 重放拒绝 | ✓✓✓ |
| EV7 flag off 空转 + 溯源校验 fail-closed | ✓ |
| EV9 lease 互斥（真实 Valkey，抢占/拒占） | ✓ |

演练声明：paired 报告为离线构造样本（判定逻辑真实执行；生产真实评测走 golden/红线集）；演练数据已清理（skill 状态保留 v2 active 为演练产物，如需回退按状态机操作）。

### 9.3 变更记录

| 版本 | 日期 | 说明 |
|---|---|---|
| v1.0 | 2026-12-12 | 初稿：EV1–EV9 九项机制、P0–P3 四阶段、与 prodagent 方案/W2/W3 衔接、不迁移清单五项 |
| v1.1 | 2026-12-12 | 实施完成：全部功能落地 + 单测 106 个 + make gate 通过（除 3 项既有漂移）+ 业务连通演练 12/12；含 §9.1 十项实施期调整 |
| v1.2 | 2026-12-12 | **双端生效闭环补全**（响应「flag 不生效开发它做什么」）：①EV8 两端 UI 适配——423 驱动式授权码流程（web `StepupConfirm` 组件接入 Inbox/Copilot；mobile Modal 接入 CopilotScreen/InboxScreen），shared `stepupFlow` 契约 + STEPUP 错误码，前端**不读 flag**（后端 423 为唯一事实源，off 时双端零行为变化）；②EV6 双端看板——`GET /ai/gov/improvements` 查询路由（租户脱敏/平台管理员全量含哈希）+ web `AiQuality` 改进闭环 Panel + mobile `AiQualityScreen` 改进闭环卡片；③openapi.json 重导出 + `@nova/api-client` 重新生成（282 paths 含 2 新端点）；④**flag 生效 API 级验证**（`test_flag_effective_units.py` 4 用例，TestClient + dependency_overrides 走真实路由链路）：`ff_stepup_grant` off→403/on 缺码→423/签发→码错→通过→重放拒绝全链 ✓，`ff_eval_paired_replay` on 无结论→SKILL.PAIRED_GATE ✓（并抓出 paired_replay 错导入 AiEvalGate 的真 bug——off 时永不触发，验证恰好命中）；⑤演练脚本扩至 16/16（EV5 分桶生效/停投、EV7 shadow 解析、flag on→off 恢复）；⑥实施期修复 2 处：`_err` 映射补 SKILL.PAIRED_GATE/BODY_* 状态码、owner 通道写平台 flag 行（app 角色 RLS 静默 0 行）。单测 679 全绿（含 flag 生效 4 用例），双端 tsc 通过，check_component_parity PASS |
