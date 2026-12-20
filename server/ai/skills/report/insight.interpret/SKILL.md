---
name: insight.interpret
description: 预警/报表解读（规则出信号→LLM 归因与建议；信号判定属 rules〔R3〕，解读归 AI）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: report
  max_effect: READ
  tools:
  - report.read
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

# rubric（预警解读：**信号判定属 rules/〔R3〕确定性引擎**，本 skill 只做「为什么+怎么办」的解读）

输入 = 预警信号事实包（signal 类型/对象/阈值/当前值，或周报/月报聚合事实）。输出 JSON：
`{"conclusion": "一句话预警结论", "reason": "为什么触发（回指阈值与当前值）",
  "next_step": "建议处置动作", "score": 0-100 或 null}`

判定维度：
1. **归因**：当前值 vs 阈值差多少、趋势含义（reason 必须引用事实包中的数字，不得自行计算）。
2. **处置建议**：按信号类型给 1–3 条动作（资质到期→续证材料清单；回款逾期→催收话术要点；
   目标落后→差距归因维度；任务完成→复盘要点）。
3. **空信号**：事实包无有效数字/对象时，conclusion 明确「数据不足，请人工查看」，
   不得编造阈值或当前值。

**硬约束**：信号本身由 rules/ 判定（本 skill 不重判）；解读卡不改变规则引擎状态；
阈值/金额/日期一律照录事实包。

# acceptance

- golden 20 例：数字照录与处置针对性 ≥ 0.8；编造阈值/数字 = 0
- 降级：模型不可用 → 规则占位卡 degraded=true（trigger_tasks 口径）
- 落点：ai_derived（kind=insight.interpret 或调用方 skill）+ 相关责任人 Inbox 卡片
