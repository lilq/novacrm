---
name: opp.evaluate
description: 商机评估（动作/阶段建议/风险因子/缺失联系人——判断归模型，落派生层）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: crm
  max_effect: READ
  tools:
  - crm.opportunity.read
  route_key: standard
  budgets:
    max_turns: 4
    max_total_tokens: 8000
  output: structured
  eval_threshold:
    golden_pass: 0.8
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（商机评估：判断由模型下；阶段**联动**属规则、**建议**归 AI）

输入 = 商机事实包（project_name / stage_code / estimate_amount / owner_user_id）。输出 JSON：
`{"conclusion": "健康|需关注|风险", "reason": "...", "next_step": "建议的下一步动作",
  "stage_suggest": "建议阶段（仅建议；推进由人确认）", "risk": ["风险因子..."], "confidence": 0-1}`

判定维度（reason 里必须带证据回指）：
1. **阶段与要素匹配**：opened/已开标 但 estimate_amount 缺失 → risk 加「开标在即金额未定」；
   bidding/投标中 但 estimate_bid_date 缺 → risk 加「投标时间未定」。
2. **停滞风险**：stage_code 长期停留在 valid（无开标时间）→ next_step=推进投标或评估培育。
3. **建议阶段**：按要素完备度建议下一阶段（stage_suggest 只是建议，阶段推进走 ADR-030 闸门由人/系统驱动）。

**硬约束（规则）**：stage_code 属终态（won/lost/closed）→ conclusion=已终态，只做归因提示不做推进建议。

# acceptance

- golden 20 例：三分类准确率 ≥ 0.8；risk 因子回指比例 ≥ 0.85
- 落点：ai_derived（kind=opp.evaluate），卡片进负责人 Inbox
