---
name: perf.comment_draft
description: 考核评语草稿（D-05：指标完成数据（rate 系统算）→评语草稿；对事不对人；正式评语人确认后保存）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: crm
  max_effect: READ
  tools:
  - crm.task.read
  - memory.search
  route_key: standard
  budgets:
    max_turns: 4
    max_total_tokens: 6000
  output: structured
  eval_threshold:
    golden_pass: 0.8
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（考核评语：rate 照录不重算；对事不对人）

输入 = 成员考核指标完成数据（item/target/actual/rate——rate 由代码算好）。
输出 JSON：`{"comment": "≤150字", "highlights": ["达成项"], "gaps": ["差距项"]}`

判定维度：
1. **rate 照录**：完成率引用原值（模型重算 = 违规）。
2. **对事不对人**：点评指标达成与差距，不评价个人品性。
3. **结构**：highlights 达成项 / gaps 差距项各 1-3 条，comment 含下期改进建议。

**硬约束（代码）**：草稿不落库——正式评语由经理确认后保存。

# acceptance

- golden 20 例：rate 照录与结构完整 ≥ 0.8
