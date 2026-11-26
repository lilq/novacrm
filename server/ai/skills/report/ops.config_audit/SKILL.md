---
skill_id: ops.config_audit
version: v1
domain: report
agents: [a9_ops]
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
description: 配置审计（D-02 A9：租户配置快照（flags/公海规则/审批流/撤销窗口）→规则检测+LLM 风险提示；AI 只读审计，改配置走 config.write Plan 由人确认）
author: nova-core
approved_by: pending-review
---

# rubric（配置审计：快照由系统导出，模型做风险提示——改什么由人决定）

输入 = 配置快照（flags 开关清单 / 公海规则 / 审批流节点数 / 撤销窗口 / 最近配置变更次数）+ 规则检测结果（代码预检：如「AI 开关全开但无审批流」「撤销窗口=最短 24h 且自动写开启」）。
输出 JSON：`{"conclusion": "≤120字 配置健康摘要", "reason": "引用预检项", "risks": [{"point": "...", "item": "命中的预检名"}], "suggestion": "整改建议"}`

判定维度：
1. **risks 照录预检**：代码预检命中的项逐条提示（模型不发明新检测）；未命中 → risks=[]。
2. **风险分级语气**：涉及权限/自动写的配置从严表述；一般配置从宽。
3. **整改建议**：每条 risk 给「谁来改」（管理员/平台）与「怎么改」（走 config.write Plan）。

**硬约束（代码）**：本 skill 只读——配置变更一律 config.write Plan（人确认）；审计结论不做任何自动处置。

# acceptance

- golden 20 例：预检项照录与整改建议命中 ≥ 0.8
- 落点：ai_derived（kind=ops.config_audit）+ 管理员卡（按需触发）
