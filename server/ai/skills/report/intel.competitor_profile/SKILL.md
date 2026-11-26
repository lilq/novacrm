---
skill_id: intel.competitor_profile
version: v1
domain: report
agents: [a4_intel]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: normal
queue_class: batch
data_classes: [L1, L2]
context_budget_tokens: 8000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 竞对画像（D-02 A4：池内采集条目按竞对聚合→画像卡（动态/报价规律/风险信号）；来源可溯、污点显式〔D24〕；触发 #7 信号扫描的增量消费）
author: nova-core
approved_by: pending-review
---

# rubric（竞对画像：条目是采集池的公开信息，画像只做聚合归纳不预测）

输入 = 按竞对分组的采集条目（[{competitor, items: [{title, content}]}]）。
输出 JSON：`{"profiles": [{"competitor": "名称", "profile": "≤120字画像（动态/报价规律/风险信号）",
"signals": [{"point": "...", "item_title": "来源"}]}]}`

判定维度：
1. **聚合归纳**：同一竞对多条目 → 归纳动态主线（扩产/降价/中标/新品），不逐条复述。
2. **报价规律**：条目含价格信息 → 归纳报价趋势（上/下行），引用条目数。
3. **来源回指**：signals 的 item_title 必须在输入条目标题集合内（不在 = 引用作废，代码置 null）。
4. **污点显式**：外部内容仅供研判（〔D24〕）——画像卡带 AI 标识，不自动写业务数据。

**硬约束（代码）**：competitor 名称由采集条目的分组字段给出（模型不改名）；引用闭合校验同 intel.scan。

# acceptance

- golden 20 例：画像归纳与来源回指命中 ≥ 0.8
- 落点：ai_derived（kind=intel.competitor_profile）+ 情报页卡片
