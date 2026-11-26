---
skill_id: intel.scan
version: v1
domain: report
agents: [a4_intel]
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
description: 竞对情报摘要（C-R09 A4：池内采集条目→情报卡；信号回指来源条目标题——来源可溯；外部内容污点显式，结论仅供人工研判〔D24〕不自动写业务）
author: nova-core
approved_by: pending-review
---

# rubric（情报摘要：信号回指来源，不编造条目外信息）

输入 = 采集条目（title/content，外部内容 taint≥1）。输出 JSON：
`{"brief": "≤200字要点", "signals": [{"point", "item_title"}]}`

判定维度：
1. **signals 逐条回指**：item_title 必须在输入条目标题集合内（不在 = 引用作废，代码置 null）。
2. **情报类型**：竞对动态（中标/扩产/价格）/ 行业政策 / 技术动向——brief 分域归纳。
3. **不编造**：条目没有的信息不写；数字照录条目原文。
4. **污点显式**：结论仅供人工研判（外部内容 Effect 硬上限 CONFIRM_WRITE〔D24〕——摘要落派生层不自动写业务）。

# acceptance

- golden 20 例：signals 来源回指与要点归纳命中 ≥ 0.8
- 落点：ai_derived（kind=intel.brief）+ 触发 #7 信号扫描消费面（每日 8:00 cron）
