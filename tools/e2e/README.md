# NovaCRM E2E 接口测试套件（ tools/e2e ）

针对运行中的全栈（docker compose 全套 + nginx :80）做黑盒接口回归。
依赖：server/.venv 里的 httpx（websockets 用于 WS 用例）。

## 运行

```bash
cd server && source .venv/bin/activate
python ../tools/e2e/e2e_test.py        # 主链路（注册/线索/立项/跟进/任务/规则/止血/WS）
python ../tools/e2e/pool_e2e_test.py   # 公海（flag 门控/自动回收/领取/冷却/R13 豁免）
python ../tools/e2e/notify_e2e_test.py # 通知中心 + WS 实时推送 + 商机阶段校验
python ../tools/e2e/brief_e2e_test.py  # 每日简报四类聚合 + 一键记录
python ../tools/e2e/gate_e2e_test.py   # 商机阶段准入闸门 + 分析报告归档终态闸
```

## 说明

- 每个脚本自建独立租户（register），结束后可按租户名清理（见仓内 DB 清理口径：名称含 E2E 的测试租户）
- 会临时开关租户级 feature flag（ff_kill_switch / ff_pool_rules / ff_daily_brief），结束后复位
- brief 套件会临时将测试租户置 status=4（跳过 scheduler 规则轮次避免竞态），结束恢复
- gate 套件依赖阶段闸门与 crm_win_loss_report（I2 批次三/四交付）
- LLM 相关正向链路（AI 录入解析）需本地 llama-server（172.30.0.1:8088）在线；离线时断言降级路径（503 LLM.UNAVAILABLE）
