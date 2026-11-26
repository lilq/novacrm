---
skill_id: doc.extract
version: v1
domain: crm
agents: [a4_intel]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: normal
queue_class: standard
data_classes: [L1, L2]
context_budget_tokens: 8000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 票据/合同/资质文档结构化抽取（C-R05：字段+逐字证据；金额算术与校验位由代码校验；低置信进待审；预填草案人确认提交=CW）
author: nova-core
approved_by: pending-review
---

# rubric（文档抽取：原文没有的字段填 null，不编造；每字段附逐字证据）

输入 = 文档文本（docparse 解析产物：合同正文/发票票面 OCR/证书扫描件）。输出 JSON：
每字段 `{"value": ..., "evidence": "原文逐字片段≤50字"}`。

判定维度：
1. **金额**：纯数字（元）；千分位/「元」后缀剥离由代码归一——模型只给原文数值表述剥离后的数字。
2. **日期**：YYYY-MM-DD；「2026年3月15日」→ 2026-03-15。
3. **发票**：价税合计/金额/税额三值必须来自票面数字（算术一致性由代码校验——模型不计算）；税率给票面标注值。
4. **资质**：类型/等级/发证机关/证书编号/有效期逐项对照证书原文；等级用原文表述（一级/贰级照录）。
5. **回款计划**：合同付款条款 → 期次数组；每期 ratio+amount+due，无明确期次条款则空数组。

**硬约束（代码，模型不可越过）**：evidence 不在原文逐字出现 → 该字段证据作废（计数）；
金额算术/发票号位数/税率枚举由代码校验器核对；置信 <0.8 进待审（review）；
本 skill 只读不写——预填草案经人确认后由既有 REST 提交（CW）。

# acceptance

- golden 20 例（合同 6 / 发票 7 / 资质业绩 7）：关键字段值命中与 evidence 逐字回指准确率 ≥ 0.8
- 降级：LLM 不可用 → 503 显式（不做规则盲抽）
- 落点：ai_derived 草案（kind=extract.{kind}）+ 前端预填；人确认提交（CW）
