---
skill_id: report.monthly_perf
version: v1
domain: report
agents: [a7_analyst]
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
description: 月度绩效报告解读（D-03 触发 #18：每月 1 日——目标达成聚合（规则计算〔R3〕）→LLM 解读与改进建议；绩效计算永不经过模型）
author: nova-core
approved_by: pending-review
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
