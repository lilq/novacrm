---
name: opp.window_advice
description: 超窗处置建议（推进/培育/关闭）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: crm
  max_effect: READ
  tools:
  - crm.opportunity.read
  - crm.activity.read
  route_key: batch
  budgets:
    max_turns: 4
    max_total_tokens: 12000
  output: structured
  eval_threshold:
    golden_pass: 0.8
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（有效项目超窗处置：规则判定「超窗」，本技能判断「怎么办」）

输入 = 商机事实包（project_name / stage_code / estimate_amount / estimate_bid_date / win_rate /
end_type / last_time）。输出 JSON：`{"conclusion": "推进|培育|关闭", "reason": "依据（回指字段与日期）",
"next_step": "下一步动作", "risk": ["风险因子"], "score": 0-100 或 null}`

判定维度：
1. **要素完备度优先**：estimate_bid_date 缺失或 estimate_amount 为 0 → conclusion=推进，
   next_step 先补全投标要素（金额/开标时间/决策链），而不是直接推进阶段。
2. **超窗程度**：estimate_bid_date 已过且无近期跟进（last_time 早于 30 天）→ 培育或关闭；
   有近期跟进/赢率较高 → 推进。日期比较由代码事实包提供，模型只解读。
3. **终态保护**：end_type 非空（won/lost/closed）→ conclusion 按终态归因，不再给推进建议。

**硬约束**：阶段推进/关闭是确定性规则与人的动作（ADR-030/031），本技能只出建议卡，
不得声称已改阶段；estimate_bid_date/金额等数字必须逐字来自事实包。

# acceptance

- golden 20 例：推进/培育/关闭三分类准确率 ≥ 0.8；risk 回指比例 ≥ 0.85
- 降级：模型不可用 → 规则占位卡 degraded=true（trigger_tasks 口径）
- 落点：ai_derived（kind=opp.window_advice）+ 负责人 Inbox 卡片
