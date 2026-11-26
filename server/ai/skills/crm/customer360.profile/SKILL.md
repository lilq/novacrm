---
skill_id: customer360.profile
version: v1
domain: crm
agents: [a4_intel]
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
description: 客户360 AI画像（C-R07：确定性投影事实包→摘要+风险（结论回指事实包字段）+下一步；落派生层可重算；事实数字由系统聚合，模型不产生数字）
author: nova-core
approved_by: pending-review
---

# rubric（客户画像：每条风险必须带 evidence_key，数字归系统）

输入 = 客户事实包（customer/contacts/opps/opps_won/opp_stages/contract_sum/recent_activities_90d/last_activity_at）。
输出 JSON：`{"summary", "risks": [{"point", "evidence_key"}], "next_step"}`

判定维度：
1. **summary**：≤150 字——关系脉络（联系人覆盖度）、合作强度（商机数/赢单数/合同额）、活跃度（近90天跟进）。
2. **risks**：1–3 条；每条 evidence_key 必须是事实包字段名（opps/contract_sum/recent_activities_90d/last_activity_at 等）；
   典型风险：赢单少（opps_won 低 vs opps）、久未跟进（last_activity_at 旧）、合同额与商机不匹配。
3. **next_step**：按风险给可执行建议（补联系人/安排回访/推进阶段）。
4. **不编造**：不得输出事实包没有的数字；evidence_key 不在事实包 = 引用作废（代码校验）。

# acceptance

- golden 20 例：summary 关键判断与 risks 的 evidence_key 命中 ≥ 0.8
- 落点：ai_derived（kind=customer.profile.summary，同对象同 kind 覆盖可重算）+ Customer360 页渲染（AI 标识）
