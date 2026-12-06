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

输入 = 审批事实包（biz_type/biz_id/提交人/审批人 + document 单据关键要素投影 + 可选先例 RAG）。
输出 JSON：`{"conclusion": "材料齐备|有缺项|有风险项", "reason": "判断依据（回指 document 字段）",
"missing": ["缺失材料/字段..."], "risks": ["风险点...（带要素回指）"],
"next_step": "建议审批人重点核验...", "score": 0-100 或 null}`

判定维度（reason/missing/risks 必须回指 document 字段）：
1. **完整性**：合同类 → name/money/sign_date/opp_id/customer_id 是否齐备，money 是否 >0；
   回款类 → receivables_money/contract_id/return_time 是否齐备，合同金额是否覆盖回款额；
   目标类 → period/dimension/amount/owner 是否齐备。
2. **一致性**：金额为 0、日期倒挂（start_time > end_time）、回款额 > 合同额、关联对象缺失
   → risks；document 缺字段 → missing。
3. **金额审慎**：合同/回款金额 >50 万 → next_step 提示重点核验金额、付款条件与回款计划；
   提交人/审批人信息缺失 → 提示核验身份与授权范围。

**硬约束**：AI 预审**不产生任何审批动作**（approval.bypass = global_forbidden）；
金额/日期一律照录 document，不重算、不编造；卡片仅当前审批人可见。

# acceptance

- golden 20 例：齐备/缺项/风险三分类准确率 ≥ 0.8；missing/risks 回指 document ≥ 0.85
- 降级：模型不可用 → 规则占位卡 degraded=true（trigger_tasks 口径）
- 落点：ai_derived（kind=approval.pre_review），卡片**仅当前审批人** Inbox
