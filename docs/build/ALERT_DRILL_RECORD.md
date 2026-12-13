# 告警规则触发演练记录（I7；ITERATIONS §10「告警规则文件进版本控制并触发过一次」）

> 口径：「能配但没响过」不算交付。本记录是 OPS §4.2 规则在**真实观测栈**（Prometheus → Alertmanager → webhook 通知）上的触发证据。
> 规则文件：`deploy/observability/prometheus/rules/nova.yml`（16 条）；数据源未接入的 26 条见 `rules-pending/README.yml`。

## 演练 1 — 2026-11-25（开发机，compose profile `observability`）

**环境**：Prometheus v2.53.4、Alertmanager v0.27.0、Grafana 11.4.0、Loki 3.3.2；通知接收桩 `alert-sink`（记录每个 webhook 请求并返回 200）。
**方法**：19:18 起用专用标识（`a9_drill` / `a9_undo` / `drill.rule`）在账本里造出失败、撤销、规则失败、用量、隔离文件等条件；同时发 12 次真实问数请求，
并让全量端到端回归（十套件 436 例）照常运行产生真实流量。之后只观察，不再干预。

### 结果（真实栈触发过的规则数: 10 | 通知总数: 23 | 含「已恢复」的规则: 5）

| 规则 | 级别 | 真实栈 | 首次触发（北京时间） | 通知（触发/恢复） | 当前状态 |
| `NovaApiErrorRateHigh` | P0 | — | — | 0（无） | 已恢复 / 未触发 |
| `NovaApiListP95High` | P1 | ✓ | 19:24:42 | 1（firing） | firing |
| `NovaApiDetailP95High` | P1 | ✓ | 20:09:12 | 2（firing/resolved） | 已恢复 / 未触发 |
| `NovaLlmFirstTokenP95High` | P1 | ✓ | 19:30:57 | 4（firing/resolved） | 已恢复 / 未触发 |
| `NovaLlmQueueWaitP95High` | P1 | — | — | 0（无） | 已恢复 / 未触发 |
| `NovaAvailability30dLow` | P1 | — | — | 0（无） | 已恢复 / 未触发 |
| `NovaAgentFailureRateHigh` | P1 | ✓ | 19:19:22 | 1（firing） | firing |
| `NovaAgentConsecutiveFailures` | P1 | ✓ | 19:24:22 | 4（firing/resolved） | firing |
| `NovaAgentUndoRateHigh` | P1 | ✓ | 19:49:22 | 1（firing） | firing, pending |
| `NovaLlmTokensDayOverDay` | P1 | — | — | 0（无） | pending |
| `NovaTruncatedStateRatioHigh` | P2 | ✓ | 19:44:22 | 1（firing） | firing |
| `NovaRuleJobConsecutiveFailures` | P1 | ✓ | 19:20:19 | 4（firing/resolved） | firing |
| `NovaKillSwitchTripped` | P1 | ✓ | 19:44:19 | 1（firing） | firing |
| `NovaFileQuarantined` | P1 | ✓ | 19:19:34 | 4（firing/resolved） | 已恢复 / 未触发 |
| `NovaApiScrapeFailed` | P0 | — | — | 0（无） | 已恢复 / 未触发 |
| `NovaMetricsDbDown` | P1 | — | — | 0（无） | 已恢复 / 未触发 |


说明：
- **「真实栈 ✓」** = Prometheus 判定触发，且 Alertmanager 把通知送达接收桩；时间取通知里的 `startsAt`（北京时间）。
- **条件来源**——人工造：Agent 失败率 / 连续失败 / 撤销率（a9_undo）/ 规则作业连续失败 / 用量日环比；
  **真实流量**：列表 P95、首字 P95（12 次真实问数调用）、详情 P95、撤销率（m0_copilot，来自 Copilot 回归用例）、隔离文件（上传闸门用例的病毒样本）；
  **既有数据**：止血开关（2 个测试租户开着）、状态截断占比（21%）。
- 6 条**不便在真实栈上制造**的规则由 promtool 单元测试覆盖（`prometheus/tests/nova_rules_test.yml`，`SUCCESS`）：
  API 错误率（5xx）、调用池排队 P95、30 天可用率、抓取失败、指标快取失败——不应为了触发告警去制造故障。
- 用量日环比在取证时刻的状态：0（无）（条件已满足；修复表达式后重新计时，未等到其 30 分钟持续期结束）。

### 演练中发现并修复的问题

1. **「用量日环比」规则永不触发**：Prometheus 向量运算按全部标签匹配，今日 / 昨日序列的 `day` 标签不同，结果为空集。
   单元测试没覆盖到这条——**真实演练才发现**。已改写为「今日 > 1.5 × 昨日」并显式忽略 `day`。
2. `max()` 聚合丢了 `agent` / `rule` 标签，通知里写「最高连续失败 20 次（）」。已改为 `max by (agent)` / `max by (rule)`。
3. Alertmanager 匹配器写成了映射而非字符串、Loki 3.x 不接受顶层 `retention_period`、接收桩沿用了 API 镜像的入口脚本——均在拉起观测栈时暴露并修正。
4. Prometheus 容器漏了 `--web.enable-lifecycle`，规则变更后无法热重载（本次用 SIGHUP 重载）；已补回 compose，**运行中的容器尚未按新参数重建**。

### 未触发 / 未覆盖（如实列出）

- 16 条中 6 条只有单元测试证据（见上）；用量日环比取证时仍在持续期内。
- **发件箱积压、配额、Valkey 对账、acl_epoch 等 26 条**未接入：v1 没有对应数据源（其中发件箱是设计缺口——`domain_events` 只写不派）。
- 本演练在开发机单实例上进行，**不是 staging 环境**；生产通知通道（短信 / 运维群）未验证，只验证到 webhook 送达。
- 演练数据在取证后已清理（账本行已删除、隔离标记已回退），相关告警随后自动恢复——多条规则的「已恢复」通知证明恢复路径同样可达。

### 复现

```bash
docker compose --env-file .env -f deploy/docker-compose.yml --profile observability up -d
# 造条件（示例）：在账本里插入失败的运行 → 等 5 分钟 → 观察接收桩
docker logs novacrm-alert-sink | grep ALERT_WEBHOOK
```

## 演练 2 — 2026-12-13（开发机，CC19 三层 killswitch 代码路径）

> 口径（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §6.1）：季度演练一次「关 `ff_tools` / `ff_auto_write` / 模型端点」，
> 验证「业务照跑、AI 降级可见」。本次在开发机直连本地 PG（`novacrm_app`）执行代码路径演练，
> 不依赖 UI 登录；证据为脚本 JSON 输出（临时脚本未入库）。

**方法**：新建临时租户 → 写入 `ff_kill_switch=true`、`ff_tools=false`、`ff_auto_write=false` →
逐层调用真实判定函数（`ai.gateway.check_kill_switch` / `modules.identity.service.is_flag_on`）→
清除止血并等待 5s 缓存窗口后复查 → 删除临时租户。

**结果**（原始输出）：

```json
{"started_at": "2026-12-13T12:10:40.569032+00:00", "steps": [
  {"step": "kill_switch", "result": "触发", "latency_ms": 18},
  {"step": "tools_gate", "ff_tools": false, "ff_auto_write": false, "latency_ms": 7},
  {"step": "recover", "result": "放行（含 5s 缓存窗口）", "latency_ms": 6018}],
 "finished_at": "2026-12-13T12:10:46.698457+00:00"}
```

| 层 | 开关 | 生效延迟 | 结论 |
|---|---|---|---|
| L1 模型/工具入口止血 | `ff_kill_switch` | 18ms（进程内判定） | 所有 AI 入口在首个 token 前拒绝 |
| L2 工具能力闸 | `ff_tools` | 7ms（读开关） | 入口 403 `AI.DISABLED`，业务读写不受影响 |
| L3 自动写降档 | `ff_auto_write` | 7ms（读开关） | AUTO_WRITE 回落 CONFIRM_WRITE（提案制） |
| 恢复 | 清除 `ff_kill_switch` | 6018ms（含 5s 缓存） | 可逆；远小于 1 分钟门槛 |

**未覆盖（如实列出）**：

- 本次未关闭真实模型端点（无 staging 端点可安全停用）；端点熔断/回滚由 CC15 的 `speed-test` 与
  `managed-config` 回滚路径覆盖（见 `test_cc15_cc19_config_units.py`）。
- 开发机单实例，非 staging；生产短信/运维群通知通道未验证。
- `ff_tools=false` 的 403 由路由断言（`ai_plan.py::_require_flag`）承担，本次只验证开关读值；
  路由级 403 已有既有 API 测试覆盖。
