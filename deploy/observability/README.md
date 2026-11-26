# 观测栈（I7；OPS §4.3）

## 启动

```bash
cd <仓库根目录>
# .env 需设置 NOVA_GRAFANA_ADMIN_PASSWORD（必填）；可选 NOVA_ALERT_WEBHOOK_URL
docker compose --env-file .env -f deploy/docker-compose.yml --profile observability up -d
```

| 组件 | 地址（仅绑定 127.0.0.1） | 说明 |
|---|---|---|
| Prometheus | http://127.0.0.1:9090 | 抓取 `api:8000/metrics`（15s）；规则求值；TSDB 保留 45 天（30 天可用率需要） |
| Alertmanager | http://127.0.0.1:9093 | 按级别路由（P0 立即）；通知走 webhook |
| Grafana | http://127.0.0.1:3000 | 管理员 `admin` / `NOVA_GRAFANA_ADMIN_PASSWORD`；已置备两个数据源与「NovaCRM 运行总览」 |
| Loki | http://127.0.0.1:3100 | 日志保留 7 天；Promtail 采集 docker json-file 日志 |

> 变量插值读仓库根目录的 `.env`，命令须带 `--env-file .env`。

## 目录

```
prometheus/prometheus.yml        抓取与告警配置
prometheus/rules/nova.yml        【已加载】16 条告警规则（只收录数据源在 v1 已存在并验证过的）
prometheus/rules-pending/        【不加载】其余 26 条：逐条写明缺失的数据源与接入前提
prometheus/tests/                promtool 规则单元测试（不便在真实栈上制造的条件）
alertmanager/alertmanager.yml    路由与 webhook 接收器
grafana/                         数据源 / 仪表盘的文件置备
loki/ alloy/                     日志采集（Grafana Alloy，A-02 替代已 EOL 的 Promtail）与存储配置
alert-sink/sink.py               告警接收桩（仅演练 / 开发：记录每个通知并返回 200）
```

## 指标来源

- **进程内**（`server/infra/metrics.py`，API 容器）：请求量 / 状态码、时延（list / detail / write）、模型池排队等待、首字时延（含排队）。
  重启后归零——比例类计算在 Prometheus 侧用 `rate()`。
- **数据库快照**（`fn_metrics_snapshot()`，SECURITY DEFINER 汇总函数）：Agent 运行 / 失败 / 连续失败 / 自动写入与撤销、
  token 用量、状态截断占比、发件箱存量、规则作业连续失败、记忆存量、隔离文件、止血开关。只返回聚合数；
  应用角色对基表没有任何新增授权。

## 规则校验与测试

```bash
cd deploy/observability/prometheus
docker run --rm -v "$PWD:/work" -w /work --entrypoint promtool prom/prometheus:v2.53.4 check rules rules/nova.yml
docker run --rm -v "$PWD:/work" -w /work --entrypoint promtool prom/prometheus:v2.53.4 test rules tests/nova_rules_test.yml
```

改动规则后：`curl -X POST http://127.0.0.1:9090/-/reload`（或在 `ALERT_DRILL_RECORD.md` 留一次真实触发证据）。

## 已知限制（如实列出）

- 只覆盖 API 进程：worker / scheduler 内的排队与时延没有指标端点（其运行结果体现在 `agent_runs` 账本类指标里）。
- 日志只有容器 ID 标签（`cid`），没有容器名——取名字需要挂 docker 套接字，未做；用 `docker ps --no-trunc` 对照。
- 调用池排队告警只统计 API 进程内的调用；成本按 token 口径近似（本地模型金额成本为 0）。
- otel-collector 未部署（应用侧无 OTel 埋点）；postgres / node exporter 未部署（复制延迟、磁盘、归档失败暂无告警）。
- `alert-sink` 是演练用的接收桩，生产不要部署——把 `NOVA_ALERT_WEBHOOK_URL` 指向运维群机器人 / 短信网关适配器。
