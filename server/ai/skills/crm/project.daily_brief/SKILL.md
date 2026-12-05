---
skill_id: project.daily_brief
version: v1
domain: crm
agents: [a3_project]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: normal
queue_class: interactive
data_classes: [L1, L2]
context_budget_tokens: 3000
acceptance:
  golden_min: 20
  order_match_min: 0.8
description: 今日工作摘要（任务逾期/今日到期/待审批/AI 卡片聚合 → 优先级排序与理由；只读，不写业务）
author: nova-core
approved_by: pending-review
---

# rubric（今日工作摘要：只基于聚合数字排序并解释，不新增事项、不编造数量）

输入 = 用户今日工作聚合：`{kind, count}`（task_due 逾期任务 / task_today 今日到期 /
approval_pending 待审批 / ai_cards 近 3 日 AI 建议卡）。输出严格 JSON：
`{"summary": "2-3 句", "order": ["kind"], "reason": "排序理由（引用数字）"}`。

判定维度：
1. **排序口径（确定性优先级）**：逾期任务 > 今日到期 > 待审批 > AI 卡片；同类按数量降序。
2. **数字照录**：reason 中引用的数量必须与输入一致，不得编造或合并未出现的类别。
3. **空态**：所有 count 为 0 时 summary 明确「今日无待处理事项」，order 为空。
4. **只读边界**：摘要不创建/修改任务，不替用户做决定；行动仍由用户在卡片/任务页执行。
5. **简洁**：summary 2-3 句，不复述全部原始数字列表。

**硬约束（代码，模型不可越过）**：聚合查询由代码做且只读；LLM 不可用 → 确定性摘要降级
（degraded=true，引用真实计数）；不写任何业务对象。

# acceptance

- golden 20 例：order 与确定性优先级一致 ≥0.8；reason 数字与输入一致
- 空态：全 0 → 「今日无待处理事项」
- 降级：模型不可用 → 确定性摘要（不静默、不空返回）
