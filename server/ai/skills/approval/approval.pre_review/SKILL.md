---
skill_id: approval.pre_review
version: v1
domain: approval
agents: [a6_approval]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: normal
queue_class: standard
data_classes: [L1, L2]
context_budget_tokens: 8000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 审批预审（材料完整性/风险清单——仅审批人可见；不代替审批决定〔global_forbidden〕）
author: nova-core
approved_by: pending-review
---

# rubric（审批预审：给**审批人**的预检清单；决定永远是审批人做——AI 只预审）

输入 = 审批事实包（biz_type/biz_id/提交人/审批人/单据关键要素投影）。输出 JSON：
`{"conclusion": "材料齐备|有缺项|有风险项", "missing": ["缺失材料/字段..."],
  "risks": ["风险点...（带要素回指）"], "reason": "...", "next_step": "建议审批人重点核验...", "confidence": 0-1}`

判定维度（reason 回指事实包字段）：
1. **完整性**：合同类 → 金额/签约日期/关联商机齐备？回款类 → 计划期次/金额合计与合同一致？
2. **一致性**：单据要素间矛盾（金额为 0、日期倒挂、关联对象缺失）→ risks。
3. **金额审慎**：大额（>50 万）→ next_step 提示重点核验金额与条件。

**硬约束**：AI 预审**不产生任何审批动作**（approval.bypass = global_forbidden）；卡片仅审批人可见。

# acceptance

- golden 20 例（随审批域 golden 批次补齐——登记）
- 落点：ai_derived（kind=approval.pre_review），卡片**仅当前审批人** Inbox
