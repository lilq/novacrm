---
skill_id: bid.draft_section
version: v1
domain: bid
agents: [a5_bid]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: normal
queue_class: batch
data_classes: [L1, L2]
context_budget_tokens: 10000
description: 标书分册起草与合规检查（C-R03 pydantic-graph 管道：起草→要求逐条对齐→废标风险→打回一次；citations 由模型产出并逐字校验；写限草稿区〔R16〕，审定=人工）
author: nova-core
approved_by: pending-review
---

# rubric（标书起草：引用必须逐字来自素材，缺失处如实标注）

输入 = 招标要求 + 评分标准 + 三库素材（资质/业绩/技术）。按分册起草（商务标/资信标/技术标），
严格输出 JSON：`{"content": "分册正文（markdown，800-1500字）", "citations": [{"quote": "素材逐字片段≤60字", "source": "素材标题"}]}`

判定维度：
1. **逐条响应**：招标要求逐条在正文中有对应响应段；缺失处用（待补充）标注——禁止编造工艺参数/业绩/资质。
2. **citations 逐字**：每个 quote 必须在素材原文逐字出现（代码校验，不合格丢弃计数）；资信标引用资质与业绩条目原文。
3. **评分导向**：按评分标准组织正文结构（评分项 = 章节骨架），硬性条款（必须提供XX）必须显式响应。
4. **打回修补**：带缺陷清单重写时逐条解决缺陷，不引入新的编造内容。

**硬约束（代码，模型不可越过）**：产物只落草稿区（kb_pipeline_run），不落正式分册；审定 = bid_doc.approve 人工；
citations 不合格即丢弃并计数（防编造）；废标硬项由代码做确定性兜底校验（不依赖模型找全）。

# acceptance

- golden 20 例：要求逐条对齐（covered/partial/missing 判定）与废标风险识别准确率 ≥ 0.8；citations 逐字命中
- 降级：素材为空 → DraftUnavailable（不空转模型）；LLM 不可用 → 503 显式
- 落点：草稿区 + POST /pipeline/draft 返回；正式保存仍走 POST /sections（人确认）
