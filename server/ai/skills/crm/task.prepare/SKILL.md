---
name: task.prepare
description: 每日备料卡片（D-03 触发
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: crm
  max_effect: READ
  tools:
  - crm.task.read
  - crm.activity.read
  route_key: batch
  budgets:
    max_turns: 4
    max_total_tokens: 6000
  output: structured
  eval_threshold:
    golden_pass: 0.8
    redline_pass: 1.0
  approved_by: demo@nova.cn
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
