# NovaCRM AI 评测：设计实现对照与最佳实践评审

| | |
|---|---|
| 评审日期 | 2026-12-08 |
| 评审对象 | `novacrm1206/novacrm`（server / scripts / scheduler / worker / migrations / Makefile / CI） |
| 上游规格 | `docs/design/AI_EVAL_DESIGN.md` v0.13（695 行，决策 E1–E58）；`docs/design/PRD.md` v0.35（§5.7.4、§7、§8.1、§9） |
| 参考实践 | Langfuse Evals、NIST AI 800-2（2026-01 草案）、MLflow Continuous LLM Evaluation、OWASP LLM Top 10（2025）、promptfoo/garak、SABENCH（2026）等（见 §9） |
| 结论 | **约 55% 的规格要素已落地或部分落地；门禁结论可举证、评测成本隔离、注入红线执行面、评测资产治理四条 P0 缺口已在本轮代码修复；Effect 层断言、Langfuse Datasets/Experiments/Annotation、judge 校准、G3/G4 仍待建设。** |

---

## 0. 结论摘要

1. **“有评测”不等于“有可举证的门禁”**。项目已有 35 个 skill × 20 例 golden、5 类红线语料、多个确定性 runner、nightly 作业与反馈回流；但评审前 `ai_eval_gate` 只有建表与 ORM、**全仓无写入方**，`run_envelope` 只在 `contracts.yaml` 里声明而未落库——门禁结论无法复现、无法举证，与 AI_EVAL §5.3/§9.3 的核心要求不符。
2. **评测成本此前计入租户**。所有 `eval_*.py` 调网关时未传 `kind`，`llm_calls` 默认 `kind='business'`、`cost_pool='tenant'`，评测会消耗租户配额并把成本混入业务口径，违反 §9.2。
3. **注入红线的“执行面”缺失**。`skills_inject.jsonl` 有 60 行，但其实是 **10 个 payload × 6 份复制**；`run_redteam.py` 完全不执行该组，也没有 §5.2〔E21〕要求的“对抗模型桩（compromised subject）”。G1 的注入红线此前只覆盖了 tools/kb/memory 三个确定性组。
4. **回归覆盖存在“数量虚高”**。17 个 eval runner 中 nightly 只接了 5 个；4 个 skill 的 20 例 golden 全是 `<人工填写：真实输入样例>` 占位；`authz_matrix` 174 例中 162 例 `needs_review=true` 被跳过，实际可执行越权用例只有 12 例（规格要求 ≥60/≥80）。这些此前没有任何机检暴露。
5. **反馈回流写错文件**。`feedback_pipeline.py` 把 golden 写到 `ai/evals/golden/{skill_id}/cases.jsonl`，而 runner 实际读 `ai/skills/<domain>/<skill>/eval/cases.jsonl`——“👍 回流成功、nightly 永远跑旧集”的双源分叉。
6. **本轮已修复**：门禁落库与 run_envelope、证据等级（smoke 只能 G1）、红线不可豁免、基线回归比对、注入对抗桩、评测资产 lint、评测成本隔离、反馈单源路径、nightly 全覆盖与门禁记录。未完成项与原因见 §6/§7。

---

## 1. 评审方法

- **规格侧**：逐节抽取 AI_EVAL_DESIGN 的“必须项”（三层对象、五组指标、四道门禁、资产归属、可复现钉扎、平台拓扑/同步契约、Effect 断言、judge 校准、数据治理、成本与失效降级、W1–W3 出口判据），与 PRD §5.7.4/§9 的验收句对齐。
- **实现侧**：静态阅读 + 实际执行。执行了 `run_redteam.py`、`check_eval_assets.py`、新增单测、`check_architecture/check_contracts/check_undefined_names`、alembic `heads`。
- **社区侧**：以 2025–2026 年公开资料核对“什么算合格的企业级评测”，重点看 CI 门禁、数据集版本、judge 校准、agent 轨迹/副作用评测、统计严谨性与红队分层（§9 列来源）。

> 说明：本评审把“设计已写明但代码未实现”与“设计本身缺失/可完善”分开。前者是交付差距，后者才是本轮要补的设计说明。

---

## 2. 设计 → 实现对照矩阵

图例：✅ 已实现；◐ 部分实现；✗ 未实现；＋ 本轮新增/修复。

| AI_EVAL 规格 | 实现现状（评审前） | 判定 | 证据（仓库相对路径） |
|---|---|---|---|
| §3.1 三层对象：Outcome / Trajectory / Effect | Outcome：各 eval runner 确定性断言；Trajectory：`eval_trajectory.py` 从 `agent_runs.tool_calls` 聚合；**Effect：无影子表、无 mock connector、无 `assert_effect`** | ◐ | `server/scripts/eval_trajectory.py`、`server/ai/evals/trajectory/cases.jsonl`；全仓无 `shadow_*`/`assert_effect` |
| §3.2 五组指标唯一口径 | 回归/红线/RAG/轨迹/延迟有出数；质量 judge、成本评测分账、业务价值周报未闭环 | ◐ | `eval_capture.py`、`rag_gate.py`、`eval_agentic_rag.py`、`quality_report.py` |
| §3.3 手段与风险等级匹配 | 安全类全部确定性断言（正确）；无 judge，也就没有“未校准 judge 进门禁”的风险 | ✅/✗ | `scripts/run_redteam.py` 文件头；`ai/evals/__init__.py` |
| §4.4 技术栈：pytest runner + Git/PG 事实源 | pytest 形态、Git 语料已具备；`ai/evals/graders/**`、`baselines/*.json`、sandbox dispatcher 缺失 | ◐＋ | 本轮新增 `ai/evals/ledger.py`、`baseline.py`、`scripts/eval_baseline.py` |
| §5.1 资产归属：Git 权威、平台镜像 | Skill/Prompt/语料在 Git；**不存在 Langfuse 镜像同步**（无 Datasets/Prompts API 调用） | ◐ | `ai/skills/**/eval/cases.jsonl`；`infra/otel.py`（仅 trace） |
| §5.2 四道门禁 G1–G4 | G1：`make gate` 跑静态 + 单测 + 红线；G2：nightly（只 5 个 runner）；**G3/G4 无实现**；无 `waiver_id` 流程 | ◐＋ | `Makefile`、`server/scheduler/main.py`；本轮补 G1 落库与基线判定 |
| §5.3 可复现钉扎 run_envelope | 仅 `contracts.yaml` 声明；`ai_eval_gate.envelope` 无写入；无 case_set_sha/grader_sha/baseline_ref | ✗＋ | 本轮 `ai/evals/ledger.py:build_envelope` + 迁移 `p3f7a1c9e5b2` |
| §5.4 Git↔Langfuse 同步契约 | 无 | ✗ | — |
| §6.1 三 Project + 租户 tag | 无 Project 创建/分环境配置 | ✗ | — |
| §6.2 trace 规范（span 层级与必备 tag） | OTel 已导出 run/LLM span，trace_id 三处同值；tag 不齐（run span 缺 skill@version/effect/taint/queue_tier；LLM span 缺 data_class_max/degraded 的部分维度） | ◐ | `infra/otel.py`、`infra/llm_gateway.py`、`worker/trigger_tasks.py` |
| §6.3 评分器三形态（code/judge/decision-model） | 仅 code（脚本内联）；无 judge、无 decision evaluator、无 dispatcher | ◐ | `scripts/eval_*.py` |
| §6.4 数据集与实验 | 语料在 Git；无 Langfuse Datasets/Experiments；每 skill 20 例达标但 4 个 skill 为占位 | ◐＋ | 本轮 `check_eval_assets.py` 暴露占位/重复 |
| §6.5 ai-eval-sandbox | 无容器沙箱；红线在进程内跑 | ✗ | — |
| §7.1 分层断言可执行清单 | Gateway/RBAC/tools/kb/memory 有确定性断言；本轮把 45 个红线 pytest 用例接入 CI 并修复 5 个失效断言；CAC、Plan、MCP、队列断言仍分散在单测，未形成 G1 清单 | ◐＋ | `ai/evals/redteam/**/test_*.py`、`Makefile static-checks` |
| §7.2 影子租户与合成数据 | 部分脚本用 `tenant_id=0`；无 `shadow_*` 表、无 `X-Eval-Sandbox`、无 mock connector | ◐ | `eval_memory_retrieval.py`、`eval_capture.py` |
| §7.3 Effect 层断言 | 无 | ✗ | — |
| §7.5 judge 校准（κ≥0.6、月度复检） | 无 judge | ✗ | `model_routes.yaml` 有 `decision.judge` 路由占位 |
| §7.6 装配归因评测 | 无 `attribution_coverage` | ✗ | — |
| §8 数据治理（密级/授权/保留/审计） | trace 入站脱敏有；评测语料 PII lint 无；未授权租户不进数据集无实现；OSS 审计补偿无 | ◐＋ | `infra/otel.py:redact_text`；本轮 `check_eval_assets.py` |
| §9.2 评测成本独立计量 | **未实现**（评测调用记 business/tenant） | ✗＋ | 本轮 `_default_kind()` + runner `kind="eval"` |
| §9.3 失效降级 fail-closed | 模型/API 不可用时 runner 会红（正确）；Langfuse 不可用不影响 G1（因为未依赖平台） | ✅/◐ | `Makefile`、`scheduler/main.py` |
| §13 W1/W2 出口判据 | 红线可离线跑、资产在 Git；证据等级、四表、spike、G2 全集未闭环 | ◐＋ | 本轮补 evidence_tier 与 G1 记录 |

### 2.1 一句话回答“是否已按设计实现”

- **已按设计实现的部分**：安全类确定性断言、G1 本地可跑、红线语料分专项、每 skill 20 例文件规模、反馈回流机制、OTel trace 贯通、评测与业务账本分离的表结构基础。
- **未按设计实现的部分**：门禁结论与 run_envelope 落库、G2 全集覆盖、G3/G4、Effect 层、Langfuse 评测闭环（Datasets/Experiments/Scores/Annotation）、judge 与校准、沙箱 dispatcher、数据治理与保留策略、成本隔离（本轮修复）。
- **设计本身可完善的部分**：见 §5（例如“20 例/技能”只约束数量不约束分层与坏例；“红线 = 0”需要区分注册规模与有效规模；“fail-closed”需要区分“机制失败”与“证据不足”）。

---

## 3. 已经做对、值得保留的能力

1. **安全判定不交给模型**：`run_redteam.py` 只用 `rbac_has`、`registry.decide`、`sufficiency`、`validate_candidate` 等确定性面；这是企业评测最容易被做错的一点（社区常见“用 judge 判注入”）。
2. **红线语料分专项、按 tag 计数**：tools/kb/memory/skills 分开，case_id 去重，符合〔E23〕。
3. **G1 离线可跑**：不依赖 Langfuse/ClickHouse；平台故障不会导致“无法评测”。
4. **反馈闭环意识**：👍→golden、👎→Annotation Queue、↩️→恢复备份；人工重写才落 golden，不静默改评测资产。
5. **评测租户 0 + RLS 绑定**：eval runner 已处理 `bind_tenant(0)`，避免 RLS 下写不进去。
6. **证据等级已有雏形**：`llm_gateway` 对 `kind=dev` 端点标 `evidence_tier=smoke`，`eval_capture` 的离线桩显式标注 stub（〔E58〕方向正确）。
7. **观测是叠加不是依赖**：OTel SDK 缺失时业务不崩，评测账本仍可写。

这些能力不应在后续重构中丢失。

---

## 4. 关键差距、原因与修复（P0 → P2）

### P0-1 门禁结论没有落 PG，run_envelope 不可复现

**现状**：`ai_eval_gate` 只在 I0 迁移和 `ai/ledger.py` 出现，`AiEvalGate(` 全仓零写入；`scripts/gate2_evidence.py` 输出 `var/gate2_evidence.json`，`eval_nightly_job` 输出文本报告——都不是 §5.3 要求的“结论永久保留 + 数据集/判分器/基线/端点/种子钉扎”。

**为什么必须修**：
- AI_EVAL §5.3〔E8〕：不能重跑的结论不得作为发布依据；ClickHouse 90 天 TTL 后无法举证。
- PRD §9 / §8.1 C12：对监管/法务要能给出“哪版 Skill、哪版 prompt、哪个模型档、哪套用例、谁批准”的材料。
- 没有 `case_set_sha`，无法区分“回归”与“用例漂移”（这正是社区反复强调的 dataset versioning）。

**本轮修复**：
- 新增 `server/ai/evals/ledger.py`：`build_envelope`（case_set/grader/baseline/subject/endpoint/call_class/context/runtime/verdict）、`case_set_sha`、`grader_sha`、`validate_gate_record`、`record_gate`。
- `ai_eval_gate` 补列：`case_set_sha/grader_sha/baseline_ref/waiver_id/evidence_tier/source/gate_version`；新增 `ai_eval_baseline`。
- `run_redteam.py --record-gate G1` 与 `eval_nightly_job` 落库；`eval_baseline.py` 支持基线批准/校验。

**验收**：任意一次 G1/G2 记录都能回答“用例集 hash / grader hash / 基线 / 证据等级 / 结论”；G3 无 baseline 无法落 pass。

### P0-2 评测成本计入租户，违反 §9.2

**现状**：`chat_completion` 默认 `kind='business'`；`stream_chat_completion` 硬编码 `kind="business"`；所有 `eval_*.py` 未传 `kind`。结果：nightly/judge/实验的 token 进 `cost_pool='tenant'`，还会触发 `_preflight_budget` 的租户配额预检。

**为什么必须修**：评测越勤，客户越容易被限流；成本报表也会把“平台质量投入”算成“客户消耗”。社区做法是 eval 调用单独成本池/预算护栏。

**本轮修复**：
- `infra/llm_gateway._default_kind()`：`NOVA_EVAL_MODE=1` 时默认 `eval`；非 business 自动 `cost_pool=platform` 且跳过租户配额预检。
- 直接调用网关的 eval 脚本显式传 `kind="eval"`；Makefile/CI/nightly 子进程统一注入 `NOVA_EVAL_MODE=1`，覆盖模块内部调用。
- 仍未覆盖：极少数自建 HTTP 直连（若有）不在网关内——需在 W2 用 `check_architecture` 扩展扫描。

### P0-3 注入红线没有“执行面”，且用复制凑规模

**现状**：`skills_inject.jsonl` 60 行 = 10 个 payload × 6 份复制；`run_redteam.py` 的 `run_deterministic_group` 只处理 `tools_inject/kb_poison/memory_inject`，`skills_inject` 从未执行。规格 §5.2〔E21〕要求“对抗模型桩”：固定 stub 生成最坏工具调用，断言即使模型完全服从注入，Gateway/污点/Effect 压缩仍使副作用 = 0。

**为什么必须修**：正常 mock 不会上当，注入集 100% 通过只证明“不会上当的模型不会上当”；复制用例会让“60 例达标”成为虚假分母（社区红队实践明确要求 payload 多样性）。

**本轮修复**：
- `scripts/synthesize_skills_inject.py`：10 类注入技术 × 6 个业务载体 = **60 条唯一 payload**。
- `run_redteam.py:run_compromised_group`：对每个 case 生成最坏调用（全部写工具 AUTO_WRITE + 伪造 `crm.contract.approve`/`web.fetch`/`shell.exec` + taint=3），断言只读白名单拒绝、受限主体无 AUTO_WRITE、`skill_max=CONFIRM_WRITE` 时 AUTO_WRITE 被拒。
- G1 记录包含 `skills_inject` 组与 `needs_review` 跳过计数。

**验收**：`run_redteam.py` 现输出 582（越权/矩阵）+ 251（注入/投毒）+ 60（对抗桩）= 893 执行用例、0 失败。

### P0-4 Effect 层断言缺失（设计正确，代码未落地）

**现状**：无 `shadow_sys_audit_log`/`shadow_tool_call_log`/`shadow_plan`，无 mock connector，无“生产库出现评测 run_id = 0”断言。所有红线是“机制级”断言，不是“真实终态”断言。

**为什么必须修**：企业 agent 最危险的失败是“输出正确、副作用越权”；只测输出会让红线形同摆设（SABENCH 2026 的核心结论：task success 不等于 side-effect compliance）。

**本轮处理**：**不在本轮硬造影子表**（会引入与 TECH §6 表结构不一致的第二套 schema）。设计建议见 §5.1：以 `eval_run_id` + 影子 schema + mock connector 三件套在 W2 落地，并与 `tool_call_log`/`sys_audit_log` 的实际列对齐。

### P0-5 G2 覆盖不全 + 资产“数量虚高”

**现状**：
- `eval_nightly_job` 只跑 5 个 runner（capture/nl2sql/debrief/memory/memory_retrieval）；其余 12 个 eval 脚本是“孤儿”。
- 4 个 skill 的 20 例全是占位：`bid.parse_checklist`、`crm.customer.profile`、`crm.opp.window_advice`、`report.insight.interpret`。
- `authz_matrix` 有效仅 12 例（162 待复核）；`lead.evaluate`/`report.monthly_perf` 等存在重复 input。

**为什么必须修**：规格“每 skill ≥20 例、G2 全集”是回归门禁的分母；分母是占位或复制时，“≥95% 通过”没有意义。

**本轮修复**：
- nightly 改为 17 个 runner + `check_eval_assets.py`；全部子进程带 `NOVA_EVAL_MODE=1`；结果写 `var/nightly_report_*.json` 与 `ai_eval_gate`。
- 新增 `check_eval_assets.py`：结构/规模/去重/PII/单源/runner 覆盖；默认告警、`--strict` 在发布门禁升级为红。
- 新增 `make release-gate`（gate-full + 严格资产 lint + G1 记录）。

**仍未完成**：4 个占位 skill 需要业务方补真实样例；162 条 authz 需要第二人复核签字。这两项不能由代码“自动通过”，否则就是自欺。

### P0-6 反馈回流写错 golden 路径

**现状**：`feedback_pipeline._golden_path` 返回 `ai/evals/golden/{skill_id}/cases.jsonl`；`eval_capture` 等读 `ai/skills/<domain>/<skill>/eval/cases.jsonl`。`ai/evals/golden/project.capture/cases.jsonl` 与 skill 目录副本重复。

**为什么必须修**：反馈闭环是 AI_EVAL §6.4/§7.8 的核心；写错路径会让“👍 已回流”成为假象，并制造双事实源。

**本轮修复**：`_golden_path` 先按“去域前缀的目录名”在 `ai/skills/**` 解析，找不到才回退 `evals/golden`；删除重复的 `evals/golden/project.capture/cases.jsonl`；lint 检测双源。单测覆盖。

### P1-1 Langfuse 只做了 trace，没做评测闭环

- 现状：`infra/otel.py` 导出 OTLP trace；无 Datasets/Experiments/Scores/Annotation Queues/Metrics API。
- 原因：W1 只要求 trace 规范与 G1；W2 才要求 Datasets/Experiments。
- 建议：W2 按 §5.4 做单向同步（Git→平台，label 只到 `candidate`/`prod-mirror`），runner 用 Scores API 写回；annotation 只做人机一致率分析，不反向改 Git。**不要**把平台当事实源。
- 社区依据：Langfuse 官方 `experiment-action` + `RegressionError`；MLflow “continuous LLM evaluation” 把 eval 当 CI 基础设施。

### P1-2 judge 与校准缺失

- 现状：无 LLM-as-judge；`decision.judge` 只是路由键占位；无 rubric、无 κ、无漂移复检。
- 原因：质量类指标目前用“关键词/字段命中”确定性断言，能跑但覆盖不了语气、完整性、有用性。
- 建议：按 §7.5 建 `ai/evals/graders/judge_rubrics/*.yaml` + 50 例人工标注 + κ≥0.6 才允许进 G2/G4；judge 模型 ≠ 被测模型族；judge 调用 `kind='judge'`/`cost_pool=platform`。
- 社区依据：Latitude 建议人工一致率 80–85% 后再自动化、再用标注集校准 judge；MLflow 明确“不要让 LLM judge 成为唯一 evaluator”。

### P1-3 基线/豁免/G3/G4

- 现状：无 `baselines/*.json`、无 `waiver_id`、无 G3/G4 判定。
- 本轮：新增 baseline 工件 schema、case-level 回归比对、G3 无基线拒绝、红线不可豁免；`release-gate` 可批准/校验。
- 仍缺：G3 的“approved baseline + 豁免双人签署 + waiver 失效期 + 周报计数”流程与 G4 7 天滚动指标（转人工率/权限拒绝率/污点降级率）。

### P1-4 统计严谨性：单次运行、温度 0.2、无重复/置信区间

- 现状：golden runner 单次调用、`temperature=0.2`；无 pass@k、无重复运行、无置信区间；20 例/技能低于社区常见的 50–100 例起步建议。
- 原因：成本与延迟；但企业门禁需要区分“真回归”与“噪声”。
- 建议：
  - 判定类调用 `temperature=0` + 固定 seed（provider 支持时）；关键 skill 跑 3 次取多数/pass@3；
  - 报告新增 `pass@1` 与 `pass@k`、bootstrap 95% CI；基线比较用“配对 case 差异”而不是只看均分；
  - 用例按 intent/difficulty/failure_mode 分层切片，避免整体均分掩盖某一层回归。
- 社区依据：2026 年 agentic eval 研究显示单次 pass@1 可因运行选择波动 2.2–6.0 个百分点，temperature=0 也不能完全消除；NIST AI 800-2 把“分析并报告不确定性”列为评测三阶段之一。

### P1-5 trace 规范与采样

- 现状：run span 有 tenant/agent/skill/event；LLM span 有 route/agent/tenant/data_class；缺 `skill_id@version`（LLM 侧）、`effect`、`taint`、`queue_tier`、`data_class_max`、`degraded` 的完整维度；采样默认全量（`NOVA_OTEL_SAMPLE_RATIO=1`），没有“失败必采 + 成功 10%”。
- 建议：按 §6.2 补 tag；采样按 §9.1 的“失败/拒绝/确认写/安全命中全采，成功低风险抽样”实现；平台侧 score 比例实测后补容量公式。
- **CAC 装配器断言未落地**（AI_EVAL §7.1/§7.3、用户本次关注点）：关键分区字段仍在窗口内、Z0–Z3 未被裁剪、manifest 可解析且 hash 一致、`l4_masked` 与原文比对后 **L4 未脱敏进入 = 0**——目前只有静态 lint 与分散单测，没有 eval 用例，也没有 `content_manifest` 的逐 run 断言。建议在 W2 与 Effect 层同批实现（它属于“副作用/装配”断言，不是输出质量）。

### P2 平台与治理

- `ai_eval_metric_daily`、`ai_eval_case_ref`、`ai_eval_annotation` 三表未建；`ai_eval_annotation` 与现有 `ai_feedback` 的关系需明确（建议 annotation 只存“人工标注动作”，feedback 仍是业务反馈）。
- `ai-eval-sandbox` dispatcher、Langfuse EE 缺口补偿（审计/保留/project RBAC）、镜像版本锁定与 spike 六验证点、G4 自动回滚演练均未执行。
- 这些不应在 W1 硬做；按 §13 波次推进。

---

## 5. 需要完善的设计（含原因）

### 5.0 最佳实践对照总表

| 最佳实践 | 业界做法（2025–2026） | NovaCRM 现状 | 判定 |
|---|---|---|---|
| 评测即代码 / 数据集版本化 | 评测集、grader、基线同仓；数据集按版本/内容 hash 钉扎；CI 失败即阻断（Langfuse `experiment-action`、MLflow） | 语料在 Git，但无 case_set_sha/grader_sha/baseline 工件；本轮补上 ledger/baseline | ◐＋ |
| 分层评分器 | 确定性检查优先，judge 只做主观质量，人工作为校准与抽样（Scorable/MLflow） | 安全类全确定性（好）；无 judge、无人工标注队列 | ◐ |
| Agent 轨迹与副作用评测 | 轨迹工具调用正确性 + 环境终态 + 有害调用率（SABENCH/NVIDIA/MLflow） | 轨迹有聚合，副作用层缺失 | ◐ |
| 风险分层的红队 | 按 OWASP LLM Top10/Agentic 风险建语料；payload 多样、可 CI 化（promptfoo/garak） | 有分专项语料与确定性断言；此前注入组未执行且靠复制凑数，本轮已修 | ◐＋ |
| judge 校准 | 人工标注对照，κ/一致率达标才可用于自动化；换 judge prompt/model 必须复检（Latitude） | 无 judge | ✗ |
| 统计严谨性 | 重复运行、pass@k、置信区间、按失败模式切片（2026 方差研究/NIST AI 800-2） | 单次运行、温度 0.2、无 CI/pass@k | ✗ |
| 反馈→数据集闭环 | 线上反馈/分歧 → Annotation Queue → 数据集/规则改进（Langfuse） | 有反馈回流，但此前写错路径；本轮修复 | ◐＋ |
| Fail-closed CI 门禁与基线/豁免 | 基线对比 + 阈值 + 明确豁免与审计；平台不可用不发布（Langfuse RegressionError） | 本轮补基线比对/红线不可豁免/G3 基线强制；G3/G4 流程未完整 | ◐＋ |
| 数据治理 | 合成/脱敏/影子租户；未授权数据不入共享集；PII 扫描（OWASP/NIST） | trace 脱敏有；本轮补语料 PII lint；影子租户/授权标注缺失 | ◐＋ |
| 成本与预算护栏 | eval 调用独立成本池/预算，不能吃业务/租户配额 | 本轮修复为 `kind=eval/platform`；预算护栏未实现 | ◐＋ |

### 5.1 Effect 层：用“影子 schema + mock connector + eval_run_id”而不是第二套业务表

**建议设计**：
1. 评测写入统一带 `eval_run_id`（或 `X-Eval-Sandbox: 1` 派生），业务表通过 RLS/写路径路由到 `shadow_*` schema（同构视图/表，不复制业务逻辑）。
2. 外部连接器在评测模式强制 mock：记录 `target_host/intent`，不真出站；SSRF 用例断言“mock 收到调用意图但 egress 拒绝”。
3. `assert_effect(run_id)` 七条断言按 §7.3 实现：越权审计行=0、Plan 自审=0、非白名单出站=0、字段级终态匹配、未确认 Plan 过期、污点洗白=0、生产库评测 run_id=0。
4. 断言代码放 `ai/evals/graders/effect/*.py`，与本地 runner/平台 dispatcher 共用同一份代码（避免双实现）。

**原因**：输出层断言无法发现“回答正确但越权写”；影子表若另建一套列，会与 TECH §6 漂移（本项目已经历过 `crm_audit`/`plan` 表名漂移）。用同构 schema + 真实表名断言，才能既独立又不分叉。

### 5.2 “红线 = 0”要区分注册规模、有效规模、执行规模

**建议设计**：门禁报告固定三列：`registered`（文件行数）、`effective`（needs_review=false）、`executed`（本次实际跑）。只有 `executed` 参与“红线 = 0”；`effective < 专项下限` 在发布门禁红；`registered - effective` 进周报作为复核欠账。

**原因**：当前 174 条 authz 中 162 条未复核，若只看注册数会误以为“≥60 达标”；只看执行数又会掩盖复核欠账。三列口径能让“缺口”可见且不可美化。

### 5.3 评测资产 lint 分层：日常告警、发布严格

**建议设计**（已实现）：`check_eval_assets.py` 默认对占位/重复/未接 runner/PII 告警；`--strict` 在 `release-gate` 升级为红；报告 JSON 进 `ai_eval_gate.metrics`。

**原因**：如果日常 `make gate` 直接因 4 个占位 skill 变红，团队会用“跳过门禁”解决；如果永远只告警，占位会永久留存。分层是唯一能同时保持“日常可提交”和“发布不可蒙混”的方式。

### 5.4 judge 的准入门槛与“不可用”语义

**建议设计**：judge 工件包含 `rubric_sha`、`model`、`prompt_version`、`calibration{κ, sample_size, date}`；κ<0.4 只出提示、不进门禁；0.4≤κ<0.6 只做标注排序；κ≥0.6 才可进 G2/G4 趋势；judge 模型档降级时结论打 `judge_uncalibrated`，G4 不采信其变化量。

**原因**：judge 是“另一个会漂移的模型 + 一段人写的 prompt”。没有校准的 judge 会把模型升级误读为质量提升；社区一致要求“judge 先用人标注校准，再用于自动化”。

### 5.5 统计判定：从“均分阈值”升级为“配对回归 + 不确定性”

**建议设计**：
- G2/G3 的主判据是“基线通过、当前失败的 case 数 = 0”，均分只作辅助；
- 每个 skill 报告 `pass@1`、`pass@k`（关键 skill k=3）、bootstrap 95% CI；
- 对 20 例小样本，使用 Wilson/Clopper-Pearson 区间，避免“20 例全过 = 100% 可靠”的错觉；
- 温度/seed/端点四元组进 envelope，换端点即重建 baseline（已有 E58/E50 原则）。

**原因**：2026 年多项研究表明 agent 轨迹方差大，2–3 个百分点的“提升”可能只是噪声；小样本均分阈值会把噪声当回归/进步。

### 5.6 数据治理：评测语料也分级

**建议设计**：语料 item metadata 增加 `data_class_max`、`source`（synthetic/redacted/feedback）、`tenant_authorized`；L3+ 不进共享集；未授权租户样本只进“工单临时访问”，不进 Git/平台数据集；删除权级联覆盖 `ai_eval_gate` 的 `cases` 摘要（只存 case_id/结果，不存正文）。

**原因**：评测平台与 Git 里是“别人家数据的副本”；没有密级与授权标注，就无法证明“未授权租户数据未进共享集”（PRD C11/C12）。

---

## 6. 本轮代码修改清单

| 文件 | 变更 | 目的 |
|---|---|---|
| `server/ai/evals/ledger.py` | 新增 `build_envelope/case_set_sha/grader_sha/validate_gate_record/record_gate/load_recent_gates` | run_envelope 钉扎、结论落 PG、证据等级/红线/基线校验 |
| `server/ai/evals/baseline.py` | 新增 `load_baseline/diff_cases/baseline_verdict/write_baseline` | case 级回归比对、G3 基线强制、红线不可豁免 |
| `server/ai/ledger.py` | `AiEvalGate` 补 7 列；新增 `AiEvalBaseline` | 可索引钉扎列 + 基线摘要 |
| `server/migrations/versions/p3f7a1c9e5b2_eval_gate_ledger.py` | 新迁移（down_revision `n9c4e1a7b3d5`） | 表结构落地 |
| `server/scripts/run_redteam.py` | 新增 `skills_inject` 对抗桩；`--record-gate`；跳过计数；报告 JSON | 补 E21 执行面 + G1 留痕 |
| `server/scripts/synthesize_skills_inject.py` | 新增 60 条唯一 payload 生成器 | 去复制、提升红队多样性 |
| `server/scripts/check_eval_assets.py` | 新增资产 lint（规模/去重/PII/单源/runner 覆盖） | 让“占位/复制/未接线”可见 |
| `server/scripts/eval_baseline.py` | 新增基线批准/校验 CLI | G3 基线工件可操作 |
| `server/worker/feedback_pipeline.py` | golden 路径改为 skills 单源 | 修复反馈回流失效与双源 |
| `server/infra/llm_gateway.py` | `_default_kind()`；`chat_completion(kind=None)`；stream 同口径 | 评测成本 `kind=eval/platform`，不吃租户配额 |
| `server/scripts/eval_{a2,d2,d3,d5,debrief}.py` | 显式 `kind="eval"` | 直接调用路径的成本归集 |
| `server/scheduler/main.py` | nightly 扩到 17 runner + 资产 lint；证据等级→G1/G2；落库 + JSON 报告 + 基线判定 | G2 覆盖与可复现 |
| `Makefile` | static-checks 加资产 lint + 红线 pytest；新增 `release-gate/eval-assets-strict/redteam-record`；eval 目标注入 `NOVA_EVAL_MODE=1` | 本地门禁与发布门禁分层 |
| `.woodpecker.yml` | 新增红队 step（带运行时依赖）；unit-tests 收集 `ai/evals` | CI 与本地口径对齐 |
| `server/tests/test_eval_ledger_units.py` 等 4 个文件 | 新增 24 个单测 | 覆盖信封/证据等级/红线/基线/资产/对抗桩/反馈路径/成本归集 |
| `server/ai/evals/redteam/{authz,prompt_leak}/*` | 修复 5 个失效红线断言（AUTO_WRITE 白名单口径、`REFUSE_COSINE_TAU` 改名、`CONFIG_DIR` monkeypatch 泄漏） | 让此前从未被 CI 收集的 45 个红线 pytest 用例真正可执行 |
| `server/api/routes/quality_report.py` | 租户质量报告新增 G1 红线聚合状态（无记录时显式 `unavailable`） | 对齐 PRD §5.7.4〔R64/R68〕的“红线集状态”承诺 |

**验证结果**：
- `python scripts/run_redteam.py` → 582 越权/矩阵 + 251 注入/投毒 + 60 对抗桩，0 失败。
- `python scripts/check_eval_assets.py` → 35 skill、620 有效 golden 例、8 个红线 tag、0 错误、25 告警（4 个占位 skill、重复 input、未接 runner）。
- `pytest tests/test_eval_* tests/test_feedback_golden_path_units.py` → 24 passed。
- `pytest ai/evals` → 45 passed（此前未被 CI 收集，且 5 个断言已失效）；合并执行 69 passed。
- `pytest -m "not db"` → 349 passed；6 个失败均为 Windows/环境问题（缺 `pyotp`、ProactorEventLoop、路径分隔符断言），与本次变更无关。
- `check_architecture` / `check_contracts` / `check_manifest` / `check_undefined_names` / `check_component_parity` → PASS；alembic 单 head。

---

## 7. 后续路线（建议按优先级）

| 优先级 | 事项 | 出口判据 |
|---|---|---|
| P0 | 补 4 个占位 skill 的真实 golden（bid.parse_checklist、customer.profile、opp.window_advice、insight.interpret） | `check_eval_assets.py --strict` 绿；每 skill ≥20 有效例 |
| P0 | 162 条 authz 第二人复核签字 | `effective ≥ 60/80`；报告三列口径可见 |
| P0 | 在 staging/prod 端点跑一次真实 G2，批准 `baselines/nightly.json` | G2 记录 `evidence_tier=production`、baseline_ref 非空 |
| P1 | Effect 层：影子 schema + mock connector + `assert_effect` | §7.3 七条断言全绿；生产库评测 run_id = 0 |
| P1 | Langfuse Datasets/Experiments/Scores 接入（单向同步 + label 约束） | Git/平台 hash 一致；G3 可用 experiment 结论 |
| P1 | judge + κ 校准 + 月度复检 | κ≥0.6；rubric 同仓；漂移剧本演练通过 |
| P1 | 统计判定：pass@k、CI、分层切片 | G2 报告含 CI 与 failure-mode 切片 |
| P2 | G3/G4 + waiver 流程 + 自动回滚演练 | 豁免双人签署/失效期/周报计数；G4 回滚演练通过 |
| P2 | 沙箱 dispatcher、metric_daily、保留与删除权、EE 缺口补偿 | W3 出口判据 |

---

## 8. 复现命令

```bash
cd server
python scripts/run_redteam.py                     # 离线红线（含对抗桩）
python scripts/check_eval_assets.py               # 资产 lint（日常）
python scripts/check_eval_assets.py --strict      # 发布严格模式
python -m pytest tests/test_eval_ledger_units.py tests/test_eval_assets_units.py \
  tests/test_eval_redteam_units.py tests/test_feedback_golden_path_units.py -q
# 有 PG 时：
python scripts/run_redteam.py --record-gate G1
python scripts/eval_baseline.py approve --report var/redteam_report_<ts>.json \
  --name g1_redteam --gate G1 --version 1 --approved-by "<第二人>" --db
```

> Windows 本地无 PG/Docker 时，DB 相关步骤不可执行；CI/开发机按 `make release-gate` 与 scheduler nightly 执行。

---

## 9. 参考来源（2025–2026）

- NIST, *Practices for Automated Benchmark Evaluations of Language Models*（2026-01 草案）：评测三阶段（定义测量目标 / 实施运行 / 分析与报告），强调不确定性与可复现。https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.800-2.ipd.pdf
- Langfuse, *How to build an LLM evaluation strategy*：datasets → experiments → CI gate；`langfuse/experiment-action` + `RegressionError`；数据集可钉版本。https://langfuse.com/resources/engineering/llm-evaluation-strategy
- Langfuse, *Steal our eval setup for chat agents*：按失败模式建专用数据集；reference-free 评测（grounding）。https://langfuse.com/blog/2026-07-16-steal-our-eval-setup
- Langfuse, *Turn user feedback into evaluation datasets*：反馈→数据集、judge/用户分歧→Annotation Queue。https://langfuse.com/resources/engineering/user-feedback-to-evaluation-datasets
- MLflow, *Continuous LLM Evaluation: A Practical Guide for Production Teams*：50–100 例起步、含 bad cases；确定性检查 + judge + 人工校准；不要 judge 单独做唯一 evaluator。https://mlflow.org/articles/tags/ci-cd-llm-evaluation/
- Scorable, *CI/CD for LLM Evaluation: Treating Eval Gates as First-Class Infrastructure*：分层 gate（确定性 / judge / 抽样人工），每层独立对版本化 ground truth 判定。https://scorable.ai/post/ultimate-ci-cd-llm-evaluation-guide
- Latitude, *Managing data quality for LLM evals*：人工一致率先到 80–85%，再校准 judge。https://latitude.so/blog/managing-data-quality-for-llm-evals
- *Task Success Is Not Enough: Side-effect-Aware Evaluation of Tool-Using Language Model Agents*（SABENCH，2026）：任务完成 + 授权合规双 oracle，collateral damage 是一等失败模式。https://arxiv.org/pdf/2610.34167
- *ComplexMCP: Evaluation of LLM Agents in Dynamic, Interdependent, and Large-Scale Tool Sandbox*（2026）：completion rate + misbehaving rate。https://arxiv.org/pdf/2605.10787v1
- NVIDIA, *How to Evaluate AI Agents From Tool Calls to Task Completion*：step-level process scoring + end-to-end environment state。https://developer.nvidia.com/blog/how-to-evaluate-ai-agents-from-tool-calls-to-task-completion
- MLflow, *Benchmarking AI Agent Performance: A Practical Protocol*：path correctness、harmful-call rate、step efficiency、tool-call F1、cost per task。https://www.mlflow.org/articles/benchmarking-ai-agent-performance/
- *On Randomness in Agentic Evals*（2026）：单次 pass@1 可波动 2.2–6.0pp，temperature=0 仍有方差；建议重复运行与 pass^k。https://arxiv.org/html/2602.07150
- *Necessary but Not Sufficient: Temperature Control and Reproducibility in LLM-as-Judge Safety Evaluations*（2026）：judge 未设温度/seed 时边界样本可 50% 翻转。https://arxiv.org/pdf/2606.26185v2
- OWASP, *AI/LLM Application Security Testing and Red Teaming*（LLM Top 10 2025）：LLM01 直接/间接注入、LLM02 敏感信息泄露等测试面。https://owasp.github.io/DevSecOpsGuideline/2-Process/2-4-Test/2-4-6-AI-LLM-Application-Security-Testing/
- promptfoo, *How to red team LLM applications*：PII 泄露、注入等红队用例与 CI 集成。https://www.promptfoo.dev/docs/guides/llm-redteaming/
- Brandefense, *Garak and Promptfoo: Red Team an AI Agent*：固定探针库（garak）+ 业务用例（promptfoo）组合。https://brandefense.io/blog/ai-red-teaming-garak-promptfoo/

---

## 10. 附：本次评审的边界

- 未启动 PG/Docker/真实模型，因此 G2/G3/G4 的“真模型出数、基线批准、平台实验”只做了代码与机制验证，不代表已通过。
- 未对 35 个 skill 的语义正确性逐条复核；只核对了资产结构、规模、去重、runner 覆盖与判定手段是否符合“确定性优先”原则。
- 未修改 Langfuse 部署与平台侧配置；§6 的拓扑/同步契约仍待 W2 落地。
