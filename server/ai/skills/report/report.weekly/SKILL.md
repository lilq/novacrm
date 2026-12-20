---
name: report.weekly
description: 经营周报（D-03 触发
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: report
  max_effect: READ
  tools:
  - report.read
  route_key: batch
  budgets:
    max_turns: 4
    max_total_tokens: 6000
  output: structured
  eval_threshold:
    golden_pass: 0.8
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（经营周报：指标是系统聚合的周度事实，模型做归因与提示）

输入 = 周度事实包（leads_new / opps_new / opps_won / contracts_new / receivable_sum / activities，本周值与上周值）。
输出 JSON：`{"conclusion": "≤150字 本周经营摘要", "reason": "关键变化归因（引用数字与环比）", "next_step": "下周关注点", "highlights": ["亮点/风险"]}`

判定维度：
1. **数字照录**：本周值与环比全部来自事实包——不得自行计算新指标（环比已由代码给出）。
2. **归因**：变化 ±30% 以上的指标必须给出归因假设（引用事实包字段名）。
3. **空周**：全零 → 「本周无新增业务动作」（不编造）。

**硬约束**：周报只读推送管理层（权限范围内）；不自动写任何业务数据。

# acceptance

- golden 20 例：数字照录与环比归因命中 ≥ 0.8；空周用例不编造
- 落点：ai_derived（kind=report.weekly）+ 管理层 Inbox 卡（每周一 8:00，打扰预算）
