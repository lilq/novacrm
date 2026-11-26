---
skill_id: report.attribution
version: v1
domain: report
agents: [a7_analyst]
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
description: 中标/失标归因聚合（D-05：报告份数聚合由系统统计→LLM 归因解读；PRD §5.3 P2 报表）
author: nova-core
approved_by: pending-review
---

# rubric（归因聚合：统计由代码，归因解读归模型）

输入 = 赢输报告聚合（won_reports/lost_reports 份数 + top_lost_reason_code 最高频失因）。
输出 JSON：`{"conclusion": "≤150字 归因概览", "reason": "引用统计数字", "patterns": ["常见输因模式"], "next_step": "赢单经验固化建议"}`

判定维度：
1. **数字照录**：报告份数引用聚合值（模型不重算）。
2. **模式归纳**：输因按高频码归纳模式；赢单给可复制经验建议。
3. **空聚合**：报告为 0 → 「暂无归因样本」（不编造）。

**硬约束（代码）**：聚合统计由 SQL 完成；单份报告的归因解读已有独立能力（赢输报告起草）。

# acceptance

- golden 20 例：数字照录与模式归纳 ≥ 0.8；空样本不编造
