---
skill_id: semantic.diff
version: v1
domain: bid
agents: [a5_bid]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: normal
queue_class: standard
data_classes: [L1, L2]
context_budget_tokens: 6000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 标书版本语义差异（C-R07：difflib 结构化 diff（确定性——差异召回基线算法）+ LLM 影响归纳；关键条款删除 hard 预警由代码兜底；审定仍由人）
author: nova-core
approved_by: pending-review
---

# rubric（版本影响归纳：不重复 diff 原文，只归纳影响）

输入 = 结构化差异（stats + changes 前 12 条）+ 系统检测的被删条款号。
输出 JSON：`{"impact": [{"point", "severity": hard|soft|info, "kind": risk|score|term}]}`

判定维度：
1. **hard**：改动触及硬性响应（删除资质/保证金/工期承诺条款；响应从承诺改为待定）。
2. **soft**：影响评分项（技术方案段修改/业绩数量变化/方案细节增删）。
3. **info**：常规文字修订、格式调整。
4. **确定性兜底**：被删条款号非空而模型未判 hard → 代码补 hard 预警（不依赖模型找全）。

# acceptance

- golden 20 例：severity 三值判定准确率 ≥ 0.8；structural_diff 增/删/改召回由单测确定性断言
- 落点：只读返回；降级 = LLM 不可用时 diff 照给、归纳显式标记不可用（不静默）
