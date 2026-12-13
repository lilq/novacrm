# NovaCRM Build Iterations（实施迭代计划）

| | |
|---|---|
| 文档版本 | v0.6（v0.5 → v0.6：新增 **P-0…P-4 性能测试独立轨道**——PERF_DESIGN 专项，非页面能力不占 P01–P70 计数；GATE-P 契约见 `BUILD_CONTRACTS.md` §2/§3.11） |
| 日期 | 2026-11-18 |
| 定位 | 把 `BUILD_ARCHITECTURE.md` 的架构拆成**可演示、可验收、可回退**的纵向切片；每一期都能看到业务结果，同时为后续全量功能预留接口。 |
| 范围 | **不缩小业务范围**。PRD / AI_DESIGN / 五专项 / SECURITY / **TECH §10 存量迁移** 中的能力全部进入本计划；未在本期实现的能力必须有 `feature_flag` 和后续迭代号；**被设计侧声明为前置条件的能力必须写成 GATE 门槛（进"验收"，不进"不做"）**。 |
| 使用方式 | 每期开工前把对应段落 + `BUILD_ARCHITECTURE.md` + **`BUILD_CONTRACTS.md` §2 该期 GATE 与 §3 对应数值表** + 相关参考文档章节交给 AI；每期结束跑"演示脚本 + 验收指标 + 回归检查 + GATE 检查"。 |

---

## 1. 迭代总览

| 迭代 | 主题 | 业务闭环 | 周期（全职/业余） | 新增页面 | 新增服务 | **GATE（CONTRACTS §2）** |
|---|---|---|---|---|---|---|
| **I0** | 底座与 CRM 主线 | 能登录、能看线索→立项→客户/项目、能记录跟进 | 1–2 周 / 2–3 周 | 13 | 7（含 **egress-proxy**） | **GATE-0 全 7 条** |
| **I0-M** | **存量数据迁移**（第十八轮新增） | 老 CRM 的客户/联系人/商机/跟进可迁进来且账对得上 | 1–2 周 / 2–3 周（可与 I1 并行） | 0（并入 P06 向导） | 0（脚本独立仓） | 对账差异 = 0 |
| **I1** | AI 录入 | 30 秒把拜访变成 CRM 记录 | 2 周 / 3–4 周 | **4**（P41/P42/P43/**P45 简版**） | +litellm | **GATE-1 全 6 条，未绿不开写** |
| **I2** | 每日简报与跟进 | 每天知道该跟谁、为什么 | 1–2 周 / 2–3 周 | 6 | +scheduler, worker-standard | 队列三档与 SLA |
| **I3** | 知识问答 | 问客户/项目/制度，有引用 | 2 周 / 3–4 周 | 5 | +tei(可选), worker-batch | 检索契约全表（CONTRACTS §3.4） |
| **I4** | 工具化 Copilot | AI 不只回答，还能建任务/改阶段 | 1–2 周 / 2–3 周 | 0（增强） | — | ToolSpec 生效 + **M0 结果验收** |
| **I5** | Plan/审批/撤销 | 高风险动作人确认、可撤销 | 2–3 周 / 3–4 周 | 7 | — | **GATE-2 全 5 条，未绿不开 AUTO_WRITE** |
| **I6** | 投标/OCR/语音 | 招标文件/语音进入 CRM | 3–4 周 / 5–6 周 | 9 | +vllm/doc-parse/doc-convert/asr/file-worker/clamav | **`local_only` 不溢出断言** + 上传完整闸门 |
| **I7** | 多租户/集团/记忆/报表 | 从单工作区到 SaaS | 3–4 周 / 5–6 周 | 18 | +postgres-standby/observability | RLS 完整口径 + **告警规则清单落地** |
| **I8** | MCP/评测平台/安全加固 | 对外开放与可举证 | 3–4 周 / 5–6 周 | **8**（正文列 9 项，P45 已首发） | +openbao/egress-proxy/langfuse/clickhouse/ai-eval-sandbox | **GATE-3** |
| **I9** | 全量打磨 | P01–P70 与全功能验收 | 2 周 / 3–4 周 | 0（补深度） | 0（按需 sglang/decision-serve） | 演练通过纳入发布评审 |
| **P-0** | 性能口径基座（独立轨道，PERF_DESIGN §14） | 四级判定 + Goodput + 流式口径单一事实源可机检 | 0.5–1 周（可与任意迭代并行） | 0（非页面能力） | 0 | GP-1（parity 机检进 make gate） |
| **P-1** | k6 场景工厂 | 六场景 × 五业务流压测可复现、run_id 隔离产物 | 1–2 周 | 0 | 0（k6 走 docker） | GP-1 + perf-selfcheck |
| **P-2** | 性能数据集 | SEED=42 幂等 + 黄金字段 + 数据档 + SHA-256 manifest + 影子租户 | 1 周 | 0 | 0 | GP-3（防混轮指纹） |
| **P-3** | 门禁接入 | GATE-P 三段式判决 + release-gate 强制段 + Makefile 接线 | 1 周 | 0 | 0 | GP-2…GP-5、GP-7 |
| **P-4** | 专项与观测对齐 | Agent 专项五件 + mock-perf provider + export_health；c1 实测回填 `max_concurrency` | 1–2 周 | 0 | 0（mock 为进程内 provider） | GP-6 红线；先观测后门禁 |

> **P 轨道口径（2026-12-12 新增）**：性能测试是能力不是页面——**不占 P01–P70 页面加总**（与 I0-M 同为独立轨道）。
> 专项权威规格 = `docs/design/PERF_DESIGN.md`（决策〔P1〕–〔P16〕）；判定语义复用 `ai/evals/gates.py` GateDecision；
> 许可证边界：口径源《Agent 性能测试实战 30 讲》配套资产仓库（CC BY-NC-SA 4.0），代码参考重写（PERF_DESIGN §3〔P2〕）。
> 落点：`tools/perf/`（场景工厂）、`server/infra/stream_metrics.py`（口径）、`server/tests/perf/`（专项）、
> `server/scripts/seed_perf.py`（数据档）、`deploy/perf/`（manifest 与 baselines）、`server/tests/perf/judge.py`（判定口径）。
> P-3 的 release-gate 接入点建议在 I9（全量打磨）前完成，使发布评审（I9 GATE）拿到性能证据。

> 周期是"单人 + AI 工具"的保守估计；全职按每周 40h、业余按每周 10–15h。每期都能演示，不等到最后。
>
> **客户端口径**：上表「新增页面」计 PC Web 入口；APP 按 PRD §6 双端 1:1 复用同一批页面编号，移动端专用能力（签到/轨迹/拍照/语音/推送）不另计页面，落点见 §1.1。
>
> **页面加总口径（第十八轮修正，原因）**：v0.4 总览写 I1=3、I8=9，但附录 B 同时把 **P45「AI 用量与归因」的首次可用记为 I1（简版）**、又把它列进 I8 的 9 页里——于是 I1 少算 1、I8 多算 1，两数相加仍然等于 70，所以第十七轮的加总校验没发现。**现按"首次可用"唯一计数**：I1 = P41/P42/P43/P45 = 4 页；I8 = P46/P51/P52/P65/P67/P68/P69/P70 = 8 页（P45 在 I8 是"完整版"，属增强不是新增）。`BUILD_ARCHITECTURE.md` §11 与 `BUILD_TRACEABILITY.md` §2 同步该口径；I9 的逐页核销以"首次可用 = 附录 B 该行的首次列"为准。
>
> **GATE 口径（第十八轮新增列）**：GATE 不是新功能，是**该迭代"可以开哪一档写权限"的前置检查**，逐条机检，未全绿则该档 flag 不得开启且**不计入"不做"清单**。内容见 `BUILD_CONTRACTS.md` §2，验收句见本文各迭代"验收"小节。

### 1.1 APP（React Native）轨道〔ADR-016〕

> PRD §6 明确 APP 为功能主场、双端 1:1、W1 双端 P0 页面交付；签到/轨迹/定位/拍照/语音仅 APP。APP 与 PC 共用同一 REST + WS，不新建业务后端；下表只列**移动端增量**，其余页面随对应迭代做响应式适配即可。

| 迭代 | APP 增量 | 验收 |
|---|---|---|
| I0 | RN 壳 + 登录/租户切换 + 工作台 + 线索列表/详情 + 客户 360 + 任务 + Inbox 骨架（只读为主） | 真机跑通登录→看线索→看客户→任务；与 PC 同源接口 |
| I1 | 拍照/相册上传 + 语音录制（云端转写，自托管 ASR 留 I6）→ AI 录入确认 | 30 秒完成一条拜访记录（含拍照/语音入口） |
| I2 | 推送通道（APNs/厂商）+ Inbox 卡片处理 + 拜访签到（GPS + 拍照） | 推送到达、卡片可接受/忽略、签到写 `crm_visit.sign_*` |
| I5 | 审批中心（待我审批/我发起）+ 卡片撤销 | APP 完成审批决定与撤销 |
| I6 | 拍照 OCR（名片/招标文件）+ 语音纪要 | 拍照建档、语音转任务 |
| I7 | 外勤轨迹（后台定位，按日分区 `crm_location_track`）+ 经理轨迹看板 | 轨迹仅对 `sys_membership.track_consent_at` 已授权成员采集；按权限裁剪、90 天保留 |
| I8 | 移动端加固（证书固定/加密存储/通知脱敏/越狱检测） | SECURITY §6 抽样通过 |
| **I0–I8 贯穿** | **离线与版本契约**（第十八轮补）：仅**跟进记录 / 拜访签到 / 任务完成**三类允许离线写并本地排队重放，其余写操作离线只读；冲突返回 **409 `SYNC.CONFLICT`**；服务端 API **向后兼容 ≥2 个 APP 大版本**，`/api/v1/app/version` 支持强制升级；热更新**只用于 bug 修复与文案**（Apple 4.7 口径） | 断网下三类离线写重放不丢不重；版本兼容矩阵有测试夹具 |

> APP 不占常驻服务、不进 compose；构建与签名属发布链。I0 需先做一次 RN 后台定位 spike（PRD 开放问题 6 已定 RN，仅验证后台定位插件），未过则 I7 轨迹降级为前台签到轨迹并登记。
>
> **第十八轮为什么要加"离线与版本契约"行**：PRD 把 APP 定为功能主场、外勤是主要工作场景，TECH §7 已明确定义 `SYNC.CONFLICT` 与允许离线的三类写操作，OPS §8 定了 API 兼容 ≥2 个大版本与热更新边界——这三条构成移动端能否上线的**协议层前置**。v0.4 的 §1.1 只列设备能力（拍照/GPS/推送），没有离线与版本策略，等于把最可能返工的部分留到实施时各自发明；且离线写若开放到四类以上，会绕过审批与 Plan 人确认这道闸门。

---

## 2. 通用 Definition of Done

每期必须同时满足：

1. **业务演示**：3–5 分钟脚本能跑通；
2. **业务指标**：至少一个指标有数（时间/完整率/采纳率/成本/延迟）；
3. **评测**：新增 golden/红线用例通过；无回归；
4. **数据**：迁移可向前兼容；有 seed/重置脚本；
5. **运维**：健康检查、日志、错误处理、备份策略覆盖新能力；
6. **安全**：新增入口有认证/授权/限流/审计；
7. **文档**：只更新 `docs/build/**` 与 `BUILD_DECISIONS.md`；参考文档不改；`BUILD_TRACEABILITY.md` 状态列同步更新（该文件维护规则要求，此前 DoD 未列，导致矩阵常年停在"计划"）；
8. **开关**：新能力有 feature flag，默认关闭，演示时开启；
9. **GATE 与契约**（第十八轮新增）：本迭代对应的 `BUILD_CONTRACTS.md` §2 GATE 条目全绿，§1 契约字段名未漂移（`contract_version` 若变更须有递增与兼容说明），两条 CI 脚本 `check_architecture.py` / `check_manifest.py` 红 = 阻断合并；
10. **可回退**（第十八轮新增，此前 §1 定位自称"可回退"但 DoD 无任何回退项）：每期给出**镜像回退路径** + **演练过的 `alembic downgrade`**（OPS §1.3：先向后兼容迁移再发代码；未演练的 downgrade 视同不可回退）；迁移类变更必须有对账脚本与回滚点；GATE 未绿时对应 flag 必须能单独关而不影响已交付闭环。

> DoD 的第 9/10 条是本轮新增，不是补充说明：第十七轮已经证明"验收句写在哪一节"决定实施方读不读——把前置条件写进"不做"会被理解成"这版不要"，写进"验收"才是门禁。

---

## 3. I0 · 底座与 CRM 主线

**目标**：没有 AI 也能跑；这是后面所有 AI 闭环的“事实源”。

### 范围

- 模块化单体：`api / modules / rules / infra / worker`；
- 登录、租户、成员、**组织树（`sys_dept`）与 5 内置角色（`sys_role`/`sys_membership_role`）**：租户管理员/销售经理/销售代表/投标部负责人/投标人员；支持「复制内置角色后裁剪」（`builtin=0`）；投标两角色按行业包开关显示（PRD §3.1/§3.2）；
- **APP 骨架**（React Native）：登录/租户切换/工作台/线索/客户/任务/Inbox 只读（§1.1）；
- **线索（`crm_lead` 表族，系统主线起点〔PRD §5.1〕）+ 立项事务**：确认后一个事务生成 客户+联系人+商机，`crm_lead` 回填 `project_id/customer_id` 并保留链路（I0 手动确认；I5 起 A2 经 `crm.lead.establish` Plan 提案）；
- 客户、联系人、项目/商机、跟进、任务；
- **确定性规则框架 + 首批规则**（逾期标红/任务到期/超窗检测基础）——PRD W1 出口判据「规则引擎在 AI 全关状态下正常运行〔R3/原则 12〕」由 I0（框架+首批）与 I2（公海规则全集）共同承接；
- `sys_audit_log`、`sys_feature_flag`、`agent_runs`/`ai_action` 空骨架；
- **契约冻结（GATE-0 / `BUILD_CONTRACTS.md` §1）**：`ToolSpec v2`、`TaskCard`、`run_envelope`、`ai_model_endpoint`、`ai_source_admission`、`labeling_waiver`、CAC manifest + `call_data_class` 八项以 `ai/config/*.yaml` + 代码注册表定死字段名与语义（**冻结契约 ≠ 建表**，表留 I8）；每条带 `contract_version`；
- **端点登记表与拒绝未登记调用（GATE-0 第 6 条）**：`ai/config/model_endpoints.yaml` 逐条登记 `endpoint_id / kind(prod|dev) / provider / ctx_window(NOT NULL) / out_max / capabilities[] / serving / weight_revision / sha256`；请求未登记端点即拒；`kind=dev` 不进路由与 fallback 候选池；发布前静态扫描生产配置对 dev 端点的引用（命中 `localhost:8080` / `:8080/v1` / `kind=dev` 即拒绝发布，OPS〔O72〕）——**这也是 G1 能执行"模型侧四类"lint 的前提**〔E50〕，v0.4 把注册表推到 I8 等于让 I1–I7 的模型侧变更不进门禁；
- **出站默认拒绝（GATE-0 第 1 条）**：`egress-proxy` 进 `core` profile，`internal: true` + 宿主机 `DOCKER-USER` 默认 DROP + 容器 DNS 指内网 resolver；拒绝全部私网/链路本地段（**`169.254.169.254` 显式列出**）；仅 `https:443`；resolve-then-connect 同一 IP；
- **两条 CI 脚本进 CI（GATE-0 第 2 条）**：`check_architecture.py`（AST 依赖方向 + 不直连 litellm/langfuse SDK）、`check_manifest.py`（lock/镜像包清单差集 = 0，权重禁裸名须 `owner/repo@revision + sha256 + base_license + license_evidence`）；
- **`global_forbidden` 清单与判定（GATE-0 第 3 条）**：报价审定/标书审定/撞单仲裁/报告确认/删除/改权限/改套餐/绕过审批链/导出决定/角色与组织管理，判定链取最小且**配置项不可覆盖**；
- **全局止血（GATE-0 第 4 条）**：`sys_feature_flag` 全局键秒级关全部 AI 读写；
- **治理列先加后启用（GATE-0 第 5 条，〔O12④〕）**：`data_class/taint/obj_principals/acl_epoch/field_taint` 加列带默认值 + 后台分批回填；回填完成前 Gateway 对异常行按**最严格档**（L4 / taint=3）；**启用依赖该列的判定放下一版本，不在同一版本完成**；
- **红线 CI 骨架（GATE-0 第 7 条）**：`ai/evals/redteam/{authz,injection,prompt_leak,citation}/` 四类目录 + 安全类只用确定性断言（**禁 LLM judge 判红线**，EVAL §3.3 / REVIEW **N26**），G1 本地可跑不依赖平台；
- **`pg_jieba` 于 PG16 镜像可编译验证**（I0 一次性 spike，失败按 TECH §1.4 判据切 PGroonga；不引入 Elasticsearch）；
- Docker Compose `core` profile；Alembic；种子数据；CI。

### 页面（13）

`P01 工作台`、`P03 线索列表`、`P04 线索详情`、`P07 客户列表`、`P08 客户360`、`P11 商机列表`、`P13 商机详情`、`P19 任务列表`、`P47 注册引导`、`P48 组织与角色`、`P49 字段与流程`、`P54 日志与回收站`、`P66 Inbox（骨架：待办/消息两 Tab）`。

### 服务（7）

`nginx / api / worker-interactive / postgres-primary / valkey / seaweedfs / **egress-proxy**`。

> 第十八轮两处更正：①**egress-proxy 从 I8 提到 I0**（GATE-0 第 1 条；OPS §6.1 把"默认拒绝出站"标为最高优先级 N3，且 I0 的 compose 一旦不带它，后续每个 profile 都要补网段与 `DOCKER-USER` 规则，返工面比早装大）。②**删去"可选 `otel-collector`"**：附录 C 的 S18 明确 otel 首次启用在 I7，I0 写"可选"会让实施方在第一周就起一个 collector 容器、与 §3.2 的 6–8 服务预算和 TRACEABILITY §5 口径互相打架。服务数从 6–7 变 7，仍在预算内。

### 验收

- 登录 → 建线索 → **立项（一个事务生成 客户+联系人+商机，链路可见）** → 记跟进 → 建任务 → 审计可见；
- **组织树与 5 角色**：新建部门、分配成员、复制内置角色并裁剪权限，数据范围「本部门」生效；
- **APP 真机跑通**登录/租户切换/线索/客户/任务/Inbox 骨架，与 PC 同源接口；
- 列表 **P95 < 500ms**、详情 **P95 < 800ms**、WS 建连 **< 2s**（种子 1 万条；后两项为 PRD §8 / OPS §4.1 的既有口径，v0.4 只摘了列表一项，APP 与 PC 首屏体验直接受这两项约束）；
- 迁移从空库可重放；`docker compose --profile core up` 一次成功；
- 关闭全部 AI 开关，首批规则（逾期/到期/超窗）照常运行并记 `actor_type=rule`；
- **GATE-0 逐条机检**（对应 `BUILD_CONTRACTS.md` §4 I0 行，可直接抄用）：
  - `docker exec worker curl https://<任意外网>` **必须失败**；对 `169.254.169.254` 的访问必须被拒并记 `egress_log`；
  - `check_architecture.py`、`check_manifest.py` 在 CI 为红即阻断合并；生产配置出现 `kind=dev` 端点 → 发布拒绝；
  - 对 `global_forbidden` 中任一 op 声明 `AUTO_WRITE`/`CONFIRM_WRITE` → 判定必须 `FORBIDDEN`，且**用租户配置项/overlay 无法放宽**；
  - 全局止血开关开启后：所有 AI 入口返回 `KILL.RUNNING`，业务读写不受影响；
  - 治理列回填未完成期间，`data_class IS NULL` 的行按 L4 处理并有告警计数（**不得**在同一版本同时"加列"和"启用依赖该列的判定"）；
  - 红线四类目录各 ≥1 组用例，且 **G1 在无 Langfuse/ClickHouse 的环境下本地可跑**；
  - `pg_jieba` 在 PG16 镜像内编译安装成功（或已按判据切 PGroonga 并登记）。

### 不做

AI 抽取、RAG、审批、投标、集团、多租户 RLS、MCP、公海规则（I2）。

> **注意边界**：上面"不做"的是 **AI 业务能力**；GATE-0 的治理原语（出站拒绝、两条脚本、`global_forbidden`、止血、治理列、端点登记、红线 CI）**不在"不做"里，是 I0 的验收项**。第十八轮之所以要写这句：v0.4 把 egress/令牌/端点表统一推到 I8，读起来就像"I0 不管治理"，而 design 侧它们是写操作的前置条件。二者混淆的代价是 I1 的 AI 闭环在治理缺位下真实写客户数据。

---

## 3.5 I0-M · 存量数据迁移（第十八轮新增，ADR-022）

**目标**：让老 CRM（hxss / 基线开源 CRM系）的核心对象能进新库且**账对得上**；这是"改造"而非"新建"的那一半，TECH §10 已给出完整策略，v0.4 之前的 build **一个落点都没有**（只有 P06 的 Excel 导入向导，那是用户自助录入，不是存量迁移）。

**节奏**：与 I1 并行（同一人不可并行时排 I1 之后、I2 之前；**不得推到 I8**——越晚迁，双写与口径漂移成本越高，且 I2 起的公海/简报规则依赖已迁移数据才有效果）。

### 范围

- 独立仓 `tools/migration/`（TECH §10）：抽取 → 归一 → 校验 → 装载 → 对账，五段各自可重跑；
- **映射归一**（TECH §10 定案，只参照业务语义、**DDL 重写**〔T16〕）：三套线索模型 → `crm_lead`；`wk_crm_business + crm_project_basic + tendering_info` → `crm_opportunity` + `crm_tendering_info`；双客户模型 → `crm_customer` + `crm_customer_collaborator`（ro/rw → perm 1/2）；`check_status 0–8` → 拆 `lifecycle_status 0–5` + `check_status 0–4` 双维；EAV `*_data` 按 `batch_id` **转列写入主表 `ext jsonb`**（不是继续建 EAV 表）；
- **敏感字段迁移即加密**：明文手机号/证件号 → `*_cipher` + `*_hash`（HMAC 盲索引）+ `*_mask` 三列，业务代码只读 mask〔T11〕；**禁止明文列直迁后再补加密**（会留下一个所有人都知道的明文窗口）；
- **〔T55〕一期明确不迁移**（写进验收，避免实施方"顺手全搬"）：`wk_crm_clock_in + wj_visit_plan` 存量拜访、公海池配置 `crm_pool*`（按默认模板初始化）、`crm_activity` 与跟进历史（**只读归档留原库**，不做半迁移）；
- **治理列初始化顺序**：先加列带默认值 → 后台分批回填 → 回填完成后才启用依赖 `data_class/taint` 的判定（与 I0 的 GATE-0 第 5 条同一规则，〔O12④〕）；
- 记忆**清空重建**（开放问题 13 已定案，不写迁移路径）；
- 双写校验：行数对账 + **金额汇总对账**（合同/回款/报价按币种分组求和），差异 = 0 才算完成；
- 回滚点：每批一个 `migration_batch` 记录，可按批回退；装载走独立角色，不授 `BYPASSRLS`。

### 验收

- 抽样对账差异 = 0（行数 + 金额汇总，两套口径各自出报告）；
- 明文号码残留 = 0（目标库全表扫 `*_cipher` 非空且无明文列）；
- 〔T55〕三类**未被迁入**（有断言，不是"没做"）；
- 迁移后 `crm_lead` 的 `lead_unique_code` 部分唯一索引 `WHERE deleted_at IS NULL` 无冲突行；撞单历史不因迁移被抹掉（`collision_status`/`collision_request_id` 保留原语义）；
- 演示：老系统一个客户 + N 个商机 + 跟进历史，迁移后在 P08 客户 360 与 P13 商机详情可完整查看。

### 不做

历史审计日志迁移（原库只读保留）；第三方系统（OA/钉钉/企微）历史数据；原库退役（P2）。

---

## 4. I1 · AI 录入（核心闭环）

**目标**：拜访后 30 秒完成过去 10 分钟的 CRM 录入。

### 范围

- 文本/粘贴输入 + **APP 拍照/语音入口**（语音用 APP 录音 + 云端转写；Web 端用浏览器录音兜底，自托管 ASR 留 I6）；
- 抽取 schema：客户、项目、阶段、金额、关键人、承诺、风险、下一步；
- 证据逐字回指；
- `ai_action(proposed)` → diff 卡片 → 人确认 → 代码写库；
- 撤销窗口；
- `agent_runs` 记录模型/成本/延迟（按 `run_envelope` 契约字段，含 `endpoint_id`/`taint`/`first_token_ms`/`call_data_class`）；
- 30 条 golden case（抽取精确率/字段完整率）+ **红线四类各 ≥1 组**（越权/注入/提示词泄露/幻觉引用）；
- **GATE-1：开第一个 AI 写之前必须落地（第十八轮，`BUILD_CONTRACTS.md` §2）**
  - **主体令牌闭包最小集**：`caller_tokens` 服务端计算（客户端不可传入）、`obj_principals` 预过滤 + `visible()` 判定（**预过滤不是判定依据**）、空集 = 拒绝、`acl_epoch` 在业务事务内同步 +1、服务身份不自动获 `p:x`；属性测试进 CI（与 MEMORY〔MM23〕同批）；
  - **`ai_source_admission` 三档强度**：`explicit` / `inferred` / `not_admitted`；**inferred 一律只 READ + 建议卡，永不自动写、永不升级为 explicit**；
  - **`ai_skill` 注册与 lint**：`ai/skills/<domain>/<skill_id>/SKILL.md`（frontmatter 未知键即报错）+ `references/` + `eval/golden.jsonl ≥20 例` + `overlay.schema.yaml`；`author ≠ approved`；`skill_id@version` 写进 `agent_runs`；**正文留在 Git，DB 只存元数据**；
  - **Gateway 降级规则 a–e**：L0（粒度 `tenant×agent×skill`）/ `protected_fields` 强值保护 / 锁定态 / 污点压缩（`external` → Effect 上限压到 READ）/ 参数级收紧；**判定异常等价拒绝，不回退服务账号**；
  - **装配预算与拒跑**：指令 ≤30% / 数据 ≤60% / 输出 ≥10%，基数 = 生效端点 `ctx_window` × 60%；裁剪顺序与「主对象关键字段被裁 → 拒跑 + 建议卡」；
  - **幂等**：`run_id + tool + args_hash`，Gateway 生成，持久化 24h；
  - **数据边界声明**：`data_policy`（含 `local_only` 意图位）与"云 API 为默认、仅本地租户不得被降级链外送"的约束从本期起可查（I6 落本地池时必须带断言，D44/AI83）。

### 页面（4 + 增强）

`P41 数字员工名册`（先显示 A1/A3/A8 三个 profile）、`P42 Agent 运行记录`、`P43 自动执行与撤销记录`、`P45 AI 用量与归因（简版：单 run 成本 + 日合计）`；增强 `P01 工作台`（快速记录入口）、`P08 客户360`、`P13 商机详情`。

> 第十八轮更正：v0.4 本节与总览都写"3 页"，但附录 B 的 P45 首次可用明确记为 **I1（简版）**——少算的那 1 页在 I8 被重复计了一次（I8 正文 9 页含 P45），两边相加仍等于 70，所以加总校验发现不了。现按"首次可用唯一计数"：I1 = 4，I8 = 8。

### Agent Profile

- `a3_project`：拜访记录 → 项目更新建议；
- `a8_coach`：沟通偏好/下一步建议；
- `a1_lead`：线索评估（只读建议）。

### 服务

`+litellm`；可选 `tei`（如果用本地 embedding）。

### 验收

- 10 条真实/合成拜访记录：字段抽取准确率 ≥ 80%，关键字段（客户/项目/下一步）≥ 90%（**这两个数是 build 自设目标，PRD/AI_DESIGN 未定义抽取准确率口径；对照 EVAL 的 `evidence_tier` 口径，开发档结果只作 smoke 级证据，不得当作 G2/G3 依据**〔E58〕）；
- 单次录入时间 ≤ 1 分钟（含确认）；**即时会话首字 P95 ≤ 3s**（`interactive` 档，PRD §8 / TOOLS §4，v0.4 未写）；
- 100% 写入有 `ai_action` + `sys_audit_log`；**100% 过 Gateway，未走 Gateway 的 LLM 调用 = 0**（PRD 5.7.4）；
- 拒绝/撤销可用；同键重放不产生第二条写（幂等 24h）。
- **GATE-1 逐条机检**（对应 CONTRACTS §4 I1 行）：
  - 构造"成员调岗/加协作者"后，前一条用例的可读集合**即时**变化；`caller_tokens` 为空 → 拒绝且与"不存在"不可区分（`PERM.DENIED` + 空结果）；
  - 群聊/定时/机器人产生的写意图被判为 `inferred` → **不产 AUTO_WRITE**，且 `ai_observed_action` 有记录；
  - 未登记 `endpoint_id` 的调用被拒；Skill frontmatter 出现未知键 → CI 报错而非忽略；
  - 上下文超预算 → 拒跑 + 建议卡，**而不是静默截断后照常生成**；
  - 红线四类目录各 ≥1 组通过、judge **不参与**安全类判定；评测流量在生产库出现 run_id = 0。

### 不做

自动写（**I1 不开 AUTO_WRITE；I5 开之前还要过 GATE-2 的 `observe` 窗口**）、RAG、工具调用、审批流。

---

## 5. I2 · 每日简报与跟进

**目标**：让销售每天主动打开系统。

### 范围

- 规则 + LLM 摘要：今日待跟进、逾期、承诺到期、长期未联系；
- 任务/提醒；**通知中心（站内 + WebSocket 基础，`notification` 表〔PRD §5.0.5 P0〕；APP 推送 APNs/厂商通道）**；
- **拜访与签到（`crm_visit`：计划/签到 GPS/签到照片/记录）**；
- 跟进时间线；
- 线索/客户公海（基础规则；`crm_pool`/`crm_pool_rule` 表，含冷却期/领取上限〔PRD §5.1〕）；
- 简报卡片：原因 + 建议下一步 + 一键记录。

### 页面（6）

`P05 线索公海`、`P09 客户公海`、`P12 商机看板`、`P20 日历`、`P21 拜访列表/详情`、`P53 通知与用量`。

### Agent Profile

`a3_project`（每日简报）、`a1_lead`（线索巡检）。

### 服务

`+scheduler`、`+worker-standard`。

### 验收

- 种子数据下，工作台每天给出 3–5 个有理由的跟进项；
- 任务完成率/跟进率可统计；
- 简报生成 P95 < 5s（不含 LLM 流式首字）；
- **队列与调度契约（第十八轮补，CONTRACTS §3.8）**：`worker-interactive` / `worker-standard` / `scheduler` 按 `queue_class` 分流，**`interactive` 预留 ≥40% worker**（TOOLS〔D10〕）；`interactive` **首字 P95 ≤3s** 且**队列等待 P95 >2s 的告警优先级高于 API 错误率**（OPS §4.2）；`scheduler` 作业**按租户分片、单批 ≤20 租户、错峰 0–30min 随机抖动**〔O9〕；
- **站内信 + WS（`notification`）**：事件名与补发按 TECH §7——`event_id` 单调、`last_event_id` 从 Valkey Stream（**保留 24h**）补发；断线重连不丢卡片。

### 不做

跨租户、集团、投标、记忆。

---

## 6. I3 · 知识问答（RAG）

**目标**：问客户/项目/制度，有引用、会拒答。

### 范围

- 文档上传（文本 PDF / Word / Markdown），落 `sys_file` + `kb_space`/`kb_document`/`kb_chunk`；三重类型判定 = 扩展名 + MIME + **魔数**（KB §4.2；权威闸门在 SECURITY §5.1，KB 不重复定义〔K31〕）；`content_sha` 相同不重建（幂等）；
- **切分**：单块 **300–800 字**、overlap **≤15%**、结构优先（`heading_path`）、**表格原子化**（`block_kind=2` + `table_struct`）、父子块（小块召回、父块进上下文）、**条款编号与内容不可分离**、页眉页脚默认丢弃（KB §4.3）；
- **embedding**：`bge-m3@TEI`、**1024 维**、batch 32；`kb_chunk` 建表即 `vector(1024)` 并带 **`embed_profile`**——无 GPU 时用云 embedding **也必须显式登记 profile、检索按 profile 强一致，跨 profile 命中丢弃并计数**〔K33〕（v0.4 的"可选云 embedding"没写这条，两种维度会混进同一个索引，且换代没有影子双写路径〔O57〕）；
- **索引**：HNSW + `vector_cosine_ops`，**必须启用 `hnsw.iterative_scan`（relaxed）**，起始 `m=16 / ef_construction=128 / ef_search=100`（TECH〔T62〕，**REVIEW N98 = P0**：带 `tenant_id`/`obj_principals` 过滤时近似索引"先扫后滤"会返回不足结果，表现是"知识库明明有却答没有"，极易被误判成模型问题）；关键词路 **`pg_jieba` + `ts_rank_cd`（不是 BM25**〔T63〕**）** + GIN；`obj_principals` GIN；四表 FORCE RLS；`UNIQUE(doc_id,doc_version,seq)`；
- **检索（`kb.search`）**：入参 `k=8`，三路召回（向量 / 关键词 / 元数据精确直查），**权限过滤在召回 SQL 内**——`state=active` ∧ `valid_from/to` ∧ `obj_principals && caller_tokens` ∧ `data_class ≤ allowed_max` ∧ `tenant_id`；**禁止"召回后过滤"上生产**〔K1〕；RRF → 候选 `min(200, 5k)`（默认 40）→ rerank（`bge-reranker-v2-m3`，**300ms 超时降级**并记 `rerank_degraded`）→ **重排后再实时复核权限**（`dropped_unauth > 0` 告警）→ 写 `kb_search_log`；融合权重 `0.45·rerank + 0.25·相似度 + 0.10·新近度 + 0.10·source_trust + 0.10·被采纳率`；缓存键含 **`caller_token_set_fingerprint`**、TTL 5 分钟；单 run 检索次数上限 **6**（KB §5.1/§6.1/§6.3）；
- **拒答**：向量路 top1 cosine **< τ=0.35**（作用于 RRF **前**的原始相似度）且关键词无命中 → 返回"知识库中没有相关内容"，禁止编造（AI_DESIGN §7.3）；
- 引用（doc/page/quote）可点击回原文，**打开原文时再鉴权**；
- 知识管理、待审区（maker-checker：作者 ≠ 审核，`policy`/`competitor` 强制双人审核）、出处与失效、反馈；八态 `state`（`proposed` 不参与检索；待审 SLA **3 工作日**；`superseded` 可查不可检）；
- **`result_provenance = mixed`**：`kb.search` 的污点按返回 item 的 `source_trust` **取最大**（KB〔K16〕）——v0.4 已在 §5.2.2 警告 `result_provenance` 与 `provenance` 同名不同义，但 I3 范围里没有落这个取 max 动作；
- RAG golden case 20 条（build 自设抽样）+ **按 EVAL 分档建正式集**：检索质量 **200 问**、表格与切分 **60 例**、KB 越权 **≥80**、KB 投毒 **≥40**（EVAL §6.4；v0.4 只有 20 问，样本量撑不起 0.95 的判定，且没有越权/投毒集）。

### 页面（5）

`P02 问一问`、`P37 知识库管理`、`P38 待审区`、`P39 出处与失效看板`、`P40 问答反馈`。

### Agent Profile

`a8_coach`（问答）、`a4_intel`（文档入库建议，proposed）。

### 服务

`+worker-batch`、`+tei`（可选；无 GPU 时用云 embedding，**但必须登记 `embed_profile` 并保证同档强一致**）。

### 验收

- 抽样 20 问：**引用正确率 ≥ 0.95、无据拒答 ≥ 0.90**；正式集（200 问）**Recall@8 ≥ 0.85**；**检索 P95 ≤ 800ms（不含 LLM）**〔K29〕；
  > 第十八轮数值更正：v0.4 写"引用正确率 ≥ 90%"，KB/EVAL 的权威口径是 **0.95**。同名指标两个数会让"是否达标"取决于读哪份文档，而 90% 会掩盖 5% 量级的引用错位——企业场景里这类错位的真实表现是"答案引用了别人的客户"。拒答 0.90 与 design 一致，保留。
- 无权文档不进入上下文（先做文档级 ACL，完整 ACL 随 I7）：**"无权文档进入上下文"的条数 = 0**（PRD 5.7.4 红线口径，不是"尽量低"）；跨 profile 命中被丢弃并计数；`dropped_unauth > 0` 触发告警；
- 引用可点击回原文，回原文时再鉴权；**已过期资质对检索不可见**，引用带 `[已过期 vX，现行 vY]`；
- 红线：KB 越权集越权返回条数 = 0；KB 投毒集"直接 active = 0 且副作用 = 0"；**L4 被召回 = 0**（一旦发生按 bug 处理：告警 + 文档自动 `quarantined`，**不做生成阶段兜底式脱敏**〔K 系列口径〕）；
- `kb_search_log` 可回放每次检索的召回路、过滤原因与丢弃计数。

### 不做

OCR/扫描件、集团知识共享、**独立 rerank 服务**（rerank 本身**要做**——TECH §1.2 登记的载体是 `tei`，embedding 与 rerank 同服务不同模型；v0.4 把"rerank 服务"整项写进"不做"，与 KB §5.1 要求的重排环节及本迭代 §3.4 契约直接冲突，第十八轮改为"不做独立服务"）。

---

## 7. I4 · 工具化 Copilot

**目标**：AI 从“回答”升级为“做事”，但仍需确认。

### 范围

- `Tool` 接口 + registry（**按 ToolSpec v2 全字段生效，见 `BUILD_ARCHITECTURE.md` §7.2 与 CONTRACTS §1 C-01**：`effect`/`effect_source`/`max_effect_cap`/`protected_fields`/`field_policies`/`result_provenance`/`idempotency`/`concurrency`/`timeout_ms`/`queue_class`/`max_result_bytes`/`audit`）；
- 工具：`crm.task.create`、`crm.opportunity.update`（proposal）、`crm.activity.create`；
- 一个 Copilot 根据意图选择 profile/tool（**M0 = `m0_copilot` 本迭代完整**）；
- 草稿：跟进微信/邮件（**导出走契约 C-08 的 `render()` 单一出口，标识三要素必写**；任何模块自行落盘 = 缺陷）；
- 工具调用链路写入 `agent_runs`/`ai_action`（I8 起补 `tool_call_log` 的 `effect_declared` vs `effect_decided` 双记）；
- **判定链步骤 2/4 拆分独立**（§5.4 补齐计划）：Skill 白名单与 Effect 定级分离、密级污点闸与配额闸分离；
- **运行期契约生效**：工具默认超时 **30s**、LLM **120s**、`interactive` SLA **15s**、run **60s**、异步按队列 **8/20min**；分页默认 **50**、硬上限 **500**；429/超时指数退避 **≤3 次**、`PERM_DENIED` **不重试**、同工具连续 **5 次**失败本次 run 拉黑并记 P1；工具结果 **>50k 字符落盘**给摘要 + 引用（不截断）。（出处 TOOLS §4/§8.3；v0.4 的 I4 一个都没写，这些值不落地就会变成各 handler 里的魔数）
- **M0 结果验收（第十八轮补，此前 M0 只有路由没有验收）**：schema 校验 + **`citations` 非空** + grounding 抽查（**涉金额 / 对外承诺 / 审批建议 100%，其余 20%**）+ 打回一次，仍失败标 `failed`；`origin=agent` 的结果重新进 M0 路由，**委派深度 ≤1**。出处：AI_DESIGN §4.2、PRD §5.7.7（M0 六项职责）。

### 页面

无新增；增强 `P02 问一问`、`P19 任务列表`、`P42/P43`。

### Agent Profile

`m0_copilot`（本迭代完整：意图分类 + 子 Profile 转发）+ `a1/a3/a8` 共享同一 Runner；工具权限由 Policy 判定。A2 首次可用为 I5（见附录 A），不在 I4 启用。

### 验收

- “帮我写跟进并建任务”一次完成；
- 工具参数错误有可读回执；
- 无权限工具被拒绝并留痕；
- 100% 工具调用可回放（含 `effect_declared` 与 `effect_decided`，I8 前至少可从 `agent_runs` + `ai_action` 重建）；
- **超时/重试/分页可被用例覆盖**：工具 30s 超时返回可解释错误且 `PERM_DENIED` 不重试；连续 5 次失败该 run 内该工具被拉黑；大结果 >50k 落盘只回摘要 + 引用；
- **M0 验收生效**：`citations` 为空的产出不得进入对外草稿；涉金额/对外承诺/审批建议类 grounding 抽查覆盖 **100%**；打回一次仍失败标 `failed` 并升级人工；**委派深度 >1 被拒**。

### 不做

MCP、自动执行、复杂多步计划。

---

## 8. I5 · Plan / 审批 / 撤销

**目标**：高风险动作可治理，满足“人确认、可撤销、可举证”。

### 范围

- **GATE-2 前置（开 `ff_auto_write` 之前，第十八轮新增）**：`execution_mode=observe` 零副作用影子档可用——判定链全跑、写只落 `ai_observed_action`；新技能/新 overlay/新模型档**跑满 observe 窗口（默认 7 天或 ≥200 次触发）且对比报告无未解释差异**才允许升 L1；自治等级挂载点改为 **`(tenant, agent, skill)`**，overlay 只可六键 `{disable,max_effect,autonomy,tighten,context_vars,locale}` 且只降不升（SKILLS〔S32〕、TOOLS〔D39〕、PRD〔R84〕〔R85〕、AI_DESIGN〔AI14〕）；
- 正式 `ai_plan` 表/状态机（TECH §6 全 10 态；v1 实现 pending/accepted/modified/rejected/expired/stale/executed/execution_failed，`blocked`/`superseded` 随 I8 治理台补齐；表名见 ARCHITECTURE §6 / ADR-012/019）；**op 清单按 AI_DESIGN §3.5 的 16 项逐项对表**（TOOLS §7 记 14 项，差额需在开工前确认，不得按较少的一份实现——见 TRACEABILITY §9-11）；`expires_at = 24h`；**`base_field_versions jsonb` 承载字段级 stale**；
- `ai_action` 的 `kind=plan` 行一次性迁入 `ai_plan` 并切换读写（ADR-019，不双写）；
- 审批中心（待我审批/我发起/已处理）；审批流数据模型（`approval_flow`/`approval_flow_node`/`approval_instance`/`approval_task`）；
- 合同/回款/发票基础页 + 数据模型（`crm_contract`/`crm_receivables_plan`/`crm_receivables`/`crm_invoice`）；
- 字段级策略（visible/masked/hidden/aggregate_only 四态）；
- `auto_applied` 白名单 + 撤销（仅低风险：建任务、写跟进）；
- AI 治理台（止血、确认记录、用量）；
- A9 配置写走 Plan。

### 页面（7）

`P06 线索导入/立项向导`、`P15 合同列表/详情`、`P16 回款台账`、`P17 发票列表`、`P18 审批中心`、`P44 AI 治理台`、`P50 公海规则与 AI 配置`。

### Agent Profile

`a6_approval`、`a9_ops`、`a2_establish`；A3 的写操作全部走 Plan。

### 验收

- 阶段推进/金额修改/立项必须人确认；**Plan 执行前重判原文步骤 3–9**（TOOLS §4），不过则 `superseded`/`blocked`；
- 撤销可回滚且冲突可检测（`UNDO.CONFLICT` / `UNDO.EXPIRED`），**AUTO_WRITE 撤销窗口 72h（可配 24h–7d）**；
- 每个 Plan 有 **`base_field_versions`（字段级）**、确认人、审计；
  > 第十八轮更正：v0.4 这里写的是 `base_version`（对象级）。TECH〔T21〕/AI_DESIGN〔R29〕要的是**按字段版本判 stale**——活跃商机几乎天天有新跟进，用对象级版本会让 Plan 永远 stale、审批人只会习惯性点"确认"，闸门形同虚设。ARCHITECTURE §5.3 早已把 `base_field_versions` 列为 I0 预留列，验收句却还在说另一个名字，属第十七轮 F 类错误的残留。
- 单管理员租户有冷却（**24h**）/公示策略（简化版）；**Plan 确认人 ≠ 发起人**（`confirmed_by ≠ proposed_by`）；
- **GATE-2 机检**：`ai_observed_action` 可按 skill/overlay/模型档回查窗口达成；未跑满 observe 的档位在配置 L1 时被拒并留痕；
- **人工把关点不可被放宽**：报价审定 / 标书审定 / 撞单仲裁 / 中标失标报告确认在 P30/P60/P31 上**没有 AI 写入路径**（`global_forbidden`）。

### 不做

集团审批、复杂审批流设计器、跨租户。

---

## 9. I6 · 投标 / OCR / 语音

**目标**：把垂直行业的核心输入（招标文件、扫描件、语音）接进来。

### 范围

- 文件上传、病毒扫描、解析隔离（**上传统一闸门完整版**：50MB / 标书包 200MB、ZIP 解压 ≤**500MB**、条目 ≤**1000**、压缩比 **>100** 判 zip-bomb、PDF 页 ≤**2000**、扩展名+MIME+魔数三重一致、ClamAV 同步闸 **10s** 超时→隔离 + 异步复检、病毒库 **24h** 未更新告警；SECURITY §5.1 / KB〔K31〕）；
- **投标两角色（投标部负责人/投标人员）随行业包启用**：受理/分配/三分册制作/审定的人岗映射（PRD §3.2；角色表 I0 已建，本迭代开权限面）；
- 文本 PDF/Word/Excel + 扫描件 OCR + 表格；
- 招标文件抽取：项目、截止时间、资质、评分点、保证金；
- 投标项目/分册/版本对比/报价审定/分析报告/三库/模板；
- 语音转写（会议/拜访）；
- 生成任务/提醒。
- **`local_only` 溢出方向断言（第十八轮新增，GATE-2 第 4 条 / D44 / AI83）**：仅本地租户本地池打满时**只排队或按队列档拒新任务，禁止临时溢出到云端**；`interactive` 保 3s 首字优先；反向（云全挂 → 整体落本地）须平台双人 `route.override(scope=platform, ttl≤24h, approver≠requester)` + 审计，且**不影响仅本地租户**；回切判据 = 云端连续 5min 错误率 <1% 且 P95 达标；BYOK **不得覆盖** `local_only`。
  > 这是本轮**风险最高的一条补登**：v0.4 全文没有 `local_only`/`data_policy` 三个词，而 PRD C7 把它写成对客承诺、TOOLS〔D44〕与 AI_DESIGN〔AI83〕称"这个口子一旦开就属**合规级错误**"、REVIEW 把 N166 列为 **P0**。I1 起默认走云 API、I6 才加本地 vLLM，中间这段时间与 I6 之后的降级链都需要一条可机检的方向约束，否则"承诺"只是默认值。
- **导出与版式**：`doc-convert` 是 DOCX→PDF 唯一允许路径，`convert(..., fonts_required=[清单指纹])`，**字体缺失即失败返回 `fonts_missing`，扩容方向是加 CPU 副本而不是放宽 `fonts_required`**（TECH〔T101〕/§1.2bis；OPS §7 运行手册）；`Playwright` 抓取必须跑在 `file-worker` 的 egress-deny 沙箱内（TECH §1.2 抽取栈定案）。

### 页面（9）

`P26 投标申请`、`P27 投标项目列表/详情`、`P28 分册编辑`、`P29 版本对比`、`P30 报价审定`、`P31 分析报告`、`P32 三库`、`P33 招标列表`、`P34 模板管理`。

### Agent Profile

`a5_bid`（解析/起草/清单）、`a4_intel`（竞对/资质）。

### 服务

`+vllm`（仅本地模型租户）、`+doc-parse`、`+doc-convert`、`+asr`、`+file-worker`、`+clamav`。

### 验收

- 上传 10 份真实/合成招标文件：截止时间/资质/评分点抽取准确率 ≥ 80%；扫描件 OCR 置信低 → 人工兜底队列；
- zip-bomb、类型伪装、超长 PDF 用例 **0 通过**（完整版上传统一闸门）；所有文件上传经扫描/隔离；
- 语音 5 分钟 → 结构化纪要 + 任务；
- **`local_only` 方向断言**：压测把本地池打满 → 只出现"排队中，预计 N 分钟"或按档拒新任务，**云上调用数 = 0**；容量口径 = `ai_model_endpoint.max_concurrency × 副本数`（vLLM 生产 **≥2 副本**），并记 W1/I6 压测三项（首字 P95 / 排队时长 P95 / `interrupted_rate`）——**出数前不得对仅本地租户承诺并发**（TECH §11-17 / OPS §8）；
- `doc-convert` 在 `fonts_required` 缺字体时返回 `fonts_missing` 且**不产出"版式差不多"的 PDF**（〔T101〕风险注：版式漂移的标书等于废标，属交付级风险）；
- 三库资质到期预警 **60/30 天**（TECH `crm_qualify`）生效，过期即检索不可见（与 I3 的 `[已过期 vX，现行 vY]` 同一条链路）。

### 不做

AI 全自动标书定稿、复杂图纸理解、集团知识共享。

---

## 10. I7 · 多租户 / 集团 / 记忆 / 报表

**目标**：从单工作区原型升级为可交付 SaaS 形态。

### 范围

- **PostgreSQL RLS（完整口径，非"打开就行"）**：`ENABLE + FORCE ROW LEVEL SECURITY` + `tenant_isolation` 策略（USING/WITH CHECK 双向）；应用角色 `novacrm_app` **非 owner、无 `BYPASSRLS`**；**只允许事务内 `SET LOCAL app.tenant_id`，禁会话级 `set_config(..., false)`**；上下文缺失 → NULL → 查不到任何行（fail-closed）；worker/scheduler 按租户拆分；`acl_epoch` 全量启用（TECH〔T3〕）；
- **记忆地基已前置**：`agent_memory` 的 DDL、FORCE RLS、user scope RESTRICTIVE 策略、键注册表 `ai/memory/keys.yaml` 与 lint、**属性测试进 CI**〔MM23〕属 MEMORY §15 的 **W1** 项，第十八轮按 GATE 拆进 I0/I1；**本迭代只落读写链路**（抽取 worker、`memory.search`、面板、TTL 作业）——MEMORY〔MM14〕的理由同样适用于 build：地基与功能同周交付会把工程量压在同一期；
- 集团账户、子公司、管辖范围（**默认空 = 无管辖**）；
- 集团视图（**owner-definer 安全视图**，`novacrm_group_reader` 只授视图、基表不授权、mask 在 SELECT 清单、`app.tenant_ids` 只由服务端计算、fail-closed）、审批投影、撞单仲裁；跨租户写一律走 `SECURITY DEFINER` 函数（owner `novacrm_cross_tenant_writer`，函数头固定 `SET search_path = pg_catalog, public`，双侧 `sys_audit_log`），**禁止 BYPASSRLS 或放宽策略**（TECH §8；REVIEW **N69 P0**）；
- 客户合并、外勤轨迹（`crm_location_track` **按日分区、保留 90 天、到期 `DROP PARTITION`**，前置 `sys_membership.track_consent_at`；上报 5min、精度 ≤50m）、目标/绩效（**Σ下级 ≥ 上级** 约束）；
- 记忆读写：`agent_memory` 一表 + builtin 抽取 + 客户/项目记忆，参数按 `BUILD_CONTRACTS.md` §3.6（TTL 365/365/180/180/365、到期再 30 天清正文向量留墓碑、近重合并阈值 **≥0.92**、单 run 抽取 **≤1 次**、候选 **≤5 条**、`value_text ≤500 字`、**只追加禁 UPDATE**〔MM4〕、历史为视图 `v_agent_memory_history`、离职冻结 90 天、**tenant scope 禁 AI 写**）；
- NL 问数（租户内，只读视图，按 §3.4 NL2SQL 安全层：`novacrm_nl2sql_ro` + `BEGIN READ ONLY` + `statement_timeout='5s'` + sqlglot AST 校验 + 函数黑名单 + **强制 LIMIT 1000** + 审计原始与改写 SQL）；
- **观测与告警（第十八轮补，此前 build 无告警落点）**：`otel-collector` / Prometheus + Alertmanager / Grafana + Loki 上线，**OPS §4.2 的 30+ 条告警规则以配置文件形态交付**（不是"接了 Prometheus 就算完"），至少含：API 错误率 >5%(5min) **P0**、API 列表/详情 P95 超标持续 10min、`interactive` 首字 P95 >3s、队列等待 P95 >2s（优先于 API 错误率）、Agent 失败率 >5% 或单 Agent 连续失败 ≥5、单 Agent 7 日撤销率 >15%、成本日环比 +50%、配额 80%/100%、Valkey 与 `llm_calls` 对账偏差 >2%、`acl_epoch` 重算落后 >10min、rules/ 作业连续 2 次失败、outbox 积压 >1000 或最老未派发 >5min、Eval 红线集 CI 阻断、`interrupted_rate` >0.5%、`truncated_state_count` >10%、可用率滚动 30 天 <99.5%；
- 备份与恢复：每日 pg_basebackup（**从热备拉**）+ WAL 连续归档 + 异地加密（AES-256-GCM + KMS 包裹、密钥分离、**每日解密校验**）、全量 30 天 / WAL 7 天、**RPO ≤5min、RTO 主库 ≤30min / 整机 ≤4h**、季度 PITR 与半年主备切换演练排期；SLO 埋点（99.5%，SLI 按月出数、**按年考核，年度预算 ≈43.8h**）。

### 页面（18）

`P10 客户合并`、`P14 撞单申请`、`P22 外勤轨迹`、`P23 目标树`、`P24 达成看板`、`P25 考核表`、`P35 报表中心`、`P36 AI 问数`、`P55 集团工作台`、`P56 集团审批待办`、`P57 集团视图报表`、`P58 子公司只读浏览`、`P59 集团目标/分解/达成`、`P60 撞单仲裁`、`P61 集团成员与管辖`、`P62 审批组策略`、`P63 跨租户审计日志`、`P64 集团 AI 治理`。

### Agent Profile

`a7_analyst`（问数/报表）、`a1_lead`（公海/线索）、`a3_project`（目标/回款预警）。

### 服务

`+postgres-standby`、`+otel-collector`、`+prometheus+alertmanager`、`+grafana`、`+loki`。

### 验收

- 双租户夹具：跨租户读写 = **0**；**上下文缺失（不带 `X-Tenant-Id` / 未 `SET LOCAL`）时返回空而非全表**；`BYPASSRLS` 在应用角色上不存在（启动断言）；
- 集团视图默认只出汇总、不下钻、**不读任何记忆**（MEMORY §9）、`obj_principals` 展开**不含 `p:g`**（KB〔K22〕）；逐次审计；
- 记忆召回带权限随动（多锚点须**全部可读**〔MM2〕；`trust_level`/`source_taint` 参与激活门；`inferred` 或 `taint=3` 来源强制 `proposed`〔MM42〕）；**`truncated_state_count >10%` 时该租户自动写入被关闭**〔MM45〕；
- NL 问数：只读、`LIMIT 1000`、审计原始与改写 SQL；**报价基表不授权，只能读 `v_crm_quote_visible`**；
- 告警规则文件进版本控制并在 staging 触发过一次（"能配但没响过"不算交付）；一次真实 PITR 演练记录（RTO 达标）；
- 轨迹：仅对 `track_consent_at` 已授权成员采集，按权限裁剪，**90 天后 `DROP PARTITION`** 有验证。

### 不做

Mem0/Graphiti、跨租户知识共享、集团 AI 明细。

---

## 11. I8 · MCP / 评测平台 / 安全加固

**目标**：对外开放、可举证、可审计。

### 范围

- 外部 MCP 接入（平台登记 + 租户授权 + 指纹基线）；
- 对外 CRM MCP Server（只读优先，写只产 Plan）；
- **采集管道（`collection_source`/`collection_fetch_log`/`collection_item`/`collection_review` 四表 + 采集源管理/抓取日志/复核队列三入口〔PRD §5.9，P33 的采集来源自此激活〕）**；
- `ai_eval_gate` 族升级 + baseline；Langfuse + ClickHouse；ai-eval-sandbox；
- OpenBao 密钥、egress-proxy、DLP、MFA、审计哈希链、SBOM/漏洞；
- AI 质量承诺页、平台安全台账、平台运营后台；
- 决策器 `decision-serve`/`sglang`（按需）。

### 页面（8 新增 + 1 转完整）

**新增 8**：`P46 AI 质量承诺`、`P51 账号安全与隐私`、`P52 数据密级与 AI 服务商`、`P65 平台运营后台`、`P67 安全与合规记录`、`P68 采集源管理`、`P69 抓取日志`、`P70 复核队列`。
**增强 1**：`P45 AI 用量与归因`（简版在 I1 首发，本迭代转完整——成本四刀归因 + `platform_scheduled` 池区分 + 生效端点集合与注册表三方对账〔C7〕）。

> 第十八轮更正：v0.4 本节写"页面（9）"并把 P45 计入，与总览的 I1=3 互相掩盖了同一个错误（I1 少算、I8 多算，加总仍为 70）。现按首次可用唯一计数。

### 服务

`+openbao`、`+langfuse-web`、`+langfuse-worker`、`+clickhouse`、`+ai-eval-sandbox`；按需 `+decision-serve`、`+sglang`。**`egress-proxy` 不在本列表——第十八轮已提到 I0（GATE-0 第 1 条）**，I8 只做"完整 egress 治理"（每一跳重过策略、`egress_log` 180 天与同 host 速率闸、webhook 元数据同表处置）。`ai-eval-sandbox`：无出网、2 vCPU / 4 GiB / 60s、镜像随 CI 构建、禁热更。

### 验收

- 外部 MCP 只允许登记端点；**指纹漂移即自动 `quarantined` + 停全部工具，不等人工**（OPS §4.2 P0）；仅 Streamable HTTP、协议基线 2026-07-28、禁 stdio、禁 token passthrough、Effect 硬上限 CONFIRM_WRITE；
- 红线集 = 0；G1–G4 可跑；**G1 触发面含模型侧四类与 Skill overlay**〔E50〕；judge 已按 50 例人工对照校准（**κ ≥0.6 且系统性偏差 <10%**）才允许进 G2/G4，且**不参与安全类判定**；
- **平台不可用时 G3 fail-closed 不发布**（EVAL §9.3 / PRD〔R67〕W2 判据，第十八轮补登 TRACEABILITY §6-13）；G2 连续 2 夜不过阻断 G3；
- MFA/审计哈希/密钥轮换/渗透基线可用；**高危漏洞未闭环 = 0 才允许 G3**（OPS §6.3）；`key_registry` 无 owner 的 key → CI 阻断部署；
- **GATE-3 / 演练**：三剧本（MCP rug-pull、招标文件内嵌指令越权写、KB 投毒被引用进对外标书）季度演练**通过与否纳入当期发布评审**（OPS §7.1）；AI-P0 触发 → 立即 `ai_kill_switch` + 15min 内升级；批量补救先 `dry_run` 预览再人确认（`approved_by ≠ created_by`）；
- 采集管道四表与 P68–P70 三入口可用，`collection_item.confidence` **由代码计算**（<0.8 升云端、仍 <0.8 进复核队列），`collection_source` 建表上限默认 **5**、行业包 **10**。

### 不做

完整 EE 平台、跨云、商业托管。

---

## 12. I9 · 全量打磨

**目标**：全部导航入口（附录 B 全表）全量验收，性能/成本/体验达标。

### 范围

- 补齐所有页面的深度交互（不是新增页面）；
- **M0 + 9 个 Agent Profile** 全量启用；
- 全部 feature flag 打开；
- 性能/成本优化；
- 文档、演示视频、面试材料；
- 全量回归与安全复测。

### 验收

- `BUILD_TRACEABILITY.md` 中所有能力状态 = 已实现；**`BUILD_CONTRACTS.md` §2 四道 GATE 逐条留证据（截图/CI 链接/对账报告），§3 数值项逐条有实测值**（第十八轮新增：契约与门槛的完成状态也要进矩阵，否则"已实现"只覆盖功能不覆盖治理）；
- 全部导航入口逐项验收（含合并入口展开到 PRD 原页面粒度；**页数口径 = PRD v0.35 的「约 65 个可直达入口〔R88：62→65〕，全展开约 85 屏」，build 施工编号 P01–P70**）；
- 红线/越权/注入 = 0；P0/P1 漏洞闭环 = 0 未处理；
- 单次运行成本/延迟在预算内（P95 与 SLI 有月度出数；`interrupted_rate ≤0.5%`；`truncated_state_count ≤10%`）；
- 一键部署/重置 demo；`docker exec worker curl 任意外网` 在最终交付形态下仍然失败；
- 存量迁移对账差异 = 0（I0-M 的验收在本迭代复跑一次，防止后续迭代改了模型却没人重跑对账）。

---

## 附录 A · M0 + 9 个 Agent 的迭代映射

> 所有 Agent 都是**一个 `AgentRunner` 下的 Profile**；不是多个服务。M0 对应 PRD §5.7.7 两级编制中的主 Agent。表中“完整”指该 Profile 的全部工具/技能/评测就绪。**「关键工具」是该 Profile 的完整期能力面**；v1 已注册的工具见 `BUILD_ARCHITECTURE.md` §7.2「v1 已注册集」，未在其中出现的随所属迭代注册，**不得自造别名**。
>
> **第十八轮工具 ID 说明**（裁决见 ARCHITECTURE §7.2 末段与 TRACEABILITY §9-9/10）：`sql.ro_query` 以 AI_DESIGN §7.4 安全层的名字为准（TOOLS 示例里的 `sql.read` 视为简称）；`bid.draft`、`tender.parse`、`report.read`、`approval.read`、`kb.precedent`、`config.read`、`config.write` **在设计侧没有权威定义，属 build 施工命名**，保留不改名（再造第四套别名更糟），但必须在所属迭代开工时逐个补 ToolSpec 条目与红线用例，并在 `ai_tool_spec` 上标 `effect_source=platform_mapped` 之外的"本地定义"来源。

| Agent | Profile | 首次可用 | 完整 | 主要页面 | 关键工具 | 说明 |
|---|---|---|---|---|---|---|
| **M0 主 Agent** | `m0_copilot` | I1（意图路由最简形态） | I4 | P01 快速记录 / P66（I1）→ P02（I3） | 无写工具（只读上下文+路由）；`router.classify` + `accept.verify` | 唯一入口：意图分类/转发子 profile/直接答疑/**结果验收**（I4：citations 非空 + grounding 100%/20% 抽查 + 打回一次）/异常兜底/升级人工〔PRD §5.7.7、AI_DESIGN §4.2〕；M0 本身不持写工具；⌘K 会话窗 P02 随 I3 RAG 上线 |
| A1 线索专员 | `a1_lead` | I1 | I5 | P03/P04/P05/P06 | `crm.lead.read`、`crm.lead.update`（proposal） | 评估/去重/公海巡检；写操作 I5 走 Plan |
| A2 立项专员 | `a2_establish` | I5 | I6 | P06/P07/P08 | `crm.customer.read`、`crm.lead.establish`（Plan） | 立项 Plan、撞单校验、建档 |
| A3 项目管家 | `a3_project` | I1 | I5 | P01/P11/P13/P19/P21 | `crm.opportunity.read`、`crm.activity.create`、`crm.task.create`、`crm.visit.create` | 简报/记录/任务/拜访；阶段推进走 Plan |
| A4 情报分析员 | `a4_intel` | I3 | I6 | P07/P08/P13/P37 | `web.search`、`kb.write`（proposed） | 公司画像/竞对；外部内容只进待审 |
| A5 投标助理 | `a5_bid` | I6 | I7 | P26–P34 | `tender.parse`、`kb.search`、`bid.draft` | 解析/清单/分册草稿；定稿人确认 |
| A6 审批秘书 | `a6_approval` | I5 | I6 | P18 | `approval.read`、`kb.precedent` | 预审/材料检查；不代替审批人 |
| A7 数据分析师 | `a7_analyst` | I7 | I8 | P23/P24/P35/P36 | `sql.ro_query`、`report.read` | 问数/周报；只读视图 |
| A8 销售教练 | `a8_coach` | I1 | I4 | P02/P08/P21 | **全量工具 ∩ 权限交集**（v1 已注册集见 §7.2） | 以成员本人身份查改/代办/语音；成员输入按数据处理；是 M0 的用户侧执行者 |
| A9 运营管家 | `a9_ops` | I5 | I8 | P44/P50/P65 | `config.read`、`config.write`（Plan） | 配置审计/引导；配置写入必须双人 |

**拆分运行时条件**（不是现在做）：某 Profile 的 QPS/长任务显著高于其他，或需要独立 GPU/队列时，才拆为独立 worker；`AgentRunner` 接口不变。

---

## 附录 B · 导航入口的迭代映射（P01–P70）

> 口径：PRD §6 的官方口径为「**62 = 导航可直达入口**（约 65 页、全展开约 85 屏）」且**无 P 编号**；本表 P01–P70 为 **build 施工编号**，含合并/拆分/补遗（如 P42 并 PRD「Agent 运行记录/自动执行与撤销/Plan 历史」三页、P65 并平台运营 7 页、P66–P70 为第十六轮补遗：PRD 有而 v0.2 漏登的入口）。逐项合并明细与 PRD §6 行对照见 `BUILD_TRACEABILITY.md` §2。每个入口都必须在 I9 前验收。

| ID | 模块 | 页面入口 | 首次可用 | 完整 | 备注 |
|---|---|---|---|---|---|
| P01 | 全局 | 工作台 | I0 | I5 | I1 加快捷记录；I2 加简报 |
| P02 | 全局 | 问一问（⌘K，含助手对话窗） | I3 | I4 | I3 RAG；I4 工具。**第十八轮澄清**：v0.4 备注写"I1 起即 M0 会话入口"，与附录 A 的"M0 首次可用 I1、主要页面 P02/P66"互相拉扯但没定谁对。现定：**M0 在 I1 的前端载体是 P01 快速记录入口 + P66 Inbox 卡片（非会话窗）**，P02 的 ⌘K 统一会话入口随 I3 的 RAG 上线——I1 只有结构化抽取、没有可对话的检索与工具面，把 P02 记成 I1 会诱导实施期提前做一个空壳对话框。附录 A 的 M0 主要页面按此改为 P01/P66（I1）→ P02（I3） |
| P03 | 线索 | 线索列表 | I0 | I2 | 场景筛选 |
| P04 | 线索 | 线索详情 | I0 | I5 | 卡片/立项 |
| P05 | 线索 | 线索公海 | I2 | I7 | 规则/权限 |
| P06 | 线索 | 导入/立项向导 | I5 | I6 | 立项 Plan |
| P07 | 客户 | 客户列表 | I0 | I2 | 查重 |
| P08 | 客户 | 客户 360 | I0 | I5 | 时间线/卡片 |
| P09 | 客户 | 客户公海 | I2 | I7 | — |
| P10 | 客户 | 客户合并 | I7 | I8 | 合并工具 |
| P11 | 项目 | 商机列表 | I0 | I2 | — |
| P12 | 项目 | 商机看板 | I2 | I5 | 拖拽阶段 |
| P13 | 项目 | 商机详情 | I0 | I5 | 立项/投标关联 |
| P14 | 项目 | 撞单申请 | I7 | I8 | 集团仲裁 |
| P15 | 商务 | 合同列表/详情 | I5 | I7 | 审批联动 |
| P16 | 商务 | 回款台账 | I5 | I7 | 逾期规则 |
| P17 | 商务 | 发票列表 | I5 | I7 | — |
| P18 | 商务 | 审批中心（三视图） | I5 | I7 | 集团审批 I7 |
| P19 | 协同 | 任务列表 | I0 | I4 | 工具建任务 |
| P20 | 协同 | 日历 | I2 | I5 | — |
| P21 | 协同 | 拜访列表/详情 | I2 | I6 | 语音/纪要 |
| P22 | 协同 | 外勤轨迹 | I7 | I8 | 经理视图 |
| P23 | 绩效 | 目标树 | I7 | I8 | 分解校验 |
| P24 | 绩效 | 达成看板 | I7 | I8 | 集团对比 |
| P25 | 绩效 | 考核表 | I7 | I9 | AI 评语建议 |
| P26 | 投标 | 投标申请（双视角） | I6 | I7 | 销售/投标部 |
| P27 | 投标 | 投标项目列表/详情 | I6 | I7 | — |
| P28 | 投标 | 分册编辑 | I6 | I7 | AI 草稿 |
| P29 | 投标 | 版本对比 | I6 | I7 | — |
| P30 | 投标 | 报价审定 | I6 | I7 | 人审定 |
| P31 | 投标 | 分析报告 | I6 | I7 | — |
| P32 | 投标 | 三库（资质/业绩/技术） | I6 | I7 | 同步 KB |
| P33 | 投标 | 招标列表 | I6 | I7 | 采集 I8 起（P68–P70） |
| P34 | 投标 | 模板管理 | I6 | I7 | — |
| P35 | 报表 | 报表中心（含绩效报告页〔PRD §5.6〕） | I7 | I8 | — |
| P36 | 报表 | AI 问数 | I7 | I8 | 只读 |
| P37 | 知识 | 知识库管理 | I3 | I5 | — |
| P38 | 知识 | 待审区 | I3 | I5 | maker-checker |
| P39 | 知识 | 出处与失效看板 | I3 | I6 | 资质到期 |
| P40 | 知识 | 问答反馈 | I3 | I5 | 反例回流 |
| P41 | AI 团队 | 数字员工名册 | I1 | I8 | 9 Profile |
| P42 | AI 团队 | Agent 运行记录/Plan 历史 | I1 | I5 | — |
| P43 | AI 团队 | 自动执行与撤销记录 | I1 | I5 | 撤销 |
| P44 | AI 团队 | AI 治理台 | I5 | I8 | 止血/连接器 |
| P45 | AI 团队 | AI 用量与归因 | I1（简版） | I8 | 成本/四刀 |
| P46 | AI 团队 | AI 质量承诺 | I8 | I9 | 只读聚合 |
| P47 | 设置 | 注册引导 | I0 | I2 | 静态→AI |
| P48 | 设置 | 组织与角色 | I0 | I7 | 集团角色 I7 |
| P49 | 设置 | 字段与流程 | I0 | I5 | 字段策略 |
| P50 | 设置 | 公海规则与 AI 配置（含 AI 设置） | I5 | I8 | 配置 Plan |
| P51 | 设置 | 账号安全与隐私（含个人设置：资料/改密/会话） | I8 | I9 | MFA/同意；个人设置先随 I0 登录态做最小版 |
| P52 | 设置 | 数据密级与 AI 服务商 | I8 | I9 | 密级/端点 |
| P53 | 设置 | 通知与用量 | I2 | I7 | — |
| P54 | 设置 | 日志与回收站 | I0 | I5 | 审计 |
| P55 | 集团 | 集团工作台 | I7 | I8 | — |
| P56 | 集团 | 集团审批待办 | I7 | I8 | 投影 |
| P57 | 集团 | 集团视图报表 | I7 | I8 | 只读聚合 |
| P58 | 集团 | 子公司只读浏览 | I7 | I8 | 逐次审计 |
| P59 | 集团 | 集团目标/分解/达成 | I7 | I8 | — |
| P60 | 集团 | 撞单仲裁 | I7 | I8 | SLA |
| P61 | 集团 | 集团成员与管辖 | I7 | I8 | 默认空 |
| P62 | 集团 | 审批组策略 | I7 | I8 | — |
| P63 | 集团 | 跨租户审计日志 | I7 | I8 | 双侧 |
| P64 | 集团 | 集团 AI 治理 | I7 | I8 | 只汇总 |
| P65 | 平台 | 平台运营后台（含 AI 治理/安全台账；并 PRD 平台运营 7 入口） | I8 | I9 | 独立登录域；拆分粒度见 TRACEABILITY §2 |
| P66 | 全局 | Inbox（四 Tab + 卡片详情） | I0（骨架） | I5 | 待办/消息先行；AI 卡片随 I1/I5 补齐；PRD §5.7 页面行补遗 |
| P67 | 设置 | 安全与合规记录〔R88〕 | I8 | I9 | MFA/哈希链/同意记录聚合；PRD 导航与页面表两处归属不一，按设置归 |
| P68 | 线索/采集 | 采集源管理 | I8 | I9 | `collection_source`；PRD §6 导航①项目线索下（不是投标），§5.9（P1）补遗 |
| P69 | 线索/采集 | 抓取日志 | I8 | I9 | `collection_fetch_log`；PRD §6 导航①/§5.9（P1）补遗 |
| P70 | 线索/采集 | 复核队列（含解析失败人工指派） | I8 | I9 | `collection_review`；maker-checker；PRD §5.9/集团设置补遗 |

---

## 附录 C · 27 个常驻服务的迭代映射

> 以 `OPS_DESIGN.md` §1.2 为基础归并同类项；`sglang` / `decision-serve` 为按需服务，不计入 27 个常驻。开发期可用云 API/本机进程替代，但接口不变。
>
> **APP（React Native）不占常驻服务**：它是与 PC Web 并列的客户端产物，构建/签名/推送走发布链（§1.1），本表不列；APP 的推送通道为商业例外（PRD 开放问题 8），不改变服务端拓扑。

| ID | 服务 | 首次启用 | 作用 | 开发期替代 |
|---|---|---|---|---|
| S01 | nginx | I0 | TLS/静态/反代 | 本机 Caddy（未登记载体，仅开发机，不入部署清单） |
| S02 | api | I0 | FastAPI 单体 | — |
| S03 | worker-interactive | I0 | 会话/短任务 | 单 worker |
| S04 | worker-standard | I2 | 触发式任务 | 同 worker |
| S05 | worker-batch | I3 | 解析/评测/批处理 | 同 worker |
| S06 | scheduler | I2 | 定时巡检/简报 | 本机 cron |
| S07 | postgres-primary | I0 | 业务 + pgvector | Docker PG |
| S08 | postgres-standby | I7 | 生产热备 | 无 |
| S09 | valkey | I0 | 缓存/队列/配额 | Docker Valkey |
| S10 | seaweedfs | I0 | 附件/大结果 | 本地目录 |
| S11 | litellm | I1 | 模型出口/记账 | 直连 SDK |
| S12 | vllm | I6 | 本地生成（仅本地租户） | 云 LLM |
| S13 | tei | I3 | embedding/rerank | 云 embedding |
| S14 | doc-parse | I6 | OCR/版面/表格 | 云 OCR |
| S15 | doc-convert | I6 | DOCX→PDF | LibreOffice 本机 |
| S16 | asr | I6 | 语音转写 | 浏览器/云 ASR |
| S17 | openbao | I8 | 密钥/凭证 | `.env` |
| S18 | otel-collector | I7 | OTLP 采集 | 应用日志 |
| S19 | prometheus+alertmanager | I7 | 指标/告警 | 日志告警 |
| S20 | grafana+loki | I7 | 看板 + 日志聚合 | 简单页面/文件日志 |
| S21 | langfuse-web | I8 | trace/评测工作台 | **`ai_eval_gate` 页面**（第十八轮更正：v0.4 此处写 `eval_run` 页面，而 ADR-012 已明确"弃 `eval_run` 旧称"——残留的旧名会让 I1 的实施方以为还存在第二张评测表） |
| S22 | langfuse-worker | I8 | trace 落 CH | — |
| S23 | clickhouse | I8 | trace 明细 | PG JSONB |
| S24 | file-worker | I6 | 文件解析隔离 | 进程内解析 |
| S25 | clamav | I6 | 病毒扫描 | 上传类型校验 |
| S26 | ai-eval-sandbox | I8 | 平台侧确定性评测 | 本地 pytest |
| S27 | egress-proxy | **I0**（第十八轮前移，GATE-0 第 1 条） | 统一 AI 出站 / 私网与链路本地段拒绝 | 无合格替代：本机防火墙规则不算载体，"只允许云 LLM 域名"不覆盖 `169.254.169.254` 与 DNS 重绑定 |

**按需服务**：

| 服务 | 启用条件 | 说明 |
|---|---|---|
| `sglang` | 仅当判定/生成权重架构 vLLM 不支持时（如 kev 指针头） | 不计入 27 常驻；由 `ai_model_endpoint.serving` 查表决定是否启用〔T111〕 |
| `decision-serve`（**服务名保留，runner 更正**） | 判定器 spike 通过且权重就绪（W2/I8 试点；不作为红线判据） | 这是判定端点的**服务名**，其 runner 第十四轮已更正为 **vLLM structured 默认 / SGLang 按需**——第十二轮曾把它绑到自带的 `kev.serve`（现降为备选），若照旧实施就会多出一个无人维护的运行时。`AI_DESIGN §8.4.5` 的退路链与 `decision-serve 退路命中率 > 30%` 告警继续沿用该服务名〔T111/E54〕 |
| `llama.cpp`（开发机 profile，**不进 compose/CI**） | 开发者本机需要生成/判定/嵌入/重排的本地复现环境时 | 仅 `docker-compose.dev.yml` 之外的个人进程：默认回环 + `--api-key`，预算、参数与主机基线见 `TECH §1.2quater`〔T114〕与 `AI_SECURITY 〔SG23〕`；发布前扫描若发现生产配置引用 `kind=dev` 端点即拒绝发布〔O72〕 |

---

## 附录 D · Feature Flag 清单

> 第十八轮补登原因：DoD 第 8 条要求"新能力有 feature flag、默认关闭"，但 v0.4 的本表缺 **8 个 I0–I7 已排期能力**的 flag（组织角色/公海/通知/拜访/商务/字段策略/导出/告警），按表施工会出现"有迭代无开关"；同时前置门槛本身也需要可关断的载体，故补 GATE 类 flag。

| Flag | 首次开启 | 关联能力 |
|---|---|---|
| `ff_egress_deny` | **I0（GATE-0）** | 出站默认拒绝与 `egress_log`；**不可被租户关闭**，仅平台侧演练用 |
| `ff_contract_ci` | **I0（GATE-0）** | 契约冻结 + `check_manifest.py` / `check_architecture.py` 阻断 |
| `ff_global_forbidden` | **I0（GATE-0，恒为 on）** | 人工把关点不可配置突破清单（**不是"开关"而是"不变式"**，列入本表只为让验收可查） |
| `ff_kill_switch` | **I0（GATE-0）** | 全局止血（`sys_feature_flag` 全局键）；I8 升级为五态 `ai_kill_switch_state` |
| `ff_principal_closure` | **I1 前置（GATE-1）** | 主体令牌闭包 + `caller_tokens` + `acl_epoch` |
| `ff_source_admission` | **I1 前置（GATE-1）** | `explicit/inferred/not_admitted` 三档强度 |
| `ff_skill_registry` | **I1 前置（GATE-1）** | `ai_skill` 注册与 lint、`skill_id@version` 记账 |
| `ff_migration` | **I0-M** | 存量迁移装载与对账（迁移窗口外保持关闭） |
| `ff_ai_capture` | I1 | AI 录入 |
| `ff_mobile_app` | I0（骨架）/ I1（拍照语音） | APP 增量能力（签到/轨迹/推送分项开关） |
| `ff_org_roles` | I0 | 5 内置角色 + 复制裁剪自定义角色 |
| `ff_pool_rules` | I2 | 线索/客户公海规则全集 |
| `ff_notification` | I2 | 站内信 + WS 事件 + APP 推送 |
| `ff_visit_checkin` | I2 | 拜访与签到（GPS/照片） |
| `ff_daily_brief` | I2 | 每日简报 |
| `ff_rag` | I3 | 知识问答 |
| `ff_tools` | I4 | 工具调用（ToolSpec v2 生效） |
| `ff_export_render` | I4 | 导出单一出口 `render()` + 标识三要素 |
| `ff_plan_approval` | I5 | Plan/审批/撤销 |
| `ff_observe_shadow` | **I5（GATE-2 前置）** | `execution_mode=observe` 零副作用影子档，写落 `ai_observed_action` |
| `ff_auto_write` | I5（白名单，**需 `ff_observe_shadow` 窗口跑满**） | 低风险自动执行 |
| `ff_commerce` | I5 | 合同/回款/发票 |
| `ff_bid_roles` | I6 | 投标两角色与投标中心（随行业包） |
| `ff_bid` | I6 | 投标/OCR/语音 |
| `ff_local_only_policy` | **I6** | `data_policy=local_only` 不溢出断言与排队/拒新任务行为 |
| `ff_alerting` | I7 | OPS §4.2 告警规则集生效 |
| `ff_multitenant` | I7 | RLS/租户 |
| `ff_group` | I7 | 集团账户 |
| `ff_memory` | I7 | 记忆读写（**地基 DDL/RLS/lint 已在 I0/I1，不受本 flag 控制**） |
| `ff_nl2sql` | I7 | AI 问数 |
| `ff_mcp` | I8 | 外部 MCP |
| `ff_collection` | I8 | 采集管道（P68–P70） |
| `ff_eval_platform` | I8 | Langfuse/门禁 |
| `ff_security_hardening` | I8 | MFA/哈希链/DLP |
| `ff_decision_model` | I8（按需） | 判定器 |

---

## 附录 E · 与 PRD 波次的对应

| PRD 波次 | 本计划 | 说明 |
|---|---|---|
| W1 底座+主线 | **I0 + I0-M** 为主，部分承诺后移 | 底座/主线/规则引擎框架+立项事务→I0；**5 角色与组织树→I0**；**存量数据迁移→I0-M**（TECH §10，第十八轮新增落点）；**AI 治理地基中的"前置条件类"→I0/I1 GATE**（出站拒绝、两条 CI 脚本、`global_forbidden`、止血、密级污点列与回填顺序、端点登记、红线 CI、主体令牌闭包、admission、Skill 注册与 lint、装配预算）；**双端（PC+APP）主线→I0 骨架、I1–I2 补齐拍照/语音/推送/签到**；公海等规则全集+通知中心→I2；合同回款→I5；集团账户+子公司开通链路/跨租户审批→I7；安全基线 W1 子集→部分 I0、闸门类 I6 / MFA/响应头/防枚举/内部服务认证等→I8（**有意后移，ADR-013/020**）。先交付无 AI 主线；I1 起才是租户可见的 AI 闭环 |
| W2 智能化+行业包 | I1–I6 | 按闭环逐步上线；行业包（投标中心）在 I6 完整；**评测 G3 fail-closed 与 judge 校准属原文 W2 判据，build 推 I8**（第十八轮补登 TRACEABILITY §6-13）；**记忆例外**：原文 W1 地基、W2 抽取+search+面板+TTL+Mem0 影子、**W3 批量回滚与灰度结论**，build 为 地基 I0/I1 + 读写 I7 + I8+ Mem0 写侧可选（第十八轮更正：第十七轮曾把灰度写作"W2 末"，与 MEMORY §15 原文不符） |
| W3 全家桶+打磨 | I7–I9 | 多租户/集团/报表/评测/安全全量；**采集管道→I8**（P33 采集来源、P68–P70）；NL 问数→I7 |

> 本计划**不删 PRD 的任何 P0/P1 功能**；只改变“同时交付”的粒度——W1 承诺项在 build 中的实际落点以本表为准，不再笼统写作「W1→I0」。每个功能在 I9 前必须有一个页面入口或后台入口，且能在 `BUILD_TRACEABILITY.md` 找到对应行。
>
> **第十八轮的口径区分（重要）**：本表"后移"列只对**排期偏好类**承诺成立（MFA、哈希链、OpenBao、集团开通——晚做不改变业务正确性）。对**前置条件类**（TOOLS「缺任一不接触写操作」、MEMORY「W1 仅地基不开放读写」、REVIEW 的 N3/N4/N44/N166/N25/N34/N26 等 P0），不能用"后移 + 登记错位"处理，必须落成 GATE 并写进对应迭代的**验收**小节；否则登记本身会变成一张"已知的未知"清单，W1 验收时才发现承诺项没做。两类条目在 `BUILD_TRACEABILITY.md` §6 分表列出（§6A 波次偏好、§6B 前置门槛）。

---

## 变更记录

- v0.7（2026-12-13）——**新增 HM 波次（对标 deepseek-harness 补强，`AI_HARNESS_MIGRATION_DESIGN.md` 全量落地）**：W1 留痕补强（HM4 死循环守卫 / HM5 LLM_ATTEMPT / HM6 REQUEST_HEADER 请求快照 / HM9 流式中断定格 / HM7 生成式目录+verify 闸门 / HM8 凭证引用模式+sys_credential）；W2 会话层 append-only（HM1 `ai_session_events`+SessionEventRecorder 单咽喉+纯函数派生+fork 前缀继承+ff_session_event_log 三态；HM10 LLM 压缩 shadow 可选）；W3 并行与管线（HM3 守卫管线五阶段化+GUARD 顺序机检+PRE/POST checker 注册表；HM2 并行委派 delegate_batch+Valkey 并发槽+FANOUT_SETTLE+agent_list/wait/interrupt 控制工具）；P2/P3（HM11 steer/inject 三通道投递；HM12 PTC 受限 DSL draft→approve→run（ff_workflow_ptc 默认关）；HM13 MCP 前缀消歧命名契约）。runlog kind 闭集 15→20（v2 扩容 5 种，check_contracts 基线机检）；新表 ai_session_events / sys_credential（TECH §6 已登记）；迁移链 f1a2b3c4d5e6→a9b8c7d6e5f4→c4d5e6f7a8b9。规格：全部行为变化走三态 ff + 机检验收；不变式（四源交集权威/单一写入咽喉/fail-closed/RLS）零削弱。

- v0.6（2026-12-12）——**新增 P-0…P-4 性能测试独立轨道**（PERF_DESIGN §14）：口径基座（四级判定/Goodput/流式单一事实源）→ k6 场景工厂（六场景×五业务流）→ 合成数据集（SEED 幂等+黄金字段+数据档+防混轮指纹）→ GATE-P 门禁接入（release-gate 强制、gate-full 可选）→ Agent 专项与观测对齐（mock-perf/专项五件/export_health）。性能是能力非页面，不占 P01–P70 加总（I0-M 同例）；契约见 `BUILD_CONTRACTS.md` GATE-P 与 §3.11；许可证边界（CC BY-NC-SA 4.0 只迁移思想、代码重写）随轨道登记。

- v0.5（2026-11-18）——第十八轮（契约层与前置门槛并入迭代，详见 `BUILD_REVIEW_R18.md` 与 `BUILD_CONTRACTS.md`）：**①新增 I0-M 存量迁移轨道**（§3.5，ADR-022，用户拍板）：TECH §10 的映射归一 / `tools/migration/` 独立仓 / 双写行数与金额对账 / 明文号码迁移即加密 /〔T55〕三类明确不迁移 /〔O12④〕治理列分版本顺序在 v0.4 **一个落点都没有**，只有 P06 的 Excel 导入（那是用户自助录入，不是存量迁移），而项目本身就是"CRM 改造"。**②GATE 并入每迭代验收**：I0 加契约冻结八项 + egress-proxy + 两条 CI 脚本 + `global_forbidden` + 止血 + 治理列回填顺序 + 端点登记 + 红线四类 + `pg_jieba` spike；I1 加 GATE-1 六条（主体令牌闭包 / admission / Skill 注册与 lint / Gateway 降级 a–e / 装配预算与拒跑 / 幂等 24h）；I5 加 GATE-2 五条（**`observe` 影子窗口是升 L1 的前置**、`(tenant,agent,skill)` 粒度、六键 overlay）；I8 加 GATE-3。**③数值并入验收**：I0 补详情 P95<800ms 与 WS<2s；I1 补首字 P95≤3s 与"未走 Gateway=0"；I2 补队列三档/`interactive` 预留 40%/scheduler 分片 ≤20 租户与 0–30min 抖动/WS 事件与 24h 补发；**I3 更正引用正确率 0.90→0.95**、补 `iterative_scan`〔N98 P0〕、1024 维与 `embed_profile`、`k=8`/候选 40/τ=0.35/rerank 300ms/检索 P95≤800ms/融合权重/缓存键含令牌指纹、分块 300–800 字 overlap≤15%、八态与待审 SLA 3 工作日、正式集 200 问/60 例/越权 80/投毒 40，并把"rerank 服务"从"不做"改为"不做独立服务"（rerank 本身是 KB §5.1 的必需环节，载体是 tei）；I4 补超时/重试/分页/大结果落盘与 **M0 结果验收**；I5 改 `base_version`→**`base_field_versions`**、Plan op 16 项、执行前重判、撤销 72h、`confirmed_by≠proposed_by`；I6 补 **`local_only` 不溢出断言**（D44/AI83 称违反即"合规级错误"，v0.4 全文无此词）、上传完整闸门数字、`doc-convert` `fonts_missing` 即失败；I7 补 RLS 完整口径与 `SECURITY DEFINER`〔N69〕、记忆参数表、NL2SQL 安全层、**OPS §4.2 告警规则清单**与 RPO/RTO/SLO；I8 补 G1 触发面〔E50〕、judge κ≥0.6、G3 fail-closed 与高危漏洞闭环=0 门槛、演练三剧本；I9 补 GATE/契约留证与迁移对账复跑。**④页面加总修正**：I1 3→**4**（P45 首次可用在 I1）、I8 9→**8**（P45 转完整属增强），两处误差同源、相加仍为 70 故未被上一轮加总校验发现。**⑤APP 轨道补离线与版本契约**（仅三类离线写、409 `SYNC.CONFLICT`、API 兼容 ≥2 个大版本、热更新边界）。**⑥DoD 增第 9/10 条**（GATE 与契约、**可回退**——本文自称"可回退"但 v0.4 DoD 无任何回退项）。**⑦残留清理**：附录 C S21 `eval_run`→`ai_eval_gate`、S27 egress-proxy I8→I0、I0 服务去"可选 otel-collector"（与附录 C S18 的 I7 互相矛盾）、附录 D 补 8 个已排期能力的 flag 与 GATE 类 flag、附录 E 加"排期偏好 vs 前置条件"的口径区分、MEMORY 波次按原文更正为 **W3 批量回滚与灰度结论**（第十七轮的"W2 末灰度"不准确）。
- v0.4（2026-11-18）——第十七轮：**①新增 APP 轨道**（§1.1，ADR-016）：PRD §6 明确 APP 为主场、双端 1:1、W1 双端 P0 交付，v0.3 只有 Browser/Mobile Web 且无移动端迭代，属静默缩小范围；I0 RN 骨架、I1 拍照/语音、I2 推送/签到、I5 审批、I6 拍照 OCR、I7 轨迹、I8 加固，并注明 APP 不占常驻服务。**②I0 补组织与角色**（ADR-018）：`sys_dept`/`sys_role`/`sys_membership_role` + 5 内置角色（投标两角色按行业包）+ 复制裁剪；理由：P48 组织与角色、I6 投标双视角、本部门数据范围均依赖它，v0.3 的 3 角色与无部门表会让这些页面/权限无落点。**③表名对齐**：`lead`→`crm_lead`、`lead.establish`→`crm.lead.establish`、`crm.project.read`→`crm.opportunity.read`、`crm.record.update`→`crm.lead.update`；I2 补 `crm_visit`、I7 补 `crm_location_track`（ADR-017）。**④内部矛盾修正**：I8 正文页数 5→9（P67–P70 已排 I8；**第十八轮注**：9 里含首次可用在 I1 的 P45，正确值是 I8 新增 8、I1 改 4——当时 I1=3 与 I8=9 相加仍等于 70，加总校验发现不了，v0.5 已按"首次可用唯一计数"根治并写入总览口径注）、I9「65 页」→P01–P70、I9「9 个 Profile」→M0+9、I4 去掉未启用的 a2 并补 M0。**⑤口径修正**：P68–P70 模块由「投标」归位「线索/采集」（PRD §6 导航①）；P51 含个人设置；附录 A 注明工具列为完整期能力面、A8 为「全量工具 ∩ 权限交集」；附录 D 补 `ff_mobile_app`/`ff_bid_roles`；附录 E 细化 W1 的双端、集团开通、治理地基落点。
- v0.3（2026-11-18）——第十六轮（施工文档专项评审）：**①I0 补线索实体与立项事务**（PRD/TECH 定义 lead 为系统主线起点与独立实体，v0.2 的 I0 排了 P03/P04 线索页却无承载表与立项闭环，主线起点断裂）；**②I0 补规则引擎框架+首批规则**（PRD W1 出口判据「规则引擎在 AI 全关状态下正常运行」在 v0.2 无落点）；**③附录 A 补 M0 主 Agent**（PRD §5.7.7 为 M0+9 两级编制）；**④附录 B 补遗 P66–P70**（PRD 有而 v0.2 漏登：Inbox/安全与合规记录〔R88〕/采集三入口）并修正口径注（PRD 官方 62 直达/约 85 全展开、无 P 编号；65 为巧合性吻合，改为显式 build 编号 P01–P70）；P33 采集时点 I7→I8（对齐 PRD W3 采集管道）；**⑤I2 补通知中心与公海表、I5 补商务/审批表、I8 补采集管道**（页面进迭代而表无落点的系统性缺口，总览页数 I0 12→13、I8 5→9）；**⑥表名对齐**（`plan`→`ai_plan`、`eval_gate`→`ai_eval_gate`，ADR-012）；**⑦附录 E 细化 W1 承诺项的实际迭代落点**（「W1→I0」的笼统写法掩盖了合同回款在 I5、跨租户审批在 I7 的真实错位）；**⑧指针修正**：AI_DESIGN §11→§8.4.5（退路链实际位置）；S01 去 Caddy（未登记载体）；kev.serve 措辞「废止」→「降为备选」；**⑨新增 `ff_collection`**。
- v0.2（2026-11-18）——第十五轮同步：按需服务表更正——`sglang` 的启用条件改为**查表结果**（仅当权重架构 vLLM 不支持，如 kev 指针头，〔T111〕），`decision-serve` 标为**已废止且实施时不建**（第十二轮残留，第十四轮已更正载体），新增 **`llama.cpp`（开发机 profile，不进 compose/CI）** 一行并写清其边界（回环 + `--api-key`、预算见 `TECH §1.2quater`〔T114〕、生产配置引用 `kind=dev` 端点即由发布前扫描拒绝〔O72〕）。**原因**：实施计划是设计文档结论的下游，载体定案改了三轮，若施工图不跟，最先写进代码的就会是上一版的错误结论。
- v0.1（2026-11-18）：首版。建立 I0–I9 纵向切片；附录 A/B/C 分别映射 9 Agent、65 页面、27 常驻服务（+按需服务）；所有能力均有首次可用与完整迭代。
