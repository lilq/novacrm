# NovaCRM 部署与运营设计（OPS_DESIGN）

| | |
|---|---|
| 文档版本 | v0.1 |
| 日期 | 2026-11-14 |
| 上游文档 | `PRD.md` v0.18、`TECH_DESIGN.md` v0.1、`AI_DESIGN.md` v0.2 |

---

## 1. 环境与部署拓扑

### 1.1 环境

| 环境 | 用途 | 数据 | 说明 |
|---|---|---|---|
| dev | 开发联调 | 种子数据 | docker-compose 本机 |
| staging | 预发/Eval 真模型回归 | 脱敏种子 | 与 prod 同构，AI 真实调用（限额） |
| prod | 生产 | 真实 | 云服务器（厂商待定，开放问题） |

### 1.2 Docker Compose 服务清单（prod）

| 服务 | 镜像/说明 | 副本 | 端口 |
|---|---|---|---|
| nginx | TLS 终止/静态资源/反代 | 1（+keepalived 预留） | 80/443 |
| api | FastAPI 后端（uvicorn 多 worker） | 2 | 内网 8000 |
| worker | ARQ 异步任务（Agent 运行/采集/通知） | 2 | — |
| scheduler | APScheduler（每日巡检/信号扫描/绩效/配额月结） | 1（单实例锁） | — |
| postgres | PostgreSQL 16 + pgvector | 1（主） | 内网 5432 |
| redis | 会话/队列/预算计数 | 1 | 内网 6379 |
| minio | 附件/标书/工具结果落盘 | 1 | 内网 9000 |
| ollama | qwen2.5:7b + bge-m3（采集/embedding） | 1（GPU 可选） | 内网 11434 |
| otel-collector + grafana/prometheus/loki | 观测栈 | 1 | 内网 |

- 配置全部走 `.env` + 启动注入；密钥不入库不入仓（PRD 合规）。
- 单机起步（8C32G + 可选 GPU），容量到瓶颈时拆分顺序：postgres 独立 → worker 横向 → 多机。

### 1.3 发布与灰度

- 版本：语义化版本 + 镜像 tag；迁移脚本（Alembic）与代码分离、先向后兼容迁移再发代码。
- **灰度按租户白名单**：`sys_feature_flag(tenant_id, flag, enabled)` 控制新功能/新版本路由；PRD §8 可用性要求。
- 回滚：镜像回退 + Alembic downgrade 演练过的迁移；发布窗口：每日凌晨维护窗口外零计划内停机。

---

## 2. 租户生命周期运营（SOP）

### 2.1 自助注册（独立企业）
注册页（手机号+验证码）→ 创建业务租户+租户管理员 → Free 试用 → 首次引导（邀请成员/导入线索/公海规则模板，A9 运营管家驱动）。

### 2.2 集团开通（平台运营 SOP）
1. 创建集团账户（type=2）+ 集团管理员账号；
2. 批量创建子公司租户（模板导入：名称/管理员手机号/套餐）+ 建立关联；
3. 配置集团侧角色人员（集团管理人员/集团审批人）+ **管辖范围**（sys_group_member_scope）；
4. 各租户套餐开通（§3）、AI 配额初始化；
5. 交付验收：跨租户审批链测试 + 集团视图测试。

### 2.3 套餐变更 / 注销
- 变更：运营后台调整 `tenant_plan`，即时生效；席位/存储/AI 配额按新套餐（用量不回退）。
- 注销（PRD 5.0.1）：状态置「注销封存」→ 不可登录/不占席位/退出检索 → **数据与审计永久保留**；集团账户注销需运营确认级联处置清单。

---

## 3. 计费与 AI 配额

### 3.1 套餐模型

```sql
plan(id, code, name, price_monthly, price_yearly)
plan_feature(plan_id, feature_key, enabled)          -- 功能开关（nl_qa/target/tender_pkg/…）
plan_quota(plan_id, quota_key, limit_value)          -- users/storage_gb/lead_sources/…
tenant_plan(tenant_id, plan_id, effective_from, billing_mode)  -- billing_mode: 集团统一付款|子公司独立
agent_quota(tenant_id, period, token_limit, token_used, status)  -- AI 月度池（TECH §6）
```

一期人工开通：线下对公转账 → 运营后台确认开通（发票对集团或子公司，PRD 4.1）；在线支付 P2。

### 3.2 AI 配额折算（统一计费单位：折算 token）

| 模型档位 | 折算系数 | 说明 |
|---|---|---|
| 本地 Ollama（qwen2.5/bge-m3） | 0.2 | 鼓励低成本路径 |
| deepseek-chat / glm-flash（快档） | 1.0 | 基准 |
| GLM 旗舰档 / 长文档档 | 3.0 | 标书/报告 |
| 深度调研（A4，多步子任务） | 5.0 + 步数上限 | 实验期单独计量 |

- 计量点：LLM 网关逐调用写 `llm_calls`（tokens×系数），日结聚合进 `agent_quota.token_used`。
- **检查点三道**：①任务下发前（M0）②LLM 网关调用前③AUTO_WRITE 执行前；超限 → PRD 4.2 策略（数据功能不受影响；80%/100% 站内通知管理员）。
- 集团账户只读汇总各子公司用量；集团统一付款时由运营分配各租户额度。

---

## 4. 监控与告警

### 4.1 指标分层

| 层 | 指标 | 来源 |
|---|---|---|
| 基础设施 | CPU/内存/磁盘/PG 连接与慢查询/Redis 内存 | node_exporter |
| API | P95 延迟（列表<500ms/详情<800ms）、错误率、WS 在线数 | OTel + nginx |
| 异步 | ARQ 队列堆积、任务时长、失败率 | worker 上报 |
| AI（PRD §10） | 自动化率/人工介入率/卡片采纳率/打回率/grounding 拦截率/各模型降级率/每租户成本 | agent_runs + llm_calls 聚合 |
| 业务 | 租户日活、卡片生成量、审批平均时长、配额水位 | 业务表聚合 |

### 4.2 告警规则（初始阈值，运行期校准）

| 规则 | 级别 | 路由 |
|---|---|---|
| API 错误率 > 5%（5min） | P0 | 短信/电话（一期站内+运维群） |
| Agent 任务失败率 > 5% / 单 Agent 连续失败 ≥ 5 | P1 | 站内 + 运维群 |
| 成本日环比 +50% / 单租户异常用量 | P1 | 站内 + 运营 |
| 配额 80% / 100% | P2 | 租户管理员站内信 |
| PG 主备延迟 / 磁盘 > 80% | P1 | 运维群 |
| Eval nightly 回归通过率 < 95% | P1 | AI 工程师 |

### 4.3 观测栈

OTel（trace_id 贯穿 M0→子 Agent→Gateway→L1→LLM 网关）→ Prometheus（指标）+ Loki（日志）+ Grafana 仪表盘（运营/租户/AI 三视图）；`agent_runs` 支持按 run 回放工具调用序列。

---

## 5. 备份与恢复

| 对象 | 策略 | 保留 |
|---|---|---|
| PostgreSQL | 每日全量（pg_basebackup）+ WAL 归档（连续） | 全量 30 天 / WAL 7 天；**封存租户数据随库保留（不清理）** |
| MinIO | 版本化 + 跨桶异机同步（每日） | 90 天 |
| 配置/密钥 | .env 加密托管（密码管理器 + 离线备份） | 长期 |
| 恢复演练 | 每季度一次 PITR 演练（恢复到临时实例 + 对账脚本） | 记录归档 |

轨迹数据例外：`crm_location_track` 按 PRD 5.5 保留 90 天，到期自动清理作业（scheduler）。

---

## 6. 安全运营

- TLS 证书自动续期（acme）；内网服务不暴露公网（仅 nginx 入口）。
- 密钥清单与轮换周期（DB/Redis/MinIO/LLM key/JWT 签名），LLM key 按模型分账户便于计量与封禁。
- 审计导出：管理员界面按人/时间/对象导出（CSV，必审计）；等保/个保法条目对照清单（PRD §8）随版本评审。
- 越权测试用例纳入 CI（跨租户访问/改写他租户对象必须 403/404）。

---

## 7. SLO 与支持

- 可用性目标 99.5%（PRD §8）；故障分级 P0（全端不可用，30min 响应）/P1（核心功能降级，2h）/P2（4h）。
- 支持路径：租户管理员 → 平台运营（站内/工单）→ 工程值班；常见故障运行手册（Redis 失联降级、Ollama 不可用采集降级、LLM 全挂挂起补跑、队列堆积扩容）随版本维护。

---

## 8. 开放问题

| # | 问题 |
|---|---|
| 1 | 云厂商与账号（含 GPU 实例决策） |
| 2 | 在线支付/发票自动化（P2） |
| 3 | 短信服务商（注册验证码 + R2 告警短信） |
| 4 | 邮件渠道 R1 的发信域名与送达率预热 |
