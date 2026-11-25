# NovaCRM AI-First 实施路线与 I7/I8/I9 衔接方案 v1.2

> 版本：v1.2（2026-11-25）｜与设计文档 **v2.2** 逐条对齐；v1.1 原件保留
> 关联文档：`docs/design/NovaCRM_AI-First改造方案_v2.2.md`
> 适用代码基线：本地仓库 `novacrm` HEAD `0e78651`（I7 主体 `911dda1` + I7 收尾 `0e78651`，工作区干净）；v1.1 所称 `novacrm1124` 实测停在 I6 提交 `b232749`
> 文档定位：把设计 v2.2 落成任务分解、依赖关系、验收标准与旧迭代迁移映射。
> **v1.2 相对 v1.1 的变化**：①取消 W0–W3 编号，改为**三轨四阶段**（任务一律挂 I 序列）；②R 轨（只读 / 派生层 AI）不再等写路径加固，与 W 轨并行；③逐条修复设计文档附录 J 列出的 22 处不一致；④补上 v1.1 漏掉的 8 个设计任务（授权内核、Plan 状态机、工具化、worker 三档、`valid_from`、撤销窗口、observe 开关、触发器引擎）；⑤指标全部回到已定案值，删除百分比参与度与成本降幅目标。

---

## 0. 执行总则

### 0.1 四条路线决定

| 决定 | 内容 | 理由 |
|---|---|---|
| I7 只承接「残余」 | I7 主体与收尾已提交（`911dda1`、`0e78651`）；本阶段只做 I7 残余（轨迹后台定位与真机、备份异地 / KMS / 主备切换、未接入告警的数据源）+ 本方案的前置项 | 按 `BUILD_TRACEABILITY.md`「I7 核销」，I7 自身范围大多已交付；真正的缺口是 CI、注册表、路由、检索与技术基线 |
| I8 拆成 I8a / I8b | I8a = 第一批 AI 化 + 写路径加固 + 平台底座；I8b = 代做与多模态 | I8 既有范围已超载 |
| I9 逐能力 GATE | 不做「全部 flag 一次性打开」 | 一次性全开与 GATE / 灰度冲突 |
| **R 轨不等 W 轨** | 只读与派生层 AI（评估 / 摘要 / 建议 / 问答 / 预审 / 解读）只依赖阶段 A，阶段 B 一开始就开工 | 这些能力不写业务数据，排在四源 + 两闸之后没有安全收益，只是推迟交付 |

### 0.2 任务归属判定（对任何一条任务按顺序问）

1. **是否已被新方案替代？** 是 → 改需求，不实现。
2. **它写业务数据吗？** 否 → 进 R 轨（只依赖阶段 A）。是 → 进 W 轨（按 GATE-1 / GATE-2 顺序）。
3. **它是观测 / 评测 / MCP / 审计底座吗？** 是 → 平台轨。
4. **都不是？** → legacy backlog，不占主路径。

### 0.3 文档治理

- 设计 v2.2 + 本文件 + `agents.yaml` + `model_endpoints.yaml` + `tool_registry.yaml` + traceability 矩阵为唯一执行事实源；原 `BUILD_ITERATIONS.md` 的 I8 / I9 不标废弃，在其范围内标注本文件的追加项。
- 任何偏离本文件的架构变更必须补 ADR（清单见设计 v2.2 §11）。
- 两份文档的指标、排期、技术名必须一致；不一致以设计 v2.2 为准并回改本文件。

### 0.4 质量闸门（口径 = `BUILD_CONTRACTS.md` §3.5，未改任何数值）

| 闸门 | 时机 | 通过条件 |
|---|---|---|
| G1 | 每个 PR | 红线 = 0、lint = 0、对抗桩副作用 = 0；**安全类禁 LLM judge**；必须本地可跑、不依赖平台 |
| G2 | 每夜 | 真模型全集；业务回归 ≥95% 且每 skill ≥20 例；judge 分跌破基线 >5% 建缺陷卡；连续 2 夜不过阻断 G3 |
| G3 | 发布前 | 对 approved baseline 无新增失败 + 红线 = 0；**平台不可用 = 不发布**；唯一豁免 `waiver_id`（第二人签署 + 失效期），红线类不可豁免 |
| G4 | 灰度（发布后 7 天） | 前置 = observe 窗口跑满；撤销率 ≤15%；转人工率 +30% / 权限拒绝率 +50% / 污点降级率 +100%（或绝对值 >5%）相对偏离即自动回滚 + `quarantined` |

---

## 1. 现状（要点，详见设计 v2.2 §0.2）

| 域 | 状态 |
|---|---|
| LLM 调用点 | 8 个，端点全部硬编码；Skill 只有 1 个 `SKILL.md` |
| 工具面 | 注册 5 个；业务路由基本未工具化 |
| AI 写 | 全部 CONFIRM_WRITE；`AUTO_APPLY_OPS` 4 个 op 写死在代码、`auto_write.yaml` 不存在；GATE-2 从未满足 |
| 触发器 | PRD §5.7.5 的 8 行 P0 触发器无一落地；无「事件 → Agent×Skill」分发组件 |
| 观测 | `0e78651` 已提交 Prometheus / Alertmanager / Grafana / Loki / **Promtail（已 EOL）**；告警 16 条已接入（10 条真实栈触发、8 条 promtool 单测），未接入的列在 `rules-pending/README.yml`；无 OTel 埋点 / collector / Langfuse / ClickHouse；镜像未钉 digest |
| CI | 无；五个机检脚本（`0e78651` 新增 `check_undefined_names.py`）无 CI 调用方；单测 193 / E2E 436 全绿靠人工触发（ADR-041） |
| 评测资产 | golden 1 个 skill（20 例） |
| 授权内核 | `decisions` 单源；`skill_max_effect` 仅测试赋值；RBAC `startswith` |
| I7 范围 | 按「I7 核销」：RLS 地基（82/82 表）、集团域与 P55–P64、客户合并 / 撞单 / 目标 / 考核 / 报表 / 问数页、记忆读写**已实现**；APP 轨迹（仅前台采集、未真机验证）、观测、告警、备份（演练通过；异地 / KMS / 主备切换未做）**部分实现** |

---

## 2. 总览

```mermaid
flowchart LR
  A[阶段 A · 地基与 I7 残余<br/>CI / 观测 / 注册表 / 路由 / 检索] --> B[阶段 B · I8a<br/>R 轨 9 项 ∥ W 轨 6 项 ∥ 平台 5 项]
  B --> C[阶段 C · I8b<br/>代做与多模态 · 首批 L1 开闸]
  C --> D[阶段 D · I9<br/>自主与全量验收]
```

| 阶段 | 目标 | 出口标准 |
|---|---|---|
| A · 地基与 I7 残余 | 现有 AI 能力可信、可测、技术基线不过时；I7 残余完成或显式登记 | 第 3.2 节 |
| B · I8a | 第一批 AI 化到位；写路径判定链闭合 | 第 4.3 节 |
| C · I8b | AI 开始「代做」；L1 在试点租户开启 | 第 5.2 节 |
| D · I9 | 自主与全量 | 第 6.2 节 |

---

## 3. 阶段 A：地基与 I7 残余

### 3.1 任务分解

| ID | 任务 | 关键动作 | 依赖 | 验收 |
|---|---|---|---|---|
| A-01 | CI 载体 | 本地 `make gate` + Woodpecker 流水线：串 `check_architecture` / `check_contracts` / `check_manifest` / `governance_baseline` + pytest + golden + `tools/e2e/gate_e2e_test.py`；新增 `pytest.ini` | 无 | PR 红灯阻断合并；nightly 出 golden 报告；四个脚本有调用方 |
| A-02 | 观测补全与技术基线对齐 | Promtail → **Grafana Alloy**（官方转换器）；Prometheus / Alertmanager / Loki / Grafana 升到当前稳定线并钉 digest；应用侧接 OTel SDK 埋点后再部署 otel-collector（GenAI 快照钉扎）；`rules-pending/` 的规则按「数据源落地一条、迁一条、触发一次」补齐 | 无 | compose 无 EOL 组件；镜像带 digest；已接入的 16 条触发证据随版本回归（**已有**）并在 staging 触发一次；新增告警逐条有触发证据；`trace_id` 三处同值 |
| A-03 | `agents.yaml` 与名册 | 注册表（`id / name / skills / tools / route_keys / queue_class / status / max_effect / first_avail_iteration`）；名册由它生成；M0 入册 | 无 | 名册 100% 由注册表生成；CI 校验名册 = 代码调用 |
| A-04 | 路由表与端点登记 | 13 条路由键；`model_endpoints.yaml` 生产文件补齐能力字段；8 处 `ENDPOINT_ID` 改引用路由键；`capabilities` 与 `context_budget_tokens` 真正参与装配 | A-03 | `grep ENDPOINT_ID server/` = 0；`requires ⊆ capabilities` 进 CI；dev 端点不进生产路由 |
| A-05 | WS 流式与首字真值 | `chat_completion` 增 `stream=True`；WS 按 `run_id` 推 token 帧（事件类型向 AG-UI 对齐，不换传输）；`first_token_ms` 改真值；治理判定先于首字 | A-04 | 首字 P95 ≤3s 可测且出数 |
| A-06 | 检索三修与 rerank | `SHOW hnsw.iterative_scan` 验证后显式开启（`relaxed_order` + `max_scan_tuples`，含会话级兜底）；检索加 `embed_profile` 谓词 + `dropped_cross_profile`；`ix_kb_chunk_vec` 重建带 `WITH`；起 `tei`，Qwen3-Reranker-0.6B 与 bge-reranker-v2-m3 用 200 问集 A/B | 无 | 带过滤时召回条数 = top-k；检索 P95 ≤800ms；`rerank_degraded` 在无 tei 时为 true 且不伪造；A/B 报告入档 |
| A-07 | RLS 双租户用例纳入 CI 常驻 | 双租户夹具已由 ADR-041 交付（82/82 表 FORCE RLS、跨租户读写 = 0、启动断言）；本任务只把「缺上下文 fail-closed」「仅事务内 `SET LOCAL`」用例挂到 A-01 的流水线 | A-01 | CI 每次都跑；跨租户读写 = 0；缺上下文返回空 |
| A-08 | 开关、试点租户与 observe | 建 `ai/config/auto_write.yaml`（唯一白名单载体）；`ff_observe_shadow` 接消费者；试点租户白名单；GATE 全绿才可应用预设 | A-01 | 关文件即回全人工确认；observe 可按租户关；非试点租户 L1 开启 = 0 |
| A-09 | 依赖与选型对齐 | taskiq 钉 0.13.x 并全量回归；ASR 按 TECH §1.5 定案换 FunASR（SenseVoice-Small + 内置说话人分离），faster-whisper 退为回退路径；OPS / TECH / AI_DESIGN 删除 LiteLLM；`requirements.txt` 与 `deploy/manifests/registry.yaml` 同步 | 无 | `check_manifest.py` 差集 = 0；全量测试绿；文档与代码登记一致 |
| A-10 | I7 残余（并行，不阻塞阶段 B） | APP 轨迹：后台定位技术验证 + 真机验证；备份：异地同步、KMS 包裹、主备切换演练、`archive_timeout`；未接入告警的数据源（随对应能力任务落地后迁入 `rules/`） | — | 每项完成或显式登记，不静默 |

### 3.2 出口标准（2026-11-25 阶段 A 收口核验，状态见 §3.1 与 BUILD_TRACEABILITY「阶段 A 核销」节）

- [x] CI 红灯真能阻断合并（A-01）——`make gate/gate-full` 三级门禁全绿；Woodpecker 配置就绪待 CI 主机接入（**过渡态显式登记**：接入前红线阻断由提交前人工 `make gate` 承担，ADR-042 D.1）。
- [x] `grep ENDPOINT_ID server/` = 0；名册与代码一致（A-03 / A-04）——8 处常量全删、业务代码端点字面量=0 且进 CI；名册 100% 由 agents.yaml 生成 + 双向差集机检。
- [x] rerank 非降级；三项检索修各有断言（A-06）——实测 rerank_degraded=false、检索 470ms；hnsw 显式入迁移链、embed_profile 谓词、索引 WITH 各有载体。
- [x] 已接入的 16 条告警的触发证据随版本回归（历史记录在案）；compose 无 EOL 组件（Promtail→Alloy）、观测栈镜像钉 digest（A-02，ADR-050）——**staging 触发一次显式登记**（无 staging 环境，环境就绪后执行）。
- [x] RLS 双租户用例在 CI 中常驻并通过（A-07）——tests/test_rls_units.py 5 例，make gate-full 常驻。
- [x] I7 残余逐项有结论（A-10）——archive_timeout 已配、主备演练安全部分完成、异地同步脚本就绪、KMS/轨迹/promote 全切换显式登记（BACKUP_DRILL_RECORD 追记）。
- [x] 文档与代码的技术登记一致（A-09）——LiteLLM 移除（ADR-048）、taskiq 钉 0.13、ASR 定案核对一致、check_manifest 差集 = 0。

---

## 4. 阶段 B：I8a

### 4.1 R 轨（只读 / 派生层，不写业务数据）

| ID | 任务 | 关键动作 | 依赖 | 验收 |
|---|---|---|---|---|
| B-R01 | 答案层 | 检索命中 → 带引用答案；**独立充分性判定**（不复用弱 τ，τ 只留在检索层）；流式；打回一次 | A-05、A-06 | 引用正确率 ≥0.95；拒答 40 例 ≥0.90；Recall@8 ≥0.85 |
| B-R02 | 触发器引擎 + P0 触发器 8 行 | `trigger_rules.yaml`；事件源 = outbox + 规则信号 + 增量游标；确定性路由；`inferred` 强度；产出 = 派生层 + 卡片；落 PRD §5.7.5 的 #1 / 2 / 3 / 4 / 8 / 13 / 14 / 16 | A-03、B-W01（只读授权部分）、B-R08 | 8 / 8 逐项可演示；`inferred` 任务产生业务写 = 0；每行 skill golden ≥20 |
| B-R03 | 线索评估（A1） | LLM 快档 rubric：判定 / 评分 / 理由 / 下一步 → 派生层；规则硬约束；历史结果校准监控；去重候选由 LLM 判定并给合并建议 | B-R02、B-R08 | 评分带证据与置信；校准误差有基线；「培育」判定按 L1 置位 |
| B-R04 | 商机评估 / 简报解读 / 跟进建议（A3） | 商机跟进评估（动作 / 阶段建议 / 风险 / 缺失联系人）；简报逐条「为什么 + 下一步」；任务备料卡 | B-R02 | 触发器 #3 / #5 / #6 可演示；卡片采纳率有出数 |
| B-R05 | 审批预审（A6） | 材料完整性 + 先例 RAG（`kb.precedent`）+ 风险清单；仅审批人可见，以审批人投影读取 | B-R02、B-W02 | 触发器 #4 可演示；预审命中率与审批时长有出数；越权可见 = 0 |
| B-R06 | 报表 / 周报 / 预警解读与 Inbox 摘要（A7） | 确定性指标 → LLM 归因；经营周报、月度绩效报告；目标 / 回款 / 资质预警解读；Inbox「今日该处理什么」摘要（受打扰预算约束） | B-R02 | 触发器 #9 / #10 / #11 / #17 / #18 可演示 |
| B-R07 | 语义层三表 | `semantic_metric / semantic_dim / semantic_term`；AI 只读；变更 maker-checker；口径冲突返回「口径冲突」 | A-07 | 覆盖内置报表全部指标；口径冲突用例通过 |
| B-R08 | AI 化生产线 | `scripts/new_skill.py` 脚手架；golden 合成 + 人工复核；红线用例生成（**判定仍只走确定性断言**）；线上反馈回流；`router.classify` 补 SKILL.md | A-01、A-03 | 新增 skill 资产齐全率 100%；红线规模达到〔E23〕各专项要求 |
| B-R09 | 全局找记录 | ⌘K 自然语言找线索 / 客户 / 项目 / 文档；复用 READ 工具与 KB 检索 | B-W02 | Top-3 命中率有基线；无权对象不出现 |

### 4.2 W 轨与平台轨

| ID | 任务 | 关键动作 | 依赖 | 验收 |
|---|---|---|---|---|
| B-W01 | 授权内核四源 + 两闸 | `declare_effect` 四源交集（单源断言失败）；`skill_max_effect` 生产赋值；overlay `max_effect` 进 `decide()`；密级与污点入 kernel；admission 接运行期；RBAC `startswith` 改精确 / 通配 | A-07 | 四源为列表；去掉任一源用例失败；`crm:["wri"]` 不再通过 `crm.write` |
| B-W02 | 功能工具化第一批 | READ 14 个 + CW 13 个（设计 v2.2 §5.10）；`crm.lead.create` 先补；`check_contracts.py` 增两条差集断言；READ 同样过判定链 | B-W01 | `SKILL.md` 引用未注册工具 = 0；READ 工具越权用例 = 0 |
| B-W03 | Plan 状态机与 handler | 16 op 全部可达或显式留痕；`modified` / `stale` / `blocked` / `superseded` 赋值路径与 UI；`base_field_versions` 真比对 | B-W02 | 八态全部可达；accept 后状态正确；`PLAN.STALE_FIELDS` 用例通过 |
| B-W04 | worker 三档、预算与成本 | `worker-standard` / `worker-batch`；`interactive` 预留 ≥40%；`llm_calls` → 折算系数 → Valkey 实时计数 → 超限排队 / 拒新；`agent_runs.cost` 写入 | A-04 | 三档起且 SLA 生效；`v_group_ai_usage` 非空；对账偏差 ≤2%。**必须在 B-R02 全量开之前完成** |
| B-W05 | observe 接线与试点开 CW | observe 落 `ai_observed_action`；试点租户开 CW 类 flag；对比报告；影子回放（**拍板后**才做） | A-08、B-W03 | 试点租户 observe 可查；至少 1 个 skill 窗口跑满 |
| B-W06 | 记忆与撤销细节 | `valid_from` 写入 + 回填；MM45 关写验证；撤销窗口接租户配置（24h–7d）；记忆消费面 ≥3 处 | 无（记忆读写链路已由 ADR-041 交付） | 双时态成立；`truncated_state_count` >10% 真关写并留痕 |
| B-G01 | MCP 客户端底座 | 官方 SDK（2026-07-28）；仅 Streamable HTTP；平台预审 + 租户授权；指纹钉扎 + 漂移隔离；**不含 Tasks**（官方 Python SDK 未实现） | A-04 | 未授权调用 = 0；指纹漂移自动 `quarantined` |
| B-G02 | 审计哈希链 | `prev_hash / row_hash / seq` 按日分段 + 日锚点 + 举证包 | A-10 | 篡改可检测 |
| B-G03 | Langfuse + ClickHouse | **同批部署**（ClickHouse 是 Langfuse v3 的必需组件）；OTLP 双导出；`/ee` 不用 | A-02 | Langfuse 可查 trace；其故障不影响业务与计费 |
| B-G04 | `ai_run_context` / `tool_call_log` 落表 | 从 JSONB 拆独立表；YAML ↔ 表列名对账 | B-W01 | 任一 run 可回放至工具与 LLM 层 |
| B-G05 | 评测平台 | G2 nightly 真模型全集；judge 校准（50 例、κ≥0.6）；G3 fail-closed；评测成本 ≤ 业务日均 8% | B-G03、B-R08 | G2 连续 2 夜通过；平台不可用时不发布 |

### 4.3 出口标准

- [ ] 触发动作覆盖 ≥12/18；P0 触发器 8 / 8 可演示。
- [ ] 引用正确率 ≥0.95、拒答 ≥0.90、Recall@8 ≥0.85。
- [ ] 四源交集为列表且单源断言失败；两闸用例通过。
- [ ] 功能工具化第一批完成（READ 14 + CW 13）；`PLAN_OPS` 16 个 op 全部可达或显式留痕。
- [ ] 试点租户 observe 开始累计；预算硬上限生效。
- [ ] 站上 A2 及以上的业务功能 ≥15（辅助描述量，不作门禁）。

---

## 5. 阶段 C：I8b

### 5.1 任务分解

| ID | 任务 | 关键动作 | 依赖 | 验收 |
|---|---|---|---|---|
| C-R01 | 多对象智能建档 | 客户 / 联系人 / 商机草案；10 字段全量证据回指；`lead.establish` Plan | B-W03 | 字段准确率有基线；确认率有出数 |
| C-R02 | 纪要：说话人分离 + 行动项 | FunASR 说话人分离；LLM 抽行动项 / 承诺 → `task.create` 提案（去重） | A-09、B-W03 | 行动项召回率、说话人标注准确率有基线 |
| C-R03 | 标书多轮起草 + 合规检查 + 报价测算 | pydantic-graph 管道：起草 → 要求逐条对齐 → 废标风险 → 打回一次；citations 由模型产出；写限草稿区；报价测算的算术由代码做 | B-W03、C-R04 | 人工修改率、废标项漏检率有基线；审定仍由人 |
| C-R04 | 版面解析 + VLM | `doc-parse`：PaddleOCR 3.7 + PaddleOCR-VL-1.6（60 例表格与切分集 A/B）；Qwen3-VL-8B-Instruct 兜底 | A-09 | 表格与切分 60 例 ≥0.85；招标解析字段完整率有基线 |
| C-R05 | 导入 / 合同 / 发票 / 资质抽取 | 设计 v2.2 §5.8 前四项 | C-R04 | 各对象字段准确率有基线；金额与校验位由代码校验 |
| C-R06 | SMQ + 编译 + EXPLAIN | 模型只出 SMQ → 确定性编译 → `guard.validate_and_rewrite` → `EXPLAIN` dry-run；审计三件齐 | B-R07 | golden 起步 ≥0.80、收口 ≥0.85；越权与注入 = 0 |
| C-R07 | 客户 360 画像 + 版本语义 diff | PG 视图投影；摘要 + 引用；结构化 diff + 影响归纳 | B-R03、B-R04 | 摘要采纳率有出数；差异召回率有基线 |
| C-R08 | 话术 / 邮件起草 | Skill + 记忆偏好 + 引用；发送一律人工 | B-W03、B-W06 | 采纳率、修改率有出数 |
| C-R09 | 采集管道 + 竞对情报 + 合同条款初筛 | 四表 + 三入口；污点降级；待审区 | B-G01 | `confidence` 由代码计算；来源可溯 |
| C-R10 | 前端 AI 组件 | ⌘K、行内建议（派生层）、来源面板、可撤销卡、降级提示、AI 标识；双端 1:1 | B-R01 | 主要页面覆盖；AI 生成内容 100% 带标识 |
| C-W01 | **GATE-2 首批 L1 开闸** | 按 `(tenant, agent, skill)` 证据逐个开；72h 可撤销卡 | B-W05 | GATE-2 五条逐项有证据；撤销率 ≤15% |
| C-W02 | MCP 客户端试点 | 1–2 个只读外部源 | B-G01、C-R01 | 未授权 = 0；污点降级生效 |
| C-G01 | RAG 实验轨道 | Contextual Retrieval（上下文头只进 embedding 输入）、Agentic 检索（计入 `max_turns`）、Qwen3-Embedding-4B（MRL 到 1024 维）的离线对照 | B-R01、A-06 | 每项出「转正 / 不转正」结论；不达 KB §8.2 基线不切 |

### 5.2 出口标准

- [ ] 首个 L1 skill 在试点租户开启，撤销率 ≤15%。
- [ ] 触发动作覆盖 ≥15/18。
- [ ] 站上 A2 及以上的业务功能 ≥25（辅助描述量）。
- [ ] 所有 AI 生成内容带显式 + 隐式标识；写操作带撤销。

---

## 6. 阶段 D：I9

| ID | 任务 | 关键动作 | 依赖 | 验收 |
|---|---|---|---|---|
| D-01 | A2 立项管道 | 撞单校验 → 建档草案 → 关联 → 补全；Plan 由人确认 | C-R01、C-W02 | 触发器 #13 完整；立项仍由人确认 |
| D-02 | A4 情报 + A9 运营 | 信号扫描（增量）、竞对画像、配置审计、AI 向导 | C-R09 | 两个 profile 完整 |
| D-03 | P1 触发器 10 行 | #5 / 6 / 7 / 9 / 10 / 11 / 12 / 15 / 17 / 18 + 新增「合同附件上传」 | B-R02…C-R09 | 18 / 18（+1） |
| D-04 | L1 逐 skill 扩面 | 按 GATE-2 证据逐个开 | C-W01 | 每个开启的 skill 有窗口证据 |
| D-05 | 补全项 | 审批流自然语言配置草案、考核评语、客户分群 / 流失、归因聚合、集团材料摘要卡 | — | 各自有 golden 与降级路径 |
| D-06 | 多 Agent 委派 | M0 hub；深度 ≤1；`origin=agent` 重进 M0 | B-W01 | 委派链路可回放 |
| D-07 | 质量承诺页 + 平台运营视图 | 对租户只出脱敏聚合，不暴露 judge 分与 trace | B-G05 | 指标真实可查 |
| D-08 | 全量验收 | traceability 全绿、红线 = 0、三剧本演练通过 | 全部 | 设计 v2.2 §12 DoD 全绿 |

**出口**：10/10 profile（含 M0）；触发动作覆盖 ≥16/18；红线 / 越权 / 注入 = 0；首字 P95 ≤3s；单位任务成本 ≤ 上版 ×1.3。

---

## 7. 原 I8 / I9 条目处置（已按设计 v2.2 修正）

| 原条目 | 处置 | 目标 | 说明 |
|---|---|---|---|
| 外部 MCP 接入 | 吸收 | I8a 底座（B-G01）+ I8b 试点（C-W02） | 协议 2026-07-28（无状态核心）；Tasks 属扩展且官方 Python SDK 未实现，不排期 |
| 对外 CRM MCP Server | **不进一期** | P2 | PRD §10〔R61〕 |
| 采集管道四表 + P68–P70 | 保留 | I8b（C-R09） | 绑定 A4 情报 |
| `ai_eval_gate` 族 + baseline | **升级，不是替代** | I8a（B-G05） | 门禁结论仍在 PG；Langfuse 只留明细（ADR-008） |
| Langfuse + ClickHouse | 吸收，**同批** | I8a（B-G03） | ClickHouse 是 Langfuse v3 必需组件，不能延后 |
| ai-eval-sandbox | 吸收 | I8a（B-G05） | 无出网、资源限额、禁热更 |
| OpenBao / MFA / DLP / SBOM | 并行安全轨 | I8a–I8b | 不阻塞 R 轨 |
| 审计哈希链 | 前移 | I8a（B-G02） | AI 写操作前置 |
| decision-serve / sglang | 不排期 | spike | 判定器只作降本替换位，过阈值才评估 |
| GATE-3 演练 | 吸收 | 每阶段 | 三剧本进发布评审 |
| 平台运营后台 | 降级 | I9（D-07） | 先做只读视图 |
| 全部 feature flag 打开 | 改需求 | — | 逐能力 GATE 通过后开 |

---

## 8. 量化目标（凡与已定案值冲突，一律以已定案值为准）

| 指标 | 现状 | 阶段 A | 阶段 B（I8a） | 阶段 C（I8b） | 阶段 D（I9） | 口径 / 约束 |
|---|---|---|---|---|---|---|
| 有 LLM 调用的触发动作覆盖 | 0 / 18（P0 触发器 0 / 8） | — | ≥12/18，P0 8 / 8 | ≥15/18 | ≥16/18 | PRD §5.7.5；辅助描述，不作门禁 |
| 站上 A2 及以上的业务功能数 | 约 8 | — | ≥15 | ≥25 | §5 表内全部达标 | v1.2 自定描述量，**不作门禁** |
| 活跃 Agent Profile | 5 / 10 有实现（名册仅 1 active） | 名册与代码一致 | ≥7 / 10 | ≥8 / 10 | 10/10（含 M0） | ITERATIONS 附录 A |
| 工具注册 | 5 | 5 | READ 14 + CW 13（累计 32） | 随能力补 | — | 设计 v2.2 §5.10 |
| 自动化率（净） | 0 | 0 | 0（observe 累计） | 试点租户按 GATE-2 开 | 逐 skill 扩 | AI_DESIGN §10.2；不作发版门禁 |
| 撤销率 | 未测 | 观测 | 观测 | ≤15% | ≤15% | GATE-2 G2-5 |
| 卡片采纳率 / 修改率 | 未测 | 有出数 | 有出数 | 有出数 | 有出数 | AI_DESIGN §10.2；不设阶段阈值 |
| 引用正确率 | 无答案层 | — | ≥0.95 | ≥0.95 | ≥0.95 | CONTRACTS §3.5 / KB §8.2 |
| 拒答正确率 | 无答案层 | — | ≥0.90 | ≥0.90 | ≥0.90 | CONTRACTS §3.5 / KB §8.2 |
| Recall@8 | 未测 | A/B 基线 | ≥0.85 | ≥0.85 | ≥0.85 | KB §8.2（200 问） |
| NL2SQL golden 准确率 | 未测 | — | — | 起步 ≥0.80，收口 ≥0.85 | ≥0.85 | **本方案自定，入 `baselines/*.json` 后才可门禁** |
| 抽取字段准确率 / 完整率 | 未统一 | — | — | 建基线 | 达标 | **本方案自定**，按对象分层，入 baseline 后才可门禁 |
| 首字 P95 | 不可测（非流式） | 可测且出数 | ≤3s | ≤3s | ≤3s | PRD〔R55〕 |
| 单位任务成本 | 未归因 | — | 有归因 + 硬上限 | ≤ 上版 ×1.3 | ≤ 上版 ×1.3 | EVAL §3.2 / OPS §3.2；**不设降幅目标** |
| Eval 红线 | 资产不足 | G1 本地可跑 | 各专项达〔E23〕规模 | = 0 | = 0 | CONTRACTS §3.5 |

---

## 9. 落地工作流

**分支与合并**：`main` 保护；分支按任务编号命名（`feat/a-01-ci`、`feat/b-r02-trigger`…）。每个任务一个 PR，带变更说明、契约影响、回归结果、回滚方式。迁移按阶段独立编号。

**契约优先**：先冻结字段与语义再写实现（`ToolSpec`、`run_envelope`、`ai_model_endpoint`、`ai_source_admission`、Plan run envelope、CAC manifest、`trigger_rules`、`ai_derived`）。新增字段带 `contract_version`；旧字段先 deprecated 不删。

**双跑与灰度**

| 场景 | 策略 |
|---|---|
| rerank / embedding 换模型 | 影子列双写 → 影子索引 → 同批评测 → 切读 → 旧 profile 保留 30 天 |
| 派生层 | 按租户白名单 + skill 级 flag；关闭即停写，已有数据保留 |
| 触发器 | 先只读类与派生层；批量任务进 `batch` 队列；每租户日上限 |
| L1 自动执行 | observe 影子 → 对比报告 → GATE-2 → 按 `(tenant,agent,skill)` 开 |
| MCP 客户端 | 单租户试点 → 白名单 → 全量 |

**数据与安全**：只做加法迁移；外部内容一律先进待审 / 建议，禁止直接进指令区；`local_only` 租户在路由层硬断言；所有 AI 业务写可撤销。

**回滚**：逐项策略见设计 v2.2 §7.5。

---

## 10. 风险与应对

| 风险 | 触发信号 | 应对 |
|---|---|---|
| R 轨铺量抬高调用量与成本 | 单位成本日环比 +50%、配额告警 | **B-W04 预算硬上限先于 B-R02 全量开**；巡检归平台成本池；每租户日上限 |
| 派生层结论误导用户 | 反馈踩率上升 | 证据链接 + 置信 + 「AI 生成」标识；`auto_derived` 信任度；可重算 |
| `inferred` 任务被误开自动写 | G1 用例失败 | 用例断言 `inferred ∧ AUTO_WRITE = 0`；GATE-2 逐 skill 开 |
| RLS 收口导致查询为空 | 缺上下文返回空被误判为 bug | A-07 夹具先行；启动断言 |
| 影子回放被用来「凑窗口」 | 真实流量占比过低 | 拍板时同时定下限；未拍板则只认真实流量 |
| 换 ASR / 解析模型后质量回退 | A/B 不达基线 | 不切；旧路径保留一个迭代 |
| 观测升级引入不兼容 | 告警失效 | staging 先触发一遍；镜像钉 digest |
| 范围回潮（按旧 I8/I9 或 W0–W3 开工） | 任务编号对不上 | §0.2 四问；变更需 ADR |

---

## 11. 里程碑验收清单

- [ ] **阶段 A**：§3.2 全部通过。
- [ ] **阶段 B**：§4.3 全部通过。
- [ ] **阶段 C**：§5.2 全部通过。
- [ ] **阶段 D**：10/10 profile；触发动作 ≥16/18；红线 / 越权 / 注入 = 0；首字 P95 ≤3s；成本 ≤ 上版 ×1.3；traceability 全绿。

---

## 12. v1.1 → v1.2 修订记录

| # | 修订 | 对应不一致 | 原因 |
|---|---|---|---|
| 1 | 取消 W0–W3 编号，改三轨四阶段 | J21 | 自称对齐设计的 F 块，实际 12 项里混入了设计放在 I8b / I9 的内容 |
| 2 | R 轨与 W 轨并行，R 轨不等写路径加固 | — | 只读 / 派生层能力不写业务数据，没有理由排在治理之后 |
| 3 | 删除「AI 参与业务动作 ≥50%」「L1 占比 ≥50%」 | J4 | 设计已废止自造参与度公式；改为「站上 A2 及以上的功能数」描述量 |
| 4 | 删除成本降幅目标与「人工推翻率」阶段阈值 | J5、J6 | 设计口径是「不设口号、≤ 上版 ×1.3」 |
| 5 | Recall@8 恢复 ≥0.85；引用 / 拒答出处改回 CONTRACTS §3.5 / KB §8.2 | J7、J8 | 已定案值 |
| 6 | 抽取准确率数值标注「自定，入 baseline 后才可门禁」 | J9 | 无定案值，不能冒充 |
| 7 | NL2SQL 安全描述改为「AST 白名单 + 禁用节点清单」 | J10 | 代码事实；v1.1 把 v2.0 的同类错误带了回来 |
| 8 | 拒答改为「答案层独立充分性判定；τ 只留检索层」 | J11 | 设计 §6.2 |
| 9 | Agentic 检索按 `max_turns` 预算表述，移入 C-G01 实验轨道 | J1、J12 | 设计定为实验位；v1.1 把它当前置必做 |
| 10 | Contextual Retrieval / Late Chunking 移入 C-G01；W0-03 中「混合索引」删除（已实现） | J1 | 同上；已实现的不该再排期 |
| 11 | rerank（A-06）去掉对入库改造的依赖 | J2 | rerank 只依赖 `tei` 载体 |
| 12 | 语义层三表进 I8a（B-R07）；SMQ / 编译 / EXPLAIN 进 I8b（C-R06） | J3 | 设计放 I9 偏晚，前置块又太早 |
| 13 | 文档解析写明确切选型（PaddleOCR 3.7 + PaddleOCR-VL-1.6 + Qwen3-VL-8B），不写「MinerU 类」 | J13 | TECH〔T108〕：MinerU 许可不装 |
| 14 | Langfuse 与 ClickHouse 同批（B-G03） | J14 | Langfuse v3 自托管必需 ClickHouse（已核实） |
| 15 | A1 线索评估进 I8a 的 R 轨（B-R03），不再在 I7 做 | J15 | 统一一套排期 |
| 16 | 判定器不排期；评分用 LLM 快档 rubric | J16 | 设计与实施原本互相矛盾 |
| 17 | `ai_eval_gate` 改为「升级」，不再列为「不实现」 | J17 | ADR-008：门禁结论在 PG |
| 18 | 删除「记忆 2.0」「无时序事实」表述；改为 `valid_from` 写入（B-W06） | J18 | 设计 §6.3 |
| 19 | 重画总览图（§2），I8a / I8b 各一个节点 | J19 | 原图 I8a 不出现、I9 出现两次 |
| 20 | 基线改为本地仓库 `911dda1` + 2026-11-25 工作树 | J20 | `备份/novacrm1124` 实为 I6 提交 |
| 21 | 补 8 个设计有、v1.1 无的任务：B-W01、B-W03、B-W02、B-W04、B-W06、B-R02、A-08（`ff_observe_shadow`）、B-G04 | J22 | 设计 P0-7 / P0-8 / P0-9 / P0-10 / P1-4 / P1-9 / P1-10 原本没有任务行 |
| 22 | 新增阶段 A 的技术基线对齐（A-02 Promtail → Alloy 与镜像钉版、A-09 taskiq 0.13 / ASR / LiteLLM） | — | 设计 v2.2 §2 的替换项需要任务承载 |
| 23 | 新增派生层、触发器引擎、生产线、冷启动相关任务（B-R02、B-R08、B-W05、A-08）与 §9.1 需拍板项 | — | 设计 v2.2 §6.13–§6.15、§9.1 |
| 24 | 基线更新为 HEAD `0e78651`；I7 完成度按「I7 核销」重述；阶段 A 改为「地基与 I7 残余」，A-07 降为 CI 常驻、A-10 改为 I7 残余 | J20 | 写文档期间仓库提交了 I7 收尾（观测栈、备份 / PITR、ADR-041） |
| 25 | 提议的 ADR 编号自 042 起 | — | ADR-041 已被 I7 实施记录占用；**2026-11-25 追记：ADR-042 已被阶段 A「CI 载体与 RLS 常驻用例」实施记录（BUILD_DECISIONS ADR-042）实际占用，后续提议编号顺延为 043 起** |

---

## 13. v1.1 旧任务映射

| v1.1 | v1.2 |
|---|---|
| I7-01 / I7-02 / I7-03 / I7-04 / I7-05 / I7-06 / I7-11 | A-07 / A-10 + B-W06 / A-02 / A-10 / A-08 / A-03 / A-01 |
| I7-07 … I7-10 | A-10（并行，不阻塞） |
| W0-01 / W0-02 | A-03 + A-04 + A-08 / A-04 + B-W04 |
| W0-03 | 拆：已实现部分删除；上下文头 → C-G01；解析 → C-R04 |
| W0-04 / W0-05 / W0-06 | A-06 / B-R01 / C-G01 |
| W0-07 / W0-08 / W0-09 / W0-10 / W0-11 / W0-12 | A-02 + B-G03 / B-R08 + B-G05 / A-08 / B-G01 / B-G02 / B-R07 + C-R06 |
| W1-01 … W1-11 | B-R03 / B-R03 / C-R01 / B-R04 / B-R04 + C-R02 / B-R05 / B-R01 / C-R06 / B-W02 + B-W03 / C-W02 / C-R10 |
| W2-01 … W2-09 | C-R04 / C-R03 / C-R03 / C-R07 / C-R02 / C-R09 / C-R07 / C-R03 / C-R09 |
| W3-01 … W3-08 | D-01 + D-02 / D-03 / C-W02 / D-06 / D-07 / C-W01 + D-04 / D-07 / D-08 |
