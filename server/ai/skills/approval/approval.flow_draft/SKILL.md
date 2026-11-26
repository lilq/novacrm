---
skill_id: approval.flow_draft
version: v1
domain: approval
agents: [a6_approval]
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
description: 审批流自然语言配置草案（D-05：现有流结构参考→NL 诉求→节点/条件草案；草案校验由代码，生效=管理员确认（config.write CW））
author: nova-core
approved_by: pending-review
---

# rubric（审批流草案：生成草案不生效——生效前过校验与双人确认）

输入 = 同单据类型的现有流结构 + 配置诉求（自然语言）。输出 JSON：
`{"flow_name", "nodes": [{"name", "approver", "condition"}], "notes"}`

判定维度：
1. **诉求逐条落节点**：NL 里的每级审批要求 → 一个节点（name/approver/condition 三字段齐）。
2. **风格一致**：与现有流的节点命名/审批人类型风格对齐（参考事实包）。
3. **代码校验**：草案节点 ≥1、每节点审批人/名称非空（校验问题清单随草案返回给人）。

**硬约束（代码）**：草案不落库——生效走 PUT /approvals/flows/{biz_type} 由管理员确认；绕审批链（approval.bypass）属 global_forbidden。

# acceptance

- golden 20 例：诉求要点落节点与三字段齐全 ≥ 0.8
- 降级：LLM 不可用 → 503 显式（草案不生成）
