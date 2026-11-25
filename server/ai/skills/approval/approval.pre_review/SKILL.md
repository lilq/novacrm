---
skill_id: approval.pre_review
version: v1
domain: approval
agents: [a6_approval]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: observe   # 准备态：rubric/golden 复核签字后人工改 normal（G1-3 生效）
queue_class: standard
data_classes: [L1, L2]
context_budget_tokens: 12000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 审批预审（材料完整性/先例/风险清单——仅审批人可见）
author: nova-core
approved_by: pending-review
---

# rubric（评分/判定规则——**人工填写**，这是判断由谁下的契约）

<!-- 按 §5.0 判定准则：需要读懂内容才能得出的结论由模型给；能用确定性规则表达且 AI 不可用时
     也必须成立的动作由规则做。此处写 rubric：输入 → 判断维度 → 输出 schema → 置信与拒答条件 -->

## acceptance（验收口径）

- 字段/结论准确率 ≥ 0.8（golden 全集）
- 拒答条件：<在此写何时拒答>
- 降级路径：模型不可用 → <规则占位卡，degraded=true 显式标记>

## 落点

- 产出落点：<派生层（ai_derived）/ 卡片 / Plan 提案>
- 反馈回流：ai_feedback 采纳/推翻按周回流本 golden
