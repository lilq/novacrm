---
name: customer.segment
description: 客户分群/流失解读（D-05：分层规则打分由代码（流失风险/高价值A/成长期B/维持C）——LLM 不给分数只解释；设计 §5.8 明令）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: crm
  max_effect: READ
  tools:
  - crm.customer.read
  - crm.lead.read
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

# rubric（客户分群：分层是规则打分，模型只解释经营含义）

输入 = 分层结果（各层 count 与样本客户名；规则口径随事实包给出）。
输出 JSON：`{"conclusion": "≤150字 分群概览与经营含义", "reason": "分层规则引用", "next_step": "各层处置建议"}`

判定维度：
1. **不评分**：分群归属由规则算好（照录各层 count）——模型给分数 = 违规。
2. **经营含义**：流失风险层给挽回优先级；高价值层给维护节奏；引用各层客户数。
3. **处置建议**：每层一条可执行动作。

**硬约束（代码）**：分层打分规则 = 代码常量（近90天无跟进+有商机→流失风险；合同额前25%或赢单≥3→A；有效商机≥2→B；其他→C）。

# acceptance

- golden 20 例：分群照录与处置建议 ≥ 0.8
