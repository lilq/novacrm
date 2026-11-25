# NovaCRM E2E 接口测试套件（ tools/e2e ）

针对运行中的全栈（docker compose 全套 + nginx :80）做黑盒接口回归。
依赖：server/.venv 里的 httpx（websockets 用于 WS 用例）。

## 运行

```bash
cd server && source .venv/bin/activate
python ../tools/e2e/e2e_test.py        # 主链路（注册/线索/立项/跟进/任务/规则/止血/WS）30 例
python ../tools/e2e/pool_e2e_test.py   # 公海（flag 门控/自动回收/领取/冷却/R13 豁免）14 例
python ../tools/e2e/notify_e2e_test.py # 通知中心 + WS 实时推送 + 商机阶段校验 9 例
python ../tools/e2e/brief_e2e_test.py  # 每日简报四类聚合 + 一键记录 10 例
python ../tools/e2e/gate_e2e_test.py   # 商机阶段准入闸门 + 分析报告归档终态闸 13 例
python ../tools/e2e/kb_e2e_test.py     # 知识库 36 例：检索/拒答/隔离 + 批次2（待审 maker-checker/
                                       # 版本 supersede/失效/obj_principals 越权/缓存/429 上限/反馈）
python ../tools/e2e/copilot_e2e_test.py # I4 Copilot 24 例：ff_tools 门控/提案→确认→落库/幂等重放/
                                        # 越权 403 不重试/止血 503/agent_runs.tool_calls 可回放/clarify 不瞎猜
python ../tools/e2e/i5_e2e_test.py     # I5 35 例：GATE-2 机检（开 AUTO_WRITE/配 L1 双口径 + 留痕审计）/
                                       # overlay 六键/审批链/Plan 单轨 maker-checker/auto_applied 撤销/导入
python ../tools/e2e/i6_e2e_test.py     # I6 62 例：上传闸门 0 通过（伪装/zip-bomb/PDF-JS/超限）+ permissive
                                       # pending 口径/投标全链〔T22〕〔R22〕/报价审定制〔T54〕+〔R15〕/
                                       # 〔R43〕资质过滤/60-30 预警/local_only 云调用=0/语音挂起不外发/
                                       # 招标抽取五要素+citations（ff_asr 门控 + file_id 字符串契约）
python ../tools/e2e/i7_e2e_test.py     # I7 205 例：RLS（跨租户读写=0/上下文缺失返回空/BYPASSRLS 不在应用角色）
                                       # /集团域（开通-邀请-加入/安全视图/撞单查重与裁决/管辖默认空/审计逐次留痕）
                                       # /集团目标分解/集团审批（只读投影+裁决校验+越权回归）/审批组策略
                                       # （指定人员、部门负责人节点解析）/记忆（校验 a–g/激活门/多锚点全部可读/
                                       # user scope 数据库层隔离/TTL/MM45）/客户合并/轨迹（50m 精度/分区维护）/
                                       # 目标树 Σ下级≥上级/考核/报表/AI 问数安全层/集团 AI 治理只汇总
```

全套共 **438 例**（30+14+9+10+13+36+24+35+62+205）。

所有套件使用 `e2e_common.RetryingClient`：仅对入口粗筛 429（COMMON.RATE_LIMITED）
指数退避 ≤3 次（TOOLS §4 契约）；业务级 429（如 KB.RATE_LIMIT 检索上限）不重试，交给断言。

## 说明

- 每个脚本自建独立租户（register），结束后可按租户名清理（见仓内 DB 清理口径：名称含 E2E 的测试租户）
- 会临时开关租户级 feature flag（ff_kill_switch / ff_pool_rules / ff_daily_brief / ff_bid / ff_asr / ff_local_only），结束后复位
- brief 套件会临时将测试租户置 status=4（跳过 scheduler 规则轮次避免竞态），结束恢复
- gate 套件依赖阶段闸门与 crm_win_loss_report；I6 起「投标中」为 system_driven（ADR-030/039）——
  gate/notify 套件的进投标中用例已适配为投标申请受理路径（人工拖入返回 422 属预期行为）
- LLM 相关正向链路（AI 录入解析 / 招标抽取五要素）需本地 llama-server（172.30.0.1:8088）在线；
  离线时断言降级路径（503 LLM.UNAVAILABLE / human_review 兜底）
- 招标解析/语音转写/OCR 在 file-worker 容器执行（file_broker 队列）——需 `--profile docs` 拉起
  file-worker；ClamAV 同步闸需 clamav 容器（dev 未配置 → pending permissive 口径）
