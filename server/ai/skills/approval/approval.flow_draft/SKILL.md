---
name: approval.flow_draft
description: 审批流自然语言配置草案（D-05：现有流结构参考→NL 诉求→节点/条件草案；草案校验由代码，生效=管理员确认（config.write
  CW））
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: approval
  max_effect: READ
  tools:
  - approval.read
  route_key: standard
  budgets:
    max_turns: 4
    max_total_tokens: 6000
  output: structured
  eval_threshold:
    golden_pass: 0.8
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（审批流草案：生成草案不生效——生效前过校验与双人确认）

输入 = 同单据类型的现有流结构 + 配置诉求（自然语言）。输出 JSON：
`{"flow_name", "nodes": [{"name", "approver", "condition"}], "notes"}`

判定维度：
1. **诉求逐条落节点**：NL 里的每级审批要求 → 一个节点（name/approver/condition 三字段齐）。
2. **风格一致**：与现有流的节点命名/审批人类型风格对齐（参考事实包）。
3. **代码校验**：草案节点 ≥1、每节点审批人/名称非空（校验问题清单随草案返回给人）。

**硬约束（代码）**：草案不落库——生效走 PUT /approvals/flows/{biz_type} 由管理员确认；绕审批链（approval.bypass）属 global_forbidden。

# acceptance

- golden 20 例：诉求要点落节点与三字段齐全 ≥ 0.8
- 降级：LLM 不可用 → 503 显式（草案不生成）
