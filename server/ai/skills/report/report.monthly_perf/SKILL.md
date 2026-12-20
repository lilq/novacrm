---
name: report.monthly_perf
description: 月度绩效报告解读（D-03 触发
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: report
  max_effect: READ
  tools:
  - report.read
  - sql.ro_query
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

# rubric（月度绩效解读：达成率/排名由绩效模块算好，模型只解读与建议）

输入 = 月度事实包（成员达成列表 [{name, target, actual, rate}]，rate 由 perf 模块算好；团队合计）。
输出 JSON：`{"conclusion": "≤150字 团队月度绩效解读", "reason": "分布与差距归因（引用数字）", "next_step": "下月改进重点", "members": [{"name": "...", "note": "一句话点评"}]}`

判定维度：
1. **rate 不重算**：达成率/排名引用事实包原值（模型重算 = 硬约束违规）。
2. **members 点评**：≤5 人；差距大（rate<60%）给改进建议，达标（≥100%）给保持建议——对事不对人。
3. **空月**：无目标数据 → 「本月无考核数据」。

**硬约束**：绩效数字归 perf 模块（〔R3〕精确算术）；评语草稿经人确认（考核评语正式版走 CW）。

# acceptance

- golden 20 例：rate 照录与点评针对性 ≥ 0.8；空月不编造
- 落点：ai_derived（kind=report.monthly_perf）+ 管理层卡
