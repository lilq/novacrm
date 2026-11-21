# 第十六轮评审草稿（施工文档专项，供并入 REVIEW_FINDINGS.md）

> **历史存档**：本轮结论已并入 build 文档 v0.3；后续第十七轮全量复核见 `BUILD_REVIEW_R17.md`（build v0.4/v0.2）。本文件保留原始记录，不再更新。

| | |
|---|---|
| 日期 | 2026-11-18 |
| 评审对象 | `docs/build/BUILD_ARCHITECTURE.md` v0.2、`docs/build/BUILD_ITERATIONS.md` v0.2 |
| 核对基准 | `docs/design/**` 全 11 份（PRD/AI_DESIGN/TECH/OPS/五专项/SECURITY/REVIEW_FINDINGS v1.15） |
| 评审方式 | 四路并行全量核对（PRD 映射 / TECH+OPS 映射 / AI 系列映射 / REVIEW 十五轮结论回查） |
| 处置 | 两份施工文档升级 v0.3；补建 `BUILD_TRACEABILITY.md`、`BUILD_DECISIONS.md`；设计文档归位 `docs/design/`（用户拍板）；安全基线维持后移并显式登记（用户拍板）。**N 编号留空，由维护者分配。** |

---

## 1. 硬伤（已修，v0.3）

| # | 问题 | 依据 | 处置 |
|---|---|---|---|
| H1 | 核心表**无 lead 表族**，但 I0 排了 P03/P04 线索页、I2 排了 P05 线索公海——线索是 PRD「系统主线起点」、独立实体/状态机/公海规则/`lead.establish` 立项事务（TECH §4.1 三表） | PRD §5.1、TECH §4.1 | `lead` 入 v1 核心表（13+3）；I0 补立项事务（手动确认，一事务生成 客户+联系人+商机）；I5 起 A2 走 Plan |
| H2 | **M0 主 Agent 缺位**：PRD §5.7.7 为「M0+9 子」两级编制、M0 唯一入口；build 只有 9 Profile（I4 的 Copilot 实为 M0 但未对齐） | PRD §5.7.7 | `m0_copilot` profile 入 §7.1 与附录 A（I1 最简形态 / I4 完整，不持写工具） |
| H3 | **页面进迭代而表无落点**（系统性）：P05/P09 公海无 `crm_pool` 族；P15–P17 合同/回款/发票无表；P22–P25 绩效无 `perf_*`；P14 撞单无 `collision_request`；P53 通知无 `notification`；P33 采集无 `collection_*`；P49 自定义字段、套餐域、治理注册表族均无迭代 | TECH §3–§6 | ARCHITECTURE §6 按域补全各迭代表族；TRACEABILITY §3 建全量表矩阵（约百张表全部有迭代归属） |
| H4 | PRD 页面**遗漏**：Inbox（四 Tab）/卡片详情/助手对话窗（§5.7，W1 含骨架）、「安全与合规记录〔R88〕」、采集源管理/抓取日志/复核队列+解析失败人工指派（§5.9）、绩效报告页（§5.6） | PRD §5.6/§5.7/§5.9/〔R88〕 | 补 P66–P70；助手对话窗并入 P02 备注、绩效报告并入 P35、卡片详情并入 P66；总览页数 I0 12→13、I8 5→9 |
| H5 | PRD W1 出口判据「规则引擎在 AI 全关状态下正常运行〔R3/原则 12〕」在 I0 无落点 | PRD §9/§1.5 | I0 补「规则框架+首批规则（逾期/到期/超窗）」，公海规则全集留 I2，验收补「关 AI 照常跑」 |

## 2. 漂移与命名（已修）

| # | 问题 | 依据 | 处置 |
|---|---|---|---|
| D1 | `plan`（AI Plan）与 TECH 套餐域 `plan/tenant_plan` 同名异义；`eval_run` 非 TECH 表名（权威 `ai_eval_gate` 族） | TECH §6 | ADR-012：`ai_plan` / `ai_eval_gate` 字段子集 |
| D2 | 「v1 链缩短为 6 步」无步骤清单，与 TOOLS §4 的 13 步（0–12）+ Plan 重判无对照 | TOOLS §4 | ARCHITECTURE §5.4 建 13↔6 对照表 + 补齐计划 |
| D3 | CAC 四段简化未登记映射：Z2D 无落位、nonce/固定裁剪顺序/`ai_run_context`/`call_data_class` 硬规则丢失 | AI_DESIGN §3.6、SKILLS §5.2 | §5.2.1 映射表 + 硬规则保留计划 |
| D4 | 3 标签词表与原文五套词表不对齐（sensitivity 4 值 vs data_class 5 级；action_risk 3 值 vs Effect 4 值）；「Effect 由三者推导」与 PRD 四源交集语义有张力 | TOOLS §6.1/§3.3、PRD §3.4 | §5.2.2 词表映射 + 回填计划；原则 4 改为「四源取最小 + 标签只向下压」 |
| D5 | 附录 C 引「AI_DESIGN §11 的退路链」——实际在 §8.4.5 | AI_DESIGN §8.4.5 | 指针更正 |
| D6 | 「kev.serve 已废止」超出原文（TECH：「不再需要 kev.serve」，serving 枚举仍留 `kev-serve(备选)`） | TECH §1.2/§6 | 措辞回调为「降为备选」 |
| D7 | S01「nginx / Caddy」：Caddy 未在 TECH/OPS 登记（违反「未登记即不可引入」） | TECH §1.1/§1.2、OPS §1.2 | Caddy 降为开发机替代，不入部署清单 |
| D8 | 「65 个页面」口径失真：PRD 官方口径 62 直达/约 85 全展开、无 P 编号，build 的 65 系巧合性吻合；合并明细（P65 并平台运营 7 页等）未披露 | PRD §6/〔R76〕 | 附录 B 改「P01–P70 build 施工编号」+ 口径注 + TRACEABILITY §2 全量对照 |

## 3. 错位显式化（已登记，未改节奏）

| # | 问题 | 处置 |
|---|---|---|
| M1 | SECURITY §13 的 W1 项（MFA/三维限流/上传统一闸门/审计哈希链/SG23）build 推至 I6/I8，v0.2 未登记 | 用户拍板维持后移；ADR-013 + TRACEABILITY §6 显式登记风险与缓解 |
| M2 | 记忆时点：原文 W1 建表/W2 抽取/W3 灰度，build I7/I8+ | TRACEABILITY §6-4 登记（体验降级、无安全风险） |
| M3 | 附录 E「W1→I0」笼统写法掩盖合同回款在 I5、跨租户审批在 I7 的真实错位 | 附录 E 细化为逐项落点表 |
| M4 | SECURITY 完整基线差距在 §9「后续」列漏 8 项（移动端加固/备份加密+演练/泄露通知/SBOM/内部服务认证/key_registry/CSP/HSTS/CORS/预签名治理） | §9 补行 |

## 4. 设计文档侧矛盾（非 build 问题，待设计侧下轮澄清）

| # | 矛盾 | 施工口径 |
|---|---|---|
| S1 | TECH 〔T111〕 文字「`ai_model_endpoint.serving`」 vs TECH §6 DDL 把 `serving` 定义在 `decision_model_registry`（N178 表明 T90 新增 `ai_model_endpoint` 即为取代旧枚举，DDL 疑未同步） | 以 T111 文字为准 |
| S2 | OPS §1.2 decision-serve 行〔O52〕残留「kev→自带 kev.serve」未随 〔O64〕 更新 | 以 O64/AI87/T111 为准 |
| S3 | PRD「安全与合规记录」两处归属不一（导航③ AI 团队 vs 页面表设置） | build 按设置归（P67） |
| S4 | PRD 页数三套口径并存（62/约 65/约 85） | build 显式自建编号并声明口径 |

## 5. 已关闭的十五轮遗留

1. `docs/design/**` 归位——**已执行**（用户拍板，ADR-015）；
2. `BUILD_TRACEABILITY.md` 补建——**已执行**（v0.1，八大矩阵）；
3. `BUILD_DECISIONS.md` 补建——**已执行**（v0.1，ADR-001~015 展开）。

## 6. 未尽事项（留给第十七轮或设计侧）

1. S1–S4 四处设计文档矛盾需设计侧修订（建议随第十七轮落 T118/O73 等新编号）；
2. PRD §5.7.5 的 P1 触发器全集尚未逐项映射（TRACEABILITY §4 仅列 P0 8 项，I8 收尾核销时补全）；
3. REVIEW 十五轮 §5-19/22/23（双运行时运维确认、开发档基线镜像统一、llama.cpp 边缘档例外）拍板后如落 build，需同步施工文档。

## 7. 总体判断

build 两文档的**总体方案无需推翻**：单体优先 + 纵向切片 + feature flag 门控 + AI 只提案/代码执行，与主流工程实践一致（该结构本轮未改动）。本轮全部修改属于**映射完整性修复**（表/页面/Agent/触发的落点补齐）与**简化可回溯性登记**（映射表 + ADR），不改变任何迭代边界与架构决策；两处用户拍板（目录归位、安全后移）均已执行并留痕。
