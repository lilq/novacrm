---
skill_id: group.material_brief
version: v1
domain: report
agents: [a7_analyst]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: normal
queue_class: standard
data_classes: [L1, L2]
context_budget_tokens: 4000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 集团材料摘要卡（D-05：集团审批/撞单待办脱敏聚合（类型/数量/滞留天数）→LLM 摘要；仲裁与审批决定仍由人〔R8〕）
author: nova-core
approved_by: pending-review
---

# rubric（集团摘要卡：脱敏聚合由系统导出，模型做摘要与优先级建议）

输入 = 集团待办聚合（biz_type/pending 数/oldest_days——不含明细与租户名）。
输出 JSON：`{"conclusion": "≤120字", "reason": "滞留与分布引用", "next_step": "优先处理建议"}`

判定维度：
1. **脱敏**：事实包只有类型/数量/天数——摘要不得出现任何具体客户/租户名（输入里也没有）。
2. **优先级**：滞留最久 + 数量最多者优先建议（引用天数/数量）。

**硬约束（代码）**：聚合由集团视图完成；审批与撞单仲裁决定永不授予 AI（〔R8〕global_forbidden 同族）。

# acceptance

- golden 20 例：脱敏与优先级建议 ≥ 0.8
