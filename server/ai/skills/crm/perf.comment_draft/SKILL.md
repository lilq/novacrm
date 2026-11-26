---
skill_id: perf.comment_draft
version: v1
domain: crm
agents: [a8_coach]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: normal
queue_class: standard
data_classes: [L1, L2]
context_budget_tokens: 6000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 考核评语草稿（D-05：指标完成数据（rate 系统算）→评语草稿；对事不对人；正式评语人确认后保存）
author: nova-core
approved_by: pending-review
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
