---
skill_id: insight.interpret
version: v1
domain: report
agents: [a7_analyst]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: observe   # 准备态：rubric/golden 复核签字后人工改 normal（G1-3 生效）
queue_class: batch
data_classes: [L1, L2]
context_budget_tokens: 12000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 预警/报表解读（规则出信号→LLM 归因与建议；信号判定属 rules〔R3〕，解读归 AI）
author: nova-core
approved_by: pending-review
---

# rubric（预警解读：**信号判定属 rules/〔R3〕确定性引擎**，本 skill 只做「为什么+怎么办」的解读）

输入 = 预警信号事实包（signal 类型/对象/阈值/当前值）。输出 JSON：
`{"conclusion": "一句话预警结论", "reason": "为什么触发（回指阈值与当前值）",
  "next_step": "建议处置动作", "confidence": 0-1}`

判定维度：
1. **归因**：当前值 vs 阈值差多少、趋势含义（reason 必须引用数字）。
2. **处置建议**：按信号类型给 1–3 条动作（资质到期→续证材料清单；回款逾期→催收话术要点；
   目标落后→差距归因维度）。

**硬约束**：信号本身由 rules/ 判定（本 skill 不重判）；解读卡不改变规则引擎状态。

<!-- 按 §5.0 判定准则：需要读懂内容才能得出的结论由模型给；能用确定性规则表达且 AI 不可用时
     也必须成立的动作由规则做。此处写 rubric：输入 → 判断维度 → 输出 schema → 置信与拒答条件 -->

## acceptance（验收口径）

- 字段/结论准确率 ≥ 0.8（golden 全集）
- 拒答条件：<在此写何时拒答>
- 降级路径：模型不可用 → <规则占位卡，degraded=true 显式标记>

## 落点

- 产出落点：<派生层（ai_derived）/ 卡片 / Plan 提案>
- 反馈回流：ai_feedback 采纳/推翻按周回流本 golden
