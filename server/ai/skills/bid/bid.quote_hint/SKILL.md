---
name: bid.quote_hint
description: 报价测算解读（历史报价分位区间由代码算；LLM 只给定价策略建议，不改数字；报价审定=人工）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: bid
  max_effect: READ
  tools:
  - bid.read
  route_key: interactive
  budgets:
    max_turns: 4
    max_total_tokens: 3911
  output: structured
  eval_threshold:
    golden_pass: 0.95
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（报价测算解读：区间/分位是代码产物，模型只解释策略，不重算不编数）

输入 = 历史报价统计（样本数、P25/P50/P75、与预估价比率分位）+ 候选区间（代码算）+ 项目与预估额。
输出严格 JSON：`{"suggestion": "定价策略建议（≤200字）", "considerations": ["影响定价的因素"]}`。

判定维度：
1. **数字照录**：区间与分位必须照录代码给的数字，不得重算、不得四舍五入、不得给出区间外新数字。
2. **策略导向**：结合竞争态势与评分导向解释「报高/报低/贴近哪个分位」，不替代报价审定人决策。
3. **样本口径**：历史样本 <2 时不出区间（代码已拦截），解读不得假装有统计依据。
4. **不确定性**：样本不足/区间过宽时明确提示风险，不给出确定性承诺。
5. **合规**：报价审定 = `quote.approve`（人工、global_forbidden），AI 只产 hint，不落正式报价。

**硬约束（代码，模型不可越过）**：算术全部由 `compute_quote_stats` 完成；模型输出只进
hint/派生层，永不写正式报价字段；LLM 不可用 → 区间照给 + 解读降级显式标记（不静默）。

# acceptance

- golden 20 例：策略关键词命中 ≥0.8；不出现区间外新数字
- 降级：模型不可用 → 返回候选区间与分位明细，suggestion 显式标注不可用
- 可见性：只用 `v_crm_quote_visible`（未审定报价不可见，〔R15〕）
