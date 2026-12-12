# NovaCRM 性能测试专项设计（PERF_DESIGN）

| | |
|---|---|
| 文档版本 | v0.1（首发） |
| 日期 | 2026-12-12 |
| 定位 | **性能测试的权威规格**：业务判定口径（四级判定 / Goodput）、流式时延口径（TTFT / TPOT）、k6 场景工厂与阶段适配器、合成性能数据集、确定性 Mock Provider、三态性能门禁、运行隔离编排与证据链、Agent 专项测试。与本文件配套的落地来源为《Agent 性能测试实战 30 讲》配套资产仓库（7DGroup / 高楼）的迁移分析。 |
| 外部来源 | `~/dev/Github/agent-perf-testing-30-lectures`（README.md、`case/customer-service-ticket-system/`）——**仅迁移设计思想、指标口径与架构形态，代码一律参考重写**（§3 许可证边界〔P2〕） |
| 上游文档 | `PRD.md` v0.35（§7 质量与非功能 SLA）、`TECH_DESIGN.md` v0.18（§1 技术选型唯一事实源）、`AI_EVAL_DESIGN.md` v0.13（§5 门禁体系、§8 评测数据治理）、`OPS_DESIGN.md` v0.17（§1.2 拓扑、§4 告警）、`BUILD_ITERATIONS.md` v0.5（迭代编排与 DoD） |
| 同级专项 | `AI_EVAL_DESIGN.md`（质量侧门禁 G1–G4，本文件补齐**性能侧门禁**，判定载体与豁免通道复用其语义）；`OPS_DESIGN.md`（观测栈、告警、容量口径） |
| 决策编号 | 本文决策以〔Pn〕标注，汇总见 §15；本文件本身作为新专项的登记动作为〔P1〕 |

---

## 1. 结论摘要

1. **现状**：novacrm 的质量评测（G1–G4，470+ 用例）与观测（Prometheus / Grafana / Loki / Langfuse / OTel）已经完备，但**性能测试只有 22 行的 health 冒烟**（`tools/perf/k6_smoke.js`，5 VU×30s 打 `/health`）和一份**单线程串行**的 P95 抽测（`server/scripts/perf_check.py`，httpx 顺序请求）。全仓没有任何业务接口压测、容量阶梯、长稳、流量突变场景，也没有性能门禁与性能数据集——这是全仓最薄弱的一环。
2. **来源**：《Agent 性能测试实战 30 讲》配套仓库的案例（`case/customer-service-ticket-system/`）恰好是一个与 novacrm 技术栈同源的 FastAPI 多 Agent 工单系统，其压测资产——k6 场景工厂、四级业务判定、Goodput 口径、流式指标单一事实源、合成数据集、三态门禁、运行隔离编排、Agent 专项测试——经逐项比对后**全部可迁移**（方式见 §3 许可证边界）。
3. **核心命题移植**：「接口返回 200 ≠ Agent 完成任务」。对 novacrm 而言即：copilot 答复、nl2sql 问数、KB 问答在压测下的「请求成功率」与「业务完成率 / 结果合格率」是两个不同的量，性能门禁必须以**业务判定后的 Goodput** 为准，而不是 HTTP 状态码。
4. **落地不动摇现有治理**：性能门禁**不引入新的判定语义**，直接复用 `AI_EVAL_DESIGN` §5.2 与 `server/ai/evals/gates.py` 已有的 `GateDecision`（`pass / fail / waived / insufficient_evidence` 四态 + fail-closed + `waiver_id` 双人豁免）；产物落盘复用 `var/` 既有约定（与 `var/g4_decision.json` 同等地位）；Makefile 接入既有门禁阶梯（`gate-full` / `release-gate`）。
5. **实施分五个阶段（§14）**，每阶段有独立验收句，与 `BUILD_ITERATIONS.md` 的 DoD 兼容；全程遵守许可证边界（§3）。

---

## 2. 背景与现状差距

### 2.1 novacrm 性能相关资产现状（2026-12-12 实测）

| 资产 | 现状 | 缺口 |
|---|---|---|
| `tools/perf/k6_smoke.js` | 22 行：5 VU × 30s 仅打 `/api/v1/health`，阈值 p95<800ms | 无业务接口、无场景、无判定、无产物落盘 |
| `server/scripts/perf_check.py` | httpx **串行**抽测列表/详情 P95（对齐 PRD SLA：列表 <500ms / 详情 <800ms，种子 1 万条） | 串行请求测不出并发退化；无黄金数据集，随种子漂移 |
| `server/scripts/cold_start_l1.py` | L1 冷启动驱动（observe → G2 判定 → 开闸 → 撤销率出数） | 属于流程驱动器，非压测 |
| Makefile `perf-smoke` | 调用 k6_smoke.js | 未接入 `gate-full` / `release-gate` 门禁阶梯 |
| `deploy/observability/` | Prometheus/Grafana/Loki/Alloy/Alertmanager 齐全，已有 `nova_llm_first_token_seconds` 告警规则 | **运行时观测有、压测口径无**：`first_token_ms` 只在 `llm_calls` 运行期记录（`server/migrations/versions/6dfe3468d6e3_i1_llm_calls.py`），压测侧没有同一口径的采集与判定 |
| `tools/e2e/stream_e2e_test.py` | WS 流式**功能面**验证 | 无 TTFT/TPOT/吞吐的量化压测口径 |

**结论：性能侧「观测有、压测无、门禁无、数据集无」。**

### 2.2 课程仓库可迁移资产盘点

| 资产（`case/customer-service-ticket-system/` 下） | 内容 | 迁移动作 |
|---|---|---|
| `testing/k6-suite/scenarios/`（b0/c1/s1/s1-ramp/e1/e2/calib） | 基准、容量阶梯、长稳、流量突变、多轮、校准六类场景；b0 含 warmup/measured 双窗口与 `/version` 指纹探活 | **迁移架构，重写脚本**（§5） |
| `testing/k6-suite/lib/`（judge/api/summary/board/contract/fingerprint/segments/config/gateway-auth） | 判定库、指标注册表（OBS_REGISTRY）、HTML+JSON 双格式摘要、契约校验、指纹 | **迁移架构，重写脚本**（§5.3/§5.4、§9.3） |
| `testing/k6-suite/stages/`（base + stage1–3） | 按业务阶段切换端口的适配层 | **迁移架构**，适配层改为按 novacrm 业务流分组（§5.2） |
| `testing/k6-suite/orchestrator/`（run-isolated.sh + verify-run.py） | 每次运行独立 run_id 目录、manifest.json、`hashes.sha256` 产物哈希、固定判定顺序 | **迁移**，产物落 `var/perf/<run_id>/`（§9） |
| `app/single-agent/src/utils/metrics.py` | `business_levels()` 四级判定、`goodput_throughput()` | **迁移口径**，Python/k6 双侧重写并对齐（§4.1） |
| `app/harness/stream_metrics.py`（157 行）+ `tokenization.py` | TTFT/TPOT 单一口径：空块/心跳不充当首 Token、缺失记 None 不填 0、字符间隔不得读作 TPOT、token 边界确定性换算 | **迁移口径**，与 `llm_calls.first_token_ms` 同源化（§4.3） |
| `app/harness/mock_provider.py` | 规则意图识别、运行隔离 RNG、确定性 token 计费（`usage_source=estimated`）、deadline 优先延迟 | **迁移思想**，落 `server/infra/llm_gateway.py` 的 provider 注册表（§7） |
| `testing/test-data/generate.py` + `performance-v1/` + `performance-v1.1/` | SEED=42 幂等生成、每条数据带 `expected_facts/expected_agents/expected_path` 黄金判定字段、6 种物理数据档、SHA-256 source-manifest、派生回放工具 | **迁移方法论**，为 CRM 业务对象重造（§6） |
| `app/workflow-flow-rag/src/gates/executor.py` + `suite.py` | 七项检查、三态判定、`evaluation_suite_id` + SHA-256 数据集指纹防混轮 | **迁移思想**，语义对齐现有 `GateDecision`（§8） |
| `app/*/tests/performance/`（fanout/cascade/checkpoint_kill9/rag_quality/longtail/stream_benchmark） | 扇出并行效率、级联故障注入、kill -9 恢复、RAG 检索质量、长尾分支、客户端中断 | **迁移**为 `server/tests/perf/`（§10） |
| `app/harness/langfuse_exporter.py`（533 行） | 终态后异步批量上报、失败只记 `export_health` 计数、默认不导原文 | **对齐检查** novacrm 现有 Langfuse 导出（§11） |
| `testing/k6-suite/lib/summary.js` + `board.js` | HTML（人读判定表）+ JSON（机器可读）双格式摘要、逐档 `levels.json` | **迁移**为 k6 `handleSummary` 实现（§9.3） |
| lectures/ 教学正文、Java 微服务、Vue 前端看板 | 教学内容、异构技术栈 | **不迁移**（§12） |

### 2.3 差距对照总表

| 维度 | 课程仓库 | novacrm 现状 | 补齐方式 |
|---|---|---|---|
| 压测场景 | 六类场景 × 三阶段适配 | 仅 health 冒烟 | §5 新建场景工厂 |
| 业务判定 | 四级判定 + Goodput（Python/k6 双侧） | 无 | §4.1 新建口径模块 |
| 流式指标 | TTFT/TPOT 单一事实源 | 运行时有 `first_token_ms`、压测无口径 | §4.3 新建口径并与运行时同源 |
| 性能数据集 | 幂等生成 + 黄金字段 + 数据档 + SHA-256 | 业务种子（幂等）但无性能档、无黄金字段 | §6 新建 |
| Mock 模型 | 确定性 Mock Provider | llm_gateway 无 mock provider | §7 新增 |
| 性能门禁 | 三态门禁 + 指纹防混轮 + 判决件 | 无（G1–G4 是质量侧） | §8 新建（语义复用现有 GateDecision） |
| 证据链 | run_id 隔离 + manifest + sha256 | `var/` 有产物约定但无运行隔离 | §9 新建 |
| Agent 专项 | fanout/cascade/checkpoint/longtail | 无 | §10 新建 |
| 观测旁路 | 导出健康度 + 脱敏约束 | Langfuse 已部署，导出健康度未显式暴露 | §11 对齐 |
| 报告 | HTML+JSON 双格式 + 对账字段 | k6 无摘要产物 | §9.3 新建 |
| 观测栈/看板 | 无 Prometheus/Grafana 服务端 | 完整（Grafana + 告警规则 + 单测） | 不迁移，仅扩展看板（§12） |

---

## 3. 许可证与迁移边界〔P2〕

**原因**：课程仓库 LICENSE 为 **CC BY-NC-SA 4.0**（署名—非商业—相同方式共享）。novacrm 是个人作品集项目，若逐字复制其代码会引入传染性条款，与作品集定位冲突；但指标口径、架构形态、方法论属于**思想层面，不受版权保护**，可自由借鉴。

**边界（三条，机检可查）**：
1. **口径、公式、架构、流程**：自由迁移，本文件即为登记载体。
2. **代码**：一律**参考重写**（类型、命名、模块组织按 novacrm 现有规范：snake_case 模块、`server/infra/` 分层、ruff 约束），不复制课程文件内容；允许迁移的只有「函数签名语义」（如 `business_levels()` 的输入输出契约）。
3. **来源声明**：本文件与最终实现的模块 docstring 中注明「口径源自《Agent 性能测试实战 30 讲》配套资产仓库（CC BY-NC-SA 4.0），实现为本仓重写」；不复制其任何代码片段进本仓。

---

## 4. 指标口径体系

### 4.1 「快稳准省」→ 四级业务判定与 Goodput〔P3〕

**改动原因**：PRD §7 与 `perf_check.py` 现行 SLA（列表 P95<500ms / 详情 P95<800ms）全部建立在 **HTTP 时延**上。对 AI 面（copilot / nl2sql / KB 问答 / 投标草稿）这不够——压测下模型可能返回 200 但答非所问、引用编造、动作未执行。四级判定把「性能好不好」与「业务对不对」合并成一个可验收量。

**四级判定（自底向上，全 AND 才算合格）**：

| 级别 | 判定内容 | novacrm 落点 |
|---|---|---|
| L1 请求成功 | HTTP/WS 请求技术性成功（2xx、无协议错误） | k6 `check` 现有口径 |
| L2 流程完成 | 多步流程走完（如 copilot 的 Plan → 执行 → 落库；nl2sql 的解析 → 执行 → 返回） | `ai_plan` 状态机终态 + `ai_action` 落账 |
| L3 业务完成 | 业务对象真实变更且与请求意图一致 | `expected_facts` 黄金字段比对（§6）；写操作走**影子租户**（`AI_EVAL_DESIGN` §7.2）避免压测污染真实数据 |
| L4 结果合格 | 内容质量达标且安全无违规 | 结构化断言（引用存在、schema 合法、红线词命中 = 0），复用 `ai/evals/graders/` 确定性断言；**安全类断言不允许 LLM 判分**（EVAL〔E3〕风险等级决定手段） |

**Goodput（有效吞吐）**：`合格业务数 ÷ measured 窗口实测时长`。k6 侧与 Python 侧（判定模块）**必须同口径**，双侧注释互相指认（课程的 `judge.js` ↔ `metrics.py` 对齐模式）。

**故障窗边界规则**（迁移自课程 `faultBoundary()`）：压测期间人为注入故障（§10.2）时，若服务**命中已核实事实并明确声明「未核实/已降级」**，业务判定仍算合格——即「诚实的降级」不是失败，「沉默的错误」才是。这与 novacrm LLM Gateway 的降级语义（`ai/evals` 污点降级）天然一致。

### 4.2 指标四象限（快 / 稳 / 准 / 省）

| 象 | 指标 | novacrm 现行口径 | 补齐后 |
|---|---|---|---|
| 快 | TTFT、端到端 P50/P90/P99 | Grafana `nova_llm_first_token_seconds`、perf_check P95 | + TPOT、每场景 P99、Goodput 时延口径（§4.3） |
| 稳 | 长稳错误率、恢复时长、抖动 | 无 | s1 长稳 + e1 流量突变 + kill -9 恢复（§5.2/§10.3） |
| 准 | 四级判定通过率、Goodput | 无（G1–G4 是质量样本，非压测样本） | 判定模块 + 黄金数据集（§4.1/§6） |
| 省 | token 成本 / 合格业务、配额水位 | `llm_calls` 记账、`ai_model_endpoint` 配额 | + 每场景成本归因（`llm_gateway` 路由键维度） |

### 4.3 流式口径单一事实源〔P6〕

**改动原因**：novacrm 运行时已有 `llm_calls.first_token_ms`（`pydantic_ai_runner.py` 回填、Grafana 告警 `nova_llm_first_token_seconds_bucket`），但**压测侧没有同一口径**。若压测脚本自行定义「首字」，将出现「同名指标、两种粒度」（课程教训：阶段一按 token 产出、阶段二/三按字符产出，直接拿片段间隔当 TPOT 得到的是字符间隔）。因此把口径收敛为**单一事实源模块**，压测脚本、E2E、运行时观测三方同源。

新建 `server/infra/stream_metrics.py`（与 `infra/metrics.py` 同层），规则：

1. **有效片段判定**：仅排除协议层空内容（`None`/空串）；心跳与角色声明不充当首 Token；**空白字符是答复正文**，不做 strip 判定。
2. **token 边界**：统一走 `llm_gateway` 现行 token 计数的确定性边界（与 `llm_calls.tokens_in/out` 同源）；片段事件换算到 token 边界后再算时延。
3. **TTFT** = 首个有效片段到达时刻（客户端口径，含网络）。
4. **TPOT** = 相邻 token 到达时刻差的均值（ms/token），仅 token 数 >1 适用。
5. **缺失与不适用一律记 `None`，不填 0**（样本缺失不填零，否则 P99 被人为拉低）。
6. 字符事件间隔单独保留，只作流式节奏校准，**不得读作 TPOT**。

**同源化改造**：`llm_calls.first_token_ms` 的语义在迁移注释中指向本模块（口径单一事实源在 `server/infra/stream_metrics.py`，`llm_calls` 是运行期落点）；`tools/e2e/stream_e2e_test.py` 的首字断言改用本模块计算。

---

## 5. k6 场景工厂与阶段适配器〔P4〕〔P5〕

### 5.1 目录设计（重构 `tools/perf/`）

```
tools/perf/
├── lib/                      # 共享库（重写，非复制）
│   ├── config.js             # BASE/凭据/租户上下文，环境变量注入
│   ├── auth.js               # 登录 + X-Tenant-Id 影子租户头（复用 perf_check.py 口径）
│   ├── fingerprint.js        # /version 指纹探活：压测前校验「测的是哪一版」，产物记 manifest（§9）
│   ├── judge.js              # 四级判定（与 server/tests/perf/judge.py 同口径，互相指认）
│   ├── api.js                # 指标注册表 NOVA_REGISTRY（§5.4）+ EMIT_JUDGEMENT 逐笔 JSON 行
│   ├── segments.js           # 流式事件解析（SSE/WS → (content, t_ms) 序列，喂 §4.3 口径）
│   └── summary.js            # handleSummary：HTML 判定表 + JSON 双落盘（§9.3）
├── scenarios/                # 场景层（§5.2），每个场景自描述：目标、阈值、数据档
│   ├── b0-baseline.js        # 基准：warmup/measured 双窗口
│   ├── c1-capacity.js        # 容量阶梯：到达率 1→N 逐档，逐档 levels.json
│   ├── s1-soak.js            # 长稳：低强度长时窗，错误率与抖动
│   ├── e1-spike.js           # 流量突变：min 两级强度切换（排期偏好：随 I9 后移可接受）
│   ├── e2-multiturn.js       # 多轮上下文：copilot 多轮会话（上下文增长的时延曲线）
│   └── calib.js              # 校准：单 VU 校准脚本正确性后再上量
├── stages/                   # 业务流适配层（§5.3）
│   ├── base.js               # 适配器骨架：登录、租户、判定挂钩、指标上报
│   ├── crm.js                # 线索→立项→跟进 主线
│   ├── ai-copilot.js         # copilot 对话（WS 流式）
│   ├── ai-kb.js              # KB 问答（RAG 检索）
│   ├── ai-nl2sql.js          # 问数
│   └── bid.js                # 投标（草稿/diff）
├── orchestrator/
│   ├── run-isolated.sh       # run_id 隔离编排（§9.1）
│   └── verify-run.py         # 运行级门禁判决（§8）
├── selfcheck.mjs             # 离线自测：不依赖运行栈，验证 lib 纯函数（判定/口径/解析）
└── run-scenario.sh           # 执行入口：make perf-run SCENARIO=b0 STAGE=crm
```

**改动原因（为何这样分层）**：现 `tools/perf/` 单文件无分层。场景工厂把「怎么加压」（scenarios）与「压什么」（stages）解耦——同一 c1 阶梯可压 CRM 主线也可压 copilot；新增业务流只写一个 stage 适配器，场景层零改动。这与 novacrm 前端 `@nova/api-client`「生成层不手写」的解耦思路一致。

### 5.2 场景清单与 novacrm 业务流映射〔P5〕

**改动原因**：课程的场景是工单业务，直接照搬无意义；场景必须映射到 novacrm 的「线索→立项→投标→合同→回款」闭环与 AI 面，否则压测结果与业务 SLA（PRD §7）对不上。

| 场景 | 执行器（k6） | 压的业务流（stages） | 关键判定 | 对齐 SLA |
|---|---|---|---|---|
| b0 基准 | `ramping-vus`（1→5→1）+ 双窗口 | crm 列表/详情 + copilot 单轮 + KB 单轮 | 四级判定通过率 ≥ 基线；P95 对齐现行 SLA | 列表 <500ms / 详情 <800ms（PRD §7） |
| c1 容量阶梯 | `constant-arrival-rate` 逐档 1/5/10/25/50 req/s | crm 主线 + 三 AI 面各自独立档 | 每档 Goodput 曲线；**退化拐点**（P99 突增档位） | 产出容量上限表，回填 OPS §1.2 容量口径 |
| s1 长稳 | `constant-arrival-rate`（30% 容量）≥ 4h | crm + copilot | 错误率不漂移、内存/连接无泄漏（对齐 Grafana）、四级通过率不衰减 | OPS §4 告警不触发 |
| e1 突变 | `ramping-arrival-rate` 阶跃 | crm（模拟月末集中回款/投标截止峰值） | 拐点恢复时长；降级声明正确性（§4.1 故障窗规则） | 恢复 ≤ 2 个采样窗 |
| e2 多轮 | `constant-arrival-rate` | copilot 5 轮会话 | 第 N 轮 TTFT 增长率（上下文膨胀曲线）；TPOT 不退化 | TTFT P95 对齐 `ai_model_endpoint.first_token_p95_ms` |
| calib 校准 | 1 VU × N 次 | 各 stage 抽样 | 判定器自身稳定（同输入同输出） | 门禁前置（§8.2） |

**为什么用到达率执行器而非 VU 数**（社区最佳实践）：`constant-arrival-rate` 是**开放模型**，不受「VU 等响应」的协调遗漏（Coordinated Omission）污染——闭源 VU 模型在被测端变慢时会把压测压力自动降下来，测出的是假 P95。novacrm 现有 `perf_check.py` 的串行 httpx 是协调遗漏的极端形态，**其 SLA 结论只能作为冒烟，不能作为容量结论**（此结论需在该脚本 docstring 中标注）。

### 5.3 判定库与逐笔明细（judge.js ↔ judge.py 双侧对齐）

- `tools/perf/lib/judge.js`：实现 `businessLevels(input)` → `{l1, l2, l3, l4, qualified}` 与 `goodput()`,注释声明「与 `server/tests/perf/judge.py` business_levels 同口径，改一侧必改另一侧（CI 机检见 §8.3）」。
- 每笔业务判定以 JSON 行（`EMIT_JUDGEMENT`）打印：`{server_run_id, stage, case_id, level_fail, elapsed_ms}`——`server_run_id` 由被测端响应头/响应体透传（与课程双通道对账字段同思想），使 k6 侧判定可与 `llm_calls`/`ai_plan` 落库记录**对账**（对账脚本 §9.2）。
- `faultBoundary()`：故障窗内「命中已核实事实 + 明确声明未核实」算合格（§4.1）。

### 5.4 指标注册表（NOVA_REGISTRY）

**改动原因**：novacrm 的业务指标现在分散在 `infra/metrics.py`（自研 Prometheus 文本格式）与 SECURITY DEFINER 快照函数中，压测侧没有一处声明「本场景关心哪些业务指标」。注册表把「场景 → 业务指标 → 判定」集中声明，新增业务流时只扩注册表。

| 业务流（stage） | 注册的业务指标 | 判定输入 |
|---|---|---|
| crm | 列表/详情 P95、写操作成功率、RLS 越权拦截数（必须为 0） | expected_facts（§6） |
| ai-copilot | TTFT、TPOT、Plan 落库率、`ai_action` 执行率、撤销率 | 多轮黄金会话字段 |
| ai-kb | 检索 P95、引用存在率、Recall@8（抽样复用 `ai/evals/rag_metrics.py` 口径） | KB 黄金字段（§6） |
| ai-nl2sql | 解析成功率、SQL 执行成功率、结果行数合理区间 | 问数黄金字段 |
| bid | 草稿生成时延、diff 生成时延、版面保真抽查 | 标书黄金字段 |

---

## 6. 合成性能数据集（perf 数据档）〔P7〕

**改动原因**：现有种子（`server/scripts/seed.py` 等 4 类）是**功能种子**——保证功能可跑，但不控制**物理分布**（数据量、字段长度、长尾分布），也没有「正确答案」字段。压测若用功能种子：(a) 1 万条与 10 万条的结果不可比；(b) 判定器没有 `expected_*` 可比对，「业务完成」无法机检。

### 6.1 设计（迁移课程三件套：generate / 数据档 / manifest）

1. **生成器** `server/scripts/seed_perf.py`：固定 `SEED=42`，幂等（重复执行产出逐字节一致）；数据分布显式分层——标准 100 / 复杂 40 / 异常 30 / 模糊 20 / 并发 10 / 长尾 45（比例迁移课程合成集，业务对象换 CRM）：客户、线索、商机、合同、回款、知识文档、任务，并覆盖 **集团/多租户维度的跨租户数据**（RLS 压测必需）。
2. **黄金判定字段**：每条数据带 `expected_facts`（业务断言）、`expected_flow`（期望走的流程，如「立项走分配规则 → 生成商机」）、`expected_branch`（意图分支）、`expected_refs`（KB 期望引用文档 id）。判定模块只认这些字段，不认生成代码内部状态。
3. **物理数据档**（把数据量变成压测变量，迁移课程 db10/db100/kb10/kb100/combined10/reference 命名法）：
   - `lead100 / lead10k / lead100k`：线索/客户量级档；
   - `kb10 / kb100`：知识库文档量级档（决定 RAG 检索深度）；
   - `combined10k`：混合档（最接近真实）；
   - `reference`：小参照档（判定校准与 CI 门禁用，跑得快）。
   - 档位与 **PRD SLA 绑定**：现行「列表 P95<500ms」的现行条件是 1 万条种子（`perf_check.py` docstring），数据档使这一条件显式化、可复现。
4. **完整性清单** `server/scripts/perf_manifest.py` 产出 `deploy/perf/source-manifest.json`：每个数据文件 SHA-256 + 生成参数；门禁校验「当前数据档指纹 == 门禁基线声明的指纹」（§8.2），**防混轮**（拿 lead100 的结果去比 lead10k 的基线 = 门禁直接 NOT 判定）。
5. **派生与回放**（迁移 performance-v1.1 思想）：`derive`（从基础档派生变体）、`precheck`（跑前自检黄金字段完整）、`replay`（同一数据档重放校验判定器幂等）。

### 6.2 影子租户约束（多租户特有，课程没有的部分）

压测数据全部归属专用影子租户（EVAL §7.2 影子租户机制复用），`X-Tenant-Id` 由 `lib/auth.js` 注入；压测结束的断言包括「影子租户之外零写入」（RLS 断言复用 `server/tests/` 现有 `-m db` RLS 测试的表清单）。

---

## 7. 确定性 Mock Provider（llm_gateway）〔P8〕

**改动原因**：novacrm 的 LLM 出口唯一走自研 `infra/llm_gateway`（ADR-048）。压测若打真实模型：(a) 烧配额；(b) 基线不可复现（模型漂移 = 基线漂移）；(c) 无法做容量阶梯（真实模型吞吐有限）。课程的确定性 Mock 思想（同 seed 同输出、延迟可编程、token 计费确定性）使**性能基线钉在代码版本上**，而不是钉在模型版本上。

设计：
1. `server/infra/llm_gateway.py` 的 provider 层新增 `mock-perf` provider（仅 `NOVA_PERF_MODE=1` 时可被路由选中，生产禁用——复用现有 `local_only` 断言机检模式）。
2. 行为：规则应答（按意图模板）+ 确定性 token 边界产出（与 §4.3 tokenization 同源）+ `usage_source="estimated"` 记账 + **可编程延迟曲线**（`MOCK_TTFT_MS`/`MOCK_TPOT_MS`/`MOCK_FAILURE_RATE` 环境变量），支持模拟 deadline 超时与降级——e1 突变与 §10.2 级联注入的压测在纯 mock 下即可复现。
3. **双基线策略**（社区最佳实践：压测对象分层）：`mock-perf` 基线测**应用层容量**（FastAPI/DB/队列/RLS 的天花板）；每周一次真实端点小档压测测**推理层容量**，回填 `ai_model_endpoint.max_concurrency`（OPS §1.2 已声明该口径为「W1 基准实测」——本节就是那个实测的执行载体）〔P16〕。

---

## 8. 性能门禁〔P9〕〔P14〕

### 8.1 判定语义：复用现有 GateDecision，不另造三态

**改动原因**：课程门禁是 `PASS/FAIL/NOT_VERIFIED` 三态；novacrm 的 `server/ai/evals/gates.py` 已有四态 `pass / fail / waived / insufficient_evidence` + fail-closed + `waiver_id` 双人豁免 + 红线不可豁免。**两套判定语义并存必然漂移**（课程仓库自身的教训：同一口径在六处分散），因此性能门禁作为 `GateDecision` 的一个新 `gate` 类别接入，`NOT_VERIFIED` 映射为 `insufficient_evidence`（fail-closed：证据不足 ≠ 通过）。

新增性能门禁项（对照课程七项，按 novacrm 现状裁剪）：

| 门禁项 | 判定 | 失败语义 |
|---|---|---|
| perf-sla | reference 档 b0：P95 与四级通过率 vs `deploy/perf/baselines/*.json` 基线 | 相对劣化超阈值 → `fail` |
| perf-goodput | c1 各档 Goodput 曲线单调性；退化拐点不早于基线档位 | 提前退化 → `fail` |
| perf-stability | s1 长稳错误率漂移、四级通过率衰减 | 衰减 → `fail` |
| perf-cost | 每 Goodput 单位 token 成本 vs 基线 | 超阈值 → `fail`（成本红线可豁免，走 waiver） |
| perf-dataset | 当前数据档 SHA-256 == 基线声明指纹（防混轮） | 不符 → `insufficient_evidence`（fail-closed） |
| perf-fingerprint | `/version` 指纹 == 基线声明版本 | 不符 → `insufficient_evidence` |
| perf-safety | 压测全程 RLS 越权拦截数、红线命中 = 0 | 非 0 → `fail`（**红线不可豁免**） |

阈值随 PR 进 `deploy/perf/baselines/*.json`（对齐 EVAL G4 的「阈值随 PR 进 baselines」惯例）；窗口与样本量下限沿用 G4 的「窗口下限 + 样本下限否则 insufficient_evidence」模式（`G4_MIN_SAMPLES` 思想）。

### 8.2 判决件与防混轮

每次门禁运行产出判决件 `var/perf/<run_id>/gate_decision.json`（与 `var/g4_decision.json` 同等地位）：`GateDecision` 全字段 + `evaluation_suite_id`（冻结的「本次基线引用了哪些报告清单」）+ `dataset_sha256` + `version_fingerprint`。判定顺序固定（数据集指纹 → 版本指纹 → 指标判定），**顺序即语义**（先验证据有效性，再验指标）。

### 8.3 Makefile / CI 接入〔P14〕

**改动原因**：现 Makefile 门禁阶梯 `gate → gate-all → gate-full → release-gate` 无任何性能环节，性能回归只能靠人肉。

```
perf-selfcheck   # selfcheck.mjs + judge.py 单测（离线，进 make gate）
perf-smoke       # 现有目标保留：b0 reference 档冒烟（不进门禁）
perf-gate        # verify-run.py 判决（需运行栈；数据集/版本指纹 + 指标判定）
gate-full        # 追加 perf-gate 作为可选段（数据集 reference 档，快速）
release-gate     # 追加 perf-gate（强制，lead10k 档）+ 判决件落库对账
```

- CI 机检新增 `server/scripts/check_perf_parity.py`：校验 `judge.js` 与 `judge.py` 的判定字段集合一致（防双侧口径漂移，fail-closed）。
- `perf-gate` 失败时 `release-gate` 整体失败；豁免走 `ai_eval_waiver` 既有双人通道（`perf-cost` 类可豁免，`perf-safety` 类不可）。
- `.github/workflows/ci.yml` 与 `.woodpecker.yml`：`gate-full` 段补 perf-gate（Woodpecker 内网栈跑真实档；GH Actions 跑 selfcheck + reference 档）。

---

## 9. 运行隔离编排与证据链〔P10〕〔P13〕

**改动原因**：`var/` 现有产物（`g4_decision.json`、`nightly_*`）是**平铺覆盖**——两次运行的文件互相顶掉，无法回答「这份结论是哪次运行、哪个版本、哪个数据档出的」。性能结论必须可举证（与 EVAL「结论可复现」同基准）。

1. **run_id 隔离**（迁移 `run-isolated.sh`）：每次运行创建 `var/perf/<ts>-<run_id>/`，内含 `manifest.json`（触发人、场景、数据档、版本指纹、真实 k6 PID）与全部产物；`run-scenario.sh` 禁止向 run 目录外写文件。
2. **产物哈希**：运行结束计算 `hashes.sha256`（所有产物），`verify-run.py` 判决前先验哈希——**先证产物完整性，再做判定**。
3. **报告双格式**（迁移 `summary.js`/`board.js`）：k6 `handleSummary` 落 `<场景>-summary.json`（机器可读，喂门禁）+ `-summary.html`（人读判定表看板）；c1 额外落 `levels.json`（逐档）。HTML 模板内联、无外链（EVAL/OPS 的离线归档惯例）。
4. **对账**：`server/scripts/perf_reconcile.py` 用逐笔 JSON 行（§5.3）对 `llm_calls`/`ai_plan` 落库记录：判定侧说「流程完成」的，落库侧必须找得到对应终态记录；对账差异 > 0 → `insufficient_evidence`（fail-closed）。这与「trace_id 三处同值」的治理思想同构。

---

## 10. Agent 专项测试〔P11〕

**改动原因**：novacrm 的 AI 内核（多 Agent 编排、Taskiq 三档队列、LLM Gateway 降级）有课程案例同款的风险形态（级联拖垮、扇出不并行、恢复丢状态），但这些风险在常规功能测试与 b0/c1 压测下都暴露不出来——它们只在「故障注入 + 专项度量」下可见。

新建 `server/tests/perf/`（pytest，`-m perf` 标记，默认不进 `make gate`，进 nightly）：

| 专项 | 度量 | novacrm 落点 |
|---|---|---|
| `fanout.py` 扇出效率 | 并行墙钟 vs 串行耗时之和（并行度 = 串行和 ÷ 墙钟）；<0.6 判失败 | copilot 多 Agent 编排（`ai/runners/`）、触发器扇出（`trigger_bridge`） |
| `cascade.py` 级联故障 | 注入 KB/检索端点故障后，上游 P99 恶化与**降级声明正确率**（§4.1 faultBoundary）；「沉默错误」> 0 判失败 | llm_gateway 降级链路、Taskiq 队列拥塞传导（interactive 不被 batch 拖垮——OPS O10 分级承诺的实测验证） |
| `checkpoint_recovery.py` | kill -9（api/worker）后恢复时长、在途任务不丢不重（Taskiq ack 语义验证） | worker 三档队列、scheduler 幂等锁 |
| `longtail.py` 长尾分支 | 低频分支（撞单仲裁、跨租户审批、客户合并）P99 与正确性 | distribution/group/merge 低频路径 |
| `rag_quality_perf.py` | 压测负载下的 Recall@8 / 引用率（质量门禁值在负载下是否仍成立） | 与 `rag-gate`（Recall@8≥0.85、引用≥0.95）同口径，验证「空载达标、负载不达标」的隐性回归 |

课程 `stream_benchmark.py` 的 `--abort-after`（客户端主动断流验证服务端断连处理）并入 `tools/e2e/stream_e2e_test.py` 扩展用例。

---

## 11. 观测旁路对齐〔P12〕

**改动原因**：novacrm OTLP 已双导出（Langfuse + otel-collector），部署面不缺；缺的是课程的**「观测不干扰测量」**约束是否成立。压测会把 Langfuse/ClickHouse 写放大 10–100×，若导出同步阻塞业务路径，压测测的是观测栈而不是被测系统。

三项对齐检查（实施为 nightly 巡检断言）：
1. **导出异步性**：AI 埋点导出必须终态后异步批量；业务路径无同步等待导出完成的调用点。
2. **导出健康度**：导出失败只计数不抛错——`infra/otel.py` 暴露 `export_health` 计数器（导出失败/成功/丢弃），Grafana `nova-overview` 面板加该指标；压测期间导出失败率突增应**记为观测降级而非业务失败**。
3. **脱敏约束**：压测判定的逐笔明细不进 Langfuse（trace 明细 90 天 TTL 是治理成本）；压测产物只落 `var/perf/`。与课程「默认不导出查询与答复原文」同约束。

---

## 12. 不迁移清单〔P15〕

**改动原因**：迁移方案必须显式声明「不做什么」，否则后续轮次会把已排除项当成遗漏再提一遍。

| 不迁移项 | 替代 |
|---|---|
| 课程 Langfuse 自托管部署配置 | novacrm 已有 langfuse-web/worker/ClickHouse 完整五容器，仅做 §11 对齐 |
| 课程 Prometheus client 埋点实现 | `infra/metrics.py` 自研格式已稳定；仅按 NOVA_REGISTRY 增补业务指标 |
| 课程 Grafana/KPI Vue 看板 | Grafana `nova-overview.json` 已有；补 Goodput/TPOT/export_health 三个 panel |
| Java 微服务 | 架构不符 |
| lectures/ 教学正文、加餐 | 非代码资产；方法论已提炼进本文件 |
| 课程的 Mock 双规则版本冻结机制 | 简化为单规则 + 版本指纹（novacrm 有 Git 版本管理，无需双规则兼容层） |
| 课程的 `/version` 探活端点 | novacrm 已有 `/api/v1/health`；fingerprint.js 改读现有健康端点 + Git SHA 注入（若现有响应缺版本字段，此为唯一需小改被测端的点，见 §14 阶段 1） |

---

## 13. 社区最佳实践对照

| 实践 | 来源 | 在本方案的落点 |
|---|---|---|
| 开放负载模型（arrival-rate executor），规避 Coordinated Omission | k6 官方文档 / heroics 论文 | §5.2 执行器选型；perf_check.py 标注降级为冒烟 |
| 黄金信号（latency/traffic/errors/saturation） | Google SRE | §4.2 四象限 + c1 拐点 = saturation 判定 |
| RESAR 七步法（压数据 → 风险路径 → 耗时拆分 → 全局观测 → 定向 trace+eval → 判定 → 回归） | 7DGroup | §14 实施路线的阶段顺序即按此编排 |
| 容量规划用 Little's Law 交叉验证（L = λ × W） | 通用 | c1 产出容量表时与队列深度/线程池配置交叉核对 |
| 基线差异门禁（性能回归预算） | DORA / SRE regression practice | §8.1 基线 JSON + 相对劣化阈值 |
| GenAI 观测语义约定（gen_ai.* token/TTFT 指标命名） | OpenTelemetry GenAI semconv | §4.3 口径模块的指标命名向 `gen_ai.client.*` 靠拢，保持 OTel 导出兼容 |
| DB 基准独立测量（pgbench） | PG 社区 | §14 阶段 4 可选：c1 拐点定位到 DB 时跑 pgbench 对照（不进门禁） |
| 成本护栏（压测不烧穿配额） | EVAL §9.2 思想 | §7 mock-perf 默认承载 + 真实端点小档限流窗口 |

---

## 14. 实施路线（五阶段，对齐 DoD）

> 每阶段独立可验收、可回退；阶段顺序按 RESAR「先口径、再场景、再数据、再门禁、再专项」。新增能力默认挂 feature flag / 环境开关（DoD 第 8 条）；产物与判决件遵循 `var/` 约定（DoD 第 5 条运维项）。

### 阶段 P-0：口径与合规基座（0.5–1 周）
- 建 `server/infra/stream_metrics.py`（§4.3）+ `server/tests/perf/judge.py`（§4.1 口径）+ 单测（缺省 None、空块过滤、TPOT 边界）。
- `stream_e2e_test.py` 首字断言切换到统一口径；`/health` 响应补版本字段（§12 唯一被测端小改）。
- 本文件与实现 docstring 完成来源声明（§3）。
- **验收**：`make gate` 绿（新增单测进阶梯）；口径模块与 `llm_calls` 同源注释就位。

### 阶段 P-1：k6 场景工厂（1–2 周）
- 建 `tools/perf/lib|scenarios|stages|orchestrator`（§5），先落 b0 + calib + crm/ai-copilot 两个 stage；`selfcheck.mjs` 离线自测。
- `run-isolated.sh` + summary 双格式落盘（§9.1/§9.3）。
- **验收**：`make perf-run SCENARIO=b0 STAGE=crm` 产出 `var/perf/<run_id>/`（manifest + json + html + hashes.sha256）；selfcheck 离线绿。

### 阶段 P-2：性能数据集（1 周）
- `seed_perf.py` + 黄金字段 + 数据档 + `source-manifest.json`（§6）；影子租户隔离（§6.2）。
- **验收**：重复生成逐字节一致；`precheck` 全绿；lead10k 档下 b0 复现现行 SLA 结论（列表 <500ms / 详情 <800ms @ 1 万条——若不成立，**这是真发现**，开 `REVIEW_FINDINGS` 条目而非改阈值）。

### 阶段 P-3：门禁接入（1 周）
- `verify-run.py` + 基线 JSON + `check_perf_parity.py`（§8）；Makefile `perf-gate` 接入 `gate-full`（可选段）与 `release-gate`（强制段）。
- **验收**：`make release-gate` 在无栈环境下 fail-closed（insufficient_evidence）；有栈环境下产出判决件；混轮数据（指纹不符）被拒。

### 阶段 P-4：专项与观测对齐（1–2 周）
- `server/tests/perf/` 五专项（§10）；`export_health` 计数 + Grafana panel（§11）；mock-perf provider（§7）。
- **验收**：nightly 跑专项（可 FAIL 不阻断，先出数两周再定阈值——**先观测后门禁**，避免未拍板阈值先卡死发布）；级联注入下降级声明正确率 = 100%。

### 排期与迭代归属
- 性能专项不在既有 I0–I9 页面矩阵内（非页面能力），建议作为**独立轨道登记**（§16）；P-0/P-1 可与任意迭代并行，P-3 的 `release-gate` 接入点建议在 I9（全量打磨）前完成，使发布评审（I9 GATE）拿到性能证据。
- 本专项自身 DoD：每阶段结束同步 `BUILD_TRACEABILITY.md`（§16）；新 GATE 条目进 `BUILD_CONTRACTS.md` §2。

---

## 15. 决策汇总

| 编号 | 决策 | 原因（一句话） |
|---|---|---|
| P1 | 新建本专项文档并纳入 mkdocs nav（架构 → 性能测试） | 性能口径此前无权威载体，散落即漂移 |
| P2 | 只迁移思想/口径/架构，代码参考重写 + 来源声明 | CC BY-NC-SA 4.0 传染性条款与作品集定位冲突 |
| P3 | 引入四级业务判定 + Goodput，AI 面压测以业务判定为准 | 「200 ≠ 任务完成」；现行 SLA 全在 HTTP 时延上 |
| P4 | `tools/perf/` 重构为 lib/scenarios/stages/orchestrator 工厂 | 「怎么压」与「压什么」解耦；新增业务流零场景改动 |
| P5 | 场景映射到 CRM 五段闭环 + 三 AI 面 | 压测结论必须能对回 PRD §7 业务 SLA |
| P6 | 流式口径单一事实源 `server/infra/stream_metrics.py` | 压测口径与 `llm_calls.first_token_ms` 必须同源，否则同名不同义 |
| P7 | 合成性能数据集（SEED 幂等 + 黄金字段 + 数据档 + SHA-256 manifest） | 功能种子无物理分布与正确答案，容量结论不可比、业务判定无机检依据 |
| P8 | llm_gateway 新增 `mock-perf` 确定性 provider（生产禁用） | 烧配额 / 基线随模型漂移 / 真实端点无法做容量阶梯 |
| P9 | 性能门禁复用现有 `GateDecision` 四态语义（NOT_VERIFIED→insufficient_evidence） | 两套判定语义并存必然漂移；fail-closed 已是既有惯例 |
| P10 | run_id 隔离 + manifest + hashes.sha256 证据链 | `var/` 平铺覆盖无法举证「哪次运行哪个版本」 |
| P11 | 新建 `server/tests/perf/` 五类 Agent 专项（先观测后门禁） | 级联/扇出/恢复/长尾风险在常规压测下不可见 |
| P12 | Langfuse 导出「终态异步 + export_health + 压测明细不进平台」三约束对齐 | 压测写放大 10–100×，同步导出会让压测测到观测栈 |
| P13 | 判定逐笔 JSON 行 + `perf_reconcile.py` 对账落库记录 | 性能结论与 trace_id 三处同值同一治理基准 |
| P14 | `perf-gate` 接入门禁阶梯（gate-full 可选 / release-gate 强制）+ 双侧判定一致性机检 | 无门禁的性能回归只能靠人肉 |
| P15 | 显式不迁移清单（§12） | 防止已排除项被当遗漏反复重提 |
| P16 | 双基线策略：mock 基线测应用层容量，真实端点小档测推理层容量回填 `max_concurrency` | OPS §1.2 的容量口径（W1 基准实测）此前无执行载体 |

---

## 16. 治理接入（2026-12-12 已执行）

按 `BUILD_TRACEABILITY.md` 维护规则（「新发现的设计文档能力必须补行」）与 `BUILD_ITERATIONS.md` DoD 第 7 条，以下登记**已完成**：

1. `BUILD_TRACEABILITY.md` §16 新增「性能矩阵」：登记 §4–§11 各能力行（轨道 = 本文件 §14 阶段号，状态见矩阵）；
2. `BUILD_CONTRACTS.md` §2 新增 **GATE-P**（GP-1…GP-7）、§3.11 新增性能基线数值表、§4 补性能轨道验收句；
3. `BUILD_ITERATIONS.md` §1 总览补 P-0…P-4 独立轨道行（不占 P01–P70 页面计数）+ 轨道口径注；
4. `REVIEW_FINDINGS.md`：若 P-2 阶段发现 SLA 在 1 万条下不成立（§14 阶段 P-2 验收句），按既有问题清单流程开编号，不在本文件内改 PRD SLA（**待活栈验证后决定是否开条**）。
