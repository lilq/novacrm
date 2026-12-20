---
name: bid.extract
description: 招标文件结构化抽取（项目名称/截止时间/资质要求/评分点/保证金 + 逐字段原文回指；低置信转人工兜底，不编造）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: bid
  max_effect: READ
  tools:
  - bid.read
  route_key: standard
  budgets:
    max_turns: 4
    max_total_tokens: 10000
  output: structured
  eval_threshold:
    golden_pass: 0.8
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（招标信息抽取：只照录原文，缺失写 null，evidence 逐字回指）

输入 = 招标文件节选（PDF 文本层 / docx / xlsx / OCR 文本）。输出严格 JSON：
`{"project_name": {"value": ..., "evidence": ...}, "deadline": {...}, "qualifications": {...},
"score_points": {...}, "earnest_money": {...}}`。

判定维度：
1. **原文照录**：项目名称不意译、不改写；资质要求/评分点逐条照抄，最多 8/10 条；
   保证金是数字（单位元），原文写「万元」时必须换算。
2. **缺失即 null**：原文没有的字段 `value=null, evidence=null`，禁止根据行业常识补全。
3. **evidence 逐字**：每个非空字段必须给出原文连续片段（≤60 字），代码会做逐字回指校验
   （OCR 吞空格场景按去空白归一化比对）。
4. **时间规范化**：截止时间输出 ISO8601；只到日期的保留日期，不虚构时分。
5. **低置信口径（代码判定，不由模型自评）**：5 字段缺失 ≥2 或 OCR 置信 <0.6 → 转人工兜底队列。

**硬约束（代码，模型不可越过）**：抽取结果只落 `tender_extract` 快照与 `bid_pipeline_run` 草稿区；
解析失败/低置信通知负责人，不静默入库；不执行任何写工具（max_effect=READ）。

# acceptance

- golden 20 例：5 字段命中准确率 ≥0.8；evidence 逐字命中
- 非招标文本：关键字段基本为空（empty_ok），不编造
- 降级：LLM 不可用 → parse_failed / 人工兜底通知（显式，不伪装成功）
