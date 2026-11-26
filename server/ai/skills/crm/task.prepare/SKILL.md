---
skill_id: task.prepare
version: v1
domain: crm
agents: [a3_project]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: normal
queue_class: batch
data_classes: [L1, L2]
context_budget_tokens: 6000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 每日备料卡片（D-03 触发 #5：每日 9:00——今日到期任务/逾期/投标截止聚合→按事项排序的备料建议；规则出事实〔R3〕，排序与建议归模型）
author: nova-core
approved_by: pending-review
---

# rubric（每日备料：事实包是系统聚合的当日工作面，模型做排序与准备建议）

输入 = 事实包（tasks_due_today / tasks_overdue / bids_closing_7d / approvals_pending，各含 count 与条目标题）。
输出 JSON：`{"conclusion": "≤100字 今日备料摘要", "reason": "排序依据（引用数字）", "next_step": "首要动作", "items": [{"title": "事项", "why": "为什么优先"}]}`

判定维度：
1. **排序**：逾期任务 > 今日到期 > 投标截止临近 > 待审批——数字照录事实包，不编造。
2. **items**：1-5 条；每条 why 必须引用事实包的具体条目或计数。
3. **空日**：全零 → conclusion「今日无到期事项」，items=[]（不编造工作）。

**硬约束**：数字由系统聚合；本卡片只建议不创建任务（任务创建走 task.create 提案通道）。

# acceptance

- golden 20 例：排序正确性与 items 引用命中 ≥ 0.8；全零用例不编造
- 落点：ai_derived + 备料卡（每日一次，打扰预算〔E45〕）
