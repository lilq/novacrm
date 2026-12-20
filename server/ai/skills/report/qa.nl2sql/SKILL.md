---
name: qa.nl2sql
description: AI 问数 SMQ 语义化（模型只出语义查询 SMQ，SQL 由确定性编译器生成——C-R06；SMQ 失败回退直出 SQL 降级不静默）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: report
  max_effect: READ
  tools:
  - sql.ro_query
  route_key: interactive
  budgets:
    max_turns: 4
    max_total_tokens: 6000
  output: structured
  eval_threshold:
    golden_pass: 0.8
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（问数 SMQ 化：模型做语义理解，代码做算术与安全）

输入 = 用户问题 + 视图列口径（schema_text()）。输出 SMQ JSON：
`{"view", "metrics", "group_by", "filters", "time_range", "order_by", "limit"}`

判定维度（语义映射，不产 SQL）：
1. **选视图**：问题主对象定 view——商机/项目 → v_nl_opportunity；线索 → v_nl_lead；客户 → v_nl_customer；
   合同 → v_nl_contract；回款 → v_nl_receivable；报价 → v_crm_quote_visible；任务 → v_nl_task。
2. **指标**：问「多少个/几家」→ metrics=["count"]；问「总额/合计」→ metrics=["sum:金额列"]；
   问「平均」→ metrics=["avg:列"]；问明细列表 → metrics 留空 + group_by 留空。
3. **分组**：问「按 X 分布/各 X」→ group_by=[X 列]；排序 = 指标或分组列。
4. **过滤/时间窗**：问题中的条件 → filters（=,in,like）；「今年/某时间段」→ time_range。
5. **无法映射**（权限/删除/敏感/口径不明）→ 输出 view 为空串（编译失败 → 数据不足路径，不编数）。

**硬约束（代码，模型不可越过）**：列名必须在视图已知列内（编译白名单拒）；limit ≤ 1000；
金额/比率聚合算子由编译器按列口径定（sum:/avg:/count）；编译产物必经 guard.validate_and_rewrite；
EXPLAIN 预检超阈值拒执行转内置报表。

# acceptance

- golden 20 例：view 命中与关键列（metrics/group_by/filters）准确率 ≥ 0.8
- 编译与安全：SMQ 编译产物 100% 过 guard（双保险〔D29〕）；越权与注入 = 0
- 降级：SMQ 失败回退直出 SQL 老路径，note 显式标记「SMQ 回退」（不静默）
- 审计三件齐：SMQ 原文 + 编译/改写 SQL + guard 判定同存 sys_audit_log
