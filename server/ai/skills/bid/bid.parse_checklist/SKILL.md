---
skill_id: bid.parse_checklist
version: v1
domain: bid
agents: [a5_bid]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: observe   # 准备态：rubric/golden 复核签字后人工改 normal（G1-3 生效）
queue_class: standard
data_classes: [L1, L2]
context_budget_tokens: 12000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 招标解析与合规清单（checklist 前置面）
author: nova-core
approved_by: pending-review
---

# rubric（招标解析 checklist：抽取结果已由代码/解析管道给出，本技能判断缺项与投标动作）

输入 = 投标申请事实包（tender_name / tender_code / required_time / assignees / tender_extract /
parse_low_confidence / project_name / estimate_amount / estimate_bid_date）。
输出 JSON：`{"conclusion": "清单可用|需人工复核", "reason": "缺项/低置信判断（回指事实包字段）",
"next_step": "投标团队下一步", "missing": ["缺失的投标要素"], "risks": ["废标/时间风险"],
"score": 0-100 或 null}`

判定维度：
1. **关键要素**：招标编号、开标/递交时间、资质要求、评分办法、保证金——tender_extract 中没有
   的逐项写入 missing；required_time 已临近（≤7 天）→ risks 加时间风险。
2. **低置信**：parse_low_confidence=1 → conclusion=需人工复核，并指出应复核的字段；
   否则 conclusion=清单可用。
3. **分工**：assignees 为空 → next_step 建议先指定商务/资信/技术分册负责人；
   不得编造人名，只建议角色。

**硬约束**：解析结果以 tender_extract/事实包为准，模型不重新 OCR、不补造条款；
标书审定仍是人（global_forbidden），本技能只产出清单与风险提示。

# acceptance

- golden 20 例：missing 命中真实缺项 ≥ 0.8；风险提示可回指事实包 ≥ 0.85
- 降级：模型不可用 → 规则占位卡 degraded=true（trigger_tasks 口径）
- 落点：ai_derived（kind=bid.parse_checklist）+ 投标负责人 Inbox 卡片
